"""Pictures (``hp:pic``) and image file inspection.

The element skeleton (child order, attributes) follows pictures saved by
한글 as reproduced by python-hwpx, whose output was checked against a real
Hancom corpus; we verify our own output separately in 한글.

Image pixel sizes are read from the file headers with the standard library
only (PNG, JPEG, GIF, BMP).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from .section import CaptionNode, WriteContext
from .xmlwriter import Element

# 1 inch = 7200 HWPUNIT; images without DPI information are treated as 96 DPI.
HWPUNIT_PER_PIXEL_96DPI = 75

MEDIA_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
}


@dataclass(frozen=True)
class ImageInfo:
    format: str  # png | jpg | gif | bmp
    width_px: int
    height_px: int

    @property
    def media_type(self) -> str:
        return MEDIA_TYPES[self.format]


def image_info(data: bytes) -> ImageInfo:
    """Detect format and pixel size from the image bytes."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24 and data[12:16] == b"IHDR":
        width, height = struct.unpack(">II", data[16:24])
        return ImageInfo("png", width, height)
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        width, height = struct.unpack("<HH", data[6:10])
        return ImageInfo("gif", width, height)
    if data.startswith(b"BM") and len(data) >= 26:
        width, height = struct.unpack("<ii", data[18:26])
        return ImageInfo("bmp", abs(width), abs(height))
    if data.startswith(b"\xff\xd8"):
        return ImageInfo("jpg", *_jpeg_size(data))
    raise ValueError("unsupported image format (expected PNG, JPEG, GIF or BMP)")


def _jpeg_size(data: bytes) -> tuple[int, int]:
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        (length,) = struct.unpack(">H", data[i + 2 : i + 4])
        # SOF0..SOF15 except DHT (C4), JPG (C8) and DAC (CC)
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[i + 5 : i + 9])
            return width, height
        i += 2 + length
    raise ValueError("could not find the JPEG frame header")


def _matrix(tag: str) -> Element:
    return Element(tag, {"e1": 1, "e2": 0, "e3": 0, "e4": 0, "e5": 1, "e6": 0})


@dataclass
class PictureNode:
    binary_item_id: str  # manifest id, e.g. "image1"
    width: int  # displayed size, HWPUNIT
    height: int
    image_width: int  # original image size, HWPUNIT (imgDim)
    image_height: int
    treat_as_char: bool = True
    caption: CaptionNode | None = None

    def to_element(self, ctx: WriteContext) -> Element:
        object_id = ctx.new_id()
        w, h = self.width, self.height
        pic = Element(
            "hp:pic",
            {
                "id": object_id,
                "zOrder": ctx.new_z(),
                "numberingType": "PICTURE",
                "textWrap": "SQUARE" if self.treat_as_char else "TOP_AND_BOTTOM",
                "textFlow": "BOTH_SIDES",
                "lock": 0,
                "dropcapstyle": "None",
                "href": "",
                "groupLevel": 0,
                "instid": object_id,
                "reverse": 0,
            },
        )
        pic.sub("hp:offset", {"x": 0, "y": 0})
        pic.sub("hp:orgSz", {"width": w, "height": h})
        pic.sub("hp:curSz", {"width": w, "height": h})
        pic.sub("hp:flip", {"horizontal": 0, "vertical": 0})
        pic.sub("hp:rotationInfo", {"angle": 0, "centerX": w // 2, "centerY": h // 2, "rotateimage": 1})
        pic.sub(
            "hp:renderingInfo",
            children=[_matrix("hc:transMatrix"), _matrix("hc:scaMatrix"), _matrix("hc:rotMatrix")],
        )
        pic.sub(
            "hp:imgRect",
            children=[
                Element("hc:pt0", {"x": 0, "y": 0}),
                Element("hc:pt1", {"x": w, "y": 0}),
                Element("hc:pt2", {"x": w, "y": h}),
                Element("hc:pt3", {"x": 0, "y": h}),
            ],
        )
        pic.sub("hp:imgClip", {"left": 0, "right": self.image_width, "top": 0, "bottom": self.image_height})
        pic.sub("hp:inMargin", {"left": 0, "right": 0, "top": 0, "bottom": 0})
        pic.sub("hp:imgDim", {"dimwidth": self.image_width, "dimheight": self.image_height})
        pic.sub(
            "hc:img",
            {"binaryItemIDRef": self.binary_item_id, "bright": 0, "contrast": 0, "effect": "REAL_PIC", "alpha": 0},
        )
        pic.sub("hp:effects")
        pic.sub("hp:sz", {"width": w, "widthRelTo": "ABSOLUTE", "height": h, "heightRelTo": "ABSOLUTE", "protect": 0})
        pic.sub(
            "hp:pos",
            {
                "treatAsChar": self.treat_as_char,
                "affectLSpacing": 0,
                "flowWithText": 1,
                "allowOverlap": 0,
                "holdAnchorAndSO": 0,
                "vertRelTo": "PARA",
                "horzRelTo": "COLUMN" if self.treat_as_char else "PARA",
                "vertAlign": "TOP",
                "horzAlign": "LEFT",
                "vertOffset": 0,
                "horzOffset": 0,
            },
        )
        pic.sub("hp:outMargin", {"left": 0, "right": 0, "top": 0, "bottom": 0})
        if self.caption:
            pic.append(self.caption.to_element(ctx, w))
        pic.sub("hp:shapeComment")
        return pic
