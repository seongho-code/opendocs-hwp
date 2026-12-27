"""Copy and paste between documents (tabs): what was copied is kept on the server until it is pasted.

The browser's clipboard holds only the name of a clip. At a copy the editor sends the copied paragraphs and the
definitions they use (``POST /api/doc/<id>/clip``); the pictures, videos and embedded files they refer to are taken
from the document right away, so the clip still works after that tab is closed. A paste into another document
(``POST /api/doc/<id>/paste``) converts it the way 문서 끼워 넣기 converts another file (insertfile.py): equal shapes
and styles are reused, missing ones added, and what cannot be carried is listed. Nothing a web page puts on the
clipboard is used here: a clip is found by its random name or not at all.
"""

from __future__ import annotations

import copy
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass

from .common import EditError, check_structure
from .insertfile import convert_document, count_items
from .insertcheck import check_payload, check_request

MAX_CLIPS = 8
MAX_BYTES = 128 << 20
MAX_PARAGRAPHS = 20000
NAME = re.compile(r"[0-9a-z]{16,64}")
DEFINITIONS = ("charShapes", "paraShapes", "tabDefs", "borderFills", "numberings", "bullets", "styles")


@dataclass
class Clip:
    paragraphs: list
    defs: dict
    files: dict  # picture / video key → (bytes, media type)
    objects: dict  # embedded object ref → the OLE item's bytes
    size: int


class Source:
    """What insertfile.py reads from the other document."""

    def __init__(self, clip: Clip) -> None:
        self.clip = clip

    def binary(self, key: str) -> tuple[bytes, str]:
        return self.clip.files[key]

    def ole_item_bytes(self, ref: str) -> bytes | None:
        return self.clip.objects.get(ref)


def _refs(paragraphs: list):
    """(kind of reference, key) of everything the copied items take from their document."""
    def shape(sh):
        if not isinstance(sh, dict):
            return
        if sh.get("type") == "pic":
            yield "file", sh.get("src")
        for child in sh.get("children") or ():
            yield from shape(child)

    for p in paragraphs:
        for it in p["items"]:
            if "t" in it:
                continue
            kind, src = it.get("kind"), it.get("src")
            if kind == "picture":
                yield "file", src
            elif kind == "ole" and isinstance(it.get("video"), dict):
                yield "file", it["video"].get("file")
                yield "file", it["video"].get("poster")
            elif kind == "ole" and it.get("chart") is None:
                yield "object", src
            elif kind == "shape":
                yield from shape(it.get("shape"))
            for lst in it.get("lists") or ():
                yield from _refs(lst["paragraphs"])


def build(adapter, body: dict) -> Clip:
    """The clip of a ``/clip`` request, with the data it refers to read from ``adapter``."""
    paragraphs, defs = body.get("paragraphs"), body.get("defs")
    check_structure({"sections": [{"paragraphs": paragraphs}]})
    if not paragraphs or len(paragraphs) > MAX_PARAGRAPHS or not isinstance(defs, dict):
        raise EditError("nothing to copy")
    files: dict = {}
    objects: dict = {}
    size = 0
    for what, key in _refs(paragraphs):
        if not isinstance(key, str):
            continue
        try:
            if what == "file" and key not in files:
                files[key] = adapter.binary(key)
                size += len(files[key][0])
            elif what == "object":
                ref = key[4:] if key.startswith("ole~") else key
                up = adapter.uploads.get_object(key)
                data = up.storage if up is not None else adapter.ole_item_bytes(ref)
                if data and ref not in objects:
                    objects[ref] = data
                    size += len(data)
        except (KeyError, EditError, ValueError):
            pass  # the paste reports what did not come
        if size > MAX_BYTES:
            raise EditError("복사한 내용이 너무 큽니다.")
    return Clip(paragraphs, {k: defs[k] for k in DEFINITIONS if k in defs}, files, objects, size)


class ClipStore:
    """The clips of a session, the oldest leaving first."""

    def __init__(self) -> None:
        self.items: OrderedDict[str, Clip] = OrderedDict()
        self.lock = threading.Lock()

    def put(self, name, clip: Clip) -> None:
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise EditError("bad clip name")
        with self.lock:
            self.items[name] = clip
            self.items.move_to_end(name)
            while len(self.items) > 1 and (len(self.items) > MAX_CLIPS or sum(c.size for c in self.items.values()) > MAX_BYTES):
                self.items.popitem(last=False)

    def get(self, name) -> Clip | None:
        with self.lock:
            return self.items.get(name) if isinstance(name, str) else None


def paste(clip: Clip, req: dict, *, uploads, make_scratch, validate, new_tmp, fmt: str) -> dict:
    """The paragraphs the editor pastes, with this document's definitions extended for them."""
    options, at, defs, names = check_request({**req, "options": {"page": False}})
    model = {**copy.deepcopy(clip.defs), "sections": [{"paragraphs": copy.deepcopy(clip.paragraphs)}]}
    payload = convert_document(Source(clip), model, uploads, options=options, at=at, defs=defs, names=names,
                               new_tmp=new_tmp, fmt=fmt)
    check_payload(payload, make_scratch, validate)
    charts = _charts(payload["sections"][0]["paragraphs"])
    if charts:
        payload["dropped"].append({"what": "차트", "why": "편집기가 다루는 속성(종류·데이터·제목·범례 등)만 옮겼습니다",
                                   "count": charts})
    payload["stats"] = count_items(payload["sections"])
    return payload


def _charts(paragraphs: list) -> int:
    n = 0
    for p in paragraphs:
        for it in p["items"]:
            if "t" not in it:
                n += bool(it.get("chart")) + sum(_charts(x["paragraphs"]) for x in it.get("lists") or ())
    return n
