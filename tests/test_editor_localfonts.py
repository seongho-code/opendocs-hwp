"""Hancom's fonts found on the computer and served to the editor (app/localfonts.py, GET /api/localfonts)."""

from __future__ import annotations

import json
import struct
import threading
import urllib.error
import urllib.request

import pytest

from opendocs_hwp.app import localfonts as LF
from opendocs_hwp.app.server import EditorServer


def fake_font(family: str, weight: int = 400, bold: bool = False, italic: bool = False) -> bytes:
    """The parts of a TrueType file the lookup reads (table directory, name, OS/2, head): not a drawable font."""
    def name_table() -> bytes:
        text = family.encode("utf-16-be")
        records = struct.pack(">6H", 3, 1, 0x409, 1, len(text), 0)
        return struct.pack(">HHH", 0, 1, 6 + 12) + records + text
    os2 = struct.pack(">HhH", 4, 500, weight) + bytes(90)
    head = bytes(44) + struct.pack(">H", (1 if bold else 0) | (2 if italic else 0)) + bytes(8)
    tables = [(b"OS/2", os2), (b"head", head), (b"name", name_table())]
    out = struct.pack(">IHHHH", 0x00010000, len(tables), 0, 0, 0)
    offset = 12 + 16 * len(tables)
    body = b""
    for tag, data in tables:
        out += struct.pack(">4sIII", tag, 0, offset + len(body), len(data))
        body += data + bytes(-len(data) % 4)
    return out + body


def test_font_names_weight_and_style_are_read(tmp_path):
    p = tmp_path / "x.ttf"
    p.write_bytes(fake_font("HCR Batang", 700))
    assert LF.read_font_names(p) == ({"HCR Batang"}, 700, False)
    p.write_bytes(fake_font("HCR Dotum", 400, bold=True, italic=True))
    assert LF.read_font_names(p) == ({"HCR Dotum"}, 700, True)
    p.write_bytes(b"not a font at all")
    assert LF.read_font_names(p) is None


def test_only_the_known_families_are_found_once_per_weight(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "HANBatang.ttf").write_bytes(fake_font("HCR Batang"))
    (tmp_path / "sub" / "HANBatangB.TTF").write_bytes(fake_font("HCR Batang", 700))
    (tmp_path / "sub" / "copy.ttf").write_bytes(fake_font("HCR Batang"))  # the same weight again: the first wins
    (tmp_path / "Other.ttf").write_bytes(fake_font("Some Other Face"))
    (tmp_path / "notes.txt").write_bytes(fake_font("HCR Dotum"))  # not a font file name
    found = LF.find_fonts([tmp_path, tmp_path / "missing"])
    assert [(f.family, f.weight, f.path.name) for f in found] == [("HCR Batang", 400, "HANBatang.ttf"),
                                                                  ("HCR Batang", 700, "HANBatangB.TTF")]
    assert found[0].describe()["names"] == ["함초롬바탕", "HCR Batang", "HCRBatang"]


def test_the_lookup_can_be_turned_off_and_takes_extra_folders(tmp_path, monkeypatch):
    (tmp_path / "a.ttf").write_bytes(fake_font("HCR Dotum"))
    monkeypatch.setenv("OPENDOCS_HWP_FONT_DIRS", str(tmp_path))
    assert tmp_path in LF.default_dirs()
    monkeypatch.setenv("OPENDOCS_HWP_LOCAL_FONTS", "1")
    fonts = LF.LocalFonts().fonts  # the folders given come before the Hancom apps' own, so their files win
    assert [f.path for f in fonts if (f.family, f.weight) == ("HCR Dotum", 400)] == [tmp_path / "a.ttf"]
    monkeypatch.setenv("OPENDOCS_HWP_LOCAL_FONTS", "0")
    assert LF.LocalFonts().fonts == []


@pytest.fixture()
def served(tmp_path):
    data = fake_font("HCR Batang")
    (tmp_path / "HANBatang.ttf").write_bytes(data)
    srv = EditorServer(0)
    srv.local_fonts = LF.LocalFonts(dirs=[tmp_path], enabled=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, data
    srv.shutdown()
    srv.server_close()


def get(srv, path, token=True):
    port = srv.server_address[1]
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}",
                                 headers={"X-OpenDocs-Token": srv.session.token} if token else {})
    with urllib.request.urlopen(req) as res:
        return res.status, dict(res.headers), res.read()


