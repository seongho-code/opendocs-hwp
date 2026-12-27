"""Make an embedded OLE object from a file, and take the file out of one again.

The object is the 4-byte size and compound file of :mod:`opendocs_hwp.ole`. What goes into the compound file depends
on the file, decided by its bytes:

* xlsx, docx, pptx (and the macro forms): the file in the stream ``Package``, the root CLSID and ``\\x01CompObj`` of
  Excel.Sheet.12, Word.Document.12 or PowerPoint.Show.12 [Windows registry; 추정 that 한글 asks for no more],
* xls, doc, ppt (compound files themselves): their streams and storages as they are, plus our presentation,
* anything else: an OLE Package object (``\\x01Ole10Native``: the file name and the bytes), class ``Package``.

Every object gets ``\\x01Ole`` (the 20 bytes of an embedded object, MS-OLEDS 2.3.3 [관찰: basic_ole.hwp has the same]),
``\\x01CompObj`` (MS-OLEDS 2.3.8) and the picture ``\\x02OlePres000`` (MS-OLEDS 2.3.4) from
:mod:`opendocs_hwp.ole_picture`.

Executables and scripts are refused: a reader opens a package object by double-clicking it, which runs such a file.
"""

from __future__ import annotations

import io
import struct
import unicodedata
import uuid
import zipfile
import zlib
from dataclasses import dataclass

from . import ole as OLE
from . import ole_picture as PIC
from .hwp5.cfb import CfbError, CompoundFile, Entry

MAX_FILE = 20 * 1024 * 1024
MAX_UNPACKED = 400 * 1024 * 1024  # declared size of all members of an Office package
MAX_MEMBERS = 10000
MAX_NAME = 100

ZIP_MAGIC = b"PK\x03\x04"
CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

#: programs and scripts: extensions Windows (or macOS) runs on a double click
DANGEROUS = frozenset("""exe dll scr com pif cpl msi msp mst bat cmd ps1 ps1xml psm1 vbs vbe vb js jse mjs wsf wsh ws
    hta chm hlp jar class lnk url reg inf scf msc application appref-ms gadget msix appx apk app command sh bash zsh csh
    py pyw pyz pl rb php html htm xhtml mht mhtml svg xbap iqy slk xll xla xlam wll sys drv ocx website settingcontent-ms
    library-ms search-ms iso img vhd vhdx pkg dmg deb rpm run elf""".split())

TEMPLATE_NOTE = "매크로가 들어 있는 문서입니다. 믿을 수 있는 파일만 넣으세요. 받는 사람이 열면 매크로가 실행될 수 있습니다."


class EmbedError(ValueError):
    """The file cannot be embedded; the message is for the user."""


@dataclass(frozen=True)
class OleClass:
    clsid: str
    user_type: str
    prog_id: str
    badge: str
    label: str
    color: str
    ext: str


