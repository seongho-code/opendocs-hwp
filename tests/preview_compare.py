"""Dev tool: how close is the editor's page 1 to the preview image 한글 stores in the file?

HWPX files carry ``Preview/PrvImage.png``; HWP 5.0 files the ``PrvImage`` stream (BMP, GIF or PNG, found by its
magic bytes). The tool decodes it with small standard-library decoders (PNG, BMP, GIF with LZW), renders page 1 of
the same file in headless Chrome through the editor, scales our picture to the preview's size by area averaging
and compares:

* ``ncc``   normalized cross-correlation of the blurred ink maps (1.0 = same picture; the main score),
* ``rows``  / ``cols``  correlation of the per-row / per-column ink profiles,
* ``lines`` text lines found in the row profile: how many of the preview's lines we have within 1.5 px, and the
            mean offset of the matched ones (in preview pixels),
* ``ink``   our total ink divided by the preview's (heavier fonts > 1, lighter < 1).

Usage (from the repository root)::

    python tests/preview_compare.py SAMPLES_DIR [FILE_OR_DIR ...] [--json out.json] [--png-dir DIR] [--only NAME]

``--png-dir`` writes ``NAME.png`` side by side pictures (preview | ours | difference). A preview that is tiny
(< 150 px wide) or blank is skipped. This is a development aid, not part of the runtime package.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import os
import sys
import tempfile
import threading
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# ------------------------------------------------------------ image decoding --

Gray = tuple[int, int, list[bytearray]]  # width, height, rows of 0..255 (255 = white)


def _lum(r: int, g: int, b: int) -> int:
    return (r * 299 + g * 587 + b * 114) // 1000


def decode_png(d: bytes) -> Gray:
    assert d[:8] == b"\x89PNG\r\n\x1a\n"
    pos = 8
    idat = b""
    plte = b""
    trns = b""
    w = h = depth = ctype = interlace = 0
    while pos + 8 <= len(d):
        n, kind = struct.unpack(">I4s", d[pos:pos + 8])
        body = d[pos + 8:pos + 8 + n]
        pos += 12 + n
        if kind == b"IHDR":
            w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            plte = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    if interlace:
        raise ValueError("interlaced PNG")
    raw = zlib.decompress(idat)
    chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    bpp = max(chans * depth // 8, 1)
    stride = (w * chans * depth + 7) // 8
    rows: list[bytearray] = []
    prev = bytearray(stride)
    at = 0
    for _ in range(h):
        f = raw[at]
        line = bytearray(raw[at + 1:at + 1 + stride])
        at += 1 + stride
        if f == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if pa <= pb and pa <= pc else b if pb <= pc else c
                line[i] = (line[i] + pr) & 255
        prev = line
        rows.append(line)
    out: list[bytearray] = []
    for line in rows:
        g = bytearray(w)
        if depth == 8 and ctype == 2:
            for x in range(w):
                g[x] = _lum(line[3 * x], line[3 * x + 1], line[3 * x + 2])
        elif depth == 8 and ctype == 6:
            for x in range(w):
                a = line[4 * x + 3]
                v = _lum(line[4 * x], line[4 * x + 1], line[4 * x + 2])
                g[x] = (v * a + 255 * (255 - a)) // 255
        elif depth == 8 and ctype == 0:
            g[:] = line[:w]
        elif depth == 8 and ctype == 4:
            for x in range(w):
                a = line[2 * x + 1]
                g[x] = (line[2 * x] * a + 255 * (255 - a)) // 255
        elif depth == 16:
            for x in range(w):
                if ctype == 0:
                    g[x] = line[2 * x]
                elif ctype == 2:
                    g[x] = _lum(line[6 * x], line[6 * x + 2], line[6 * x + 4])
                else:
                    g[x] = line[(chans * 2) * x]
        else:  # 1/2/4-bit gray or palette
            mask = (1 << depth) - 1
            for x in range(w):
                bit = x * depth
                v = (line[bit >> 3] >> (8 - depth - (bit & 7))) & mask
                if ctype == 3:
                    r, gg, b = plte[3 * v:3 * v + 3] if 3 * v + 3 <= len(plte) else (0, 0, 0)
                    a = trns[v] if v < len(trns) else 255
                    lum = _lum(r, gg, b)
                    g[x] = (lum * a + 255 * (255 - a)) // 255
                else:
                    g[x] = v * 255 // mask
        out.append(g)
    return w, h, out


def decode_bmp(d: bytes) -> Gray:
    off = struct.unpack("<I", d[10:14])[0]
    hsize = struct.unpack("<I", d[14:18])[0]
    if hsize == 12:
        w, h, _, bpp = struct.unpack("<HHHH", d[18:26])
        comp, ncol, psize = 0, 0, 3
    else:
        w, h, _, bpp, comp, _, _, _, ncol = struct.unpack("<iiHHIIiiI", d[18:50])
        psize = 4
    if comp not in (0, 3):
        raise ValueError(f"compressed BMP ({comp})")
    flip = h > 0
    h = abs(h)
    pal = []
    if bpp <= 8:
        n = ncol or (1 << bpp)
        base = 14 + hsize
        for i in range(n):
            e = d[base + i * psize:base + i * psize + 3]
            pal.append(_lum(e[2], e[1], e[0]) if len(e) == 3 else 0)
    stride = ((w * bpp + 31) // 32) * 4
    rows = []
    for y in range(h):
        line = d[off + y * stride:off + (y + 1) * stride]
        g = bytearray(w)
        if bpp == 24:
            for x in range(w):
                g[x] = _lum(line[3 * x + 2], line[3 * x + 1], line[3 * x])
        elif bpp == 32:
            for x in range(w):
                g[x] = _lum(line[4 * x + 2], line[4 * x + 1], line[4 * x])
        elif bpp in (1, 2, 4, 8):
            mask = (1 << bpp) - 1
            for x in range(w):
                bit = x * bpp
                v = (line[bit >> 3] >> (8 - bpp - (bit & 7))) & mask
                g[x] = pal[v] if v < len(pal) else 0
        else:
            raise ValueError(f"BMP {bpp} bpp")
        rows.append(g)
    if flip:
        rows.reverse()
    return w, h, rows


def _lzw(data: bytes, min_bits: int, count: int) -> bytearray:
    clear = 1 << min_bits
    end = clear + 1
    bits = min_bits + 1
    table = [bytes([i]) for i in range(clear)] + [b"", b""]
    out = bytearray()
    acc = nb = 0
    prev = None
    for byte in data:
        acc |= byte << nb
        nb += 8
        while nb >= bits:
            code = acc & ((1 << bits) - 1)
            acc >>= bits
            nb -= bits
            if code == clear:
                table = table[:end + 1]
                bits = min_bits + 1
                prev = None
                continue
            if code == end:
                return out
            if prev is None:
                entry = table[code] if code < len(table) else b""
            elif code < len(table):
                entry = table[code]
                table.append(prev + entry[:1])
            else:
                entry = prev + prev[:1]
                table.append(entry)
            out += entry
            prev = entry
            if len(table) == (1 << bits) and bits < 12:
                bits += 1
            if len(out) >= count:
                return out
    return out


def decode_gif(d: bytes) -> Gray:
    w, h, flags = struct.unpack("<HHB", d[6:11])
    pos = 13
    gct = []
    if flags & 0x80:
        n = 2 << (flags & 7)
        gct = [_lum(*d[pos + 3 * i:pos + 3 * i + 3]) for i in range(n)]
        pos += 3 * n
    while pos < len(d):
        b = d[pos]
        pos += 1
        if b == 0x21:
            pos += 1
            while d[pos]:
                pos += d[pos] + 1
            pos += 1
        elif b == 0x2C:
            ix, iy, iw, ih, lf = struct.unpack("<HHHHB", d[pos:pos + 9])
            pos += 9
            pal = gct
            if lf & 0x80:
                n = 2 << (lf & 7)
                pal = [_lum(*d[pos + 3 * i:pos + 3 * i + 3]) for i in range(n)]
                pos += 3 * n
            mb = d[pos]
            pos += 1
            blob = bytearray()
            while d[pos]:
                blob += d[pos + 1:pos + 1 + d[pos]]
                pos += d[pos] + 1
            idx = _lzw(bytes(blob), mb, iw * ih)
            idx += bytes(max(iw * ih - len(idx), 0))
            order = list(range(ih))
            if lf & 0x40:
                order = [y for s, st in ((0, 8), (4, 8), (2, 4), (1, 2)) for y in range(s, ih, st)]
            rows = [bytearray(255 for _ in range(w)) for _ in range(h)]
            for k, y in enumerate(order):
                for x in range(iw):
                    v = idx[k * iw + x]
                    if y + iy < h and x + ix < w:
                        rows[y + iy][x + ix] = pal[v] if v < len(pal) else 0
            return w, h, rows
        else:
            break
    raise ValueError("GIF without image")


def decode_image(d: bytes) -> Gray:
    if d[:8] == b"\x89PNG\r\n\x1a\n":
        return decode_png(d)
    if d[:2] == b"BM":
        return decode_bmp(d)
    if d[:3] == b"GIF":
        return decode_gif(d)
    if d[:2] == b"\xff\xd8":
        raise ValueError("JPEG preview (not decoded)")
    raise ValueError("unknown image type")


def encode_png(w: int, h: int, rows: list[bytes | bytearray], rgb: bool = False) -> bytes:
    ch = 3 if rgb else 1
    raw = b"".join(b"\0" + bytes(r) for r in rows)

    def chunk(k: bytes, body: bytes) -> bytes:
        c = struct.pack(">I", len(body)) + k + body
        return c + struct.pack(">I", zlib.crc32(k + body))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2 if rgb else 0, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


# ------------------------------------------------------------------ previews --

def preview_bytes(path: Path) -> bytes | None:
    data = path.read_bytes()
    if data[:2] == b"PK":
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                if n.lower().startswith("preview/prvimage"):
                    return z.read(n)
        return None
    from opendocs_hwp.hwp5.cfb import CompoundFile
    try:
        cf = CompoundFile.open(data)
        return cf.read("PrvImage")
    except Exception:
        return None


# ------------------------------------------------------------------- metrics --

def resize(img: Gray, w: int, h: int) -> Gray:
    """Area-average scaling to w x h."""
    sw, sh, rows = img
    xs = [(x * sw / w, (x + 1) * sw / w) for x in range(w)]
    out = []
    # horizontal pass for every source row, then vertical
    hor = []
    for r in rows:
        line = []
        for a, b in xs:
            i0, i1 = int(a), min(int(math.ceil(b)), sw)
            acc = 0.0
            for i in range(i0, i1):
                acc += r[i] * (min(b, i + 1) - max(a, i))
            line.append(acc / (b - a))
        hor.append(line)
    for y in range(h):
        a, b = y * sh / h, (y + 1) * sh / h
        i0, i1 = int(a), min(int(math.ceil(b)), sh)
        row = bytearray(w)
        for x in range(w):
            acc = 0.0
            for i in range(i0, i1):
                acc += hor[i][x] * (min(b, i + 1) - max(a, i))
            row[x] = min(255, max(0, int(acc / (b - a) + 0.5)))
        out.append(row)
    return w, h, out


def ink_map(img: Gray) -> list[list[float]]:
    return [[(255 - v) / 255 for v in r] for r in img[2]]


def blur(m: list[list[float]], r: int = 2) -> list[list[float]]:
    h, w = len(m), len(m[0])
    tmp = []
    for row in m:
        pre = [0.0]
        for v in row:
            pre.append(pre[-1] + v)
        tmp.append([(pre[min(x + r + 1, w)] - pre[max(x - r, 0)]) / (min(x + r + 1, w) - max(x - r, 0)) for x in range(w)])
    out = [[0.0] * w for _ in range(h)]
    for x in range(w):
        pre = [0.0]
        for y in range(h):
            pre.append(pre[-1] + tmp[y][x])
        for y in range(h):
            lo, hi = max(y - r, 0), min(y + r + 1, h)
            out[y][x] = (pre[hi] - pre[lo]) / (hi - lo)
    return out


def corr(a: list[float], b: list[float]) -> float:
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    sa = sum((v - ma) ** 2 for v in a)
    sb = sum((v - mb) ** 2 for v in b)
    if sa <= 1e-12 or sb <= 1e-12:
        return 0.0
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(sa * sb)


def text_lines(profile: list[float]) -> list[float]:
    """Centers of text lines: runs of rows whose ink is above 30% of the page's typical inked row."""
    inked = sorted(v for v in profile if v > 0)
    if not inked:
        return []
    ref = inked[int(len(inked) * 0.75)]
    out, start = [], None
    for y, v in enumerate(profile + [0.0]):
        if v > ref * 0.3:
            if start is None:
                start = y
        elif start is not None:
            if y - start >= 3:
                out.append((start + y - 1) / 2)
            start = None
    return out


