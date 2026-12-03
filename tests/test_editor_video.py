"""Video objects (server side): upload and serving (type, Range), new local and web videos in both formats, reading
them back, byte-identical saves, moving and resizing, refused input, the conversions HWPX <-> HWP 5.0, the FileHeader
bit, the validators, and unknown VIDEO_DATA records. The browser side is in test_editor_video_e2e.py."""

from __future__ import annotations

import copy
import http.client
import io
import json
import re
import socket
import struct
import threading
import zipfile

import pytest

from opendocs_hwp.app import video as VID
from opendocs_hwp.app.pictures import MAX_IMAGE_BYTES, UploadStore
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import CompoundFile
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert_ex
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.archive import HwpxPackage
from opendocs_hwp.hwpx.validate import validate_hwpx

import video_lib
from test_editor_ole import oles_of, pos, with_items
from test_editor_pictures import check, make_file, upload
from test_editor_server import request
from test_editor_tables import FORMATS, open_doc, save
from test_hwp5_writer import png


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def post_video(srv, doc_id, data, *, token=True):
    port = srv.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers = {"Host": f"127.0.0.1:{port}"}
    if token:
        headers["X-OpenDocs-Token"] = srv.session.token
    conn.request("POST", f"/api/doc/{doc_id}/video", body=data, headers=headers)
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    return resp.status, json.loads(body) if body[:1] == b"{" else body


def fetch(srv, doc_id, key, headers=None):
    port = srv.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request("GET", f"/api/doc/{doc_id}/bin/{key}?t={srv.session.token}",
                 headers={"Host": f"127.0.0.1:{port}", **(headers or {})})
    resp = conn.getresponse()
    body = resp.read()
    out = (resp.status, dict(resp.getheaders()), body)
    conn.close()
    return out


def new_video(spec: dict, tmp: str = "v1", inline: bool = True, **kw) -> dict:
    return {"tmp": tmp, "cs": 0, "kind": "ole", "inline": inline, "width": 12000, "height": 7000, "zOrder": 0,
            "outMargin": [0, 0, 0, 0], "pos": pos(), "className": "동영상", "video": spec} | kw


MP4 = video_lib.tiny_mp4()


def saved_video(server, tmp_path, hwp, spec=None, **kw):
    """A document with one new local video (and a poster), saved and reopened: (path, doc, upload infos)."""
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    status, vid = post_video(server, doc["id"], MP4)
    assert status == 200, vid
    status, img = upload(server, doc["id"], png(40, 22))
    assert status == 200
    spec = spec or {"type": "local", "file": vid["id"], "poster": img["id"]}
    save(server, doc, with_items(doc, new_video(spec, **kw)))
    return path, open_doc(server, path), (vid, img)


# -- the library --------------------------------------------------------------------


def test_format_detection_by_bytes():
    assert VID.detect(MP4) == "mp4"
    for fmt in ("webm", "avi", "wmv", "mov", "mp4"):
        assert VID.detect(video_lib.fake(fmt)) == fmt
    for bad in (b"", b"hello world, not a video", png(8, 8), b"\x1a\x45\xdf\xa3mkv only"):
        with pytest.raises(Exception):
            VID.detect(bad)
    assert VID.mime_of("a.MP4") == "video/mp4" and VID.mime_of("x", "video/webm") == "video/webm"
    assert VID.mime_of("a.bin", "application/octet-stream") == "application/octet-stream"


def test_web_tags():
    assert VID.web_url("https://example.com/v.mp4") == "https://example.com/v.mp4"
    assert VID.web_url('<iframe src="https://www.youtube.com/embed/abc" width="560"></iframe>') == "https://www.youtube.com/embed/abc"
    assert VID.web_url("javascript:alert(1)") == ""
    for bad in ("", "  ", "ftp://x/y", "x" * 5000, "https://a/\x01b", 7):
        with pytest.raises(Exception):
            VID.check_tag(bad)


