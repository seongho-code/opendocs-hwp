"""The picture of a chart, stored beside ``OOXMLChartContents`` in the chart's OLE storage.

한글 does not draw a chart of an HWP 5.0 file from the chart part; it draws the storage's ``\\x02OlePres000`` picture
[관찰: 한글 뷰어]. This module makes that picture from the chart model, so that every writer of chart data (the editor,
the HWPX → HWP conversion, a merge) renews it from the same XML it stores.

It is a plainer drawing than the editor's (``app/static/js/chartsvg.js``), in the look 한글 gives a chart part without
formatting of its own: a grey frame, grey axis lines and gridlines, no plot fill. 3-D columns, lines, areas and pies are
drawn in oblique projection (cylinders, cones and pyramids as boxes); a surface or an unknown kind is a table of the data.
"""

from __future__ import annotations

import math

from . import chart as CH
from .ole_picture import Drawing, fit, format_number, text_width

GREY = "#868686"
UNIT = 20  # HWPUNIT per unit of the drawing
MAX_EXTENT = 30000  # (WMF coordinates are 16 bit)
MAX_SHAPES = 6000  # values drawn; a chart with more is thinned
TOP, SIDE = 0.7, 0.49  # brightness of the faces of a 3-D solid


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and abs(v) < 1e15 else None


def _text(v) -> str:
    return "" if v is None else str(v)


def _fmt(v, code: str | None = None) -> str:
    if v is None:
        return ""
    if code and code != "General":
        return format_number(float(v), 0, code)
    s = f"{v:.6g}"
    return s


def shade(color: str, f: float) -> str:
    return "#" + "".join(f"{max(0, min(255, round(int(color[i:i + 2], 16) * f))):02x}" for i in (1, 3, 5))


def _color(value, k: int) -> str:
    if isinstance(value, str) and len(value) == 7 and value.startswith("#"):
        try:
            int(value[1:], 16)
            return value.lower()
        except ValueError:
            pass
    return "#" + CH.PALETTE[k % len(CH.PALETTE)].lstrip("#")


def scale(lo: float, hi: float, ax: dict, pad: bool) -> tuple[float, float, float]:
    """(min, max, major unit) of a value axis that starts at zero, as the editor's ``valueScale``."""
    lo, hi = min(lo, 0.0), max(hi, 0.0)
    if pad:
        room = (hi - lo) * 0.05
        hi, lo = (hi + room if hi > 0 else hi), (lo - room if lo < 0 else lo)
    lo = ax["min"] if _num(ax.get("min")) is not None else lo
    hi = ax["max"] if _num(ax.get("max")) is not None else hi
    if not hi > lo:
        hi = lo + 1
    raw = (hi - lo) / 5
    if not (raw > 0 and math.isfinite(raw)):
        return 0.0, 1.0, 0.2
    mag = 10.0 ** math.floor(math.log10(raw))
    f = raw / mag
    step = (1 if f < 1.5 else 2 if f < 3 else 5 if f < 7 else 10) * mag
    major = _num(ax.get("major"))
    if major and 0 < (hi - lo) / major <= 100:
        step = major
    low = ax["min"] if _num(ax.get("min")) is not None else math.floor(lo / step + 1e-9) * step
    high = ax["max"] if _num(ax.get("max")) is not None else math.ceil(hi / step - 1e-9) * step
    if not high > low:
        high = low + step
    return low, high, step


def _ticks(low: float, high: float, step: float) -> list[float]:
    n = min(100, int(round((high - low) / step))) if step > 0 else 0
    return [0.0 if abs(low + i * step) < step * 1e-9 else float(f"{low + i * step:.12g}") for i in range(n + 1)]


