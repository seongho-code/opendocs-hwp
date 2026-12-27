"""Local web server for the browser editor (``opendocs-hwp edit``).

The server listens on 127.0.0.1 only. Every API call must carry the session
token (header ``X-OpenDocs-Token``, or ``?t=`` for images), and the Host header
must name the local address, so other sites open in the browser cannot reach
it. Documents are read and written on this machine only.

API (JSON):
    POST /api/open        {"path"}                    → document
    POST /api/new         {"face"?, "size"?}          → document (face/size: the default font of the new document, pt)
    GET  /api/prefs                                   → {"backup", "recent"} (settings the server must know; never in documents)
    GET  /api/hanja                                   → the 한자 readings and words (text, opendocs_hwp/hanja)
    POST /api/spell {texts} | {suggest}               → 맞춤법 mistakes of each text, or suggestions (opendocs_hwp/spell)
    GET  /api/localfonts                              → {"fonts": [{"id", "family", "names", "weight", "style", "size"}]}: Hancom's
                                                        fonts found on this computer but not installed (app/localfonts.py)
    GET  /api/localfonts/<id>                         → the font file (font/ttf), cached by the browser for a day
    POST /api/prefs       {"backup"?, "recent"?}      → the settings after the change (400 for a bad value)
    GET  /api/doc/<id>                                → document
    POST /api/doc/<id>/save {"model", "path"?, "overwrite"?} → {"created", "path", "name", "format"}; 409 with "code":
                                                        "file-changed" when another program wrote the file since
    POST /api/doc/<id>/pdf  {"path", "root", "css", "fonts", "title"} → {"path", "name", "size"}: the print pages the page
                                                        built (js/print.js), saved as PDF by a headless browser
                                                        (app/headless.py); 501 with "code": "no-browser" without one
    GET  /api/print-job/<key>?t=<token>               → the page that browser loads (only while it prints)
    POST /api/doc/<id>/bin  (raw PNG/JPEG/GIF/BMP body, up to 20 MB) → {"id", "format", "width", "height"}
    GET  /api/doc/<id>/bin/<key>?t=<token>            → image or video bytes (also uploaded ones, by their id); honours Range
    POST /api/doc/<id>/video (raw mp4/webm/mov/avi/wmv body, up to 20 MB) → {"id", "format", "mime", "size"}
    POST /api/doc/<id>/object?name=<file name> (raw file, up to 20 MB) → an embedded OLE object (app/oleobj.py)
    GET  /api/doc/<id>/olefile/<src>?t=<token>        → the file inside an embedded object, as a download
    POST /api/fs          {"path"?, "exts"?, "dirsOnly"?} → directory listing (folders, .hwp/.hwpx or the extensions given)
    GET  /api/formats                                 → {"save": [format ...], "open": {"exts", "foreign"}}: the formats of the
                                                        file dialog (app/formats.py); a format has "id", "label", "ext", "native"
                                                        and the "options" of its exporter
    POST /api/doc/<id>/export {"model", "path", "format", "options"?} → {"path", "name", "format", "files"}: the document written
                                                        as TXT/HTML/Markdown (opendocs_hwp/export); the open document's path and
                                                        format do not change. /api/open also reads .txt .html .htm .md .markdown
                                                        (opendocs_hwp/importers) as a new unsaved HWPX document
    POST /api/doc/<id>/merge/source {"path"} | {"text"}  → {"fields", "records", "warnings", ...} (메일 머지 data)
    POST /api/doc/<id>/merge {"model", "source", "mode": "document" | "files", ...}
                                                      → a new unsaved document, or the files written (app/merge.py)
    POST /api/doc/<id>/compare {"model", "path", "author", "newer": "other" | "current"}
                                                      → a new unsaved document with the differences as tracked changes
                                                        (app/compare.py); ``compare`` in the answer lists the formatting changes
    POST /api/doc/<id>/history/{list,text,open,compare,save,delete,clear}  → 문서 이력 (history.py): the versions kept in the
                                                        file, a version's text / as a new document / compared with the document,
                                                        a new version (saves the file), delete one / all
    POST /api/doc/<id>/security                       → {"signature": what signature.inspect says or null, "sha256", "size"}
    POST /api/doc/<id>/scripts                        → the document's script texts (docscripts.read), never run
    (save takes "signature": "remove" for a signed document that changed; without it: 400 [signature-choice])
    POST /api/doc/<id>/styles/other {"path"}          → the styles of another file (app/styleio.py)
    POST /api/doc/<id>/styles/import {"path", "ids", "mode", "defs"} → the document's definitions with those styles brought in
    POST /api/doc/<id>/styles/export {"model", "ids", "mode", "path"?, "confirm"?}
                                                      → the styles written into another file, or a new document that holds them
    POST /api/new         {"template"?, "user"?, "format"?} → a new unsaved document, from a built-in 문서마당 template (id, hwpx |
                                                        hwp) or one of the user's own (app/templates.py)
    GET  /api/labels                                  → {"layouts"}: the generic label sheet layouts (app/labels.py)
    POST /api/labels {"format", "layout" | "custom", "text", "mode", "source"?, "start"?, ...}
                                                      → a new unsaved document of label sheets (app/labels.py)
    GET  /api/templates                               → {"categories", "builtin", "user"}: the 문서마당 gallery
    POST /api/templates/model {"template"? | "user"?, "format"?} → {"name", "model"} to draw a thumbnail (no document is opened)
    POST /api/templates/delete {"user"}               → {"deleted"}: remove a template of the user's
    POST /api/doc/<id>/template {"model", "name", "replace"?} → {"id", "name", "format"}: store the document as a user template
    POST /api/doc/<id>/check    {"model"} → {"ok": true}: whether the model could be saved (a scratch copy, nothing changes; 400 with the reason otherwise)
    POST /api/doc/<id>/clip     {"clip", "paragraphs", "defs"} → {"ok": true}: keep what was copied, for another document (app/clip.py)
    POST /api/doc/<id>/paste    {"clip", "defs", "names", "at"} → the paragraphs to paste, like /insert (404 when the clip is gone)
    GET  /api/recent                                  → recently opened/saved files that still exist
    POST /api/recent/clear                            → forget them
    POST /api/doc/<id>/autosave {"payload"}           → store the browser's unsaved state (see autosave.py)
    GET  /api/doc/<id>/autosave                       → {"exists", "usable", "savedAt", ...}
    GET  /api/doc/<id>/autosave/payload               → the stored payload (when usable)
    POST /api/doc/<id>/autosave/clear                 → delete the stored copy
    POST /api/doc/<id>/close                          → {"closed": id}: the browser closed the document's tab; the server forgets it
                                                        (GET /api/docs lists the ones still open: the browser restores its tabs from it)

A document is ``{"id", "name", "path", "format", "saveFormat", "model"}``.
"""

from __future__ import annotations

import base64
import copy
import dataclasses
import hashlib
import html
import json
import mimetypes
import os
import re
import secrets
import shutil
import stat
import tempfile
import threading
import time
import unicodedata
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .. import docscripts as DS
from .. import history as H
from .. import privacy as PV
from .. import signature as SIG
from ..hwp5.document import HwpFile
from ..hwp5 import records as R
from ..hwp5.records import HwpError
from ..hwp5.validate import validate_hwp
from ..hwp3 import convert_ex as hwp3_convert_ex, is_hwp3
from ..hwp5.to_hwpx import convert_ex as hwp_to_hwpx_ex
from .. import hanja, spell
from ..hwp5.writer import VERTICAL_NOT_IN_HWP, hwpx_to_hwp
from ..hwpx import linenumber as LN
from ..hwpx.document import HwpxDocument
from ..hwpx.editor import HwpxFile
from ..hwpx.header import Font, per_lang
from ..hwpx.validate import validate_hwpx
from .autosave import MAX_PAYLOAD, Store
from . import clip as CLIP
from . import compare as CMP
from . import labels as LB
from .localfonts import LocalFonts
from . import oleobj as OO
from . import formats as FM
from . import merge as MG
from . import officeio as OFFICE
from . import savecheck as SC
from . import styleio as SIO
from . import track as TRK
from . import templates as TPL
from .common import EditError, check_structure
from .desktop import find_browser
from .headless import READY_JS, TIMEOUT as PDF_TIMEOUT, BrowserError, Headless
from .hwp5_model import Hwp5Adapter
from .hwpx_model import HwpxAdapter
from .pictures import MAX_IMAGE_BYTES

STATIC = Path(__file__).with_name("static")
NO_BROWSER = ("PDF를 만들 브라우저(Edge, Chrome, Whale, Brave, Chromium)를 찾을 수 없습니다. 하나를 설치하거나, 인쇄에서 "
              "\"PDF로 저장\"을 고르세요.")
FILE_CHANGED = ("이 문서를 연 뒤에 다른 프로그램이 파일을 바꾸었습니다. 그대로 저장하면 그 내용이 없어집니다. "
                "덮어쓸지 정하거나 다른 이름으로 저장하세요.")
SIGNATURE_CHOICE = ("이 문서에는 전자 서명 정보가 있습니다. 바뀐 내용을 저장하면 서명이 더는 맞지 않으므로 서명을 지우고 저장해야 합니다. "
                    "원본을 남기려면 다른 이름으로 저장하세요. [signature-choice]")
SIGNATURE_DROPPED = "전자 서명 정보를 지우고 저장했습니다(문서가 바뀌어 서명이 더는 맞지 않습니다)."
SIGNATURE_LEFT_OUT = "전자 서명 정보는 새 파일에 넣지 않았습니다(내용이 달라 서명이 맞지 않습니다)."
CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
STATIC_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".svg": "image/svg+xml"}
PORTS = range(48391, 48401)  # tried in turn when no port is asked for (see make_server)
MAX_BODY = 512 * 1024 * 1024
REBASELINE_LATER = 64_000  # bytes: a saved file this big gets its new baseline read after the response