def compare(prev: Gray, ours: Gray) -> dict:
    w, h = prev[0], prev[1]
    a, b = ink_map(prev), ink_map(ours)
    ba, bb = blur(a), blur(b)
    flat_a = [v for r in ba for v in r]
    flat_b = [v for r in bb for v in r]
    ra = [sum(r) for r in a]
    rb = [sum(r) for r in b]
    ca = [sum(a[y][x] for y in range(h)) for x in range(w)]
    cb = [sum(b[y][x] for y in range(h)) for x in range(w)]
    la, lb = text_lines(ra), text_lines(rb)
    matched, offs = 0, []
    used = set()
    for y in la:
        best = min(((abs(y - z), k) for k, z in enumerate(lb) if k not in used), default=None)
        if best and best[0] <= 1.5:
            matched += 1
            used.add(best[1])
            offs.append(best[0])
    ink_a, ink_b = sum(ra), sum(rb)
    return {
        "ncc": round(corr(flat_a, flat_b), 4), "rows": round(corr(ra, rb), 4), "cols": round(corr(ca, cb), 4),
        "lines_prev": len(la), "lines_ours": len(lb), "lines_matched": matched,
        "line_offset": round(sum(offs) / len(offs), 2) if offs else None,
        "ink": round(ink_b / ink_a, 3) if ink_a else None,
    }