def test_the_server_lists_and_hands_out_the_files(served):
    srv, data = served
    status, _, body = get(srv, "/api/localfonts")
    assert status == 200
    assert json.loads(body) == {"fonts": [{"id": 0, "family": "HCR Batang", "names": ["함초롬바탕", "HCR Batang", "HCRBatang"],
                                           "weight": 400, "style": "normal", "size": len(data)}]}
    status, headers, body = get(srv, "/api/localfonts/0")
    assert (status, headers["Content-Type"], body) == (200, "font/ttf", data)
    assert headers["Cache-Control"] == "private, max-age=86400"
    for bad in ("/api/localfonts/1", "/api/localfonts/..%2Fx", "/api/localfonts/-1"):
        with pytest.raises(urllib.error.HTTPError) as err:
            get(srv, bad)
        assert err.value.code == 404
    with pytest.raises(urllib.error.HTTPError) as err:
        get(srv, "/api/localfonts/0", token=False)
    assert err.value.code == 403
    # every other answer keeps "no-store"
    assert get(srv, "/api/localfonts")[1]["Cache-Control"] == "no-store"


# ---- in the browser: a served font is used for the faces it stands for ----------------------------------------------

MONO_FONTS = ["/System/Library/Fonts/Supplemental/Andale Mono.ttf", "/Library/Fonts/Andale Mono.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "/usr/share/fonts/dejavu/DejaVuSansMono.ttf",
              "C:/Windows/Fonts/consola.ttf", "C:/Windows/Fonts/cour.ttf"]


def test_a_served_font_draws_and_measures_the_face_it_stands_for(tmp_path):
    """A monospaced font served as 함초롬바탕: the editor loads it before the first layout, counts the face as installed
    and measures with it ('i' as wide as 'W', which no 함초롬 width table says)."""
    from cdp import Chrome, CDPError, find_chrome
    from opendocs_hwp import HwpxDocument
    from test_editor_e2e import Page

    if find_chrome() is None:
        pytest.skip("Chrome/Chromium not installed")
    found = next(((p, LF.read_font_names(p)) for p in map(__import__("pathlib").Path, MONO_FONTS)
                  if p.is_file() and LF.read_font_names(p)), None)
    if found is None:
        pytest.skip("no monospaced TrueType font found to stand in")
    src, (names, _, _) = found
    folder = tmp_path / "fonts"
    folder.mkdir()
    (folder / src.name).write_bytes(src.read_bytes())
    family = sorted(names)[0]
    srv = EditorServer(0)
    srv.local_fonts = LF.LocalFonts(dirs=[folder], families={family: ["함초롬바탕", "HCR Batang"]}, enabled=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        chrome = Chrome(1000, 800)
    except CDPError as exc:
        srv.shutdown()
        srv.server_close()
        pytest.skip(f"Chrome did not start: {exc}")
    try:
        path = tmp_path / "plain.hwpx"
        doc = HwpxDocument()
        doc.add_paragraph("가나다 iW")
        path.write_bytes(doc.to_bytes())
        Page(chrome, srv, path)
        got = chrome.js("""(async () => {
          const F = await import('/js/fonts.js');
          const faces = new Set(editor.doc.charShapes.flatMap(cs => cs.faces));
          return {uses: faces.has('함초롬바탕'), installed: F.isInstalled('함초롬바탕'), alias: F.isInstalled('HCR Batang'),
                  other: F.isInstalled('함초롬돋움'), stack: F.fontStack('함초롬바탕'),
                  i: F.width100('함초롬바탕', false, false, 'i'), W: F.width100('함초롬바탕', false, false, 'W'),
                  status: [...document.fonts].filter(f => f.family.includes('odh-local-')).map(f => f.status)};
        })()""")
    finally:
        chrome.close()
        srv.shutdown()
        srv.server_close()
    assert got["uses"], "the new document's text is in 함초롬바탕"
    assert (got["installed"], got["alias"]) == (True, True)
    assert got["stack"].startswith(f'"odh-local-{family}"')
    assert got["status"] == ["loaded"]
    assert abs(got["i"] - got["W"]) < 0.01 and 40 < got["i"] < 70