CLASSES = {
    "xlsx": OleClass("00020830-0000-0000-C000-000000000046", "Microsoft Excel Worksheet", "Excel.Sheet.12", "XLSX",
                     "엑셀 통합 문서", "#1d7044", "xlsx"),
    "xlsm": OleClass("00020832-0000-0000-C000-000000000046", "Microsoft Excel Macro-Enabled Worksheet",
                     "Excel.SheetMacroEnabled.12", "XLSM", "엑셀 매크로 통합 문서", "#1d7044", "xlsm"),
    "docx": OleClass("F4754C9B-64F5-4B40-8AF4-679732AC0607", "Microsoft Word Document", "Word.Document.12", "DOCX",
                     "워드 문서", "#2b579a", "docx"),
    "docm": OleClass("18A06B6B-2F3F-4E2B-A611-52BE631B2D22", "Microsoft Word Macro-Enabled Document",
                     "Word.DocumentMacroEnabled.12", "DOCM", "워드 매크로 문서", "#2b579a", "docm"),
    "pptx": OleClass("CF4F55F4-8F87-4D47-80BB-5808164BB3F8", "Microsoft PowerPoint Presentation", "PowerPoint.Show.12",
                     "PPTX", "파워포인트 프레젠테이션", "#c43e1c", "pptx"),
    "pptm": OleClass("DC020317-E6E2-4A62-B9FA-B3EFE16626F4", "Microsoft PowerPoint Macro-Enabled Presentation",
                     "PowerPoint.ShowMacroEnabled.12", "PPTM", "파워포인트 매크로 프레젠테이션", "#c43e1c", "pptm"),
    "xls": OleClass("00020820-0000-0000-C000-000000000046", "Microsoft Excel 97-2003 Worksheet", "Excel.Sheet.8", "XLS",
                    "엑셀 97-2003 통합 문서", "#1d7044", "xls"),
    "doc": OleClass("00020906-0000-0000-C000-000000000046", "Microsoft Word 97-2003 Document", "Word.Document.8", "DOC",
                    "워드 97-2003 문서", "#2b579a", "doc"),
    "ppt": OleClass("64818D10-4F9B-11CF-86EA-00AA00B929E8", "Microsoft PowerPoint 97-2003 Presentation",
                    "PowerPoint.Show.8", "PPT", "파워포인트 97-2003 프레젠테이션", "#c43e1c", "ppt"),
}
PACKAGE = OleClass("0003000C-0000-0000-C000-000000000046", "OLE Package", "Package", "FILE", "파일", "#5a6b7b", "")
OOXML_MAIN = {"xl/workbook.xml": "xls", "word/document.xml": "doc", "ppt/presentation.xml": "ppt"}
CFB_MAIN = (("Workbook", "xls"), ("Book", "xls"), ("WordDocument", "doc"), ("PowerPoint Document", "ppt"))
MSI_CLSID = uuid.UUID("000C1084-0000-0000-C000-000000000046").bytes_le
OFFICE_EXTS = frozenset(CLASSES)


@dataclass(frozen=True)
class Embedded:
    data: bytes  # the OLE item: size and compound file
    kind: str  # a key of CLASSES, or "package"
    name: str  # the safe file name
    cls: OleClass
    width: int  # natural size, HWPUNIT
    height: int
    warning: str = ""


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------


def safe_name(name: str | None, fallback: str = "개체") -> str:
    """A file name without path, control or direction characters, not a Windows device name, at most 100 long."""
    name = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in unicodedata.normalize("NFC", name)
                   if unicodedata.category(c)[0] != "C" and c not in '<>:"|?*')
    name = name.strip().rstrip(". ").lstrip(".")
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    if stem.split(".")[0].strip().upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)),
                                               *(f"LPT{i}" for i in range(10))}:
        stem = "_" + stem
    ext = ext[:20]
    stem = stem[:MAX_NAME - len(ext) - 1].rstrip(". ")
    if not stem:
        stem = fallback
    return f"{stem}.{ext}" if ext else stem