def side_by_side(prev: Gray, ours: Gray) -> bytes:
    w, h = prev[0], prev[1]
    rows = []
    for y in range(h):
        row = bytearray()
        for x in range(w):
            v = prev[2][y][x]
            row += bytes((v, v, v))
        row += b"\xff\x00\x00" * 2
        for x in range(w):
            v = ours[2][y][x]
            row += bytes((v, v, v))
        row += b"\xff\x00\x00" * 2
        for x in range(w):  # preview in red, ours in blue; both dark = black
            row += bytes((prev[2][y][x], (prev[2][y][x] + ours[2][y][x]) // 2, ours[2][y][x]))
        rows.append(row)
    return encode_png(2 * 2 + 3 * w, h, rows, rgb=True)


# --------------------------------------------------------------- the browser --

class Renderer:
    def __init__(self) -> None:
        from cdp import Chrome
        from opendocs_hwp.app.server import EditorServer
        self.srv = EditorServer(0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.chrome = Chrome(1400, 1400)

    def close(self) -> None:
        self.chrome.close()
        self.srv.shutdown()
        self.srv.server_close()

    def page_one(self, path: Path) -> Gray:
        import base64
        c = self.chrome
        doc = self.srv.session.open(str(path))
        c.js("window.editor && editor.markSaved(editor.doc, {}); 1")
        c.navigate(self.srv.url + f"#doc={doc.id}")
        c.wait("window.editor && window.editor.layout && document.body.classList.contains('ready')"
               f" && editor.docId === '{doc.id}'", timeout=60)
        c.js("(async () => { try { await document.fonts.ready; } catch {} editor.scroller.scrollTop = 0; "
             "document.querySelectorAll('.caret,.selection,#caret').forEach(e => e.style.visibility='hidden'); return 1; })()")
        rect = c.js("(() => { const r = editor.pageEls[0].getBoundingClientRect();"
                    " return [r.left, r.top, r.width, r.height]; })()")
        data = c.call("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                      clip={"x": rect[0], "y": rect[1], "width": rect[2], "height": rect[3], "scale": 1})["data"]
        return decode_png(base64.b64decode(data))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("paths", nargs="+", help="files or directories (searched recursively for .hwp/.hwpx)")
    ap.add_argument("--json", help="write the results here")
    ap.add_argument("--png-dir", help="write side by side pictures here")
    ap.add_argument("--only", action="append", default=[], help="only files whose name contains this")
    args = ap.parse_args(argv)
    files: list[Path] = []
    for p in map(Path, args.paths):
        files += sorted(p.rglob("*.hw*")) if p.is_dir() else [p]
    files = [f for f in files if f.suffix in (".hwp", ".hwpx") and (not args.only or any(o in f.name for o in args.only))]
    r = Renderer()
    results = {}
    try:
        for f in files:
            try:
                raw = preview_bytes(f)
                if not raw:
                    results[f.name] = {"skip": "no preview"}
                    continue
                prev = decode_image(raw)
                if prev[0] < 150:
                    results[f.name] = {"skip": f"preview {prev[0]}x{prev[1]}"}
                    continue
                total = sum(255 - v for row in prev[2] for v in row)
                if total < 255 * 30:
                    results[f.name] = {"skip": "blank preview"}
                    continue
                shot = r.page_one(f)
                ours = resize(shot, prev[0], prev[1])
                res = compare(prev, ours)
                res["size"] = [prev[0], prev[1]]
                res["aspect"] = round((shot[0] / shot[1]) / (prev[0] / prev[1]), 3)
                results[f.name] = res
                if args.png_dir:
                    Path(args.png_dir).mkdir(parents=True, exist_ok=True)
                    (Path(args.png_dir) / f"{f.name}.png").write_bytes(side_by_side(prev, ours))
                print(f"{f.name:55s} ncc {res['ncc']:.3f} rows {res['rows']:.3f} cols {res['cols']:.3f} "
                      f"lines {res['lines_matched']}/{res['lines_prev']} (ours {res['lines_ours']}) ink {res['ink']}", flush=True)
            except Exception as exc:  # one broken file must not stop the run
                results[f.name] = {"skip": str(exc)} if "JPEG" in str(exc) else {"error": f"{type(exc).__name__}: {exc}"}
                print(f"{f.name:55s} ERROR {exc}", flush=True)
    finally:
        r.close()
    scored = [v for v in results.values() if "ncc" in v]
    if scored:
        mean = lambda k: sum(v[k] for v in scored) / len(scored)  # noqa: E731
        print(f"\n{len(scored)} scored, {len(results) - len(scored)} skipped: mean ncc {mean('ncc'):.4f} "
              f"rows {mean('rows'):.4f} cols {mean('cols'):.4f}; lines matched "
              f"{sum(v['lines_matched'] for v in scored)}/{sum(v['lines_prev'] for v in scored)}")
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    # a run outside pytest must not leave autosave copies or recent files in the user's cache
    os.environ.setdefault("OPENDOCS_HWP_CACHE", tempfile.mkdtemp(prefix="opendocs-cache-"))
    sys.exit(main())
