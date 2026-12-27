"""Pictures in the editor: uploaded image data, checks for new picture items,
and the size change of a known picture (shared by the HWPX and HWP 5.0 adapters).

Upload protocol (see server.py): ``POST /api/doc/<id>/bin`` with the raw image
bytes returns ``{"id": "u1", "format": "png", "width": px, "height": px}``. The
adapter keeps the bytes until the session ends and serves them under the same
bin route, so a picture item ``{"src": "u1", ...}`` can be drawn before saving.
A new picture item (new-control protocol, see common.py)::

    {"tmp", "cs", "kind": "picture", "src": "<upload id>", "inline": true,
     "width", "height" (HWPUNIT), "zOrder": 0, "pos": {...}, "outMargin": [0, 0, 0, 0]}

New pictures are made inline; a floating one gets its placement afterwards (objects.py). The original
image size (``imgDim``) comes from the upload (pixels at 96 dpi, 75 HWPUNIT each).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..hwpx.picture import HWPUNIT_PER_PIXEL_96DPI, MEDIA_TYPES, image_info
from .common import EditError

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_UPLOADS_BYTES = 256 * 1024 * 1024  # all uploads of one document together
MAX_PIC_SIZE = 0xFFFFFF  # HWPUNIT (about 6 m)


@dataclass(frozen=True)
class Upload:
    id: str
    data: bytes
    format: str  # png | jpg | gif | bmp
    width_px: int
    height_px: int

    @property
    def media_type(self) -> str:
        return MEDIA_TYPES[self.format]

    @property
    def native(self) -> tuple[int, int]:
        return (max(1, self.width_px * HWPUNIT_PER_PIXEL_96DPI), max(1, self.height_px * HWPUNIT_PER_PIXEL_96DPI))


class UploadStore:
    def __init__(self) -> None:
        self.items: dict[str, Upload] = {}
        self.videos: dict[str, "VideoUpload"] = {}
        self.objects: dict[str, "ObjectUpload"] = {}
        self.total = 0

    def add(self, data: bytes) -> Upload:
        if not data:
            raise EditError("the image is empty")
        if len(data) > MAX_IMAGE_BYTES:
            raise EditError("the image is larger than 20 MB")
        if self.total + len(data) > MAX_UPLOADS_BYTES:
            raise EditError("too many images uploaded in this session")
        try:
            info = image_info(data)
        except ValueError as exc:
            raise EditError(str(exc)) from None
        if not (0 < info.width_px <= 65535 and 0 < info.height_px <= 65535):
            raise EditError("the image size is out of range")
        up = Upload(f"u{len(self.items) + 1}", bytes(data), info.format, info.width_px, info.height_px)
        self.items[up.id] = up
        self.total += len(data)
        return up

    def get(self, key: str) -> Upload | None:
        return self.items.get(key)

    def add_video(self, data: bytes) -> "VideoUpload":
        """A video file (mp4, webm, mov, avi, wmv by its bytes), under the same size limits as images (app/video.py)."""
        from .video import VideoUpload, detect

        if len(data) > MAX_IMAGE_BYTES:
            raise EditError("the video is larger than 20 MB")
        fmt = detect(data)
        if self.total + len(data) > MAX_UPLOADS_BYTES:
            raise EditError("too many files uploaded in this session")
        up = VideoUpload(f"v{len(self.videos) + 1}", bytes(data), fmt)
        self.videos[up.id] = up
        self.total += len(data)
        return up

    def get_video(self, key: str) -> "VideoUpload | None":
        return self.videos.get(key)

    def add_object(self, data: bytes, name: str) -> "ObjectUpload":
        """A file to be embedded as an OLE object (app/oleobj.py), under the same size limits."""
        from .oleobj import make

        if len(data) > MAX_IMAGE_BYTES:
            raise EditError("the file is larger than 20 MB")
        up = make(data, name, f"o{len(self.objects) + 1}")
        if self.total + len(up.storage) > MAX_UPLOADS_BYTES:
            raise EditError("too many files uploaded in this session")
        self.objects[up.id] = up
        self.total += len(up.storage)
        return up

    def add_storage(self, storage: bytes, class_name: str) -> "ObjectUpload":
        """An OLE item as another document holds it, to go into this one as it is (clone.py, clip.py)."""
        from .. import ole as OLE
        from .oleobj import ObjectUpload

        if len(storage) > MAX_IMAGE_BYTES or self.total + len(storage) > MAX_UPLOADS_BYTES:
            raise EditError("too many files uploaded in this session")
        try:
            picture, mime = OLE.view(storage)
        except Exception:  # noqa: BLE001 - whatever an unusual item does to the reader
            raise EditError("the embedded object cannot be read") from None
        up = ObjectUpload(f"o{len(self.objects) + 1}", bytes(storage), picture, mime, "", class_name, 0, 0, "")
        self.objects[up.id] = up
        self.total += len(storage)
        return up

    def get_object(self, key: str) -> "ObjectUpload | None":
        return self.objects.get(key)

    def any(self, key: str):
        """An uploaded image, video or object by id (what the bin route serves before the document is saved)."""
        return self.items.get(key) or self.videos.get(key) or self.objects.get(key)


def _size_ok(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= MAX_PIC_SIZE


def check_new_picture(it: dict, uploads: UploadStore) -> tuple[Upload, int, int]:
    """The upload behind a new picture item and its size, or EditError."""
    up = uploads.get(it.get("src")) if isinstance(it.get("src"), str) else None
    if up is None:
        raise EditError(f"the picture refers to an image that was not uploaded: {it.get('src')!r}")
    if not isinstance(it.get("inline"), bool):
        raise EditError("inline must be true or false")
    if not (_size_ok(it.get("width")) and _size_ok(it.get("height"))):
        raise EditError("bad picture size")
    return up, it["width"], it["height"]


def check_resize(it: dict) -> tuple[int, int]:
    if not (_size_ok(it.get("width")) and _size_ok(it.get("height"))):
        raise EditError("bad picture size")
    return it["width"], it["height"]


def fill_dims(fills: dict, binary) -> dict:
    """Give the picture fills of ``fills`` (border fills as exported) the pixel size of their image as ``dim`` so the
    editor can tile it; ``binary(src)`` returns (bytes, media type). Unreadable images just get no size."""
    seen: dict[str, list[int] | None] = {}
    for entry in fills.values():
        img = entry.get("image")
        if not isinstance(img, dict):
            continue
        src = img.get("src")
        if src not in seen:
            try:
                info = image_info(binary(src)[0])
                seen[src] = [info.width_px, info.height_px]
            except (KeyError, ValueError, OSError):
                seen[src] = None
        if seen[src]:
            img["dim"] = seen[src]
    return fills
