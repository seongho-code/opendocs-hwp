"""Embedded OLE objects made or changed in the editor (입력 > OLE 개체), shared by the HWPX and HWP 5.0 adapters.

An embedded object is an object item of ``kind == "ole"`` without ``chart`` and ``video``::

    {"kind": "ole", ..., "src": "<picture key>", "className": "Microsoft Excel Worksheet",
     "embed": {"name": "개체.xlsx", "type": "xlsx", "size": n}}

``src`` names both the picture and the data: ``"ole~<id>"`` for an object of the document, ``"o<n>"`` for an upload.
``POST /api/doc/<id>/object?name=<file name>`` with the raw bytes of a file (up to 20 MB) builds the object
(:mod:`opendocs_hwp.ole_embed`) and returns ``{"id", "name", "type", "size", "className", "width", "height",
"warning"}``; ``GET .../bin/o<n>`` serves its picture. A new item follows the new-control protocol (common.py) with
``src`` set to the upload id. Changing ``src`` of an existing object replaces the embedded file (and the picture).
``GET /api/doc/<id>/olefile/<src>`` hands the embedded file out again, as a download.
"""

from __future__ import annotations

from dataclasses import dataclass

from .. import ole as OLE
from .. import ole_embed as EMB
from .common import EditError


@dataclass(frozen=True)
class ObjectUpload:
    id: str
    storage: bytes  # the OLE item as it goes into the document
    data: bytes  # its picture (what the bin route serves)
    media_type: str
    name: str
    class_name: str
    width: int
    height: int
    warning: str


def make(data: bytes, name: str, key: str) -> ObjectUpload:
    try:
        made = EMB.embed(data, name)
        picture, mime = OLE.view(made.data)
    except EMB.EmbedError as exc:
        raise EditError(str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - a hostile file must be a refusal, never a server error
        raise EditError(f"파일을 개체로 만들 수 없습니다 ({type(exc).__name__}).") from None
    return ObjectUpload(key, made.data, picture, mime, made.name, made.cls.user_type, made.width, made.height, made.warning)


def info(up: ObjectUpload) -> dict:
    """What the upload route answers."""
    embed = EMB.describe_file(up.storage) or {"name": up.name, "type": EMB.extension(up.name), "size": len(up.storage)}
    if EMB.extension(up.name) == embed["type"]:
        embed = {**embed, "name": EMB.download_name(up.name)}
    return {"id": up.id, **embed, "className": up.class_name, "width": up.width, "height": up.height,
            "warning": up.warning}


def is_object_key(src: object) -> bool:
    return isinstance(src, str) and (src.startswith("ole~") or (src[:1] == "o" and src[1:].isdigit()))


def check_new(it: dict, uploads) -> tuple[ObjectUpload, int, int]:
    up = uploads.get_object(it.get("src")) if isinstance(it.get("src"), str) else None
    if up is None:
        raise EditError(f"the object refers to a file that was not uploaded: {it.get('src')!r}")
    for k in ("width", "height"):
        v = it.get(k)
        if not (isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 0xFFFFFF):
            raise EditError("bad object size")
    if not isinstance(it.get("inline"), bool):
        raise EditError("inline must be true or false")
    return up, it["width"], it["height"]


def comment(class_name: str) -> str:
    """The description 한글 writes for an OLE object [관찰: reader_writer_SimpleOLE.hwpx]."""
    return f"OLE 개체입니다.\n개체 형식은 {class_name}입니다."


def stored_file(adapter, src: str) -> tuple[str, bytes]:
    """(download name, bytes) of the file inside the object ``src``; KeyError when there is none."""
    up = adapter.uploads.get_object(src)
    if up is not None:
        data = up.storage
    elif src.startswith("ole~"):
        data = adapter.ole_item_bytes(src[4:])
    else:
        data = None
    found = EMB.extract(data) if data else None
    if found is None:
        raise KeyError(src)
    name, body = found
    if up is not None and EMB.extension(up.name) == EMB.extension(name):
        name = up.name
    return EMB.download_name(name), body