class ApiError(Exception):
    def __init__(self, message: str, status: int = HTTPStatus.BAD_REQUEST, *, code: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code  # for the page to act on (the message is for the person)


def distribution_notice(info) -> str:
    """The banner shown for a 배포용 문서 (policy: docs/hwp5-notes.md)."""
    if info.convert_allowed:
        return ("배포용 문서입니다. 읽기 전용으로 열었습니다. 원본에는 저장할 수 없고, "
                "'다른 이름으로 저장'으로 일반 문서 사본을 만들 수 있습니다.")
    return ("배포용 문서입니다. 복사·인쇄 제한이 설정되어 있어 읽기 전용으로 열었고, "
            "복사, 인쇄, 저장과 다른 형식으로 변환할 수 없습니다.")


LINES_NOT_IN_HWP = "줄 번호 설정은 HWP 5.0 파일에 저장하지 않았습니다(저장 위치가 공개되어 있지 않습니다. .hwpx로 저장하면 남습니다)."


def _left_out(warnings: list[str]) -> str:
    """The end of an "opened as a copy" notice: what the converter approximated or left out, by name."""
    if not warnings:
        return ""
    more = f" 외 {len(warnings) - 5}건" if len(warnings) > 5 else ""
    return f" (일부 내용은 근사하거나 생략했습니다: {len(warnings)}건 - {' / '.join(warnings[:5])}{more})"


class OpenDocument:
    def __init__(self, doc_id: str, adapter, path: Path | None, name: str, save_format: str) -> None:
        self.id = doc_id
        self.origin = secrets.token_hex(8)  # tells a clipboard of this very document from any other (js/editconv.js)
        self.adapter = adapter
        self.path = path
        self.name = name
        self.save_format = save_format  # format written to ``path``
        self.lock = threading.Lock()
        self.notice = ""  # shown in the banner (e.g. a converted HWP 3.0 file)
        self.saves = 0  # successful saves in this session (an autosave copy is only recoverable after a restart if 0)
        self.distribution = getattr(getattr(adapter, "file", None), "distribution", None)  # 배포용 문서: read-only
        self.stale = False  # the adapter's baseline still has to be re-read after a save (see Session.save)
        self.base: bytes | None = None  # the bytes the adapter holds right now (as opened, or as last saved)
        self.on_disk: bytes | None = None  # SHA-256 of the file at ``path`` as this session last read or wrote it
        self.digest: str | None = None  # fingerprint of the model last exported (what the editor holds)
        self.restore_failures = 0  # refused saves whose rollback could not give the editor its keys back
        self.compare: dict | None = None  # a 문서 비교 result: the formatting changes and the summary (see Session.compare)
        #: the HWP 5.0 file came with 한글's change-tracking bit (its change records are 한글's): they are kept when saved as .hwp
        self.hancom_track = adapter.format == "hwp" and bool(adapter.file.header.flags & R.FLAG_TRACK_CHANGES)
        self.signed = signed_state(adapter)  # the document carries 전자 서명 information (signature.py)
        self.privacy = privacy_state(adapter)  # 개인 정보 보안 문서 flag (HWP 5.0 header bit 13) and the %cpr fields: shown, see privacy.py

    def changed_outside(self) -> bool:
        """Has another program written the file since it was read or saved here? The content is compared: a cloud
        folder may touch the times of a file it leaves alone. A file that is gone has nothing to lose."""
        if self.on_disk is None or self.path is None:
            return False
        try:
            return hashlib.sha256(self.path.read_bytes()).digest() != self.on_disk
        except OSError:
            return False

    def rebaseline(self) -> dict:
        """Read the adapter's model again: the baseline the next save compares with."""
        model = self.adapter.export()
        self.digest = model_digest(model)
        self.stale = False
        return model

    def info(self) -> dict:
        out = {"id": self.id, "origin": self.origin, "name": self.name, "path": str(self.path) if self.path else None,
               "format": self.adapter.format, "saveFormat": self.save_format}
        if self.distribution is not None:
            d = self.distribution
            out["distribution"] = {"copyAllowed": d.copy_allowed, "printAllowed": d.print_allowed,
                                   "saveAllowed": d.convert_allowed, "notice": distribution_notice(d)}
        if self.notice:
            out["notice"] = self.notice
        if self.compare is not None:
            out["compare"] = self.compare
        if self.privacy["flag"] or self.privacy["fields"]:
            out["privacy"] = dict(self.privacy)
        if self.signed:
            out["signature"] = True
        return out


def signed_state(adapter) -> bool:
    try:
        return SIG.present(container_of(adapter))
    except Exception:  # noqa: BLE001 - a display convenience: never a reason not to open
        return False


def container_of(adapter):
    """The compound file or package itself."""
    return adapter.file.cfb if adapter.format == "hwp" else adapter.file.package


def unsigned(data: bytes) -> bytes:
    """``data`` without a signature (what is made from a signed document is a document of its own)."""
    try:
        c = H.open_bytes(data)
    except H.HistoryError:  # another format (HWP 3.0 ...): it has no such signature
        return data
    inner = c.cfb if c.format == "hwp" else c.pkg
    return H.to_bytes(c) if SIG.remove(inner) else data


def parts_of(data: bytes) -> dict:
    c = H.open_bytes(data)
    return {name: c.read(name) for name in c.names()}


def privacy_state(adapter) -> dict:
    """{"flag": FileHeader bit 13 (HWP 5.0), "fields": how many %cpr fields the body holds} (privacy.py). Reads the records
    the adapter has already parsed."""
    try:
        if adapter.format == "hwp":
            f = adapter.file
            fields = sum(1 for name in adapter.streams for r in f.records(name)
                         if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == PV.CTRL_ID)
            return {"flag": bool(f.header.flags & PV.FLAG), "fields": fields}
        pkg = adapter.file.package
        return {"flag": False, "fields": PV.count_fields_hwpx([pkg.read(n) for n in pkg.section_names()])}
    except Exception:  # noqa: BLE001 - a display convenience: never a reason not to open
        return {"flag": False, "fields": 0}


def container(adapter):
    """The compound file or package an adapter keeps its parts in (history.py works on it)."""
    return H.wrap(adapter.file.cfb if adapter.format == "hwp" else adapter.file.package)


def model_digest(model: dict) -> str:
    return hashlib.sha1(json.dumps(model, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def load(data: bytes):
    """An adapter for HWPX or HWP 5.0 bytes."""
    if data[:4] == b"PK\x03\x04":
        return HwpxAdapter(HwpxFile.open(data))
    if data[:8] == CFB_MAGIC:
        return Hwp5Adapter(HwpFile.open(data))
    if is_hwp3(data):
        return HwpxAdapter(HwpxFile.open(hwp3_convert_ex(data)[0]))
    raise ApiError("not an HWP or HWPX document")


def _format_for(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".hwpx":
        return "hwpx"
    if suffix == ".hwp":
        return "hwp"
    raise ApiError("the file name must end in .hwp or .hwpx")


DEFAULT_PREFS = {"backup": False, "recent": 8}
RECENT_RANGE = (1, 20)
FACE_MAX = 80
SIZE_RANGE = (1.0, 200.0)  # pt


def check_prefs(body: dict) -> dict:
    """The settings in ``body`` checked (ApiError, a 400, for anything else than the known keys with good values)."""
    out: dict = {}
    for key, value in body.items():
        if key == "backup":
            if not isinstance(value, bool):
                raise ApiError("backup must be true or false")
            out[key] = value
        elif key == "recent":
            if isinstance(value, bool) or not isinstance(value, int) or not RECENT_RANGE[0] <= value <= RECENT_RANGE[1]:
                raise ApiError(f"recent must be a whole number from {RECENT_RANGE[0]} to {RECENT_RANGE[1]}")
            out[key] = value
        else:
            raise ApiError(f"unknown setting: {key}")
    return out


def check_font(face, size) -> tuple[str | None, int | None]:
    """The default font of a new document: (face, size in HWPUNIT) or (None, None)."""
    if face in (None, ""):
        face = None
    elif not isinstance(face, str) or len(face) > FACE_MAX or face != face.strip() or any(
            ord(c) < 32 or ord(c) == 127 or c in '<>&"\'' for c in face):
        raise ApiError("bad font name")
    if size is None:
        return face, None
    if isinstance(size, bool) or not isinstance(size, (int, float)) or not SIZE_RANGE[0] <= size <= SIZE_RANGE[1]:
        raise ApiError(f"font size must be from {SIZE_RANGE[0]:g} to {SIZE_RANGE[1]:g} pt")
    return face, int(round(size * 100))


def composed(path: Path) -> Path:
    """The same file named with composed Hangul (NFC). A Mac hands over names decomposed (NFD: Finder, and the Mac app's
    command line, which Foundation decomposes) though its file system finds a file under either form; the tab, the
    title and the check for a file already open then match a name typed or saved here. Kept as given where the
    composed name is not that very file (a file system that tells the forms apart)."""
    text = str(path)
    nfc = unicodedata.normalize("NFC", text)
    if nfc == text:
        return path
    try:
        return Path(nfc) if os.path.samefile(nfc, text) else path
    except OSError:
        return path


class Session:
    def __init__(self) -> None:
        self.token = secrets.token_hex(16)
        self.sid = secrets.token_hex(8)
        self.store = Store()
        self.clips = CLIP.ClipStore()  # what was copied, for a paste into another document (clip.py)
        self.docs: dict[str, OpenDocument] = {}
        self._lock = threading.Lock()
        self._counter = 0
        #: tests of the HWP 5.0 change records only: write tracked changes into an .hwp as they are (see _hwp_track_choice)
        self.keep_hwp_track = False
        self.prefs = dict(DEFAULT_PREFS)  # 환경 설정 the server must know (the browser keeps the rest); never stored in a document

    def _add(self, adapter, path: Path | None, name: str, save_format: str, base: bytes | None = None) -> OpenDocument:
        with self._lock:
            self._counter += 1
            doc = OpenDocument(f"d{self._counter}", adapter, path, name, save_format)
            doc.base = base
            if path is not None and base is not None:
                doc.on_disk = hashlib.sha256(base).digest()
            self.docs[doc.id] = doc
            return doc

    def doc(self, doc_id: str) -> OpenDocument:
        try:
            return self.docs[doc_id]
        except KeyError:
            raise ApiError("no such document", HTTPStatus.NOT_FOUND) from None

    def close(self, doc: OpenDocument) -> None:
        """Forget a document the browser closed (its tab). A stored recovery copy stays: the browser clears it itself
        when the person chose to throw the changes away."""
        with self._lock:
            self.docs.pop(doc.id, None)

    def open(self, path: str) -> OpenDocument:
        if "\x00" in path:
            raise ApiError("bad file name")
        target = composed(Path(path).expanduser())
        if not target.is_file():
            raise ApiError(f"no such file: {target}")
        for doc in self.docs.values():
            if doc.path and doc.path.resolve() == target.resolve():
                return doc
        foreign = FM.import_format(target)
        if foreign is not None:
            return self._open_foreign(target, foreign)
        try:
            raw = target.read_bytes()
        except OSError as exc:
            raise ApiError(f"cannot read {target.name}: {exc.strerror or exc}") from None
        if is_hwp3(raw):
            return self._open_hwp3(target, raw)
        kind = OFFICE.sniff(raw, target.suffix)
        if kind:
            return self._open_office(target, raw, kind)
        try:
            adapter = load(raw)
        except ApiError:
            raise
        except Exception as exc:  # whatever a damaged file does to the parsers (zip, zlib, XML, struct ...) is "cannot open"
            raise ApiError(f"cannot open {target.name}: {exc}") from None
        self._remember(target)
        return self._add(adapter, target.resolve(), target.name, adapter.format, raw)

    def _open_hwp3(self, target: Path, raw: bytes) -> OpenDocument:
        """An HWP 3.0 file is converted and opened as a new, unsaved HWPX document (the original is never touched)."""
        try:
            data, warnings = hwp3_convert_ex(raw)
            adapter = HwpxAdapter(HwpxFile.open(data))
            base = data
        except ApiError:
            raise
        except Exception as exc:  # a damaged HWP 3.0 file: whatever the reader raises is "cannot open"
            raise ApiError(f"cannot open {target.name}: {exc}") from None
        doc = self._add(adapter, None, target.stem + ".hwpx", "hwpx", base)
        doc.notice = "HWP 3.0 문서를 HWPX로 변환해 열었습니다. 저장하지 않은 새 문서이며, 원본 파일은 바뀌지 않습니다." + _left_out(warnings)
        return doc

    def _open_office(self, target: Path, raw: bytes, kind: str) -> OpenDocument:
        """A DOCX or ODT file is converted and opened as a new, unsaved HWPX document (the original is never touched)."""
        label = kind.upper()
        try:
            data, warnings = OFFICE.convert_in(kind, raw)
            adapter = HwpxAdapter(HwpxFile.open(data))
        except ApiError:
            raise
        except Exception as exc:  # a damaged or hostile file: whatever the converters raise is "cannot open"
            raise ApiError(f"cannot open {target.name}: {exc}") from None
        doc = self._add(adapter, None, target.stem + ".hwpx", "hwpx", data)
        doc.notice = f"{label} 문서를 HWPX로 변환해 열었습니다. 저장하지 않은 새 문서이며, 원본 파일은 바뀌지 않습니다." + _left_out(warnings)
        return doc

    def export_office(self, doc: OpenDocument, model: dict, path: str, fmt: str | None = None) -> dict:
        """Save a copy of the document as DOCX or ODT (다른 이름으로 저장). The open document keeps its path and format."""
        if not isinstance(path, str) or not path or "\x00" in path:
            raise ApiError("bad file name")
        target = Path(path).expanduser()
        fmt = fmt or OFFICE.format_for_path(target.name)
        if fmt not in OFFICE.OFFICE_FORMATS:
            raise ApiError("the file name must end in .docx or .odt")
        if not target.name.lower().endswith(OFFICE.FORMATS[fmt][1]):
            target = target.with_name(target.name + OFFICE.FORMATS[fmt][1])
        if not target.parent.is_dir():
            raise ApiError(f"no such folder: {target.parent}")
        if doc.distribution is not None:
            raise ApiError("배포용 문서는 다른 형식으로 내보낼 수 없습니다. 먼저 일반 문서(.hwp/.hwpx)로 저장하세요.")
        data = self.scratch_bytes(doc, model)  # the bytes the editor would save, made on a scratch copy
        try:
            lost: list[str] = []
            if doc.adapter.format == "hwp" and LN.shown(model["sections"]):  # .hwp has no place for 줄 번호
                data, lost = hwp_to_hwpx_ex(data)
                data = LN.carry(data, model["sections"])
            out, warnings = OFFICE.export_bytes(fmt, data)
            warnings = lost + warnings
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001 - whatever an unusual document does to the converter
            raise ApiError(f"cannot export: {exc}") from None
        self._backup(target)
        _write_atomically(target, out)
        return {"path": str(target.resolve()), "name": target.name, "format": fmt, "count": len(warnings), "warnings": warnings[:20]}

    def _open_foreign(self, target: Path, fmt: FM.Format) -> OpenDocument:
        """A .txt, .html or .md file is converted and opened as a new, unsaved HWPX document (the original is never touched).
        Pictures a page refers to are taken only from files inside the folder of the file."""
        from ..importers import MAX_BYTES

        try:
            if target.stat().st_size > MAX_BYTES:
                raise ApiError(f"{target.name} is too big to open ({MAX_BYTES // (1024 * 1024)} MB at most)")
            raw = target.read_bytes()
        except OSError as exc:
            raise ApiError(f"cannot read {target.name}: {exc.strerror or exc}") from None
        try:
            data = fmt.module("import").import_(raw, base_dir=target.parent, name=target.name)
            errors = [str(i) for i in validate_hwpx(data) if i.severity == "error"]
            if errors:
                raise ApiError(f"cannot open {target.name}: the converted document would be invalid: " + "; ".join(errors[:3]))
            adapter = HwpxAdapter(HwpxFile.open(data))
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001 - a file the reader cannot handle is "cannot open" (400), never a crash
            raise ApiError(f"cannot open {target.name}: {exc}") from None
        doc = self._add(adapter, None, target.stem + ".hwpx", "hwpx", data)
        doc.notice = (f"{target.suffix.lower()[1:].upper()} 파일을 HWPX로 바꿔 연 새 문서입니다. 저장하지 않은 새 문서이며, 원본 파일은 바뀌지 않습니다. "
                      "서식은 근사한 것이니 확인하고 .hwpx나 .hwp로 저장하세요.")
        return doc

    def export(self, doc: OpenDocument, body: dict) -> dict:
        """파일 > 다른 이름으로 저장 in a foreign format (TXT, HTML, Markdown ...): the model the editor holds is written as that
        format. The document keeps its path, name and format; nothing of it changes."""
        model = body.get("model")
        if not isinstance(model, dict):
            raise ApiError("model is required")
        fmt = FM.export_format(body.get("format"))
        if fmt is None:
            raise ApiError("unknown format: " + str(body.get("format"))[:40])
        options = body.get("options", {})
        if not isinstance(options, dict):
            raise ApiError("options must be an object")
        path = body.get("path")
        if not isinstance(path, str) or not path or "\x00" in path:
            raise ApiError("choose where to save the file")
        target = Path(path).expanduser()
        if target.suffix.lower() not in fmt.exts:
            raise ApiError(f"the file name must end in {fmt.ext}")
        if not target.parent.is_dir():
            raise ApiError(f"no such folder: {target.parent}")
        if target.is_dir():
            raise ApiError(f"{target.name} is a folder")
        resolved = target.resolve()
        if any(d.path is not None and d.path == resolved for d in self.docs.values()):
            raise ApiError("this is the file of an open document; choose another name")
        try:
            check_structure(model)
        except EditError as exc:
            raise ApiError(str(exc)) from None
        with doc.lock:
            if doc.distribution is not None and not (doc.distribution.copy_allowed and doc.distribution.convert_allowed):
                raise ApiError("이 배포용 문서는 복사 제한이 있어 다른 형식으로 저장할 수 없습니다.")
            assets: dict[str, bytes] = {}
            warnings: list[str] = []
            try:
                data = fmt.module("export").export(model, assets=assets, name=target.stem, binary=doc.adapter.binary,
                                                   warnings=warnings, **options)
            except (ValueError, TypeError) as exc:
                raise ApiError(f"cannot export: {exc}") from None
            except Exception as exc:  # noqa: BLE001 - whatever an odd model does to the exporter is a 400
                raise ApiError(f"cannot export: {type(exc).__name__}: {exc}") from None
        written = []
        for rel, content in assets.items():
            parts = rel.split("/")
            if len(parts) != 2 or any(p in ("", ".", "..") or "\\" in p or "\x00" in p for p in parts):
                raise ApiError("cannot export: bad file name for a picture")
            folder = target.parent / parts[0]
            if folder.exists() and not folder.is_dir():
                raise ApiError(f"cannot write the pictures: {parts[0]} is not a folder")
            try:
                folder.mkdir(exist_ok=True)
                _write_atomically(folder / parts[1], content)
            except OSError as exc:
                raise ApiError(f"cannot write {rel}: {exc.strerror or exc}") from None
            written.append(rel)
        try:
            _write_atomically(target, data)
        except OSError as exc:
            raise ApiError(f"cannot write {target.name}: {exc.strerror or exc}") from None
        return {"path": str(resolved), "name": target.name, "format": fmt.id, "files": written, "size": len(data),
                "count": len(warnings), "warnings": warnings[:20]}

    def save_pdf(self, doc: OpenDocument, body: dict, render) -> dict:
        """파일 > PDF로 저장: `body` holds the print pages the page built (the unsaved changes and the print options are in
        them); `render(page HTML)` makes the PDF of them with a headless browser."""
        path = body.get("path")
        texts = {key: body.get(key) for key in ("root", "css", "fonts", "title")}
        if not all(isinstance(v, str) for v in texts.values()) or not texts["root"]:
            raise ApiError("root, css, fonts and title are required")
        if not isinstance(path, str) or not path or "\x00" in path:
            raise ApiError("choose where to save the file")
        target = Path(path).expanduser()
        if target.suffix.lower() != ".pdf":
            raise ApiError("the file name must end in .pdf")
        if not target.parent.is_dir():
            raise ApiError(f"no such folder: {target.parent}")
        if target.is_dir():
            raise ApiError(f"{target.name} is a folder")
        if doc.distribution is not None and not doc.distribution.print_allowed:
            raise ApiError("이 배포용 문서는 인쇄할 수 없어 PDF로 저장할 수 없습니다.")
        data = render(print_page(**texts))
        try:
            _write_atomically(target, data)
        except OSError as exc:
            raise ApiError(f"cannot write {target.name}: {exc.strerror or exc}") from None
        return {"path": str(target.resolve()), "name": target.name, "size": len(data)}

    def _backup(self, target: Path) -> None:
        """환경 설정 > 파일 > 백업: the file as it was before this save is copied next to it as ``<name>.bak``."""
        if not self.prefs["backup"] or not target.is_file():
            return
        try:
            copy_to = target.with_name(target.name + ".bak")
            shutil.copyfile(target, copy_to)  # (not copy2: a folder with that name must be an error, not a target)
            shutil.copystat(target, copy_to)
        except OSError as exc:
            raise ApiError(f"cannot write the backup copy of {target.name}: {exc.strerror or exc}") from None

    def _remember(self, target: Path) -> None:
        try:
            self.store.remember(target)
        except OSError:
            pass  # the recent list is a convenience

    def autosave_key(self, doc: OpenDocument) -> str:
        return self.store.key(doc.path, self.sid, doc.id)

    def new(self, body: dict | None = None, face: str | None = None, size: int | None = None) -> OpenDocument:
        """A new unsaved document: blank, or from a 문서마당 template (``template``: built-in id; ``user``: the user's).
        For a blank one ``face``/``size`` (HWPUNIT) replace the font of the body text styles (바탕글, 본문, 개요)."""
        body = body or {}
        if body.get("template") is None and body.get("user") is None:
            blank = HwpxDocument()
            if face is not None or size is not None:
                header = blank.header
                ref = header.char_prs[0].font_ref
                if face is not None:
                    for lang, fonts in header.fontfaces.items():
                        fonts.append(Font(face, type_info=fonts[0].type_info))
                    ref = per_lang(len(header.fontfaces["HANGUL"]) - 1)
                changed = dataclasses.replace(header.char_prs[0], font_ref=ref, **({"height": size} if size is not None else {}))
                header.char_prs[0] = changed
                header._char_pr_ids = {cp: i for i, cp in enumerate(header.char_prs)}
            data = blank.to_bytes()
            adapter = HwpxAdapter(HwpxFile.open(data))
            return self._add(adapter, None, "새 문서", "hwpx", data)
        data, fmt, name = self.template_bytes(body)
        try:
            adapter = load(data)
        except ApiError:
            raise
        except Exception as exc:  # a stored template that no longer parses
            raise ApiError(f"cannot open the template: {exc}") from None
        doc = self._add(adapter, None, f"{name}.{adapter.format}", adapter.format, data)
        doc.notice = f"문서마당 '{name}'에서 만든 새 문서입니다. 저장하지 않은 문서이며, 빨간 글자는 누름틀입니다."
        return doc

    @staticmethod
    def template_bytes(body: dict) -> tuple[bytes, str, str]:
        """(bytes, format, name) of the template a request names."""
        fmt = body.get("format", "hwpx")
        if fmt not in ("hwpx", "hwp"):
            raise ApiError("the format is hwpx or hwp")
        try:
            if body.get("user") is not None:
                if body.get("template") is not None:
                    raise ApiError("name one template")
                return TPL.user_read(body["user"])
            tid = body.get("template")
            if not isinstance(tid, str):
                raise ApiError("template is required")
            return TPL.build(tid, fmt), fmt, TPL.BY_ID[tid][2] if tid in TPL.BY_ID else tid
        except (EditError, HwpError) as exc:
            raise ApiError(str(exc)) from None

    def save_template(self, doc: OpenDocument, body: dict) -> dict:
        """파일 > 현재 문서를 문서마당에 저장: the document as the editor would save it, kept in the user's folder."""
        model = body.get("model")
        if not isinstance(model, dict):
            raise ApiError("model is required")
        name = body.get("name")
        try:
            TPL.check_name(name)
        except EditError as exc:
            raise ApiError(str(exc)) from None
        data = self.scratch_bytes(doc, model)
        fmt = "hwpx" if data[:4] == b"PK\x03\x04" else "hwp"
        errors = SC.refusals(data, doc.base)
        if errors:
            raise ApiError("the template would be invalid: " + "; ".join(errors[:5]))
        try:
            return TPL.user_save(name, data, fmt, replace=body.get("replace") is True)
        except EditError as exc:
            raise ApiError(str(exc)) from None
        except OSError as exc:
            raise ApiError(f"cannot store the template: {exc.strerror or exc}", HTTPStatus.INTERNAL_SERVER_ERROR) from None

    @staticmethod
    def payload(doc: OpenDocument) -> dict:
        with doc.lock:
            return doc.info() | {"model": doc.rebaseline()}

    def save(self, doc: OpenDocument, model: dict, path: str | None, *, version: dict | None = None,
             privacy: bool | None = None, track_changes: str | None = None, signature: str | None = None,
             overwrite: bool = False) -> dict:
        """Save the document. ``overwrite``: also over a file another program changed since it was read. ``version`` = {"author", "desc"}: also keep this state as a new version of the document
        history (history.py); ``privacy``: write (True) or clear (False) the 개인 정보 보안 문서 bit of an HWP 5.0 file,
        None keeps what the document has."""
        with doc.lock:
            if path and "\x00" in path:
                raise ApiError("bad file name")
            target = Path(path).expanduser() if path else doc.path
            if target is None:
                raise ApiError("choose where to save the new document")
            save_format = _format_for(target)
            if not target.parent.is_dir():
                raise ApiError(f"no such folder: {target.parent}")
            if doc.distribution is not None:
                if not doc.distribution.convert_allowed:
                    raise ApiError("이 배포용 문서는 복사·인쇄 제한이 있어 저장하거나 다른 형식으로 변환할 수 없습니다.")
                if doc.path is not None and target.resolve() == doc.path:
                    raise ApiError("배포용 문서 원본에는 저장할 수 없습니다. 다른 이름으로 저장하세요.")
                doc.adapter.file.allow_restricted_save()
            if not overwrite and doc.path is not None and target.resolve() == doc.path and doc.changed_outside():
                raise ApiError(FILE_CHANGED, HTTPStatus.CONFLICT, code="file-changed")
            if privacy and save_format != "hwp":
                raise ApiError("개인 정보 보안 문서 표시는 HWP 5.0(.hwp) 파일에만 쓸 수 있습니다.")
            want_private = (doc.privacy["flag"] if privacy is None else privacy) and save_format == "hwp"
            if version is not None and doc.distribution is not None:
                raise ApiError("배포용 문서에는 이력을 저장할 수 없습니다.")
            model = self._hwp_track_choice(doc, model, save_format, track_changes, target)
            doc.adapter.created = {}
            if doc.stale:  # a big document's new baseline is read in the background after a save: finish it first
                doc.rebaseline()
            # The save is all or nothing for the adapter too: whatever fails after this point puts the adapter back
            # to what the editor holds (rebuilt from ``doc.base``, with the same keys), not only the file.
            state = carry_state(doc.adapter)
            try:
                try:
                    doc.adapter.apply(model)
                    if doc.adapter.format == "hwp" and privacy is not None:
                        self._private_flag(doc, want_private)
                    # 전자 서명: a save that changes nothing writes the original bytes, so the signature stays good;
                    # any other save has to take the signature out, and asks first
                    untouched = dropped = False
                    if doc.signed:
                        untouched = (version is None and save_format == doc.adapter.format and doc.base is not None
                                     and parts_of(doc.adapter.to_bytes()) == parts_of(doc.base))
                        if not untouched:
                            if signature != "remove":
                                raise ApiError(SIGNATURE_CHOICE)
                            dropped = SIG.remove(container_of(doc.adapter))
                            if doc.adapter.format == "hwp":
                                doc.adapter.file.header = R.FileHeader.parse(doc.adapter.file.cfb.read("FileHeader"))
                    if version is not None:
                        H.add_version(container(doc.adapter), H.strip(doc.adapter.to_bytes()),
                                      author=version["author"], desc=version["desc"])
                    adapter_bytes = doc.base if untouched else doc.adapter.to_bytes()
                    data = adapter_bytes
                    warnings: list[str] = []  # what the other format could not hold: the answer says it
                    if save_format != doc.adapter.format:
                        if save_format == "hwp":
                            data = hwpx_to_hwp(data, warnings=warnings)
                        else:
                            data, warnings = hwp_to_hwpx_ex(data)
                    elif doc.adapter.format == "hwp":
                        if LN.shown(model["sections"]):
                            warnings.append(LINES_NOT_IN_HWP)
                        if any(s.get("textDir") for s in model["sections"]):
                            warnings.append(VERTICAL_NOT_IN_HWP)
                    if dropped:
                        warnings.insert(0, SIGNATURE_DROPPED)
                    if save_format == "hwpx" and doc.adapter.format == "hwp" and LN.shown(model["sections"]):
                        data = LN.carry(data, model["sections"])
                    if save_format == "hwp" and doc.adapter.format != "hwp" and want_private:
                        data = PV.set_flag_bytes(data, want_private)
                except (EditError, HwpError, H.HistoryError, KeyError, TypeError) as exc:
                    raise ApiError(f"cannot save: {exc}") from None
                errors = SC.refusals(data, doc.base)
                if errors:
                    raise ApiError("편집한 결과가 올바르지 않아 저장하지 않았습니다: " + "; ".join(errors[:5]))
                self._backup(target)
                _write_atomically(target, data)
            except BaseException:
                self._roll_back(doc, state)
                raise
            doc.on_disk = hashlib.sha256(data).digest()
            created = dict(doc.adapter.created)
            style_map = {str(k): v for k, v in getattr(doc.adapter, "style_map", {}).items()}
            doc.base = adapter_bytes
            # new baseline: the next save writes only what changes from here. Re-reading a big document takes
            # seconds, so it happens after the answer (the next save waits for it under the document's lock).
            if len(data) > REBASELINE_LATER:
                doc.stale = True
                threading.Thread(target=self._rebaseline, args=(doc,), daemon=True).start()
            else:
                doc.rebaseline()
            old_key = self.autosave_key(doc)
            doc.path, doc.name, doc.save_format = target.resolve(), target.name, save_format
            doc.distribution = None  # what was written is an ordinary document
            doc.signed = signed_state(doc.adapter)
            doc.privacy = privacy_state(doc.adapter)
            if save_format != "hwp":
                doc.privacy["flag"] = False
            elif doc.adapter.format != "hwp":
                doc.privacy["flag"] = bool(want_private)
            doc.saves += 1
            self.store.clear(old_key)
            self.store.clear(self.autosave_key(doc))
            self._remember(target)
            return doc.info() | {"created": created} | ({"warnings": warnings[:20], "count": len(warnings)} if warnings else {}) | ({"styleMap": style_map} if style_map else {}) | (
                {"history": [v.json() for v in H.list_versions(container(doc.adapter))]} if version is not None else {})

    def _hwp_track_choice(self, doc: OpenDocument, model: dict, save_format: str, choice: str | None,
                          target: Path | None = None) -> dict:
        """Tracked changes made here cannot be saved as HWP 5.0 (the file header bit that 한글 needs makes the Hancom
        viewer refuse the file [관찰]): the request must say whether the final text ("final") or the original text
        ("original") is saved, else 400. A file whose change records came from 한글 (header bit set) keeps them, and so
        does a save over the HWP 5.0 file the document came from when every marker is already in it (an edit elsewhere,
        or none): only markers made in this session, or a copy to a new file or format, ask."""
        if choice is not None and choice not in TRK.CHOICES:
            raise ApiError("trackChanges must be 'final' or 'original'")
        if save_format != "hwp" or self.keep_hwp_track:
            return model
        try:
            if not TRK.has_changes(model):
                return model
            in_place = doc.adapter.format == "hwp" and doc.path is not None and target is not None and target.resolve() == doc.path
            if in_place and not TRK.has_new_changes(model):
                return model
        except (TypeError, KeyError, AttributeError):
            return model  # a damaged model: the adapter refuses it with its own message
        if doc.hancom_track:
            return model
        if choice is None:
            raise ApiError("변경 내용 기록이 있는 문서는 HWP 5.0 파일로 저장할 수 없습니다. 최종본(모든 변경 내용 적용)이나 "
                           "원본(모든 변경 내용 취소) 중 어느 쪽을 저장할지 정해 주세요. [track-changes-choice]")
        try:
            return TRK.resolve_all(model, choice)
        except (TypeError, KeyError, AttributeError):
            return model

    @staticmethod
    def _private_flag(doc: OpenDocument, on: bool) -> None:
        """An HWP 5.0 adapter keeps the 개인 정보 보안 문서 bit in its compound file (an HWPX adapter gets it on the converted bytes)."""
        f = doc.adapter.file
        if PV.set_hwp_flag(f.cfb, on):
            f.header = R.FileHeader.parse(f.cfb.read("FileHeader"))


    def insert_document(self, doc: OpenDocument, req: dict) -> dict:
        """문서 끼워 넣기: the body of another file in the editor's insert shape (see app/insertfile.py). Nothing in the
        document changes except the images the file brings (uploads); the editor puts the result in, and the next
        save writes it."""
        from . import insertcheck

        path = req.get("path")
        if not isinstance(path, str) or not path or "\x00" in path:
            raise ApiError("path is required")
        target = Path(path).expanduser()
        if not target.is_file():
            raise ApiError(f"no such file: {target}")
        try:
            raw = target.read_bytes()
        except OSError as exc:
            raise ApiError(f"cannot read {target.name}: {exc.strerror or exc}") from None
        counter = [0]
        stamp = secrets.token_hex(4)

        def new_tmp() -> str:
            counter[0] += 1
            return f"i{stamp}x{counter[0]}"

        with doc.lock:
            if doc.distribution is not None:
                raise ApiError("배포용 문서에는 끼워 넣을 수 없습니다.")
            base = doc.base
            if base is None:
                raise ApiError("this document cannot be inserted into yet")
            adapter = doc.adapter

            def make_scratch():
                scratch = load(base)
                scratch.uploads = adapter.uploads  # the pictures the payload refers to
                return scratch

            def validate(scratch) -> list[str]:
                return SC.refusals(scratch.to_bytes(), base)

            try:
                return insertcheck.build(raw, req, load=load, uploads=adapter.uploads, make_scratch=make_scratch,
                                         validate=validate, new_tmp=new_tmp, name=target.name, fmt=adapter.format)
            except ApiError:
                raise
            except (EditError, HwpError) as exc:
                raise ApiError(f"cannot insert {target.name}: {exc}") from None
            except Exception as exc:  # whatever a damaged file does to the parsers
                raise ApiError(f"cannot read {target.name}: {type(exc).__name__}: {exc}") from None

    def copy_clip(self, doc: OpenDocument, body: dict) -> dict:
        """Keep what was copied (with its pictures and files) for a paste into another document."""
        with doc.lock:
            if doc.distribution is not None and not doc.distribution.copy_allowed:
                raise ApiError("복사 제한이 있는 배포용 문서입니다.", HTTPStatus.FORBIDDEN)
            try:
                self.clips.put(body.get("clip"), CLIP.build(doc.adapter, body))
            except EditError as exc:
                raise ApiError(str(exc)) from None
        return {"ok": True}

    def paste_clip(self, doc: OpenDocument, req: dict) -> dict:
        """A clip of another document in this one's terms; the images it brings are uploaded, nothing else changes."""
        clip = self.clips.get(req.get("clip"))
        if clip is None:
            raise ApiError("복사한 내용이 더는 남아 있지 않습니다. 다시 복사해 주세요.", HTTPStatus.NOT_FOUND)
        counter = [0]
        stamp = secrets.token_hex(4)

        def new_tmp() -> str:
            counter[0] += 1
            return f"p{stamp}x{counter[0]}"

        with doc.lock:
            base = doc.base
            if doc.distribution is not None or base is None:
                raise ApiError("이 문서에는 붙여 넣을 수 없습니다.")
            adapter = doc.adapter

            def make_scratch():
                scratch = load(base)
                scratch.uploads = adapter.uploads
                return scratch

            try:
                return CLIP.paste(clip, req, uploads=adapter.uploads, make_scratch=make_scratch,
                                  validate=lambda scratch: SC.refusals(scratch.to_bytes(), base), new_tmp=new_tmp,
                                  fmt=adapter.format)
            except (EditError, HwpError) as exc:
                raise ApiError(f"cannot paste: {exc}") from None
            except Exception as exc:  # noqa: BLE001 - an unusual object must be a refusal, never a server error
                raise ApiError(f"cannot paste: {type(exc).__name__}: {exc}") from None

    def save_distribution(self, doc: OpenDocument, model: dict, path: str | None, *, password: str | None = None,
                          no_print: bool = False, no_copy: bool = False) -> dict:
        """보안 > 배포용 문서로 저장: the edited document as a new HWP 5.0 배포용 문서. The open document stays an ordinary
        editable one (its path, name and baseline do not change), so the adapter is put back afterwards."""
        from ..hwp5.distribution import make_distribution

        with doc.lock:
            if not path or "\x00" in path:
                raise ApiError("choose the file name of the 배포용 문서")
            target = Path(path).expanduser()
            if target.suffix.lower() != ".hwp":
                raise ApiError("배포용 문서는 HWP 5.0 형식(.hwp)으로만 저장합니다. 파일 이름이 .hwp로 끝나야 합니다.")
            if not target.parent.is_dir():
                raise ApiError(f"no such folder: {target.parent}")
            if doc.distribution is not None:
                raise ApiError("이미 배포용 문서입니다. 읽기 전용으로 열려 있어 다시 배포용 문서로 저장할 수 없습니다.")
            if doc.path is not None and target.resolve() == doc.path:
                raise ApiError("배포용 문서는 원본을 덮어쓰지 않고 새 파일로만 저장합니다. 다른 이름을 고르세요.")
            if password is not None and (not isinstance(password, str) or len(password) > 256):
                raise ApiError("bad password")
            if password:
                try:
                    password.encode("utf-8")  # a lone surrogate (JSON "\ud800") cannot be hashed
                except UnicodeEncodeError:
                    raise ApiError("bad password: it holds an invalid character") from None
            doc.adapter.created = {}
            if doc.stale:
                doc.rebaseline()
            state = carry_state(doc.adapter)
            try:
                try:
                    doc.adapter.apply(model)
                    warnings: list[str] = [SIGNATURE_LEFT_OUT] if SIG.remove(container_of(doc.adapter)) else []
                    data = doc.adapter.to_bytes()
                    if doc.adapter.format != "hwp":
                        data = hwpx_to_hwp(data, warnings=warnings)
                    else:
                        if LN.shown(model["sections"]):
                            warnings.append(LINES_NOT_IN_HWP)
                        if any(s.get("textDir") for s in model["sections"]):
                            warnings.append(VERTICAL_NOT_IN_HWP)
                    data = make_distribution(data, password=password or None, no_print=bool(no_print), no_copy=bool(no_copy))
                except (EditError, HwpError, KeyError, TypeError) as exc:
                    raise ApiError(f"cannot save: {exc}") from None
                errors = SC.refusals(data, doc.base)
                if errors:
                    raise ApiError("편집한 결과가 올바르지 않아 저장하지 않았습니다: " + "; ".join(errors[:5]))
                _write_atomically(target, data)
            finally:
                self._roll_back(doc, state)  # the editor keeps its unsaved edits: nothing was saved as this document
            self._remember(target)
            return {"path": str(target.resolve()), "name": target.name, "format": "hwp", "noPrint": bool(no_print),
                    "noCopy": bool(no_copy), "passwordSet": bool(password)} | (
                        {"warnings": warnings, "count": len(warnings)} if warnings else {})

    # -- 메일 머지 (app/merge.py) --

    def scratch_bytes(self, doc: OpenDocument, model: dict, what: str = "merge") -> bytes:
        """The bytes the editor would save for ``model``, made on a scratch copy: the document itself is not touched."""
        with doc.lock:
            if doc.distribution is not None:
                raise ApiError("배포용 문서는 메일 머지의 틀로 쓸 수 없습니다.")
            if doc.stale:
                doc.rebaseline()
            fresh = load(doc.base)
            adopt_state(fresh, carry_state(doc.adapter))
            try:
                fresh.export()
                fresh.reg.end_replay()
                fresh.apply(model)
                data = unsigned(fresh.to_bytes())
                return H.strip(data) if H.has_history(container(fresh)) else data  # a result is a document of its own
            except (EditError, HwpError, KeyError, TypeError, ValueError) as exc:
                raise ApiError(f"cannot {what}: {exc}") from None

    def merge_source(self, body: dict):
        try:
            return MG.read_source(path=body.get("path") if isinstance(body.get("path"), str) else None,
                                  text=body.get("text") if isinstance(body.get("text"), str) else None, load=load)
        except MG.MergeError as exc:
            raise ApiError(str(exc)) from None
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001 - whatever a damaged data file does is "cannot read"
            raise ApiError(f"cannot read the data: {exc}") from None

    def merge(self, doc: OpenDocument, body: dict) -> dict:
        model, source = body.get("model"), body.get("source")
        if not isinstance(model, dict) or not isinstance(source, dict):
            raise ApiError("model and source are required")
        mode = body.get("mode", "document")
        if mode not in ("document", "files"):
            raise ApiError("mode must be document or files")
        data = self.merge_source(source)
        rows = data.records
        window = body.get("range")
        if isinstance(window, dict):
            lo, hi = window.get("from"), window.get("to")
            if not all(isinstance(v, int) and not isinstance(v, bool) for v in (lo, hi)) or lo < 1 or hi < lo:
                raise ApiError("bad record range")
            rows = rows[lo - 1: hi]
        if not rows:
            raise ApiError("there are no records to merge")
        template = self.scratch_bytes(doc, model)
        names = MG.field_names(load(template).export())
        if not names:
            raise ApiError("the document has no merge fields: add them with 도구 > 메일 머지 > 메일 머지 표시 달기")
        missing: set[str] = set()
        warnings = list(data.warnings)
        try:
            if mode == "document":
                merged = MG.merge_document(template, load, data.fields, rows, missing)
                return self._merged_document(doc, merged, len(rows), warnings, missing, names, data.fields)
            return self._merged_files(doc, template, data, rows, body, warnings, missing, names)
        except MG.MergeError as exc:
            raise ApiError(str(exc)) from None
        except (ApiError, HwpError):
            raise
        except Exception as exc:  # noqa: BLE001 - a template or data the merge cannot handle: 400, not 500
            raise ApiError(f"cannot merge: {type(exc).__name__}: {exc}") from None

    @staticmethod
    def _merge_warnings(warnings: list[str], missing: set[str], fields: list[str], names: list[str]) -> list[str]:
        out = list(warnings)
        for name in sorted(missing):
            out.append(f"자료에 '{name}' 필드가 없어 빈 값으로 채웠습니다.")
        unused = [f for f in fields if f not in names]
        if unused and len(unused) == len(fields):
            out.append("자료의 어떤 필드도 문서에서 쓰이지 않습니다.")
        return out

    # -- 라벨 문서 만들기 (app/labels.py) --

    def labels(self, body: dict) -> dict:
        """A new unsaved document of label sheets (``POST /api/labels``, see app/labels.py for the request)."""
        fmt = body.get("format", "hwpx")
        if fmt not in ("hwpx", "hwp"):
            raise ApiError("the format is hwpx or hwp")
        try:
            data, facts = LB.build(body, load)
            if fmt == "hwp":
                data = hwpx_to_hwp(data)
            errors = [str(i) for i in (validate_hwp(data) if fmt == "hwp" else validate_hwpx(data)) if i.severity == "error"]
            if errors:
                raise ApiError("the label document would be invalid: " + "; ".join(errors[:5]))
            adapter = load(data)
        except (EditError, MG.MergeError) as exc:
            raise ApiError(str(exc)) from None
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001 - whatever a odd request or data file does is "cannot make", not a 500
            raise ApiError(f"cannot make the labels: {type(exc).__name__}: {exc}") from None
        new = self._add(adapter, None, f"라벨 문서.{fmt}", fmt, data)
        new.notice = f"라벨 {facts['labels']}개, {facts['sheets']}쪽을 만들었습니다. 저장하지 않은 새 문서입니다." + (
            f" (경고 {len(facts['warnings'])}건: {' '.join(facts['warnings'][:3])})" if facts["warnings"] else "")
        return self.payload(new) | {"labels": facts}

    def _merged_document(self, doc, merged: bytes, count: int, warnings, missing, names, fields) -> dict:
        errors = SC.refusals(merged, doc.base)
        if errors:
            raise ApiError("the merged document would be invalid: " + "; ".join(errors[:5]))
        adapter = load(merged)
        stem = Path(doc.name).stem or "문서"
        out_format = adapter.format
        new = self._add(adapter, None, f"{stem} (메일 머지).{out_format}", out_format, merged)
        notes = self._merge_warnings(warnings, missing, fields, names)
        new.notice = f"메일 머지 결과 {count}건입니다. 저장하지 않은 새 문서이며, 틀 문서는 바뀌지 않습니다." + (
            f" (경고 {len(notes)}건: {' '.join(notes[:3])})" if notes else "")
        return self.payload(new) | {"count": count, "warnings": notes}

    def _merged_files(self, doc, template: bytes, data, rows, body: dict, warnings, missing, names) -> dict:
        folder = body.get("folder")
        if not isinstance(folder, str) or not folder or "\x00" in folder:
            raise ApiError("choose the folder for the files")
        target = Path(folder).expanduser()
        if not target.is_dir():
            raise ApiError(f"no such folder: {target}")
        if len(rows) > MG.MAX_FILE_RECORDS:
            raise ApiError(f"too many records ({len(rows)}; at most {MG.MAX_FILE_RECORDS})")
        name_field = body.get("nameField")
        if name_field is not None and name_field not in data.fields:
            raise ApiError(f"the name field {name_field!r} is not in the data")
        template_format = "hwpx" if template[:4] == b"PK\x03\x04" else "hwp"
        out_format = body.get("format") or template_format
        if out_format not in ("hwpx", "hwp"):
            raise ApiError("format must be hwpx or hwp")
        used = {c.name.rsplit(".", 1)[0].lower() for c in target.iterdir() if c.suffix.lower() in (".hwp", ".hwpx")}
        files = []
        lost: list[str] = []  # what converting a record to the other format could not keep (each once)
        index = data.fields.index(name_field) if name_field is not None else None
        for n, row in enumerate(rows):
            out = MG.merge_one(template, load, data.fields, row, missing)
            if out_format != template_format:
                try:
                    said: list[str] = []
                    if out_format == "hwp":
                        out = hwpx_to_hwp(out, warnings=said)
                    else:
                        out, said = hwp_to_hwpx_ex(out)
                    lost += [w for w in said if w not in lost]
                except (HwpError, KeyError, TypeError, ValueError) as exc:
                    raise ApiError(f"cannot convert record {n + 1} to {out_format}: {exc}") from None
            errors = SC.refusals(out, template)
            if errors:
                raise ApiError(f"record {n + 1} would be invalid: " + "; ".join(errors[:3]))
            stem = MG.file_name(row[index] if index is not None and index < len(row) else "", n, used)
            path = target / f"{stem}.{out_format}"
            _write_atomically(path, out)
            files.append({"name": path.name, "path": str(path)})
        return {"count": len(files), "files": files, "folder": str(target.resolve()),
                "warnings": self._merge_warnings(warnings + lost, missing, data.fields, names)}

    # -- 문서 비교 (app/compare.py) and 스타일 가져오기/내보내기 (app/styleio.py) --

    @staticmethod
    def read_other(path: Any) -> tuple[Path, bytes]:
        """The file another document feature works with: (path, bytes)."""
        if not isinstance(path, str) or not path or "\x00" in path:
            raise ApiError("choose the file")
        target = Path(path).expanduser()
        if not target.is_file():
            raise ApiError(f"no such file: {target}")
        try:
            return target, target.read_bytes()
        except OSError as exc:
            raise ApiError(f"cannot read {target.name}: {exc.strerror or exc}") from None

    def compare(self, doc: OpenDocument, body: dict) -> dict:
        """검토 > 문서 비교: a new unsaved document (the newer of the two) with the differences as tracked changes."""
        model = body.get("model")
        if not isinstance(model, dict):
            raise ApiError("model is required")
        newer = body.get("newer", "other")
        if newer not in ("other", "current"):
            raise ApiError("newer must be other or current")
        target, raw = self.read_other(body.get("path"))
        current = self.scratch_bytes(doc, model)
        old, new = (current, raw) if newer == "other" else (raw, current)
        old_name, new_name = (doc.name, target.name) if newer == "other" else (target.name, doc.name)
        return self._compare_open(old, new, old_name, new_name, body.get("author"))

    def _compare_open(self, old: bytes, new: bytes, old_name: str, new_name: str, author) -> dict:
        """Compare two documents' bytes and open the result as a new unsaved document (문서 비교 and 문서 이력 > 비교)."""
        try:
            old, new = unsigned(old), unsigned(new)
            res = CMP.compare_documents(old, new, load=load, author=author)
        except ApiError:
            raise
        except (EditError, HwpError, KeyError, TypeError, ValueError) as exc:
            raise ApiError(f"cannot compare: {exc}") from None
        except Exception as exc:  # noqa: BLE001 - whatever a damaged file does to the parsers
            raise ApiError(f"cannot compare: {type(exc).__name__}: {exc}") from None
        data = res["data"]
        errors = SC.refusals(data, old, new)
        if errors:
            raise ApiError("the comparison would be invalid: " + "; ".join(errors[:5]))
        adapter = load(data)
        label = f"문서 비교 ({old_name} ↔ {new_name})".replace("/", "_")
        out = self._add(adapter, None, f"{label}.{res['format']}", res["format"], data)
        s = res["summary"]
        out.notice = (f"문서 비교 결과입니다. 이전: {old_name}, 새 문서: {new_name}. 변경 내용 {s['changes']}건을 '{s['author']}'의 변경 추적으로 "
                      f"표시했습니다(적용하면 새 문서, 모두 취소하면 이전 문서의 글이 됩니다). 서식 변경 {s['formats']}건은 변경 내용 창의 목록에 있습니다. "
                      "저장하지 않은 새 문서이며 두 원본은 바뀌지 않습니다.")
        out.compare = {"old": old_name, "new": new_name, "summary": s, "formats": res["formats"], "warnings": res["warnings"]}
        return self.payload(out)

    # -- 전자 서명, 파일 지문, 문서 스크립트 (signature.py, docscripts.py) --

    def security(self, doc: OpenDocument) -> dict:
        """What the file the editor holds says about its signature, and the SHA-256 of the file on disk."""
        with doc.lock:
            found, digest, size = None, "", 0
            if doc.signed and doc.base is not None:
                try:
                    c = H.open_bytes(doc.base)
                    found = SIG.inspect(c.cfb if c.format == "hwp" else c.pkg)
                except Exception as exc:  # noqa: BLE001 - a signature that cannot be read is still reported
                    found = {"format": doc.adapter.format, "signatures": [], "problems": [f"서명 정보를 읽을 수 없습니다 ({type(exc).__name__})."]}
            if doc.path is not None and doc.path.is_file():
                try:
                    sha = hashlib.sha256()
                    with doc.path.open("rb") as f:
                        for block in iter(lambda: f.read(1 << 20), b""):
                            sha.update(block)
                            size += len(block)
                    digest = sha.hexdigest()
                except OSError:
                    pass
        return {"signature": found, "sha256": digest, "size": size}

    def scripts(self, doc: OpenDocument) -> dict:
        """The script texts of the document, to be read. Nothing here or in the page runs them."""
        with doc.lock:
            try:
                out = DS.read(container_of(doc.adapter))
            except Exception as exc:  # noqa: BLE001 - a damaged file
                raise ApiError(f"cannot read the scripts: {type(exc).__name__}: {exc}") from None
            out["removedInFile"] = not out["has"] and getattr(doc.adapter, "script_stash", None) is not None
        return out

    # -- 문서 이력 (history.py) --

    @staticmethod
    def _version_number(value) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 1_000_000:
            raise ApiError("bad version number")
        return value

    def history_list(self, doc: OpenDocument) -> dict:
        with doc.lock:
            versions = H.list_versions(container(doc.adapter))
        return {"versions": [v.json() for v in versions], "format": doc.adapter.format, "name": doc.name, "canSave": doc.distribution is None,
                "hasPath": doc.path is not None,
                "note": "이 편집기가 저장한 버전은 문서 전체를 담고 있어 보기·열기·비교를 할 수 있습니다. 한글이 저장한 이력은 "
                        + ("암호화 방법이 공개되지 않아(HWP 5.0 규격: 압축·암호화) 읽을 수 있는 항목만 번호·날짜·작성자·설명이 보입니다."
                           if doc.adapter.format == "hwp" else
                           "바뀐 곳을 적는 방법(diff의 path)이 공개되지 않아 예전 버전을 되살리지 못합니다. 번호·날짜·작성자·설명, 그리고 "
                           "함께 저장된 마지막 문서가 있으면 그 글만 볼 수 있습니다.")
                        + " 한글의 이력으로 문서를 되돌리는 일은 한글에서 하세요."}

    def _snapshot(self, doc: OpenDocument, n: int) -> tuple[bytes, H.Version]:
        n = self._version_number(n)
        try:
            return H.read_snapshot(container(doc.adapter), n)
        except H.HistoryError as exc:
            if any(v.n == n and v.kind == "hancom" for v in H.list_versions(container(doc.adapter))):
                raise ApiError("한글이 저장한 이력 항목은 본문을 복원할 수 없습니다(차이 정보 형식이 공개되지 않음).") from None
            raise ApiError(str(exc)) from None

    def history_text(self, doc: OpenDocument, n, kind=None) -> dict:
        if kind in ("lastdoc", "hancom"):  # 한글's own history: the text of the HWPML document kept with it
            if not isinstance(n, int) or isinstance(n, bool):
                raise ApiError("bad version number")
            with doc.lock:
                try:
                    text, count = H.hancom_text(container(doc.adapter), n, kind)
                except (H.HistoryError, HwpError, ValueError, StopIteration, KeyError) as exc:
                    raise ApiError(str(exc) or "cannot read it") from None
            return {"text": text, "paragraphs": count}
        with doc.lock:
            data, version = self._snapshot(doc, n)
        try:
            text, count = H.text_of_model(load(data).export())
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001 - a version whose document cannot be read
            raise ApiError(f"cannot read version {n}: {type(exc).__name__}: {exc}") from None
        return {"version": version.json(), "text": text, "paragraphs": count}

    def history_open(self, doc: OpenDocument, n) -> dict:
        """The document of a version as a new unsaved document (the file and the history stay as they are)."""
        with doc.lock:
            data, version = self._snapshot(doc, n)
        try:
            adapter = load(data)
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ApiError(f"cannot read version {n}: {type(exc).__name__}: {exc}") from None
        stem = (Path(doc.name).stem or "문서").replace("/", "_")
        out = self._add(adapter, None, f"{stem} (버전 {version.n}).{adapter.format}", adapter.format, data)
        out.notice = (f"버전 {version.n}({version.date or '날짜 없음'}, {version.author or '작성자 없음'})의 문서입니다. 저장하지 않은 새 문서이며 "
                      "이력이 든 원래 문서는 바뀌지 않습니다.")
        return self.payload(out)

    def history_compare(self, doc: OpenDocument, body: dict) -> dict:
        """A version compared with the document as the editor holds it (the version is the older one by default)."""
        model = body.get("model")
        if not isinstance(model, dict):
            raise ApiError("model is required")
        newer = body.get("newer", "current")
        if newer not in ("current", "version"):
            raise ApiError("newer must be current or version")
        with doc.lock:
            snap, version = self._snapshot(doc, body.get("n"))
        current = self.scratch_bytes(doc, model)
        label = f"{doc.name} 버전 {version.n}"
        old, new = (snap, current) if newer == "current" else (current, snap)
        old_name, new_name = (label, doc.name) if newer == "current" else (doc.name, label)
        return self._compare_open(old, new, old_name, new_name, body.get("author"))

    def history_save(self, doc: OpenDocument, body: dict) -> dict:
        """파일 > 문서 이력 > 새 버전 저장: the document is saved as usual and its state kept as a new version."""
        model = body.get("model")
        if not isinstance(model, dict):
            raise ApiError("model is required")
        desc, author = body.get("description"), body.get("author", "")
        if not isinstance(desc, str) or not desc.strip():
            raise ApiError("write a description of the version")
        if not isinstance(author, str):
            raise ApiError("bad author")
        path = body.get("path")
        choice = body.get("trackChanges")
        if choice is not None and not isinstance(choice, str):
            raise ApiError("trackChanges must be 'final' or 'original'")
        return self.save(doc, model, path if isinstance(path, str) and path else None,
                         version={"author": author.strip() or "사용자", "desc": desc.strip()}, track_changes=choice,
                         signature=body.get("signature"), overwrite=body.get("overwrite") is True)

    def history_edit(self, doc: OpenDocument, remove: int | None) -> dict:
        """Delete version ``remove``, or (None) all of them. The open adapter, the bytes the editor can fall back to and the
        file on disk are changed alike, so the deletion is not undone by the next save."""
        if remove is not None:
            remove = self._version_number(remove)

        def edit(c) -> None:
            if remove is None:
                H.clear(c, hancom=True)
                if c.format == "hwp":
                    header = R.FileHeader.parse(c.cfb.read("FileHeader"))
                    header.flags &= ~R.FLAG_HISTORY
                    c.cfb.write("FileHeader", header.to_bytes())
            else:
                H.remove_version(c, remove)

        with doc.lock:
            if doc.distribution is not None:
                raise ApiError("배포용 문서의 이력은 지울 수 없습니다.")
            if doc.signed:
                raise ApiError("전자 서명이 있는 문서의 이력은 지우지 않습니다(파일이 바뀌면 서명이 맞지 않게 됩니다).")
            cont = container(doc.adapter)
            versions = H.list_versions(cont)
            if remove is None and not versions:
                raise ApiError("지울 이력이 없습니다.")
            try:
                if remove is not None and not any(v.n == remove and v.kind == "opendocs" for v in versions):
                    raise H.HistoryError(f"no version {remove}" + (" (한글이 저장한 이력 항목은 하나씩 지울 수 없고, '이력 모두 지우기'로만 지웁니다)"
                                                                  if any(v.n == remove for v in versions) else ""))
                edit(cont)
                if doc.adapter.format == "hwp":
                    doc.adapter.file.header = R.FileHeader.parse(doc.adapter.file.cfb.read("FileHeader"))
                if doc.base is not None:
                    base = H.open_bytes(doc.base)
                    try:
                        edit(base)
                    except H.HistoryError:
                        pass
                    doc.base = H.to_bytes(base)
                if doc.path is not None and doc.path.is_file():
                    try:
                        outside = doc.changed_outside()
                        disk = H.open_bytes(doc.path.read_bytes())
                        edit(disk)
                        data = H.to_bytes(disk)
                        _write_atomically(doc.path, data)
                        if not outside:  # (else the next save still asks)
                            doc.on_disk = hashlib.sha256(data).digest()
                    except (H.HistoryError, OSError):
                        pass  # the file on disk is not (or no longer) the document: nothing to change there
            except H.HistoryError as exc:
                raise ApiError(str(exc)) from None
            return {"versions": [v.json() for v in H.list_versions(container(doc.adapter))]}

    @staticmethod
    def _styles_choice(body: dict) -> tuple[list[int], str]:
        try:
            return SIO.check_choice(body.get("ids"), body.get("mode", "replace"))
        except EditError as exc:
            raise ApiError(str(exc)) from None

    @staticmethod
    def styles_for(path: str, raw: bytes) -> dict:
        try:
            other = load(raw)
            model = other.export()
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ApiError(f"cannot read {Path(path).name}: {exc}") from None
        return {"name": Path(path).name, "format": other.format, "styles": SIO.describe(model)}

    def styles_other(self, doc: OpenDocument, body: dict) -> dict:
        target, raw = self.read_other(body.get("path"))
        return self.styles_for(str(target), raw)

    def styles_import(self, doc: OpenDocument, body: dict) -> dict:
        """The editor's definitions with the chosen styles of another file brought in (the editor puts them into the document
        in one undo step; the next save writes the new shapes)."""
        target, raw = self.read_other(body.get("path"))
        ids, mode = self._styles_choice(body)
        defs = body.get("defs")
        with doc.lock:
            if doc.distribution is not None:
                raise ApiError("배포용 문서에는 스타일을 가져올 수 없습니다.")
            base = doc.base
            if base is None:
                raise ApiError("this document cannot take styles yet")
            try:
                other = load(raw)
                result = SIO.import_styles(other.export(), SIO.check_defs(defs), ids, mode)
                scratch = load(base)
                scratch.uploads = doc.adapter.uploads
                m = scratch.export()
                m.update(copy.deepcopy(result["defs"]))
                m["styles"] = copy.deepcopy(result["styles"])
                scratch.apply(m)
                errors = SC.refusals(scratch.to_bytes(), base)
            except ApiError:
                raise
            except (EditError, HwpError, KeyError, TypeError, ValueError, IndexError) as exc:
                raise ApiError(f"cannot import the styles: {exc}") from None
            except Exception as exc:  # noqa: BLE001
                raise ApiError(f"cannot read {target.name}: {type(exc).__name__}: {exc}") from None
            if errors:
                raise ApiError("the styles would make the document invalid: " + "; ".join(errors[:3]))
        return result | {"name": target.name}

    def styles_export(self, doc: OpenDocument, body: dict) -> dict:
        """서식 > 스타일 > 내보내기: the chosen styles of this document written into another existing file (saved in place,
        only after ``confirm``), or, without a path, a new empty document that holds them."""
        model = body.get("model")
        if not isinstance(model, dict):
            raise ApiError("model is required")
        ids, mode = self._styles_choice(body)
        current = self.scratch_bytes(doc, model)
        path = body.get("path")
        try:
            source = load(current).export()
            if path in (None, ""):
                result = SIO.export_styles(source, HwpxDocument().to_bytes(), ids, mode, load=load)
                errors = SC.refusals(result["data"], current)
                if errors:
                    raise ApiError("the styles document would be invalid: " + "; ".join(errors[:3]))
                label = f"스타일 ({doc.name})".replace("/", "_")
                new = self._add(load(result["data"]), None, f"{label}.hwpx", "hwpx", result["data"])
                new.notice = (f"'{doc.name}'의 스타일 {len(result['actions'])}개를 담은 새 문서입니다. 저장하지 않은 새 문서이며 "
                              "원본은 바뀌지 않습니다. 다른 문서의 스타일 가져오기로 불러 쓰세요.")
                return self.payload(new) | {"actions": result["actions"]}
            target, raw = self.read_other(path)
            if SIG.present(container_of(load(raw))):
                raise ApiError("그 파일에는 전자 서명 정보가 있어 내용을 바꾸지 않습니다.")
            if doc.path is not None and target.resolve() == doc.path:
                raise ApiError("이 문서 자신에게는 내보낼 수 없습니다.")
            for other_doc in self.docs.values():
                if other_doc.path is not None and other_doc.path == target.resolve():
                    raise ApiError("그 파일은 편집기에 열려 있습니다. 닫은 뒤 내보내세요.")
            result = SIO.export_styles(source, raw, ids, mode, load=load)
            data = result["data"]
            errors = SC.refusals(data, raw)
            if errors:
                raise ApiError("not written, the result would be invalid: " + "; ".join(errors[:3]))
            if body.get("confirm") is not True:
                return {"written": False, "name": target.name, "path": str(target.resolve()), "actions": result["actions"]}
            _write_atomically(target, data)
            return {"written": True, "name": target.name, "path": str(target.resolve()), "actions": result["actions"]}
        except ApiError:
            raise
        except (EditError, HwpError, KeyError, TypeError, ValueError, IndexError) as exc:
            raise ApiError(f"cannot export the styles: {exc}") from None
        except Exception as exc:  # noqa: BLE001
            raise ApiError(f"cannot export the styles: {type(exc).__name__}: {exc}") from None

    @staticmethod
    def _roll_back(doc: OpenDocument, state: dict) -> None:
        """Replace the adapter by one rebuilt from the bytes it held before the failed save, giving its objects the
        keys the editor already uses. When the rebuilt document does not export exactly what the editor holds (it
        should not happen), the new adapter is kept as it is, and the editor has to reload the document."""
        try:
            fresh = load(doc.base)
            adopt_state(fresh, state)
            model = fresh.export()
            replayed = fresh.reg.end_replay()
            ok = replayed and model_digest(model) == doc.digest
        except Exception:  # noqa: BLE001 - the original error is the one to report
            ok, model = False, None
            try:
                fresh = load(doc.base)
                fresh.uploads = doc.adapter.uploads
                doc.digest = model_digest(fresh.export())
            except Exception:  # noqa: BLE001
                return  # nothing better than the adapter as it is
        if not ok:
            doc.restore_failures += 1
            if model is not None:
                doc.digest = model_digest(model)
        doc.adapter = fresh

    @staticmethod
    def _rebaseline(doc: OpenDocument) -> None:
        with doc.lock:
            if doc.stale:
                try:
                    doc.rebaseline()
                finally:
                    doc.stale = False


def carry_state(adapter) -> dict:
    """What an adapter holds that is not in its bytes: the editor's keys and the images it uploaded."""
    return {"uploads": adapter.uploads, "log": list(adapter.reg.log), "next": adapter.reg.next_number,
            "script_stash": getattr(adapter, "script_stash", None),
            "maps": {name: dict(getattr(adapter, name)) for name in ("upload_items", "upload_bins", "ole_tracked", "ole_stash")
                     if hasattr(adapter, name)},
            "sections": (list(adapter.sec_keys), adapter.sec_counter) if hasattr(adapter, "sec_keys") else None}


def adopt_state(adapter, state: dict) -> None:
    """Give a rebuilt adapter the state of :func:`carry_state` (before its first export)."""
    adapter.uploads = state["uploads"]
    adapter.script_stash = state["script_stash"]
    for name, value in state["maps"].items():
        setattr(adapter, name, dict(value))
    if state["sections"] is not None:
        adapter.sec_keys, adapter.sec_counter = list(state["sections"][0]), state["sections"][1]
    adapter.reg.replay(state["log"], state["next"])


def _write_atomically(target: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".~" + target.name, dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if target.exists():
            os.chmod(tmp, target.stat().st_mode & 0o7777)
        try:
            os.replace(tmp, target)
        except PermissionError:  # Windows: a file another program holds open (한글 keeps its document locked) or a read-only one
            if os.name != "nt":
                raise
            raise ApiError(f"{target.name}에 저장할 수 없습니다. 이 파일을 연 다른 프로그램(한글 등)을 닫거나 읽기 전용 속성을 "
                           "풀고 다시 저장하거나, 다른 이름으로 저장하세요.") from None
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _drives() -> list[str]:
    """The roots of Windows: ["C:\\", "D:\\", ...]."""
    if hasattr(os, "listdrives"):  # Python 3.12
        return os.listdrives()
    return [f"{c}:\\" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{c}:\\")]


def _hidden(child: Path) -> bool:
    if child.name.startswith("."):
        return True
    if os.name != "nt":
        return False
    try:  # $Recycle.Bin, NTUSER.DAT, the junctions of old folder names in the user's folder ...
        return bool(child.stat(follow_symlinks=False).st_file_attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))
    except OSError:
        return True


def list_dir(path: str | None, exts: tuple[str, ...] = (".hwp", ".hwpx", ".docx", ".odt"), dirs_only: bool = False) -> dict:
    """A folder for the file dialog; no path: the home folder. On Windows "" is the level above the drives."""
    if path == "" and os.name == "nt":
        return {"path": "", "parent": None, "home": str(Path.home()), "entries": [{"name": d, "dir": True} for d in _drives()]}
    folder = Path(path).expanduser() if path else Path.home()
    if folder.is_file():
        folder = folder.parent
    if not folder.is_dir():
        raise ApiError(f"no such folder: {folder}")
    folder = folder.resolve()
    entries = []
    try:
        children = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except PermissionError:
        raise ApiError(f"cannot read {folder}") from None
    for child in children:
        if _hidden(child):
            continue
        try:
            if child.is_dir():
                entries.append({"name": child.name, "dir": True})
            elif not dirs_only and child.suffix.lower() in exts:
                entries.append({"name": child.name, "dir": False, "size": child.stat().st_size})
        except OSError:
            continue
    parent = str(folder.parent) if folder.parent != folder else "" if os.name == "nt" else None
    return {"path": str(folder), "parent": parent,
            "home": str(Path.home()), "entries": entries}


def print_page(*, root: str, css: str, fonts: str, title: str) -> bytes:
    """The print pages of the editor as a page of their own: the editor's style sheets, the fonts it draws with, the
    print style sheet and the print root (js/print.js)."""
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    links = "".join(f'<link rel="stylesheet" href="/{name}">'
                    for name in re.findall(r'<link rel="stylesheet" href="([\w.-]+\.css)">', index))
    text = "".join(f"<style>{sheet.replace('</', '<' + chr(92) + '/')}</style>" for sheet in (fonts, css))
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{html.escape(title[:300])}</title>'
            f"{links}{text}</head><body>{root}</body></html>").encode("utf-8", "replace")


#: the print page runs no script (the headless browser is driven from outside) and loads nothing from elsewhere
PRINT_PAGE_CSP = ("default-src 'none'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
                  "base-uri 'none'; form-action 'none'")


class Handler(BaseHTTPRequestHandler):
    server: "EditorServer"
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - quiet by default
        if self.server.verbose:
            super().log_message(format, *args)

    # -- plumbing --

    def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        extra = dict(extra or {})
        self.send_header("Cache-Control", extra.pop("Cache-Control", "no-store"))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_ranged(self, data: bytes, content_type: str) -> None:
        """200 with the bytes, or 206 for a ``Range: bytes=a-b`` request (one range), so a <video> can seek."""
        header = self.headers.get("Range")
        extra = {"Accept-Ranges": "bytes"}
        if header and header.startswith("bytes=") and "," not in header:
            first, _, last = header[6:].strip().partition("-")
            size = len(data)
            try:
                if first == "":  # the last n bytes
                    start, end = max(size - int(last), 0), size - 1
                else:
                    start, end = int(first), (int(last) if last else size - 1)
                end = min(end, size - 1)
            except ValueError:
                start, end = 0, size - 1
                header = None
            if header is not None:
                if start > end or start >= size:
                    self._send(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, b"", content_type,
                               {**extra, "Content-Range": f"bytes */{size}"})
                    return
                self._send(HTTPStatus.PARTIAL_CONTENT, data[start: end + 1], content_type,
                           {**extra, "Content-Range": f"bytes {start}-{end}/{size}"})
                return
        self._send(HTTPStatus.OK, data, content_type, extra)

    def _json(self, value, status: int = HTTPStatus.OK) -> None:
        try:
            body = json.dumps(value, ensure_ascii=False).encode()
        except UnicodeEncodeError:  # a lone surrogate (broken UTF-16 in a file): \u escapes carry it to the browser
            body = json.dumps(value).encode()
        self._send(status, body, "application/json; charset=utf-8")

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        port = self.server.server_address[1]
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _refuse(self, status: int, message: str) -> None:
        # the request body (if any) is not read, so the connection cannot be reused
        self.close_connection = True
        self._send(status, message.encode(), "text/plain; charset=utf-8", {"Connection": "close"})

    def _body(self) -> dict:
        raw = self._raw
        try:
            value = json.loads(raw or b"{}")
        except (ValueError, RecursionError):  # not JSON, not UTF-8, or nested deeper than the parser allows
            raise ApiError("bad JSON") from None
        if not isinstance(value, dict):
            raise ApiError("expected a JSON object")
        return value

    def _authorized(self, query: dict) -> bool:
        token = self.headers.get("X-OpenDocs-Token") or (query.get("t") or [""])[0]
        return secrets.compare_digest(token, self.server.session.token)

    # -- routes --

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def _window(self) -> None:
        """GET /api/window: a WebSocket that a page of ``opendocs-hwp app`` holds open while its window lives (js/window.js,
        desktop.py). Nothing is said over it: anything that arrives is the close frame of a page that goes."""
        key = self.headers.get("Sec-WebSocket-Key")
        if (self.headers.get("Upgrade") or "").lower() != "websocket" or not key:
            raise ApiError("expected a WebSocket", HTTPStatus.BAD_REQUEST)
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.close_connection = True
        self.send_response(HTTPStatus.SWITCHING_PROTOCOLS)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.server.window_opened()
        try:
            self.rfile.read(1)
        except OSError:
            pass
        finally:
            self.server.window_closed()

    def _dispatch(self, method: str) -> None:
        self._raw = b""
        self.server.last_used = time.monotonic()
        if not self._host_ok():
            self._refuse(HTTPStatus.FORBIDDEN, "forbidden")
            return
        url = urlsplit(self.path)
        path = unquote(url.path)
        query = parse_qs(url.query)
        if path.startswith("/api/") and not self._authorized(query):
            self._refuse(HTTPStatus.FORBIDDEN, "bad token")
            return
        # Read the whole body before answering: anything left unread would be
        # taken as the start of the next request on this keep-alive connection.
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            self._refuse(HTTPStatus.LENGTH_REQUIRED, "Content-Length required")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0:
            self._refuse(HTTPStatus.BAD_REQUEST, "bad Content-Length")
            return
        is_upload = method == "POST" and path.startswith("/api/doc/") and path.rstrip("/").endswith(("/bin", "/video", "/object"))
        is_autosave = method == "POST" and path.startswith("/api/doc/") and path.rstrip("/").endswith("/autosave")
        if length > (MAX_IMAGE_BYTES if is_upload else MAX_PAYLOAD if is_autosave else MAX_BODY):
            self._refuse(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "request too large")
            return
        self._raw = self.rfile.read(length) if length else b""
        try:
            if path.startswith("/api/"):
                self._query = query
                self._api(method, path[5:].strip("/").split("/"))
            elif method == "GET":
                self._static(path)
            else:
                raise ApiError("not found", HTTPStatus.NOT_FOUND)
        except ApiError as exc:
            self._json({"error": str(exc)} | ({"code": exc.code} if exc.code else {}), exc.status)
        except OSError as exc:  # a path the file system refuses (too long, no permission ...) is the request's fault: a 400
            self._json({"error": f"cannot use the file: {exc.strerror or exc}"}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:  # report instead of dropping the connection
            self._json({"error": f"{type(exc).__name__}: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
            if self.server.verbose:
                raise

    def _static(self, path: str) -> None:
        if path in ("", "/"):
            path = "/index.html"
        target = (STATIC / path.lstrip("/")).resolve()
        if STATIC.resolve() not in target.parents or not target.is_file():
            raise ApiError("not found", HTTPStatus.NOT_FOUND)
        # (Windows reads mimetypes from the registry, where a program may have written anything: with nosniff the page
        # would lose its scripts or styles)
        kind = STATIC_TYPES.get(target.suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if kind.startswith("text/") or kind == "application/json":
            kind += "; charset=utf-8"
        csp = ("default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
               "font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'")
        self._send(HTTPStatus.OK, target.read_bytes(), kind, {"Content-Security-Policy": csp})

    def _api(self, method: str, parts: list[str]) -> None:
        session = self.server.session
        if method == "GET" and parts == ["window"]:
            self._window()
        elif method == "POST" and parts == ["open"]:
            body = self._body()
            if not isinstance(body.get("path"), str):
                raise ApiError("path is required")
            known = set(session.docs)
            doc = session.open(body["path"])
            try:
                payload = session.payload(doc)
            except Exception as exc:  # the file parses but cannot be shown: do not keep it as an open document
                if doc.id not in known:
                    session.docs.pop(doc.id, None)
                raise ApiError(f"cannot open {doc.name}: {exc}") from None
            if doc.id in known and doc.changed_outside():
                payload["changedOutside"] = True  # the answer is the open document, not what the file holds now
            self._json(payload)
        elif method == "POST" and parts == ["new"]:
            body = self._body()
            face, size = check_font(body.get("face"), body.get("size"))
            self._json(session.payload(session.new(body, face, size)))
        elif method == "GET" and parts == ["labels"]:
            self._json({"layouts": LB.listing()})
        elif method == "POST" and parts == ["labels"]:
            self._json(session.labels(self._body()))
        elif method == "GET" and parts == ["templates"]:
            self._json({"categories": TPL.CATEGORIES, "builtin": TPL.listing(), "user": TPL.user_list()})
        elif method == "POST" and parts == ["templates", "model"]:
            data, _, name = session.template_bytes(self._body())
            try:
                self._json({"name": name, "model": load(data).export()})
            except ApiError:
                raise
            except Exception as exc:  # noqa: BLE001 - a stored file that no longer parses
                raise ApiError(f"cannot read the template: {exc}") from None
        elif method == "POST" and parts == ["templates", "delete"]:
            try:
                self._json({"deleted": TPL.user_delete(self._body().get("user"))})
            except EditError as exc:
                raise ApiError(str(exc)) from None
        elif method == "GET" and parts == ["hanja"]:  # 한자 바꾸기 (js/hanja.js)
            self._send(HTTPStatus.OK, hanja.text_data(), "text/plain; charset=utf-8", {"Cache-Control": "private, max-age=86400"})
        elif method == "POST" and parts == ["spell"]:  # 맞춤법 검사 (js/spell.js): nothing leaves this computer
            try:
                self._json(spell.check_request(self._body()))
            except ValueError as exc:
                raise ApiError(str(exc)) from None
        elif method == "GET" and parts == ["localfonts"]:
            self._json({"fonts": self.server.local_fonts.listing()})
        elif method == "GET" and len(parts) == 2 and parts[0] == "localfonts":
            font = self.server.local_fonts.get(parts[1])
            if font is None:
                raise ApiError("not found", HTTPStatus.NOT_FOUND)
            kind = "font/otf" if font.path.suffix.lower() == ".otf" else "font/ttf"
            self._send(HTTPStatus.OK, font.path.read_bytes(), kind, {"Cache-Control": "private, max-age=86400"})
        elif method == "GET" and parts == ["prefs"]:
            self._json(session.prefs)
        elif method == "POST" and parts == ["prefs"]:
            session.prefs.update(check_prefs(self._body()))
            self._json(session.prefs)
        elif method == "POST" and parts == ["fs"]:
            body = self._body()
            exts = body.get("exts")
            if exts is not None and not (isinstance(exts, list) and len(exts) <= 12 and all(
                    isinstance(e, str) and 2 <= len(e) <= 10 and e.startswith(".") for e in exts)):
                raise ApiError("bad exts")
            self._json(list_dir(body.get("path") if isinstance(body.get("path"), str) else None,
                                tuple(e.lower() for e in exts) if exts else (".hwp", ".hwpx", ".docx", ".odt"), body.get("dirsOnly") is True))
        elif method == "GET" and parts == ["formats"]:
            self._json(FM.listing())
        elif method == "GET" and parts == ["recent"]:
            self._json(session.store.recent(session.prefs["recent"]))
        elif method == "POST" and parts == ["recent", "clear"]:
            session.store.forget_recent()
            self._json({"ok": True})
        elif method == "GET" and len(parts) == 2 and parts[0] == "print-job":
            page = self.server.print_jobs.get(parts[1])
            if page is None:
                raise ApiError("not found", HTTPStatus.NOT_FOUND)
            self._send(HTTPStatus.OK, page, "text/html; charset=utf-8", {"Content-Security-Policy": PRINT_PAGE_CSP})
        elif method == "GET" and parts == ["docs"]:
            self._json([d.info() for d in session.docs.values()])
        elif len(parts) >= 2 and parts[0] == "doc":
            doc = session.doc(parts[1])
            rest = parts[2:]
            if method == "GET" and not rest:
                self._json(session.payload(doc))
            elif method == "POST" and rest == ["export"]:
                body = self._body()
                fmt = body.get("format")
                if fmt is None and isinstance(body.get("path"), str):
                    fmt = OFFICE.format_for_path(body["path"])
                if fmt in OFFICE.OFFICE_FORMATS:  # DOCX / ODT (officeio.py); TXT, HTML, Markdown ... (formats.py)
                    if body.get("options") not in (None, {}):
                        raise ApiError(f"{fmt} has no options")
                    if not isinstance(body.get("model"), dict) or not isinstance(body.get("path"), str):
                        raise ApiError("model and path are required")
                    self._json(session.export_office(doc, body["model"], body["path"], fmt))
                else:
                    self._json(session.export(doc, body))
            elif method == "POST" and rest == ["pdf"]:
                self._json(session.save_pdf(doc, self._body(), self.server.print_pdf))
            elif method == "POST" and rest == ["save"]:
                body = self._body()
                if not isinstance(body.get("model"), dict):
                    raise ApiError("model is required")
                path = body.get("path")
                privacy = body.get("privacy")
                if privacy is not None and not isinstance(privacy, bool):
                    raise ApiError("privacy must be true or false")
                choice = body.get("trackChanges")
                if choice is not None and not isinstance(choice, str):
                    raise ApiError("trackChanges must be 'final' or 'original'")
                self._json(session.save(doc, body["model"], path if isinstance(path, str) and path else None, privacy=privacy,
                                        track_changes=choice, signature=body.get("signature"),
                                        overwrite=body.get("overwrite") is True))
            elif method == "POST" and rest == ["security"]:
                self._json(session.security(doc))
            elif method == "POST" and rest == ["scripts"]:
                self._json(session.scripts(doc))
            elif method == "POST" and rest == ["check"]:
                model = self._body().get("model")
                if not isinstance(model, dict):
                    raise ApiError("model is required")
                session.scratch_bytes(doc, model, "save")
                self._json({"ok": True})
            elif method == "POST" and rest == ["template"]:
                self._json(session.save_template(doc, self._body()))
            elif method == "POST" and rest == ["insert"]:
                self._json(session.insert_document(doc, self._body()))
            elif method == "POST" and rest == ["clip"]:
                self._json(session.copy_clip(doc, self._body()))
            elif method == "POST" and rest == ["paste"]:
                self._json(session.paste_clip(doc, self._body()))
            elif method == "POST" and rest == ["distribution"]:
                body = self._body()
                if not isinstance(body.get("model"), dict):
                    raise ApiError("model is required")
                path = body.get("path")
                pw = body.get("password")
                if pw is not None and not isinstance(pw, str):
                    raise ApiError("bad password")
                self._json(session.save_distribution(
                    doc, body["model"], path if isinstance(path, str) and path else None,
                    password=pw if isinstance(pw, str) and pw else None,
                    no_print=body.get("noPrint") is True, no_copy=body.get("noCopy") is True))
            elif method == "POST" and rest == ["merge", "source"]:
                self._json(session.merge_source(self._body()).json())
            elif method == "POST" and rest == ["merge"]:
                self._json(session.merge(doc, self._body()))
            elif method == "POST" and rest == ["compare"]:
                self._json(session.compare(doc, self._body()))
            elif len(rest) == 2 and rest[0] == "history" and method == "POST":
                body = self._body()
                if rest[1] == "list":
                    self._json(session.history_list(doc))
                elif rest[1] == "text":
                    self._json(session.history_text(doc, body.get("n"), body.get("kind")))
                elif rest[1] == "open":
                    self._json(session.history_open(doc, body.get("n")))
                elif rest[1] == "compare":
                    self._json(session.history_compare(doc, body))
                elif rest[1] == "save":
                    self._json(session.history_save(doc, body))
                elif rest[1] == "delete":
                    self._json(session.history_edit(doc, body.get("n") if "n" in body else -1))
                elif rest[1] == "clear":
                    self._json(session.history_edit(doc, None))
                else:
                    raise ApiError("not found", HTTPStatus.NOT_FOUND)
            elif method == "POST" and rest == ["styles", "other"]:
                self._json(session.styles_other(doc, self._body()))
            elif method == "POST" and rest == ["styles", "import"]:
                self._json(session.styles_import(doc, self._body()))
            elif method == "POST" and rest == ["styles", "export"]:
                self._json(session.styles_export(doc, self._body()))
            elif len(rest) >= 1 and rest[0] == "autosave":
                self._autosave(session, doc, method, rest[1:])
            elif method == "POST" and rest == ["close"]:
                session.close(doc)
                self._json({"closed": doc.id})
            elif method == "POST" and rest == ["bin"]:
                with doc.lock:
                    try:
                        up = doc.adapter.uploads.add(self._raw)
                    except EditError as exc:
                        raise ApiError(str(exc)) from None
                self._json({"id": up.id, "format": up.format, "width": up.width_px, "height": up.height_px})
            elif method == "POST" and rest == ["video"]:
                with doc.lock:
                    try:
                        vid = doc.adapter.uploads.add_video(self._raw)
                    except EditError as exc:
                        raise ApiError(str(exc)) from None
                self._json({"id": vid.id, "format": vid.format, "mime": vid.media_type, "size": len(vid.data)})
            elif method == "POST" and rest == ["object"]:
                with doc.lock:
                    try:
                        obj = doc.adapter.uploads.add_object(self._raw, self._query.get("name", [""])[0])
                    except EditError as exc:
                        raise ApiError(str(exc)) from None
                    answer = OO.info(obj)
                self._json(answer)
            elif method == "GET" and len(rest) == 2 and rest[0] == "olefile":
                with doc.lock:
                    try:
                        name, data = OO.stored_file(doc.adapter, rest[1])
                    except KeyError:
                        raise ApiError("there is no file in this object", HTTPStatus.NOT_FOUND) from None
                self._send(HTTPStatus.OK, data, "application/octet-stream", {
                    "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}",
                    "Content-Security-Policy": "sandbox"})
            elif method in ("GET", "HEAD") and len(rest) == 2 and rest[0] == "bin":
                with doc.lock:
                    try:
                        data, kind = doc.adapter.binary(rest[1])
                    except KeyError:
                        raise ApiError("no such binary", HTTPStatus.NOT_FOUND) from None
                self._send_ranged(data, kind)
            else:
                raise ApiError("not found", HTTPStatus.NOT_FOUND)
        else:
            raise ApiError("not found", HTTPStatus.NOT_FOUND)


    def _autosave(self, session: Session, doc: OpenDocument, method: str, rest: list[str]) -> None:
        store = session.store
        key = session.autosave_key(doc)
        if method == "POST" and not rest:
            payload = self._body().get("payload")
            if not isinstance(payload, dict):
                raise ApiError("payload is required")
            try:
                with doc.lock:
                    result = store.write(key, name=doc.name, path=doc.path, session=session.sid, saves=doc.saves,
                                         payload=payload)
            except (OSError, ValueError) as exc:
                raise ApiError(f"cannot write the autosave copy: {exc}", HTTPStatus.INTERNAL_SERVER_ERROR) from None
            self._json(result)
        elif method == "POST" and rest == ["clear"]:
            self._json({"cleared": store.clear(key)})
        elif method == "GET" and rest in ([], ["payload"]):
            record = store.read(key)
            if record is None:
                if rest:
                    raise ApiError("no autosave copy", HTTPStatus.NOT_FOUND)
                self._json({"exists": False})
                return
            ok, why = store.usable(record, session=session.sid, path=doc.path, saves=doc.saves)
            if rest:
                if not ok:
                    raise ApiError(why or "the autosave copy cannot be used", HTTPStatus.CONFLICT)
                self._json({"payload": record["payload"]})
            else:
                self._json({"exists": True, "usable": ok, "reason": why, "savedAt": record.get("savedAt"),
                            "name": record.get("name"), "sameSession": record.get("session") == session.sid})
        else:
            raise ApiError("not found", HTTPStatus.NOT_FOUND)


class EditorServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows: SO_REUSEADDR would let a second server listen on a port that is in use, not only on one just closed
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int = 0, *, verbose: bool = False) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.session = Session()
        self.verbose = verbose
        self.local_fonts = LocalFonts()
        self.print_jobs: dict[str, bytes] = {}  # pages a headless browser is printing now (print_pdf)
        self._print_lock = threading.Lock()     # one browser at a time: each takes a few hundred MB
        self.windows = 0          # windows of `opendocs-hwp app` that are open now (Handler._window)
        self.window_seen = False  # whether one has ever been
        self.last_used = time.monotonic()  # the last request, or the last window that went
        self._windows_lock = threading.Lock()

    def print_pdf(self, page: bytes) -> bytes:
        """The PDF of a print page (print_page), made by a headless browser that loads it from this server."""
        browser = find_browser()
        if not browser:
            raise ApiError(NO_BROWSER, HTTPStatus.NOT_IMPLEMENTED, code="no-browser")
        if not self._print_lock.acquire(timeout=PDF_TIMEOUT):
            raise ApiError("다른 PDF를 만들고 있습니다. 잠시 뒤에 다시 해 보세요.", HTTPStatus.SERVICE_UNAVAILABLE)
        key = secrets.token_hex(16)
        self.print_jobs[key] = page
        try:
            with Headless(browser, timeout=PDF_TIMEOUT) as view:
                view.navigate(f"http://127.0.0.1:{self.server_address[1]}/api/print-job/{key}?t={self.session.token}")
                view.wait("document.readyState === 'complete' && !!document.getElementById('print-root')", "the print pages")
                view.js(READY_JS)
                return view.pdf()
        except BrowserError as exc:
            raise ApiError(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR, code="browser") from None
        finally:
            self.print_jobs.pop(key, None)
            self._print_lock.release()

    def window_opened(self) -> None:
        with self._windows_lock:
            self.windows += 1
            self.window_seen = True

    def window_closed(self) -> None:
        with self._windows_lock:
            self.windows -= 1
            self.last_used = time.monotonic()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/?t={self.session.token}"


def make_server(port: int | None = None, *, verbose: bool = False) -> EditorServer:
    """A server on `port` (0: any free one). None: the first free one of PORTS, so that the address stays the same from
    one start to the next: the browser keeps what the page stores (환경 설정, 단축키, 매크로, 상용구 ...) per address, and with
    another port every time it would all be gone."""
    for candidate in PORTS if port is None else ():
        try:
            return EditorServer(candidate, verbose=verbose)
        except OSError:
            continue
    return EditorServer(port or 0, verbose=verbose)


def run(file: str | None = None, *, port: int | None = None, browser: bool = True, verbose: bool = False) -> None:
    server = make_server(port, verbose=verbose)
    url = server.url
    if file:
        doc = server.session.open(file)
        url += f"#doc={doc.id}"
    print(f"opendocs-hwp 편집기: {url}")
    print("끝내려면 Ctrl+C를 누르세요.", flush=True)
    if browser:
        threading.Timer(0.3, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


__all__ = ["EditorServer", "Session", "make_server", "run", "load"]
