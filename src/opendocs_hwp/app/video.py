"""Video objects (동영상) in the editor, shared by the HWPX and HWP 5.0 adapters.

A video is an OLE-like object item (``kind == "ole"``, placed, selected, moved and sized like a picture) with a
``video`` field and no ``chart``::

    {"kind": "ole", ..., "className": "동영상", "src": "<poster key or None>",
     "video": {"type": "local" | "web", "file": "<key>" | None, "poster": "<key>" | None,
               "tag": "<web tag or address>", "url": "<http(s) address found in tag>", "format": "mp4", "mime": "video/mp4"}}

Keys name binaries that ``GET /api/doc/<id>/bin/<key>`` serves (with ``Range`` support, so ``<video>`` can seek): a
manifest id in HWPX, a BinData storage id in HWP 5.0, or the id of an upload (``v1`` for videos, ``u1`` for images).

Upload protocol (see server.py): ``POST /api/doc/<id>/video`` with the raw bytes of an mp4, webm, mov, avi or wmv file
(up to 20 MB, the limit of images; the uploads of one document together count against one budget) returns
``{"id": "v1", "format": "mp4", "mime": "video/mp4", "size": n}``. The format comes from the bytes, not the name.

A new video item (new-control protocol, see common.py) is
``{"tmp", "cs", "kind": "ole", "inline", "width", "height", "video": {"type": "local", "file": "v1", "poster": "u2" | None}}``
or ``video: {"type": "web", "tag": "https://...", "poster": ...}``. Without a poster the server draws a plain one (a dark
16:9 picture with a play symbol), so 한글 always has a thumbnail to show.

File layout:

* [스펙 4.3.9.8] HWP 5.0: a ``gso `` control with a SHAPE_COMPONENT (``$vid``) and a ``HWPTAG_VIDEO_DATA`` record
  (INT32 type 0 local / 1 web; local: UINT16 BinData id of the video, UINT16 BinData id of the thumbnail; web: the tag as
  a WCHAR string, UINT16 BinData id of the thumbnail). FileHeader bit 16 says the document has video.
* HWPX: ``hp:video`` with ``videotype`` (``Local``/``Web``), ``fileIDRef``, ``imageIDRef`` and ``tag``, which are the names
  the task and hwpxlib use; no schema is public [추정].
"""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass

from .common import EditError

MAX_TAG = 4000
#: format -> (media type, extension of the BinData item)
FORMATS = {"mp4": "video/mp4", "webm": "video/webm", "mov": "video/quicktime", "avi": "video/x-msvideo",
           "wmv": "video/x-ms-wmv"}
EXT_MIME = {**FORMATS, "m4v": "video/mp4", "asf": "video/x-ms-asf", "mpg": "video/mpeg", "mpeg": "video/mpeg",
            "mkv": "video/x-matroska", "ogv": "video/ogg", "3gp": "video/3gpp", "flv": "video/x-flv"}
_ASF = bytes.fromhex("3026b2758e66cf11a6d900aa0062ce6c")
_URL = re.compile(r"https?://[^\s\"'<>\\]+", re.I)


def detect(data: bytes) -> str:
    """The format of a video file from its first bytes: mp4, webm, mov, avi or wmv; EditError for anything else."""
    if not data:
        raise EditError("the video is empty")
    head = data[:64]
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return "mov" if data[8:12] == b"qt  " else "mp4"
    if len(data) >= 12 and data[4:8] in (b"moov", b"mdat", b"wide", b"free", b"skip"):
        return "mov"  # QuickTime files without an ftyp box
    if head[:4] == b"\x1a\x45\xdf\xa3":
        if b"webm" in data[:200]:
            return "webm"
        raise EditError("only WebM is accepted of the Matroska family")
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return "avi"
    if head[:16] == _ASF:
        return "wmv"
    raise EditError("only mp4, webm, mov, avi and wmv videos can be inserted")


def mime_of(name: str, declared: str | None = None) -> str:
    """The media type to serve a stored video with: the declared one when it is a video type, else by extension."""
    if declared and declared.startswith("video/"):
        return declared
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else name.lower()
    return EXT_MIME.get(ext, "application/octet-stream")


def is_video_name(name: str) -> bool:
    return ("." in name and name.rsplit(".", 1)[-1].lower() in EXT_MIME)


def web_url(tag: str) -> str:
    """The first http(s) address in a web tag (an address, or the ``src`` of an embed code); '' if there is none."""
    m = _URL.search(tag or "")
    return m.group(0).rstrip(".,;)") if m else ""


def check_tag(tag: object) -> str:
    if not isinstance(tag, str) or not tag.strip():
        raise EditError("a web video needs an address")
    if len(tag) > MAX_TAG:
        raise EditError("the web video tag is too long")
    if any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF or ord(c) in (0xFFFE, 0xFFFF) for c in tag):
        raise EditError("the web video tag has characters that cannot be stored")
    if not web_url(tag):
        raise EditError("the web video needs an http:// or https:// address")
    return tag.strip()