def test_video_record_round_trip():
    local = VID.record_data("local", 3, 2)
    assert VID.parse_record(local) == {"type": "local", "file": 3, "poster": 2, "tag": ""}
    web = VID.record_data("web", 0, 4, "https://예.kr/v")
    assert VID.parse_record(web) == {"type": "web", "file": None, "poster": 4, "tag": "https://예.kr/v"}
    for bad in (b"", b"\x00\x00\x00", struct.pack("<i", 5), struct.pack("<iH", 1, 50), struct.pack("<ii", 0, 1)[:6]):
        assert VID.parse_record(bad) is None


def test_default_poster_is_a_png_and_the_tiny_mp4_decodes_as_isom():
    from opendocs_hwp.hwpx.picture import image_info

    info = image_info(VID.default_poster())
    assert (info.format, info.width_px, info.height_px) == ("png", 320, 180)
    assert MP4[4:8] == b"ftyp" and b"moov" in MP4[:400] and b"mdat" in MP4


def test_uploads_share_one_budget_and_limit():
    store = UploadStore()
    up = store.add_video(MP4)
    assert up.id == "v1" and store.get_video("v1") is up and store.get("v1") is None and store.any("v1") is up
    with pytest.raises(Exception):
        store.add_video(b"x" * 100)
    with pytest.raises(Exception):
        store.add_video(MP4 + b"\x00" * MAX_IMAGE_BYTES)


# -- upload and serving -------------------------------------------------------------


@FORMATS
def test_upload_serves_the_right_type_and_ranges(server, tmp_path, hwp):
    doc = open_doc(server, make_file(tmp_path, hwp))
    status, info = post_video(server, doc["id"], MP4)
    assert status == 200 and info == {"id": "v1", "format": "mp4", "mime": "video/mp4", "size": len(MP4)}
    status, headers, body = fetch(server, doc["id"], "v1")
    assert status == 200 and headers["Content-Type"] == "video/mp4" and body == MP4
    assert headers["Accept-Ranges"] == "bytes"
    status, headers, body = fetch(server, doc["id"], "v1", {"Range": "bytes=10-19"})
    assert status == 206 and body == MP4[10:20] and headers["Content-Range"] == f"bytes 10-19/{len(MP4)}"
    status, headers, body = fetch(server, doc["id"], "v1", {"Range": "bytes=-5"})
    assert status == 206 and body == MP4[-5:]
    status, headers, body = fetch(server, doc["id"], "v1", {"Range": f"bytes={len(MP4) - 3}-"})
    assert status == 206 and body == MP4[-3:]
    status, headers, _ = fetch(server, doc["id"], "v1", {"Range": f"bytes={len(MP4) + 5}-"})
    assert status == 416 and headers["Content-Range"] == f"bytes */{len(MP4)}"
    status, _, body = fetch(server, doc["id"], "v1", {"Range": "bytes=oops"})
    assert status == 200 and body == MP4
    assert fetch(server, doc["id"], "v9")[0] == 404


@FORMATS
@pytest.mark.parametrize("fmt", ["webm", "avi", "wmv", "mov"])
def test_every_format_is_accepted_with_its_type(server, tmp_path, hwp, fmt):
    doc = open_doc(server, make_file(tmp_path, hwp))
    status, info = post_video(server, doc["id"], video_lib.fake(fmt))
    assert status == 200 and info["format"] == fmt and info["mime"] == VID.FORMATS[fmt]
    assert fetch(server, doc["id"], info["id"])[1]["Content-Type"] == VID.FORMATS[fmt]


def test_bad_uploads_are_refused(server, tmp_path):
    doc = open_doc(server, make_file(tmp_path, False))
    for body in (b"", b"plain text", png(10, 10), b"\x1a\x45\xdf\xa3 matroska"):
        status, info = post_video(server, doc["id"], body)
        assert status == 400 and "error" in info, body[:10]
    assert post_video(server, doc["id"], MP4, token=False)[0] == 403
    sock = socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=10)
    sock.sendall((f"POST /api/doc/{doc['id']}/video HTTP/1.1\r\nHost: 127.0.0.1:{server.server_address[1]}\r\n"
                  f"X-OpenDocs-Token: {server.session.token}\r\nContent-Length: {MAX_IMAGE_BYTES + 1}\r\n\r\n").encode())
    assert sock.recv(64).startswith(b"HTTP/1.1 413")  # refused without reading the body
    sock.close()
    assert request(server, "POST", "/api/doc/nope/video", None)[0] in (400, 404)