class _Canvas:
    def __init__(self, model: dict, width: int, height: int) -> None:
        unit = max(UNIT, max(width, height) / MAX_EXTENT)
        self.m = model
        self.w, self.h = max(40, int(width / unit)), max(40, int(height / unit))
        self.d = Drawing(self.w, self.h)
        self.pt = 100 / unit  # units per point
        self.fs = max(4, round(9 * self.pt))

    def _c(self, v) -> int:
        return int(max(-MAX_EXTENT, min(MAX_EXTENT, v))) if math.isfinite(v) else 0  # (16 bit)

    def pts(self, points):
        return [(self._c(x), self._c(y)) for x, y in points]

    def poly(self, points, fill=None, stroke=None, width=0.75) -> None:
        self.d.polygon(self.pts(points), fill, stroke, max(1, round(width * self.pt)))

    def line(self, a, b, color=GREY, width=0.75) -> None:
        (x1, y1), (x2, y2) = self.pts([a, b])
        self.d.line(x1, y1, x2, y2, color, max(1, round(width * self.pt)))

    def rect(self, x, y, w, h, fill=None, stroke=None) -> None:
        self.poly([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], fill, stroke)

    def text(self, x, y, s, align="c", size=None, color="#000000", bold=False) -> None:
        size = size or self.fs
        (x, y), = self.pts([(x, y)])
        self.d.text(x, y, _text(s), size, color, bold, align)

    def width(self, s, size=None) -> int:
        return text_width(_text(s), size or self.fs)

    def circle(self, cx, cy, r, fill, stroke=None) -> None:
        self.poly([(cx + r * math.cos(i / 24 * 2 * math.pi), cy + r * math.sin(i / 24 * 2 * math.pi)) for i in range(24)],
                  fill, stroke)