def extension(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def download_name(name: str) -> str:
    """The name under which a stored file is handed out: a program gets ``.bin`` after it, so nothing runs it."""
    name = safe_name(name)
    return name + ".bin" if extension(name) in DANGEROUS else name


def program_magic(data: bytes) -> bool:
    return (data[:2] == b"MZ" or data[:4] == b"\x7fELF" or data[:2] == b"#!"
            or data[:4] in (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",
                            b"\xca\xfe\xba\xbe")
            or data[:8] == b"L\x00\x00\x00\x01\x14\x02\x00")


# ---------------------------------------------------------------------------
# What kind of file
# ---------------------------------------------------------------------------


def _ooxml_kind(data: bytes) -> tuple[str | None, bool]:
    """("xls" | "doc" | "ppt" | None, has macros) of a ZIP file; refuses a decompression bomb among Office packages."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            names = {i.filename for i in infos[:MAX_MEMBERS + 1]}
            if "[Content_Types].xml" not in names:
                return None, False
            main = next((v for k, v in OOXML_MAIN.items() if k in names), None)
            if main is None:
                return None, False
            if len(infos) > MAX_MEMBERS or sum(i.file_size for i in infos) > MAX_UNPACKED:
                raise EmbedError("압축을 풀면 너무 큰 파일입니다. 넣지 않습니다.")
            macros = any(n.rsplit("/", 1)[-1].lower() == "vbaproject.bin" for n in names)
            return main, macros
    except EmbedError:
        raise
    except (zipfile.BadZipFile, zlib.error, OSError, ValueError, NotImplementedError, RuntimeError, EOFError,
            struct.error, IndexError, KeyError, OverflowError):
        return None, False


def classify(data: bytes, name: str) -> tuple[str, str, CompoundFile | None]:
    """(kind, warning, the parsed compound file of an old Office file). ``EmbedError`` for what is refused."""
    ext = extension(name)
    if ext in DANGEROUS or program_magic(data):
        raise EmbedError("실행 파일과 스크립트는 넣을 수 없습니다. 받는 사람이 개체를 두 번 누르면 실행될 수 있기 때문입니다.")
    office = ext in OFFICE_EXTS or not ext
    cf = None
    kind, warning = "package", ""
    if data[:8] == CFB_MAGIC:
        try:
            cf = CompoundFile.open(data)
        except (CfbError, ValueError, struct.error, IndexError, KeyError, OverflowError, RecursionError):
            raise EmbedError("파일이 깨져 있습니다 (복합 문서를 읽을 수 없습니다).") from None
        if cf.root.clsid == MSI_CLSID:
            raise EmbedError("설치 파일은 넣을 수 없습니다.")
        streams = cf.root.children
        if "EncryptedPackage" in streams:
            return "package", "암호가 걸린 문서라 일반 파일 개체로 넣었습니다.", None
        main = next((k for s, k in CFB_MAIN if s in streams and not streams[s].is_storage), None)
        if main and office:
            kind = main
            if {"_VBA_PROJECT_CUR", "Macros"} & set(streams):
                warning = TEMPLATE_NOTE
    elif data[:4] == ZIP_MAGIC:
        main, macros = _ooxml_kind(data)
        if main:
            macro_name = macros or ext in ("xlsm", "docm", "pptm")
            if office:
                kind = main + ("m" if macro_name else "x")
            if macro_name:
                warning = TEMPLATE_NOTE
    if ext in OFFICE_EXTS and kind == "package":
        raise EmbedError(f"확장자는 .{ext}인데 내용이 그 형식의 파일이 아닙니다.")
    return kind, warning, cf if kind in ("xls", "doc", "ppt") else None


# ---------------------------------------------------------------------------
# Streams
# ---------------------------------------------------------------------------


def _ansi(s: str) -> bytes:
    return s.encode("cp949", "replace") + b"\x00"


def _lp(b: bytes) -> bytes:
    return struct.pack("<I", len(b)) + b


def comp_obj_stream(cls: OleClass) -> bytes:
    """``\\x01CompObj``: user type and ProgID, no clipboard format (MS-OLEDS 2.3.8)."""
    head = struct.pack("<HHII", 1, 0xFFFE, 0x0A03, 0xFFFFFFFF) + uuid.UUID(cls.clsid).bytes_le
    return (head + _lp(_ansi(cls.user_type)) + struct.pack("<I", 0) + _lp(_ansi(cls.prog_id))
            + struct.pack("<IIII", 0x71B239F4, 0, 0, 0))


def ole_stream() -> bytes:
    """``\\x01Ole`` of an embedded object: version 0x02000001, no flags, no moniker."""
    return struct.pack("<IIIII", 0x02000001, 0, 0, 0, 0)


def presentation_stream(drawing: PIC.Drawing, form: str = "wmf", size: tuple[int, int] | None = None) -> bytes:
    """``\\x02OlePres000``: clipboard format, aspect "content", size in 0.01 mm, the picture."""
    fmt, make = {"wmf": (OLE.CF_METAFILEPICT, PIC.to_wmf), "emf": (OLE.CF_ENHMETAFILE, PIC.to_emf),
                 "dib": (OLE.CF_DIB, PIC.to_dib)}[form]
    body = make(drawing)
    w, h = size or (drawing.width * 2540 // 96, drawing.height * 2540 // 96)
    return struct.pack("<iIIIiIIIII", -1, fmt, 4, 1, -1, 2, 0, w, h, len(body)) + body


def native_stream(name: str, data: bytes) -> bytes:
    """``\\x01Ole10Native`` of a package: the total size, then the fields the Packager writes (label, source path,
    temporary path, the data) and the same three names again in UTF-16."""
    ansi = _ansi(name)
    body = (struct.pack("<H", 2) + ansi + ansi + struct.pack("<HH", 0, 3) + _lp(ansi) + _lp(data))
    for _ in range(3):  # temporary path, label, source path
        body += struct.pack("<I", len(name.encode("utf-16-le")) // 2) + name.encode("utf-16-le")
    return struct.pack("<I", len(body)) + body


def parse_native(d: bytes) -> tuple[str, bytes] | None:
    """(file name, data) of a package's ``\\x01Ole10Native``; ``None`` when it has another layout."""
    try:
        total, flags = struct.unpack_from("<IH", d, 0)
        if flags != 2 or total > len(d) - 4:
            return None

        def zstr(at: int) -> tuple[bytes, int]:
            end = d.index(b"\x00", at, at + 1024)
            return d[at:end], end + 1

        label, at = zstr(6)
        _source, at = zstr(at)
        _mark, kind = struct.unpack_from("<HH", d, at)
        at += 4
        if kind != 3:  # 1 is a link, not an embedded file
            return None
        (n,) = struct.unpack_from("<I", d, at)
        at += 4 + n
        (size,) = struct.unpack_from("<I", d, at)
        at += 4
        if at + size > len(d):
            return None
        data = d[at:at + size]
        name = label.decode("cp949", "replace")
        at += size
        names = []
        while len(names) < 3 and at + 4 <= len(d):
            (chars,) = struct.unpack_from("<I", d, at)
            if chars > 2048 or at + 4 + 2 * chars > len(d):
                break
            names.append(d[at + 4:at + 4 + 2 * chars].decode("utf-16-le", "replace").rstrip("\x00"))
            at += 4 + 2 * chars
        if len(names) == 3 and names[1]:
            name = names[1]
        return name, data
    except (struct.error, ValueError, IndexError):
        return None


# ---------------------------------------------------------------------------
# Embedding
# ---------------------------------------------------------------------------


def embed(data: bytes, name: str, presentation: str | None = "wmf", clsid: bool = True) -> Embedded:
    """The OLE object for a file. ``presentation`` ("wmf", "emf", "dib" or ``None``) and ``clsid`` exist to try what
    a viewer needs; the editor uses the defaults."""
    name = safe_name(name)
    if not data:
        raise EmbedError("빈 파일입니다.")
    if len(data) > MAX_FILE:
        raise EmbedError("파일이 20 MB보다 큽니다.")
    kind, warning, old = classify(data, name)
    cls = CLASSES.get(kind, PACKAGE)
    cf = CompoundFile()
    if kind in ("xls", "doc", "ppt"):
        cf.root.children = old.root.children
        cf.root.state_bits = old.root.state_bits
    if clsid:
        cf.root.clsid = uuid.UUID(cls.clsid).bytes_le
    for n in [n for n in cf.root.children if n.startswith("\x02OlePres") or n in ("\x01Ole", "\x03ObjInfo")]:
        del cf.root.children[n]
    streams: list[tuple[str, bytes]] = [("\x01Ole", ole_stream())]
    if "\x01CompObj" not in cf.root.children:
        streams.append(("\x01CompObj", comp_obj_stream(cls)))
    if kind == "package":
        streams.append(("\x01Ole10Native", native_stream(name, data)))
    elif old is None:
        streams.append(("Package", data))
    drawing = None
    if kind in ("xlsx", "xlsm"):
        try:
            drawing = PIC.sheet_drawing(data)
        except PIC.UnsafeFile:
            raise EmbedError("위험한 XML(DOCTYPE)이 들어 있는 파일입니다. 넣지 않습니다.") from None
        except (ValueError, KeyError, IndexError, OverflowError, RecursionError):
            drawing = None  # a workbook we cannot draw still embeds, with an icon
    if drawing is None:
        label = cls.label if kind != "package" else (extension(name).upper() + " 파일" if extension(name) else "파일")
        badge = cls.badge if kind != "package" else (extension(name).upper()[:5] or "FILE")
        drawing = PIC.icon_drawing(name, label, badge, cls.color)
    if presentation:
        streams.append(("\x02OlePres000", presentation_stream(drawing, presentation)))
    for n, body in streams:
        cf.root.children[n] = Entry(n, data=body)
    try:
        out = cf.to_bytes()
    except (CfbError, struct.error, OverflowError, RecursionError):
        raise EmbedError("파일의 내부 구조를 옮길 수 없습니다.") from None
    return Embedded(OLE.with_size(out), kind, name, cls, drawing.width * 75, drawing.height * 75, warning)


# ---------------------------------------------------------------------------
# Taking the file out
# ---------------------------------------------------------------------------

_OURS = ("\x01Ole", "\x03ObjInfo")


def _office_ext(data: bytes) -> str:
    try:
        main, macros = _ooxml_kind(data)
    except EmbedError:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            main = next((v for k, v in OOXML_MAIN.items() if k in zf.namelist()), None)
        macros = False
    return (main + ("m" if macros else "x")) if main else "zip"


def extract(item: bytes) -> tuple[str, bytes] | None:
    """(file name, bytes) of the file inside an OLE item, or ``None`` when it holds none we can name.

    ``Package`` streams and packaged files come out byte for byte. An old Office object is a compound file of the
    object's own streams: they are unchanged, the container is written anew."""
    cf = OLE.open_compound(item)
    if cf is None:
        return None
    try:
        top = cf.root.children

        def stream(n: str) -> bytes | None:
            e = top.get(n)
            return e.data if e is not None and not e.is_storage else None

        package = stream("Package")
        if package is not None:
            return f"개체.{_office_ext(package)}", package
        info = OLE.describe(item)
        native = stream("\x01Ole10Native")
        if native is not None:
            is_package = (info is not None and info.prog_id == "Package") or cf.root.clsid == uuid.UUID(PACKAGE.clsid).bytes_le
            found = parse_native(native) if is_package or native[4:6] == b"\x02\x00" else None
            if found is not None:
                return safe_name(found[0]), found[1]
            if native[4:6] == b"BM":
                return "개체.bmp", native[4:4 + struct.unpack_from("<I", native)[0]]
            return "개체.bin", native
        contents = stream("CONTENTS")
        if contents is not None and contents[:5] == b"%PDF-":
            return "개체.pdf", contents
        main = next((k for s, k in CFB_MAIN if stream(s) is not None), None)
        if main is not None:
            out = CompoundFile()
            out.root.clsid, out.root.state_bits = cf.root.clsid, cf.root.state_bits
            out.root.children = {n: e for n, e in top.items() if n not in _OURS and not n.startswith("\x02OlePres")}
            if stream("\x01CompObj") == comp_obj_stream(CLASSES[main]):  # one we added: the file had none
                del out.root.children["\x01CompObj"]
            return f"개체.{main}", out.to_bytes()
    except (CfbError, ValueError, KeyError, struct.error, IndexError, OverflowError, RecursionError, OSError,
            zipfile.BadZipFile):
        return None
    return None


def describe_file(item: bytes) -> dict | None:
    """``{"name", "type", "size"}`` of the file an item holds, for the editor."""
    found = extract(item)
    if found is None:
        return None
    name, data = found
    return {"name": download_name(name), "type": extension(name), "size": len(data)}