# -- new videos ---------------------------------------------------------------------


@FORMATS
def test_a_new_local_video_with_a_poster_is_saved_and_read_back(server, tmp_path, hwp):
    path, doc, (vid, img) = saved_video(server, tmp_path, hwp)
    (back,) = oles_of(check(path, hwp))
    v = back["video"]
    assert v["type"] == "local" and v["format"] == "mp4" and v["mime"] == "video/mp4" and v["url"] == ""
    assert back["className"] == "동영상" and back["src"] == v["poster"] and v["poster"] and v["file"]
    assert (back["inline"], back["width"], back["height"]) == (True, 12000, 7000)
    # the stored file is the one that was uploaded, served with the video type
    status, headers, body = fetch(server, doc["id"], v["file"])
    assert status == 200 and body == MP4 and headers["Content-Type"] == "video/mp4"
    status, headers, body = fetch(server, doc["id"], v["poster"])
    assert status == 200 and headers["Content-Type"] == "image/png"
    assert fetch(server, doc["id"], v["file"], {"Range": "bytes=0-7"})[2] == MP4[:8]
    if hwp:
        header = R.FileHeader.parse(CompoundFile.open(path.read_bytes()).read("FileHeader"))
        assert header.flags & R.FLAG_VIDEO
    else:
        pkg = HwpxPackage.open(path.read_bytes())
        el = next(e for e in pkg.xml("Contents/section0.xml").root.iter() if e.tag.endswith("}video"))
        assert el.get("videotype") == "Local" and el.get("fileIDRef") in {m.id for m in pkg.manifest()}
        assert next(m for m in pkg.manifest() if m.id == el.get("fileIDRef")).media_type == "video/mp4"