def _series(model: dict) -> tuple[list, list[dict]]:
    cats = [_text(c) for c in model.get("categories") or []]
    sers = [s for s in model.get("series") or []]
    if len(cats) * max(1, len(sers)) > MAX_SHAPES:
        keep = max(1, MAX_SHAPES // max(1, len(sers)))
        cats = cats[:keep]
    return cats, sers[:60]


def _values(s: dict, n: int) -> list:
    v = list(s.get("values") or [])
    return [_num(v[i]) if i < len(v) else None for i in range(n)]


def _legend(c: _Canvas, entries: list[tuple[str, str]], box: list[float]) -> None:
    pos = c.m.get("legend")
    if not pos or not entries:
        return
    x0, y0, x1, y1 = box
    lh, icon = c.fs * 1.6, c.fs * 0.7
    if pos in ("r", "l", "tr"):
        lw = min(c.w * 0.34, max(c.width(t) for t, _ in entries) + icon * 3)
        entries = entries[:max(1, int((y1 - y0) / lh))]
        x = x0 if pos == "l" else x1 - lw
        y = y0 if pos == "tr" else y0 + (y1 - y0 - lh * len(entries)) / 2
        for t, color in entries:
            c.rect(x + icon * 0.5, y + c.fs * 0.15, icon, icon, color)
            c.text(x + icon * 2.2, y, fit(t, int(lw - icon * 2.5), c.fs), "l")
            y += lh
        if not c.m.get("legendOverlay"):
            box[0 if pos == "l" else 2] = x + lw + icon if pos == "l" else x - icon
    else:
        widths = [c.width(t) + icon * 4 for t, _ in entries]
        x = x0 + max(0, (x1 - x0 - sum(widths)) / 2)
        y = y0 if pos == "t" else y1 - c.fs * 1.3
        for (t, color), w in zip(entries, widths):
            if x + w > x1 + 1:
                break
            c.rect(x, y + c.fs * 0.15, icon, icon, color)
            c.text(x + icon * 1.6, y, t, "l")
            x += w
        if not c.m.get("legendOverlay"):
            box[1 if pos == "t" else 3] = y + lh if pos == "t" else y - c.fs * 0.3


def _label(c: _Canvas, s: dict, i: int, v, total: float) -> str:
    o = c.m.get("labelOpts") or {"value": True}
    parts = []
    if o.get("series"):
        parts.append(_text(s.get("name")))
    if o.get("category"):
        cats = c.m.get("categories") or []
        parts.append(_text(cats[i]) if i < len(cats) else "")
    if o.get("value", True) and v is not None:
        parts.append(_fmt(v))
    if o.get("percent") and total:
        parts.append(f"{_fmt(round(v / total * 1000) / 10)}%")
    return ", ".join(parts)


# -- pies ------------------------------------------------------------------------


def _pie(c: _Canvas, box: list[float]) -> None:
    cats, sers = _series(c.m)
    if not sers:
        return
    s = sers[0]
    values = [v if v is not None and v > 0 else 0 for v in _values(s, len(cats))]
    total = sum(values)
    if not total:
        return
    x0, y0, x1, y1 = box
    solid = bool(c.m.get("is3d"))
    view = c.m.get("view3d") or {}
    squash = math.sin(math.radians(min(90, max(10, _num(view.get("rotX")) or 30)))) if solid else 1.0
    thick_part = 0.2 if solid else 0.0
    explode = max(0.0, _num(s.get("explosion")) or 0) / 100
    r = max(0.0, min((x1 - x0) / 2, (y1 - y0) / (2 * squash + thick_part)) - c.fs) / (1 + min(explode, 4))
    if r <= 0:
        return
    thick = r * thick_part
    cx, cy = (x0 + x1) / 2, (y0 + y1 - thick) / 2
    turn = view.get("rotY") if solid else c.m.get("firstSliceAng")
    a = math.radians((_num(turn) or 0) % 360 - 90)
    hole = r * min(90, max(0, _num(c.m.get("holeSize")) if _num(c.m.get("holeSize")) is not None else 50)) / 100 \
        if c.m.get("type") == "doughnut" else 0
    colors = s.get("pointColors") or []
    slices = []
    for i, v in enumerate(values):
        if not v:
            continue
        b = a + v / total * 2 * math.pi
        mid = (a + b) / 2
        steps = max(2, int((b - a) / 0.06))
        angles = [a + (b - a) * k / steps for k in range(steps + 1)]
        ox, oy = explode * r * math.cos(mid), explode * r * math.sin(mid) * squash
        slices.append((i, v, mid, angles, cx + ox, cy + oy, _color(colors[i] if i < len(colors) else None, i)))
        a = b

    def at(sl, ang, radius, dy=0.0):
        return sl[4] + radius * math.cos(ang), sl[5] + radius * math.sin(ang) * squash + dy

    for sl in sorted(slices, key=lambda q: math.sin(q[2])):  # the far ones first
        i, v, mid, angles, ox, oy, color = sl
        if thick:
            for ang in (angles[0], angles[-1]):
                if explode or math.sin(ang) > 0:
                    c.poly([(ox, oy), at(sl, ang, r), at(sl, ang, r, thick), (ox, oy + thick)], shade(color, SIDE))
            front: list[list[float]] = [[]]  # the stretches of the rim that face the viewer
            for p, q in zip(angles, angles[1:]):
                if math.sin((p + q) / 2) > 0:
                    front[-1] += [q] if front[-1] else [p, q]
                elif front[-1]:
                    front.append([])
            for arc in front:
                if arc:
                    c.poly([at(sl, g, r) for g in arc] + [at(sl, g, r, thick) for g in reversed(arc)], shade(color, 0.55))
        outer = [at(sl, g, r) for g in angles]
        inner = [at(sl, g, hole) for g in reversed(angles)] if hole else [(ox, oy)]
        c.poly(outer + inner, color, None if thick else "#ffffff")
    if c.m.get("labels"):
        pos = (c.m.get("labelOpts") or {}).get("pos") or ""
        for i, v, mid, angles, ox, oy, color in slices:
            k = 1.12 if pos == "outEnd" else 0.6 if pos == "ctr" else 0.82
            radius = (r + hole) / 2 if hole else r * k
            c.text(ox + radius * math.cos(mid), oy + radius * math.sin(mid) * squash - c.fs / 2,
                   _label(c, s, i, v, total))


# -- radar -----------------------------------------------------------------------


def _radar(c: _Canvas, box: list[float]) -> None:
    cats, sers = _series(c.m)
    n = max(len(cats), 3)
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    r = max(0.0, min(x1 - x0, y1 - y0) / 2 - c.fs * 2)
    ax = (c.m.get("axes") or {}).get("val") or {}
    every = [v for s in sers for v in _values(s, len(cats)) if v is not None]
    low, high, step = scale(min(every, default=0), max(every, default=1), ax, False)

    def at(i, v):
        f = max(0.0, min(1.0, (v - low) / (high - low)))
        g = -math.pi / 2 + i / n * 2 * math.pi
        return cx + r * f * math.cos(g), cy + r * f * math.sin(g)

    def ring(points, color, width):
        for p, q in zip(points, points[1:] + points[:1]):
            c.line(p, q, color, width)

    for v in _ticks(low, high, step)[1:]:
        ring([at(i, v) for i in range(n)], GREY, 0.75)
        c.text(cx - c.fs / 2, at(0, v)[1] - c.fs / 2, _fmt(v), "r")
    for i in range(n):
        c.line((cx, cy), at(i, high))
        px, py = at(i, high)
        if i < len(cats):
            c.text(px + (c.fs if px > cx + 1 else -c.fs if px < cx - 1 else 0), py - c.fs / 2 + (c.fs if py > cy else -c.fs / 2),
                   cats[i], "l" if px > cx + 1 else "r" if px < cx - 1 else "c")
    for k, s in enumerate(sers):
        values = _values(s, len(cats))
        points = [at(i, values[i] if i < len(values) and values[i] is not None else low) for i in range(n)]
        color = _color(s.get("color"), k)
        if c.m.get("style") == "filled":
            c.poly(points, color)
        else:
            ring(points, color, 2)


# -- columns, bars, lines, areas, scatter ----------------------------------------


def _cartesian(c: _Canvas, box: list[float]) -> None:
    m = c.m
    cats, sers = _series(m)
    n = len(cats)
    kind = m.get("type")
    if not n or not sers:
        return
    x0, y0, x1, y1 = box
    xy = kind in ("scatter", "bubble")
    horizontal = kind == "bar"
    solid = bool(m.get("is3d"))
    grouping = m.get("grouping") or "clustered"
    stack = grouping in ("stacked", "percent")
    percent = grouping == "percent"
    axes = m.get("axes") or {}
    cat_ax, val_ax = axes.get("cat") or {}, axes.get("val") or {}
    values = [_values(s, n) for s in sers]
    kinds = [s.get("kind") if kind in ("col", "bar", "line", "area") and s.get("kind") in ("col", "bar", "line", "area")
             else kind for s in sers]
    second = [s.get("axis") == "secondary" for s in sers]
    totals = [sum(abs(v[i] or 0) for v in values) for i in range(n)]
    # the drawn extent of every value
    spans: list[list] = []
    acc: dict = {}
    for k, v in enumerate(values):
        row = []
        for i in range(n):
            x = v[i]
            if x is None and not (stack and kinds[k] == "area"):
                row.append(None)
                continue
            x = x or 0
            a, b = 0.0, x
            if stack and kinds[k] != "bubble" and not xy:
                if percent:
                    b = x / totals[i] if totals[i] else 0
                a = acc.get((kinds[k], second[k], i, b >= 0), 0.0)
                b += a
                acc[kinds[k], second[k], i, x >= 0] = b
            row.append((a, b))
        spans.append(row)

    def ends(sec):
        seen = [e for k, row in enumerate(spans) if second[k] == sec for p in row if p for e in p]
        return min(seen, default=0.0), max(seen, default=1.0)

    s1 = scale(*ends(False), val_ax, not (percent or solid))
    s2 = scale(*ends(True), axes.get("val2") or {}, not (percent or solid)) if any(second) else None
    code = val_ax.get("numFmt") if val_ax.get("numFmt") not in (None, "General") else ("0%" if percent else None)
    xs = []
    xlow, xhigh, xstep = 0.0, 1.0, 0.2
    if xy:
        for s in sers:
            raw = s.get("xs") or cats
            row = []
            for i in range(n):
                try:
                    row.append(_num(float(raw[i])) if i < len(raw) else None)
                except (TypeError, ValueError):
                    row.append(None)
                if row[-1] is None:
                    row[-1] = float(i + 1)
            xs.append(row)
        every = [v for row in xs for v in row]
        xlow, xhigh, xstep = scale(min(every), max(every), cat_ax, False)
    rows = len(sers) if solid and (kind == "line" or (kind == "area" and not stack) or grouping == "standard") else 1
    # -- the plot rectangle
    ticks = _ticks(*s1)
    vw = max((c.width(_fmt(v, code)) for v in ticks), default=0) + c.fs
    cw = min((x1 - x0) * 0.3, max((c.width(t) for t in cats), default=0) + c.fs)
    title_room = c.fs * 1.5
    left = x0 + (cw if horizontal else vw) + (title_room if m.get("yTitle") else 0)
    bottom = y1 - c.fs * 1.8 - (title_room if m.get("xTitle") else 0)
    right = x1 - c.fs - ((max(c.width(_fmt(v)) for v in _ticks(*s2)) + c.fs) if s2 else 0)
    top = y0 + c.fs
    names = [_text(s.get("name")) for s in sers]
    if rows > 1:
        right -= min((x1 - x0) * 0.18, max(c.width(t) for t in names) + c.fs)
    depth = 0.0
    if solid:
        depth = min(right - left, bottom - top) * (0.06 if rows == 1 else min(0.3, 0.07 * rows))
    dx, dy = depth, -depth * 0.7
    right -= dx
    top -= dy
    pw, ph = right - left, bottom - top
    if pw < 4 * c.fs or ph < 3 * c.fs:
        return

    def vpos(v, sc=s1):
        f = (v - sc[0]) / (sc[1] - sc[0])
        f = max(-0.0, min(1.0, f))
        if val_ax.get("reverse"):
            f = 1 - f
        return left + f * pw if horizontal else bottom - f * ph

    band = (ph if horizontal else pw) / n
    reverse = bool(cat_ax.get("reverse"))
    edge = kind == "area" and n > 1

    def cpos(i):
        t = i / (n - 1) if edge else (i + 0.5) / n
        if reverse:
            t = 1 - t
        return bottom - t * ph if horizontal else left + t * pw

    def pt(cat, v, sc=s1):
        return (vpos(v, sc), cat) if horizontal else (cat, vpos(v, sc))

    # -- gridlines (on the back wall and the side wall in 3-D) and axes
    if val_ax.get("gridMajor", True):
        for v in ticks:
            p = vpos(v)
            if horizontal:
                c.line((p + dx, top + dy), (p + dx, bottom + dy))
                if solid:
                    c.line((p, bottom), (p + dx, bottom + dy))
            else:
                c.line((left + dx, p + dy), (right + dx, p + dy))
                if solid:
                    c.line((left, p), (left + dx, p + dy))
    if solid:
        for a, b in (((left, bottom), (left + dx, bottom + dy)), ((right, bottom), (right + dx, bottom + dy)),
                     ((left + dx, bottom + dy), (right + dx, bottom + dy))):
            c.line(a, b)
    if not val_ax.get("hidden"):
        for v in ticks:
            p = vpos(v)
            if horizontal:
                c.line((p, bottom), (p, bottom + c.fs * 0.4))
                c.text(p, bottom + c.fs * 0.6, _fmt(v, code))
            else:
                c.line((left - c.fs * 0.4, p), (left, p))
                c.text(left - c.fs * 0.6, p - c.fs * 0.6, _fmt(v, code), "r")
    if s2:
        for v in _ticks(*s2):
            p = vpos(v, s2)
            if not horizontal:
                c.line((right, p), (right + c.fs * 0.4, p))
                c.text(right + c.fs * 0.6, p - c.fs * 0.6, _fmt(v), "l")
        c.line((right, top), (right, bottom))

    # -- the data
    zero = min(max(0.0, s1[0]), s1[1])
    labels: list[tuple[float, float, str]] = []
    bars = [k for k, t in enumerate(kinds) if t in ("col", "bar")]
    overlap = m.get("overlap")
    overlap = (100 if stack else 0) if overlap is None else max(-100, min(100, overlap))
    gap = m.get("gapWidth")
    gap = 150 if gap is None else max(0, min(500, gap))
    if solid and (stack or rows > 1):
        nb = 1
    else:
        nb = len(bars) or 1
    unit = band / (nb - (nb - 1) * (0 if solid else overlap / 100) + gap / 100)
    order = sorted(range(len(sers)), key=lambda k: {"area": 0, "col": 1, "bar": 1}.get(kinds[k], 2))
    if rows > 1:
        order = list(reversed(range(len(sers))))  # the back row first
    for k in order:
        s, t = sers[k], kinds[k]
        color = _color(s.get("color"), k)
        hollow = s.get("color") == "none"
        sc = s2 if second[k] and s2 else s1
        share = k / rows if rows > 1 else 0
        ox, oy = dx * share, dy * share
        thick = 1 / rows * 0.6 if rows > 1 else 1.0
        tx, ty = dx * thick, dy * thick
        if t in ("col", "bar"):
            j = bars.index(k) if nb > 1 else 0
            group = unit * (nb - (nb - 1) * (0 if solid else overlap / 100))
            points = s.get("pointColors") or []
            for i, span in enumerate(spans[k]):
                if span is None:
                    continue
                fill = None if hollow else _color(points[i], i) if i < len(points) and points[i] else color
                start = (n - 1 - i if (reverse != horizontal) else i) * band + (band - group) / 2 \
                    + j * unit * (1 - (0 if solid else overlap / 100))
                a, b = vpos(span[0] if stack else zero, sc), vpos(span[1], sc)
                lo, hi = min(a, b), max(a, b)
                if horizontal:
                    fx0, fy0, fx1, fy1 = lo, top + start, hi, top + start + unit
                else:
                    fx0, fy0, fx1, fy1 = left + start, lo, left + start + unit, hi
                fx0, fy0, fx1, fy1 = fx0 + ox, fy0 + oy, fx1 + ox, fy1 + oy
                c.poly([(fx0, fy0), (fx1, fy0), (fx1, fy1), (fx0, fy1)], fill, GREY if hollow else None)
                if solid and fill:
                    c.poly([(fx0, fy0), (fx0 + tx, fy0 + ty), (fx1 + tx, fy0 + ty), (fx1, fy0)], shade(fill, TOP))
                    c.poly([(fx1, fy0), (fx1 + tx, fy0 + ty), (fx1 + tx, fy1 + ty), (fx1, fy1)], shade(fill, SIDE))
                if m.get("labels"):
                    labels.append(((fx0 + fx1) / 2, (fy0 + fy1) / 2 - c.fs / 2 if stack else fy0 - c.fs * 1.2,
                                   _label(c, s, i, values[k][i], totals[i])))
        elif t == "area":
            tops = [pt(cpos(i), span[1] if span else zero, sc) for i, span in enumerate(spans[k])]
            bases = [pt(cpos(i), span[0] if span and stack else zero, sc) for i, span in enumerate(spans[k])]
            tops = [(x + ox, y + oy) for x, y in tops]
            bases = [(x + ox, y + oy) for x, y in bases]
            if len(tops) < 2 or hollow:
                continue
            if solid:
                for p, q in zip(tops, tops[1:]):
                    c.poly([p, q, (q[0] + tx, q[1] + ty), (p[0] + tx, p[1] + ty)], shade(color, TOP))
                p, q = tops[-1], bases[-1]
                c.poly([p, (p[0] + tx, p[1] + ty), (q[0] + tx, q[1] + ty), q], shade(color, SIDE))
            c.poly(tops + bases[::-1], color)
        else:
            run: list = []
            runs = [run]
            for i, span in enumerate(spans[k]):
                if span is None:
                    run = []
                    runs.append(run)
                    continue
                cat = left + max(0.0, min(1.0, (xs[k][i] - xlow) / (xhigh - xlow))) * pw if xy else cpos(i)
                p = pt(cat, span[1], sc)
                run.append((p[0] + ox, p[1] + oy, i))
            style = m.get("style") or ""
            joined = kind != "bubble" and not (kind == "scatter" and style == "marker") and s.get("lineWidth") != 0 \
                and kind != "stock"
            marker = s.get("marker") or ("none" if style in ("line", "smooth") else "circle")
            sizes = s.get("sizes") or s.get("values") or []
            biggest = max((_num(v) or 0 for q in sers for v in (q.get("sizes") or q.get("values") or [])), default=1) or 1
            for run in runs:
                if joined:
                    for p, q in zip(run, run[1:]):
                        if solid:
                            c.poly([p[:2], q[:2], (q[0] + tx, q[1] + ty), (p[0] + tx, p[1] + ty)], shade(color, TOP), color)
                        else:
                            c.line(p[:2], q[:2], color, _num(s.get("lineWidth")) or 2.25)
                for x, y, i in run:
                    if kind == "bubble":
                        size = _num(sizes[i]) if i < len(sizes) else None
                        if size and size > 0:
                            c.circle(x, y, min(pw, ph) / 8 * math.sqrt(size / biggest), color)
                    elif not solid and marker != "none":
                        r = c.pt * (_num(s.get("markerSize")) or 5) / 2
                        if marker == "square":
                            c.rect(x - r, y - r, 2 * r, 2 * r, color)
                        elif marker == "diamond":
                            c.poly([(x, y - r * 1.2), (x + r * 1.2, y), (x, y + r * 1.2), (x - r * 1.2, y)], color)
                        else:
                            c.circle(x, y, r, color)
                    if m.get("labels"):
                        labels.append((x, y - c.fs * 1.3, _label(c, s, i, values[k][i], totals[i])))
    for x, y, t in labels:
        c.text(x, y, t)

    # -- the category axis and the titles
    base = vpos(zero)
    if not cat_ax.get("hidden"):
        if horizontal:
            c.line((base, top), (base, bottom))
            every = max(1, math.ceil(n / max(1, int(ph / (c.fs * 1.4)))))
            for i in range(0, n, every):
                c.text(left - c.fs * 0.6, cpos(i) - c.fs * 0.6, fit(cats[i], int(cw - c.fs), c.fs), "r")
        else:
            c.line((left, bottom if xy else base), (right, bottom if xy else base))
            if xy:
                for v in _ticks(xlow, xhigh, xstep):
                    p = left + (v - xlow) / (xhigh - xlow) * pw
                    c.line((p, bottom), (p, bottom + c.fs * 0.4))
                    c.text(p, bottom + c.fs * 0.6, _fmt(v))
            else:
                for i in range(n + 1 if not edge else n):
                    p = left + (i / (n - 1) if edge else i / n) * pw
                    c.line((p, base), (p, base + c.fs * 0.4))
                every = max(1, math.ceil(n / max(1, int(pw / (max(c.width(t) for t in cats) + c.fs)))))
                for i in range(0, n, every):
                    c.text(cpos(i), bottom + c.fs * 0.6, cats[i])
    if not horizontal and not val_ax.get("hidden"):
        c.line((left, top), (left, bottom))
    if rows > 1:
        for k, t in enumerate(names):
            c.text(right + dx * (k + 0.5) / rows + c.fs / 2, bottom + dy * (k + 0.5) / rows - c.fs / 2, t, "l")
    if m.get("xTitle"):
        c.text((left + right) / 2, y1 - c.fs * 1.2, m["xTitle"])
    if m.get("yTitle"):
        (px, py), = c.pts([(x0, (top + bottom) / 2)])
        c.d.vtext(px, py, _text(m["yTitle"]), c.fs)


def _stock(c: _Canvas, box: list[float]) -> None:
    cats, sers = _series(c.m)
    n = len(cats)
    if not n or len(sers) < 3:
        return _table(c, box)
    values = [_values(s, n) for s in sers]
    every = [v for row in values for v in row if v is not None]
    low, high, step = scale(min(every, default=0), max(every, default=1), (c.m.get("axes") or {}).get("val") or {}, True)
    x0, y0, x1, y1 = box
    ticks = _ticks(low, high, step)
    left = x0 + max(c.width(_fmt(v)) for v in ticks) + c.fs
    bottom, top, right = y1 - c.fs * 1.8, y0 + c.fs, x1 - c.fs

    def vpos(v):
        return bottom - (v - low) / (high - low) * (bottom - top)

    for v in ticks:
        c.line((left, vpos(v)), (right, vpos(v)))
        c.text(left - c.fs * 0.6, vpos(v) - c.fs * 0.6, _fmt(v), "r")
    hi, lo, close = (1, 2, 3) if len(sers) >= 4 else (0, 1, 2)
    band = (right - left) / n
    for i in range(n):
        x = left + (i + 0.5) * band
        c.text(x, bottom + c.fs * 0.6, cats[i])
        if values[hi][i] is None or values[lo][i] is None:
            continue
        c.line((x, vpos(values[hi][i])), (x, vpos(values[lo][i])), "#000000")
        if values[close][i] is None:
            continue
        opened = values[0][i] if len(sers) >= 4 else None
        if opened is None:
            c.line((x, vpos(values[close][i])), (x + band / 5, vpos(values[close][i])), "#000000", 2)
        else:
            a, b = vpos(max(opened, values[close][i])), vpos(min(opened, values[close][i]))
            c.rect(x - band / 5, a, band / 2.5, b - a, "#ffffff" if values[close][i] >= opened else "#000000", "#000000")


def _table(c: _Canvas, box: list[float]) -> None:
    """The data as a table: what a kind we do not draw shows."""
    cats, sers = _series(c.m)
    x0, y0, x1, y1 = box
    if not sers:
        c.text((x0 + x1) / 2, (y0 + y1) / 2, "차트")
        return
    lh = c.fs * 1.8
    rows = min(len(cats), max(1, int((y1 - y0) / lh) - 1))
    cols = min(len(sers), 10)
    cw = (x1 - x0) / (cols + 1)
    values = [_values(s, len(cats)) for s in sers[:cols]]
    for r in range(rows + 1):
        for k in range(cols + 1):
            x, y = x0 + k * cw, y0 + r * lh
            c.rect(x, y, cw, lh, None, GREY)
            s = (("" if k == 0 else _text(sers[k - 1].get("name"))) if r == 0
                 else cats[r - 1] if k == 0 else _fmt(values[k - 1][r - 1]))
            c.text(x + cw / 2, y + c.fs * 0.4, fit(s, int(cw - c.fs / 2), c.fs))


def drawing(model: dict | None, width: int, height: int) -> Drawing:
    """The picture of the chart ``model`` (``chart.parse_chart``) shown ``width`` x ``height`` HWPUNIT large."""
    model = model or {}
    c = _Canvas(model, max(720, int(width or 0)), max(720, int(height or 0)))
    area = model.get("chartArea") or {}
    line = area.get("line") or GREY
    fill = area.get("fill")
    c.d.rect(1, 1, c.w - 2, c.h - 2, "#ffffff" if not fill else None if fill == "none" else _color(fill, 0),
             None if line == "none" else _color(line, 0) if line != GREY else GREY)
    pad = min(c.w, c.h) * 0.03
    box = [pad, pad, c.w - pad, c.h - pad]
    title = _text(model.get("title"))
    if title:
        size = max(4, round((_num(model.get("titleSize")) or 14) * c.pt))
        for row in title.split("\n")[:5]:
            c.text(c.w / 2, box[1], fit(row, int(c.w - 2 * pad), size, True), "c", size, "#000000", True)
            box[1] += size * 1.3
    kind = model.get("type")
    if not model:
        _table(c, box)
        return c.d
    cats, sers = _series(model)
    pie = kind in ("pie", "doughnut")
    colors = (sers[0].get("pointColors") or []) if sers else []
    if pie:
        entries = [(t, _color(colors[i] if i < len(colors) else None, i)) for i, t in enumerate(cats)]
    elif kind in ("col", "bar", "line", "area", "scatter", "bubble", "radar", "stock"):
        entries = [(_text(s.get("name")), _color(s.get("color"), k)) for k, s in enumerate(sers)]
        if kind == "area" and model.get("grouping") in ("stacked", "percent"):
            entries.reverse()
    else:
        entries = []
    _legend(c, entries, box)
    draw = (_pie if pie else _radar if kind == "radar" else _stock if kind == "stock"
            else _cartesian if kind in ("col", "bar", "line", "area", "scatter", "bubble") else _table)
    draw(c, box)
    return c.d