@dataclass(frozen=True)
class VideoUpload:
    id: str
    data: bytes
    format: str

    @property
    def media_type(self) -> str:
        return FORMATS[self.format]


def info(video: dict | None) -> dict | None:
    """A normalized ``video`` dict for the model (key order and fields fixed)."""
    if video is None:
        return None
    out = {"type": video["type"], "file": video.get("file"), "poster": video.get("poster"), "tag": video.get("tag", ""),
           "url": web_url(video.get("tag", "")) if video["type"] == "web" else "", "format": video.get("format", ""),
           "mime": video.get("mime", "")}
    return out


# ---------------------------------------------------------------------------
# HWP 5.0 record (spec 4.3.9.8, tables 123-126)
# ---------------------------------------------------------------------------


def parse_record(d: bytes) -> dict | None:
    """HWPTAG_VIDEO_DATA -> {"type", "file" (BinData id), "poster" (BinData id), "tag"}, None when it cannot be read."""
    try:
        (kind,) = struct.unpack_from("<i", d, 0)
        if kind == 0 and len(d) >= 8:
            file_id, thumb = struct.unpack_from("<HH", d, 4)
            return {"type": "local", "file": file_id, "poster": thumb, "tag": ""}
        if kind == 1 and len(d) >= 6:
            (n,) = struct.unpack_from("<H", d, 4)
            if len(d) >= 6 + 2 * n + 2:
                tag = d[6: 6 + 2 * n].decode("utf-16-le")
                (thumb,) = struct.unpack_from("<H", d, 6 + 2 * n)
                return {"type": "web", "file": None, "poster": thumb, "tag": tag}
    except (struct.error, UnicodeDecodeError):
        return None
    return None


def record_data(kind: str, file_id: int, poster_id: int, tag: str = "") -> bytes:
    """The HWPTAG_VIDEO_DATA bytes of a local (BinData ids) or web (tag) video."""
    if kind == "web":
        raw = tag.encode("utf-16-le")
        return struct.pack("<iH", 1, len(raw) // 2) + raw + struct.pack("<H", poster_id)
    return struct.pack("<iHH", 0, file_id, poster_id)


# ---------------------------------------------------------------------------
# New videos
# ---------------------------------------------------------------------------


def check_new(it: dict, uploads) -> tuple[dict, object | None, object | None, int, int]:
    """(``video`` dict, the video upload or None, the poster upload or None, width, height) of a new video item."""
    video = it.get("video")
    if not isinstance(video, dict) or video.get("type") not in ("local", "web"):
        raise EditError("the video object has no type")
    for k in ("width", "height"):
        v = it.get(k)
        if not (isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 0xFFFFFF):
            raise EditError("bad video size")
    if not isinstance(it.get("inline"), bool):
        raise EditError("inline must be true or false")
    up = None
    tag = ""
    if video["type"] == "local":
        up = uploads.get_video(video.get("file")) if isinstance(video.get("file"), str) else None
        if up is None:
            raise EditError(f"the video refers to a file that was not uploaded: {video.get('file')!r}")
    else:
        tag = check_tag(video.get("tag"))
    poster = None
    if video.get("poster") not in (None, ""):
        poster = uploads.get(video["poster"]) if isinstance(video["poster"], str) else None
        if poster is None:
            raise EditError(f"the poster is not an uploaded image: {video.get('poster')!r}")
    return {"type": video["type"], "tag": tag}, up, poster, it["width"], it["height"]


def default_poster(width: int = 320, height: int = 180) -> bytes:
    """A plain poster picture (PNG): dark background, a lighter disc and a white play triangle."""
    cx, cy, r = width / 2, height / 2, height * 0.22
    # triangle with the corners (cx - r*0.35, cy - r*0.55), (cx - r*0.35, cy + r*0.55), (cx + r*0.6, cy)
    ax, ay, bx, by, px, py = cx - r * 0.35, cy - r * 0.55, cx - r * 0.35, cy + r * 0.55, cx + r * 0.6, cy

    def inside(x: float, y: float) -> bool:
        d1 = (x - bx) * (ay - by) - (ax - bx) * (y - by)
        d2 = (x - px) * (by - py) - (bx - px) * (y - py)
        d3 = (x - ax) * (py - ay) - (px - ax) * (y - ay)
        neg = d1 < 0 or d2 < 0 or d3 < 0
        pos = d1 > 0 or d2 > 0 or d3 > 0
        return not (neg and pos)

    rows = []
    for y in range(height):
        row = bytearray(b"\x00")
        for x in range(width):
            if inside(x + 0.5, y + 0.5):
                px_ = (255, 255, 255)
            elif (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 <= r * r:
                px_ = (96, 96, 96)
            else:
                px_ = (32, 32, 36)
            row += bytes(px_)
        rows.append(bytes(row))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))