@FORMATS
def test_a_new_video_without_a_poster_gets_a_plain_one(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    _, vid = post_video(server, doc["id"], MP4)
    save(server, doc, with_items(doc, new_video({"type": "local", "file": vid["id"], "poster": None})))
    (back,) = oles_of(check(path, hwp))
    status, headers, body = fetch(server, open_doc(server, path)["id"], back["video"]["poster"])
    assert status == 200 and body[:8] == b"\x89PNG\r\n\x1a\n"


@FORMATS
def test_a_new_web_video(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    tag = '<iframe src="https://www.youtube.com/embed/abc123" width="560" height="315"></iframe>'
    save(server, doc, with_items(doc, new_video({"type": "web", "tag": tag, "poster": None})))
    (back,) = oles_of(check(path, hwp))
    v = back["video"]
    assert v["type"] == "web" and v["tag"] == tag and v["url"] == "https://www.youtube.com/embed/abc123"
    assert v["file"] is None and v["poster"]
    if hwp:
        assert HwpFile.open(path).header.flags & R.FLAG_VIDEO
    else:
        pkg = HwpxPackage.open(path.read_bytes())
        el = next(e for e in pkg.xml("Contents/section0.xml").root.iter() if e.tag.endswith("}video"))
        assert el.get("videotype") == "Web" and el.get("tag") == tag and not el.get("fileIDRef")


@FORMATS
def test_a_floating_video(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    _, vid = post_video(server, doc["id"], MP4)
    item = new_video({"type": "local", "file": vid["id"], "poster": None}, inline=False,
                     pos=pos(horzRelTo="PAGE", vertRelTo="PAGE", horzOffset=5000, vertOffset=7000, textWrap="SQUARE"))
    save(server, doc, with_items(doc, item))
    (back,) = oles_of(check(path, hwp))
    assert back["inline"] is False and back["pos"]["horzOffset"] == 5000 and back["pos"]["vertOffset"] == 7000
    assert back["pos"]["textWrap"] == "SQUARE" and back["video"]["type"] == "local"


@FORMATS
def test_two_videos_and_the_same_file_twice(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    _, vid = post_video(server, doc["id"], MP4)
    _, vid2 = post_video(server, doc["id"], video_lib.tiny_mp4(frames=3))
    items = [new_video({"type": "local", "file": vid["id"], "poster": None}, "a"),
             new_video({"type": "local", "file": vid["id"], "poster": None}, "b"),
             new_video({"type": "local", "file": vid2["id"], "poster": None}, "c")]
    save(server, doc, with_items(doc, *items))
    back = oles_of(check(path, hwp))
    assert len(back) == 3
    doc2 = open_doc(server, path)
    bodies = [fetch(server, doc2["id"], b["video"]["file"])[2] for b in back]
    assert bodies[0] == bodies[1] == MP4 and bodies[2] == video_lib.tiny_mp4(frames=3)


@FORMATS
@pytest.mark.parametrize("change", [
    lambda it: it.update(video={"type": "other"}),
    lambda it: it.update(video={"type": "local", "file": "v77", "poster": None}),
    lambda it: it.update(video={"type": "local", "file": None, "poster": None}),
    lambda it: it.update(video={"type": "local", "file": "u1", "poster": None}),
    lambda it: it.update(video={"type": "local", "file": "v1", "poster": "v1"}),
    lambda it: it.update(video={"type": "local", "file": "v1", "poster": "u99"}),
    lambda it: it.update(video={"type": "web", "tag": "ftp://nope", "poster": None}),
    lambda it: it.update(video={"type": "web", "tag": "", "poster": None}),
    lambda it: it.update(video={"type": "web", "tag": 5, "poster": None}),
    lambda it: it.update(video="movie"),
    lambda it: it.update(width=0),
    lambda it: it.update(height=10 ** 9),
    lambda it: it.update(inline="yes"),
    lambda it: it.update(width="12000"),
])
def test_bad_new_videos_are_refused_and_nothing_is_written(server, tmp_path, hwp, change):
    path = make_file(tmp_path, hwp)
    before = path.read_bytes()
    doc = open_doc(server, path)
    _, vid = post_video(server, doc["id"], MP4)
    assert vid["id"] == "v1"
    upload(server, doc["id"], png(8, 8))
    item = new_video({"type": "local", "file": "v1", "poster": "u1"})
    change(item)
    model = with_items(doc, item)
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 400 and "error" in body
    assert path.read_bytes() == before
    # the refused save left the document usable: a good video can still be saved
    save(server, doc, with_items(doc, new_video({"type": "local", "file": "v1", "poster": "u1"})))
    assert len(oles_of(check(path, hwp))) == 1


# -- known videos -------------------------------------------------------------------


@FORMATS
def test_an_untouched_video_is_saved_byte_identical(server, tmp_path, hwp):
    path, doc, _ = saved_video(server, tmp_path, hwp)
    before = path.read_bytes()
    save(server, doc, doc["model"])
    assert path.read_bytes() == before


@FORMATS
def test_a_video_can_be_moved_and_resized(server, tmp_path, hwp):
    path, doc, _ = saved_video(server, tmp_path, hwp)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    it.update(inline=False, width=20000, height=11000)
    it["pos"] = pos(horzRelTo="PAGE", vertRelTo="PAGE", horzOffset=3000, vertOffset=4000, textWrap="BEHIND_TEXT")
    save(server, doc, model)
    (back,) = oles_of(check(path, hwp))
    assert (back["inline"], back["width"], back["height"]) == (False, 20000, 11000)
    assert back["pos"]["horzOffset"] == 3000 and back["pos"]["textWrap"] == "BEHIND_TEXT"
    assert back["video"]["type"] == "local" and back["video"]["file"]


@FORMATS
def test_a_video_can_be_deleted(server, tmp_path, hwp):
    path, doc, _ = saved_video(server, tmp_path, hwp)
    model = copy.deepcopy(doc["model"])
    for p in model["sections"][0]["paragraphs"]:
        p["items"] = [i for i in p["items"] if i.get("kind") != "ole"]
    save(server, doc, model)
    assert oles_of(check(path, hwp)) == []


# -- conversion ---------------------------------------------------------------------


def stream_names(data: bytes) -> list[str]:
    return [s for s in CompoundFile.open(data).streams() if s.startswith("BinData/")]


@FORMATS
def test_videos_convert_between_the_formats(server, tmp_path, hwp):
    path, doc, _ = saved_video(server, tmp_path, hwp)
    src = oles_of(load(path.read_bytes()).export())[0]
    if hwp:
        data, warnings = convert_ex(path.read_bytes())
        assert validate_hwpx(data) == [] and warnings == []
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            assert any(n.startswith("BinData/video") and n.endswith(".mp4") for n in z.namelist())
            assert "<hp:video " in z.read("Contents/section0.xml").decode()
    else:
        data = hwpx_to_hwp(path.read_bytes())
        assert validate_hwp(data) == []
        assert HwpFile.open(data).header.flags & R.FLAG_VIDEO
        assert any(n.endswith(".mp4") for n in stream_names(data))
    (dst,) = oles_of(load(data).export())
    assert dst["video"]["type"] == "local" and dst["video"]["format"] == "mp4" and dst["video"]["mime"] == "video/mp4"
    assert (dst["width"], dst["height"]) == (src["width"], src["height"])
    assert load(data).binary(dst["video"]["file"])[0] == MP4
    assert load(data).binary(dst["video"]["poster"])[0][:8] == b"\x89PNG\r\n\x1a\n"


@FORMATS
def test_web_videos_convert_between_the_formats(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    tag = "https://vimeo.com/12345"
    save(server, doc, with_items(doc, new_video({"type": "web", "tag": tag, "poster": None})))
    if hwp:
        data, warnings = convert_ex(path.read_bytes())
        assert validate_hwpx(data) == [] and warnings == []
    else:
        data = hwpx_to_hwp(path.read_bytes())
        assert validate_hwp(data) == []
        assert HwpFile.open(data).header.flags & R.FLAG_VIDEO
    (dst,) = oles_of(load(data).export())
    assert dst["video"]["type"] == "web" and dst["video"]["tag"] == tag and dst["video"]["url"] == tag


def test_a_linked_video_file_converts_as_a_link_record_and_back(server, tmp_path):
    """한글 lists a linked video as a manifest item with isEmbeded="0" and a path outside the package (the hwpxlib
    SimpleVideo sample). HWP 5.0 gets a LINK BIN_DATA record (type 0, the path twice, no stream) in its place in the
    numbering, and converting back gives the same kind of manifest item."""
    path, _, _ = saved_video(server, tmp_path, False)
    outside = "C:\\videos\\clip.mp4"
    buf = io.BytesIO()
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        hpf = zin.read("Contents/content.hpf").decode()
        (mp4,) = [n for n in zin.namelist() if n.endswith(".mp4")]
        item = re.search(f'<opf:item [^>]*href="{re.escape(mp4)}"[^>]*>', hpf).group(0)
        hpf = hpf.replace(item, re.sub(r'isEmbeded="1"', 'isEmbeded="0"', item.replace(mp4, outside)))
        assert 'isEmbeded="0"' in hpf
        for info in zin.infolist():
            if info.filename != mp4:
                zout.writestr(info, hpf if info.filename == "Contents/content.hpf" else zin.read(info))
    linked = buf.getvalue()
    assert validate_hwpx(linked) == []

    data = hwpx_to_hwp(linked)
    assert validate_hwp(data) == []
    kinds = [struct.unpack_from("<H", r.data)[0] & 0xF for r in HwpFile.open(data).records("DocInfo")
             if r.tag == R.TAG_BIN_DATA]
    assert 0 in kinds
    assert not any(n.endswith(".mp4") for n in stream_names(data))

    back, warnings = convert_ex(data)
    assert validate_hwpx(back) == [] and warnings == []
    with zipfile.ZipFile(io.BytesIO(back)) as z:
        hpf = z.read("Contents/content.hpf").decode()
        assert f'href="{outside}"' in hpf
        assert 'isEmbeded="0"' in hpf
        assert not any(n.endswith(".mp4") for n in z.namelist())
    assert hwpx_to_hwp(back)  # and once more


def test_the_converted_video_can_be_edited_again(server, tmp_path):
    """HWPX video -> HWP -> move it -> HWPX: every step keeps the video."""
    path, doc, _ = saved_video(server, tmp_path, False)
    hwp = tmp_path / "b.hwp"
    hwp.write_bytes(hwpx_to_hwp(path.read_bytes()))
    doc = open_doc(server, hwp)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    it["width"] = 15000
    save(server, doc, model)
    data, _ = convert_ex(hwp.read_bytes())
    (back,) = oles_of(load(data).export())
    assert back["width"] == 15000 and load(data).binary(back["video"]["file"])[0] == MP4


@FORMATS
def test_no_video_flag_without_video(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    if hwp:
        assert not HwpFile.open(path).header.flags & R.FLAG_VIDEO
        data = path.read_bytes()
        assert validate_hwp(data) == []


# -- unknown records and the validators ---------------------------------------------


def test_unknown_video_records_keep_a_byte_identical_round_trip(server, tmp_path):
    """A VIDEO_DATA record the editor cannot read (a type this code does not know) is kept as it is."""
    path, doc, _ = saved_video(server, tmp_path, True)
    hwp = HwpFile.open(path)
    sec = hwp.sections[0]
    rec = next(r for r in sec.records if r.tag == R.TAG_VIDEO_DATA)
    rec.data = struct.pack("<i", 7) + b"\x01\x02\x03\x04\x05\x06"
    sec._changed()
    odd = tmp_path / "odd.hwp"
    odd.write_bytes(hwp.to_bytes())
    d = open_doc(server, odd)
    assert oles_of(d["model"]) == []  # not readable: shown as an unknown drawing object, not as a video
    before = odd.read_bytes()
    save(server, d, d["model"])
    assert odd.read_bytes() == before
    again = HwpFile.open(odd)
    assert next(r for r in again.sections[0].records if r.tag == R.TAG_VIDEO_DATA).data == rec.data


def test_the_hwp_validator_checks_video_records(server, tmp_path):
    path, doc, _ = saved_video(server, tmp_path, True)
    good = path.read_bytes()
    assert validate_hwp(good) == []

    def broken(edit):
        hwp = HwpFile.open(good)
        edit(hwp)
        return validate_hwp(hwp.to_bytes())

    def bad_id(hwp):
        sec = hwp.sections[0]
        next(r for r in sec.records if r.tag == R.TAG_VIDEO_DATA).data = VID.record_data("local", 99, 0)
        sec._changed()

    issues = broken(bad_id)
    assert any("BinData 99" in i.message for i in issues)

    def unreadable(hwp):
        sec = hwp.sections[0]
        next(r for r in sec.records if r.tag == R.TAG_VIDEO_DATA).data = b"\x00\x00"
        sec._changed()

    issues = broken(unreadable)  # an unknown record is kept, so it is a warning and not an error
    assert [i.severity for i in issues] == ["warning"] and "kept as it is" in issues[0].message

    def no_flag(hwp):
        hwp.header.flags &= ~R.FLAG_VIDEO
        hwp.cfb.write("FileHeader", hwp.header.to_bytes())

    issues = broken(no_flag)
    assert [i.severity for i in issues] == ["warning"] and "bit 16" in issues[0].message


def test_the_hwpx_validator_checks_video_elements(server, tmp_path):
    path, doc, _ = saved_video(server, tmp_path, False)
    good = path.read_bytes()
    assert validate_hwpx(good) == []

    def broken(**attrs):
        pkg = HwpxPackage.open(good)
        text = pkg.read("Contents/section0.xml").decode()
        start = text.index("<hp:video ")
        end = text.index(">", start)
        tag = text[start:end]
        for k, v in attrs.items():
            import re

            tag = re.sub(rf'{k}="[^"]*"', f'{k}="{v}"', tag)
        pkg.write("Contents/section0.xml", (text[:start] + tag + text[end:]).encode())
        return validate_hwpx(pkg.to_bytes())

    assert any("fileIDRef" in i.message for i in broken(fileIDRef="nope"))
    assert any("imageIDRef" in i.message for i in broken(imageIDRef="nope"))
    assert any("neither Local nor Web" in i.message for i in broken(videotype="Film"))
    assert any("no tag" in i.message for i in broken(videotype="Web", tag=""))
