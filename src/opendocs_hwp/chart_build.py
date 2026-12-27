"""New chart parts: the model of ``opendocs_hwp.chart`` → a complete ``c:chartSpace`` in the form 한글 writes.

Element order follows the schema of ISO/IEC 29500-1 (``CT_ChartSpace`` and its parts) except where 한글 writes it
differently and reads it back either way [관찰: hwpx-docs CH11]. Everything the model can say is written, so a chart
that was read and whose kind changes keeps its formatting."""

from __future__ import annotations

from xml.sax.saxutils import escape, quoteattr

from . import chart as CH


def _cell(col: int, row: int) -> str:
    return f"${chr(ord('A') + col)}${row}"


def _col(k: int) -> str:
    return chr(ord("A") + k) if k < 26 else "A" + chr(ord("A") + k - 26)


def _str_cache(values: list[str]) -> str:
    pts = "".join(f'<c:pt idx="{i}"><c:v>{escape(v)}</c:v></c:pt>' for i, v in enumerate(values))
    return f'<c:strCache><c:ptCount val="{len(values)}"/>{pts}</c:strCache>'


def _num_cache(values: list[float | None], fmt: str = "General") -> str:
    pts = "".join(f'<c:pt idx="{i}"><c:v>{_fmt(v)}</c:v></c:pt>' for i, v in enumerate(values) if v is not None)
    return f'<c:numCache><c:formatCode>{escape(fmt)}</c:formatCode><c:ptCount val="{len(values)}"/>{pts}</c:numCache>'


def _fmt(v: float) -> str:
    return str(int(v)) if v == int(v) and abs(v) < 1e15 else repr(float(v))


def _num_or_index(text: str, i: int) -> float:
    try:
        v = float(text)
        if v == v and abs(v) < 1e15:
            return v
    except (TypeError, ValueError):
        pass
    return float(i + 1)


def rpr_attrs(size: float | None, bold: bool | None = None) -> str:
    out = f' sz="{int(round(size * 100))}"' if size else ""
    if bold is not None:
        out += f' b="{1 if bold else 0}"'
    return out


def _rich(text: str, size: float | None = None, bold: bool | None = None) -> str:
    at = rpr_attrs(size, bold)
    paras = "".join(
        f'<a:p><a:pPr><a:defRPr{at}/></a:pPr><a:r><a:rPr lang="ko-KR"{at}/><a:t>{escape(line)}</a:t></a:r></a:p>'
        for line in (text.split("\n") or [""]))
    return f'<c:tx><c:rich><a:bodyPr/>{paras}</c:rich></c:tx>'


def txpr(size: float | None) -> str:
    return (f'<c:txPr><a:bodyPr/><a:p><a:pPr><a:defRPr{rpr_attrs(size)}/></a:pPr><a:endParaRPr lang="ko-KR"/></a:p></c:txPr>')


def fill_xml(fill: str | None) -> str:
    if fill == "none":
        return "<a:noFill/>"
    if fill:
        return f'<a:solidFill><a:srgbClr val="{fill.lstrip("#").lower()}"/></a:solidFill>'
    return ""


def ln_xml(color: str | None, width: float | None, dash: str | None, cap: str = "") -> str:
    if color is None and width is None and dash is None:
        return ""
    w = f' w="{int(round(width * CH.EMU_PT))}"' if width else ""
    inner = fill_xml(color) + (f'<a:prstDash val="{dash}"/>' if dash else "")
    return f"<a:ln{w}{cap}>{inner}</a:ln>"


def sp_xml(st: dict, default: str = "") -> str:
    inner = fill_xml(st.get("fill")) + ln_xml(st.get("line"), st.get("lineWidth"), st.get("dash"))
    return f"<c:spPr>{inner or default}</c:spPr>" if (inner or default) else ""


def _dlbls(chart: dict, kind: str) -> str:
    o = chart["labelOpts"]
    pos = o.get("pos") or ""
    pos_xml = f'<c:dLblPos val="{pos}"/>' if pos else ""
    flags = (("showLegendKey", 0), ("showVal", int(bool(o["value"]))), ("showCatName", int(bool(o["category"]))),
             ("showSerName", int(bool(o["series"]))), ("showPercent", int(bool(o["percent"]))), ("showBubbleSize", 0))
    return "<c:dLbls>" + pos_xml + "".join(f'<c:{k} val="{v}"/>' for k, v in flags) + "</c:dLbls>"


def _marker(sym: str, size: int | None, color: str) -> str:
    if sym == "none":
        return '<c:marker><c:symbol val="none"/></c:marker>'
    sz = f'<c:size val="{size}"/>' if size else ""
    return (f'<c:marker><c:symbol val="{sym}"/>{sz}<c:spPr><a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
            f'<a:ln w="9525"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill></a:ln></c:spPr></c:marker>')


def _ser_xml(chart: dict, k: int, kind: str, n: int, nser_total: int, stock_n: int = 0) -> str:
    """One ``c:ser`` for series ``k`` drawn as ``kind`` (col, bar, line, area, pie, doughnut, scatter, radar, bubble, stock)."""
    s = chart["series"][k]
    style = chart["style"]
    color = (s.get("color") if s.get("color") not in (None, "none") else None) or "#" + CH.PALETTE[k % len(CH.PALETTE)]
    color = color.lstrip("#").lower()
    tx = f'<c:tx><c:strRef><c:f>Sheet1!{_cell(k + 1, 1)}</c:f>{_str_cache([s["name"]])}</c:strRef></c:tx>'
    col = _col(k + 1)
    cat_vals = chart["categories"]
    solid = chart["is3d"]  # 3-D lines are ribbons: a fill, not a stroke, and no markers
    lineish = not solid and (kind in ("line", "scatter", "stock") or (kind == "radar" and style != "filled"))
    width = s.get("lineWidth")
    dash = s.get("dash")
    if lineish:
        if kind == "stock":
            sp = '<c:spPr><a:ln w="28575"><a:noFill/></a:ln></c:spPr>'
        elif kind == "scatter" and style in ("marker",) or width == 0:
            sp = '<c:spPr><a:ln w="28575" cap="rnd"><a:noFill/></a:ln></c:spPr>'
        else:
            w = int(round((width or 2.25) * CH.EMU_PT))
            sp = (f'<c:spPr><a:ln w="{w}" cap="rnd"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
                  + (f'<a:prstDash val="{dash}"/>' if dash else "") + '<a:round/></a:ln></c:spPr>')
    else:
        border = ln_xml(s.get("line"), s.get("lineWidth"), s.get("dash"))
        if kind in ("pie", "doughnut"):
            sp = f"<c:spPr>{border}</c:spPr>" if border else ""
        elif s.get("color") == "none":
            sp = f"<c:spPr><a:noFill/>{border}</c:spPr>"
        else:
            sp = f'<c:spPr><a:solidFill><a:srgbClr val="{color}"/></a:solidFill>{border}</c:spPr>'
    mk = ""
    if kind in ("line", "scatter", "radar", "stock") and not solid:
        if kind == "stock":
            sym = "dash" if stock_n == 3 and k == 2 else "none"
            mk = _marker(sym, 7, color)
        else:
            default = "circle" if (kind == "line" or (kind == "scatter" and style in ("marker", "lineMarker", "smoothMarker"))
                                   or (kind == "radar" and style == "marker")) else "none"
            mk = _marker(s.get("marker") or default, s.get("markerSize") or (5 if kind != "radar" else 5), color)
    extra = ""
    if kind in ("pie", "doughnut"):
        pcs = s.get("pointColors") or []
        extra = "".join(
            f'<c:dPt><c:idx val="{i}"/><c:bubble3D val="0"/><c:spPr><a:solidFill><a:srgbClr val="'
            f'{(pcs[i] if i < len(pcs) and pcs[i] else "#" + CH.PALETTE[i % len(CH.PALETTE)]).lstrip("#").lower()}"/>'
            f'</a:solidFill></c:spPr></c:dPt>' for i in range(n))
    elif s.get("pointColors") and kind in ("col", "bar", "line", "area", "bubble"):
        extra = "".join(f'<c:dPt><c:idx val="{i}"/><c:invertIfNegative val="0"/><c:bubble3D val="0"/><c:spPr><a:solidFill>'
                        f'<a:srgbClr val="{c.lstrip("#").lower()}"/></a:solidFill></c:spPr></c:dPt>'
                        for i, c in enumerate(s["pointColors"]) if c)
    inv = '<c:invertIfNegative val="0"/>' if kind in ("col", "bar", "bubble") else ""
    explosion = ""
    if kind in ("pie", "doughnut") and s.get("explosion") is not None:
        explosion = f'<c:explosion val="{int(s["explosion"])}"/>'
    labels = _dlbls(chart, kind) if chart.get("labels") else ""
    if kind in ("scatter", "bubble"):
        xs = s.get("xs") or cat_vals
        xv = [_num_or_index(x, i) for i, x in enumerate(xs)]
        cat = f'<c:xVal><c:numRef><c:f>Sheet1!$A$2:$A${n + 1}</c:f>{_num_cache(xv)}</c:numRef></c:xVal>'
        val = f'<c:yVal><c:numRef><c:f>Sheet1!${col}$2:${col}${n + 1}</c:f>{_num_cache(s["values"])}</c:numRef></c:yVal>'
        if kind == "bubble":
            sizes = [v if v is not None else None for v in (s.get("sizes") or s["values"])]
            val += (f'<c:bubbleSize><c:numRef><c:f>Sheet1!${_col(k + 1 + nser_total)}$2:${_col(k + 1 + nser_total)}${n + 1}</c:f>'
                    f'{_num_cache(sizes)}</c:numRef></c:bubbleSize><c:bubble3D val="0"/>')
    else:
        cat = f'<c:cat><c:strRef><c:f>Sheet1!$A$2:$A${n + 1}</c:f>{_str_cache(cat_vals)}</c:strRef></c:cat>'
        val = f'<c:val><c:numRef><c:f>Sheet1!${col}$2:${col}${n + 1}</c:f>{_num_cache(s["values"])}</c:numRef></c:val>'
    smooth = ""
    if kind in ("line", "scatter", "stock"):
        sm = s.get("smooth")
        if sm is None:
            sm = style in ("smooth", "smoothMarker") if kind == "scatter" else False
        smooth = f'<c:smooth val="{int(bool(sm))}"/>'
    return f'<c:ser><c:idx val="{k}"/><c:order val="{k}"/>{tx}{sp}{inv}{explosion}{mk}{extra}{labels}{cat}{val}{smooth}</c:ser>'


def _scaling(ax: dict) -> str:
    out = '<c:logBase val="10"/>' if ax.get("log") else ""
    out += f'<c:orientation val="{"maxMin" if ax.get("reverse") else "minMax"}"/>'
    if ax.get("max") is not None:
        out += f'<c:max val="{_fmt(ax["max"])}"/>'
    if ax.get("min") is not None:
        out += f'<c:min val="{_fmt(ax["min"])}"/>'
    return f"<c:scaling>{out}</c:scaling>"


def _axis(tag: str, ax_id: str, cross: str, pos: str, ax: dict, title: str, *, delete: bool = False, crosses: str = "autoZero",
          between: str = "between", numfmt_default: bool = True) -> str:
    title_xml = f'<c:title>{_rich(title, 10)}<c:overlay val="0"/></c:title>' if title else ""
    nf = ""
    if ax.get("numFmt") is not None:
        nf = f'<c:numFmt formatCode={quoteattr(ax["numFmt"])} sourceLinked="0"/>'
    elif tag == "valAx" and numfmt_default:
        nf = '<c:numFmt formatCode="General" sourceLinked="1"/>'
    sp = "" if ax.get("line", True) else '<c:spPr><a:ln><a:noFill/></a:ln></c:spPr>'
    tx = txpr(ax["size"]) if ax.get("size") else ""
    out = (f'<c:{tag}><c:axId val="{ax_id}"/>{_scaling(ax)}<c:delete val="{int(bool(delete or ax.get("hidden")))}"/>'
           f'<c:axPos val="{pos}"/>'
           + ("<c:majorGridlines/>" if ax.get("gridMajor") else "") + ("<c:minorGridlines/>" if ax.get("gridMinor") else "")
           + title_xml + nf
           + f'<c:majorTickMark val="{ax.get("majorTick", "out")}"/><c:minorTickMark val="{ax.get("minorTick", "none")}"/>'
           f'<c:tickLblPos val="{ax.get("labelPos", "nextTo")}"/>{sp}{tx}<c:crossAx val="{cross}"/><c:crosses val="{crosses}"/>')
    if tag == "catAx":
        out += '<c:auto val="1"/><c:lblAlgn val="ctr"/><c:lblOffset val="100"/><c:noMultiLvlLbl val="0"/>'
    else:
        out += f'<c:crossBetween val="{between}"/>'
        if ax.get("major") is not None:
            out += f'<c:majorUnit val="{_fmt(ax["major"])}"/>'
        if ax.get("minor") is not None:
            out += f'<c:minorUnit val="{_fmt(ax["minor"])}"/>'
    return out + f"</c:{tag}>"


def _grouping_val(grouping: str, kind: str) -> str:
    if grouping == "stacked":
        return "stacked"
    if grouping == "percent":
        return "percentStacked"
    return "clustered" if kind in ("col", "bar") else "standard"


def view3d_xml(chart: dict) -> str:
    """``c:view3D`` and the floor and walls of a 3-D chart, in the order of the schema."""
    v = chart["view3d"]
    out = f'<c:view3D><c:rotX val="{_fmt(v["rotX"])}"/>'
    if v.get("hPercent") is not None:
        out += f'<c:hPercent val="{_fmt(v["hPercent"])}"/>'
    out += (f'<c:rotY val="{_fmt(v["rotY"])}"/><c:depthPercent val="{_fmt(v["depthPercent"])}"/>'
            f'<c:rAngAx val="{int(bool(v["rAngAx"]))}"/><c:perspective val="{_fmt(v["perspective"])}"/></c:view3D>')
    if chart["type"] != "pie":
        out += "".join(f'<c:{tag}><c:thickness val="0"/></c:{tag}>' for tag in ("floor", "sideWall", "backWall"))
    return out


def link_ext(link: dict) -> str:
    """Our ``c:ext`` that remembers the table the data of the chart come from (see ``chart.LINK_URI``)."""
    attrs = " ".join(f'{k}="{int(link[k])}"' for k in ("table", "r0", "c0", "r1", "c1", "byRow"))
    return f'<c:ext uri="{CH.LINK_URI}"><od:tableLink xmlns:od="{CH.LINK_NS}" {attrs}/></c:ext>'


SER_AXIS_ID = "518202747"


def _series_axis() -> str:
    return (f'<c:serAx><c:axId val="{SER_AXIS_ID}"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
            f'<c:delete val="0"/><c:axPos val="b"/><c:majorTickMark val="out"/><c:minorTickMark val="none"/>'
            f'<c:tickLblPos val="nextTo"/><c:crossAx val="481900647"/><c:crosses val="autoZero"/></c:serAx>')


def has_series_axis(chart: dict) -> bool:
    """A 3-D chart whose series stand one behind the other (lines always; areas and "standard" bars)."""
    if not chart["is3d"]:
        return False
    kind, grouping = chart["type"], chart["grouping"]
    return kind == "line" or (kind == "area" and grouping == "clustered") or (kind in ("col", "bar") and grouping == "standard")


def _group_3d(chart: dict, sers: str, ids: tuple[str, str]) -> str:
    """The one chart group of a 3-D chart."""
    kind, grouping = chart["type"], chart["grouping"]
    if kind == "pie":
        return f'<c:pie3DChart><c:varyColors val="1"/>{sers}</c:pie3DChart>'
    axids = "".join(f'<c:axId val="{i}"/>' for i in ids)
    if has_series_axis(chart):
        axids += f'<c:axId val="{SER_AXIS_ID}"/>'
    gap = chart["gapDepth"] if chart["gapDepth"] is not None else 150
    depth = f'<c:gapDepth val="{_fmt(gap)}"/>'
    value = "standard" if grouping == "standard" else _grouping_val(grouping, "col" if kind in ("col", "bar") else kind)
    if kind in ("col", "bar"):
        width = chart["gapWidth"] if chart["gapWidth"] is not None else 150
        return (f'<c:bar3DChart><c:barDir val="{"bar" if kind == "bar" else "col"}"/><c:grouping val="{value}"/>'
                f'<c:varyColors val="0"/>{sers}<c:gapWidth val="{_fmt(width)}"/>{depth}'
                f'<c:shape val="{chart["shape"]}"/>{axids}</c:bar3DChart>')
    tag = "line3DChart" if kind == "line" else "area3DChart"
    return f'<c:{tag}><c:grouping val="{value}"/><c:varyColors val="0"/>{sers}{depth}{axids}</c:{tag}>'


def build_chart_xml(chart: dict) -> bytes:
    """A complete chart part for the model, in the form 한글 writes."""
    chart = CH.normalize(chart)
    kind = chart["type"]
    if kind not in CH.TYPES:
        raise ValueError(f"cannot write a {kind!r} chart")
    n = len(chart["categories"])
    nser = len(chart["series"])
    # groups of series: (kind, secondary) in the order of the first series of each
    order: list[tuple[str, bool]] = []
    members: dict[tuple[str, bool], list[int]] = {}
    for k in range(nser):
        key = (CH.series_kind(chart, k), chart["series"][k].get("axis") == "secondary")
        if key not in members:
            members[key] = []
            order.append(key)
        members[key].append(k)
    if not any(not sec for _, sec in order):  # at least one series stays on the primary axis
        order = [(g, False) for g, _ in order]
        members = {(g, False): sum((members[(g, s)] for g2, s in members if g2 == g), []) for g, _ in order}
    secondary = any(sec for _, sec in order)
    ids = {False: ("209644262", "481900647"), True: ("317406589", "620331254")}
    groups = ""
    stacked = chart["grouping"] in ("stacked", "percent")
    if chart["is3d"]:
        if kind not in CH.TYPES_3D or len(order) != 1 or secondary:
            raise ValueError(f"a 3-D {kind} chart of this form cannot be written")
        sers = "".join(_ser_xml(chart, k, kind, n, nser) for k in range(nser))
        groups = _group_3d(chart, sers, ids[False])
        order = []
    for gk, sec in order:
        ks = members[(gk, sec)]
        sers = "".join(_ser_xml(chart, k, gk, n, nser, nser if kind == "stock" else 0) for k in ks)
        axids = "".join(f'<c:axId val="{i}"/>' for i in ids[sec])
        grouping = chart["grouping"] if (gk != "line" or kind == "line") else "clustered"
        if gk in ("col", "bar"):
            overlap = chart["overlap"] if chart["overlap"] is not None else (100 if stacked else 0)
            if stacked and chart["overlap"] is None:
                overlap = 100
            gap = chart["gapWidth"] if chart["gapWidth"] is not None else 150
            groups += (f'<c:barChart><c:barDir val="{"bar" if gk == "bar" else "col"}"/>'
                       f'<c:grouping val="{_grouping_val(grouping, gk)}"/><c:varyColors val="0"/>{sers}'
                       f'<c:gapWidth val="{_fmt(gap)}"/><c:overlap val="{_fmt(overlap)}"/>{axids}</c:barChart>')
        elif gk == "line":
            groups += (f'<c:lineChart><c:grouping val="{_grouping_val(grouping, gk)}"/><c:varyColors val="0"/>{sers}'
                       f'<c:marker val="1"/>{axids}</c:lineChart>')
        elif gk == "area":
            groups += (f'<c:areaChart><c:grouping val="{_grouping_val(grouping, gk)}"/><c:varyColors val="0"/>{sers}{axids}'
                       f'</c:areaChart>')
        elif gk == "pie":
            ang = chart["firstSliceAng"] if chart["firstSliceAng"] is not None else 0
            groups += f'<c:pieChart><c:varyColors val="1"/>{sers}<c:firstSliceAng val="{_fmt(ang)}"/></c:pieChart>'
        elif gk == "doughnut":
            ang = chart["firstSliceAng"] if chart["firstSliceAng"] is not None else 0
            hole = chart["holeSize"] if chart["holeSize"] is not None else 50
            groups += (f'<c:doughnutChart><c:varyColors val="1"/>{sers}<c:firstSliceAng val="{_fmt(ang)}"/>'
                       f'<c:holeSize val="{_fmt(hole)}"/></c:doughnutChart>')
        elif gk == "scatter":
            groups += (f'<c:scatterChart><c:scatterStyle val="{chart["style"]}"/><c:varyColors val="0"/>{sers}{axids}'
                       f'</c:scatterChart>')
        elif gk == "radar":
            groups += f'<c:radarChart><c:radarStyle val="{chart["style"]}"/><c:varyColors val="0"/>{sers}{axids}</c:radarChart>'
        elif gk == "bubble":
            scale = chart["bubbleScale"] if chart["bubbleScale"] is not None else 100
            groups += (f'<c:bubbleChart><c:varyColors val="0"/>{sers}<c:bubbleScale val="{_fmt(scale)}"/>'
                       f'<c:showNegBubbles val="0"/>{axids}</c:bubbleChart>')
        elif gk == "stock":
            bars = ""
            if nser >= 4:
                bars = ('<c:upDownBars><c:gapWidth val="150"/><c:upBars><c:spPr><a:solidFill><a:srgbClr val="ffffff"/>'
                        '</a:solidFill><a:ln w="9525"><a:solidFill><a:srgbClr val="000000"/></a:solidFill></a:ln></c:spPr>'
                        '</c:upBars><c:downBars><c:spPr><a:solidFill><a:srgbClr val="000000"/></a:solidFill>'
                        '<a:ln w="9525"><a:solidFill><a:srgbClr val="000000"/></a:solidFill></a:ln></c:spPr></c:downBars>'
                        '</c:upDownBars>')
            groups += f'<c:stockChart>{sers}<c:hiLowLines/>{bars}{axids}</c:stockChart>'
    axes = ""
    if kind not in ("pie", "doughnut"):
        a = chart["axes"]
        dflt = CH.default_axes(kind, secondary)
        cat_ax = {**dflt["cat"], **a.get("cat", {})}
        val_ax = {**dflt["val"], **a.get("val", {})}
        horizontal = kind == "bar"
        xy = kind in ("scatter", "bubble")
        all_area = bool(order) and all(g == "area" for g, _ in order) or (chart["is3d"] and kind == "area")
        between = "midCat" if (xy or all_area) else "between"
        cat_title, val_title = (chart["yTitle"], chart["xTitle"]) if horizontal else (chart["xTitle"], chart["yTitle"])
        if xy:
            axes += _axis("valAx", ids[False][0], ids[False][1], "b", cat_ax, cat_title, between="midCat")
            axes += _axis("valAx", ids[False][1], ids[False][0], "l", val_ax, val_title, between="midCat")
        else:
            axes += _axis("catAx", ids[False][0], ids[False][1], "l" if horizontal else "b", cat_ax, cat_title)
            axes += _axis("valAx", ids[False][1], ids[False][0], "b" if horizontal else "l", val_ax, val_title, between=between)
        if secondary:
            v2 = {**dflt.get("val2", dflt["val"]), **a.get("val2", {})}
            axes += _axis("catAx", ids[True][0], ids[True][1], "t" if horizontal else "b", cat_ax, "", delete=True)
            axes += _axis("valAx", ids[True][1], ids[True][0], "t" if horizontal else "r", v2, chart["y2Title"],
                          crosses="max", between=between)
        if has_series_axis(chart):
            axes += _series_axis()
    title_xml = ""
    if chart["title"]:
        title_xml = f'<c:title>{_rich(chart["title"], chart["titleSize"], True)}<c:overlay val="0"/></c:title>'
    legend = chart["legend"]
    legend_xml = ""
    if legend:
        legend_xml = (f'<c:legend><c:legendPos val="{legend}"/><c:overlay val="{int(chart["legendOverlay"])}"/>'
                      f'{txpr(chart["legendSize"]) if chart["legendSize"] else ""}</c:legend>')
    plot_sp = sp_xml(chart["plotArea"], '<a:noFill/><a:ln w="9525"><a:noFill/></a:ln>')
    area_sp = sp_xml(chart["chartArea"])
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
        f'<c:chartSpace xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        f'xmlns:a="{CH.A_NS}" xmlns:c="{CH.C_NS}"><c:date1904 val="0"/><c:roundedCorners val="0"/>'
        f'<c:chart>{title_xml}<c:autoTitleDeleted val="{0 if title_xml else 1}"/>'
        f'{view3d_xml(chart) if chart["is3d"] else ""}<c:plotArea><c:layout/>{groups}{axes}'
        f'{plot_sp}</c:plotArea>{legend_xml}'
        f'<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart>{area_sp}'
        f'<c:txPr><a:bodyPr/><a:p><a:pPr><a:defRPr sz="1000" b="0" i="0" u="none"><a:latin typeface="함초롬돋움"/>'
        f'<a:ea typeface="함초롬돋움"/><a:cs typeface="함초롬돋움"/><a:sym typeface="함초롬돋움"/></a:defRPr></a:pPr>'
        f'<a:endParaRPr/></a:p></c:txPr>'
        f'<c:extLst><c:ext uri="CC8EB2C9-7E31-499d-B8F2-F6CE61031016"><ho:hncChartStyle '
        f'xmlns:ho="http://schemas.haansoft.com/office/8.0" layoutIndex="-1" colorIndex="0" styleIndex="0"/></c:ext>'
        f'{link_ext(chart["link"]) if chart["link"] else ""}</c:extLst></c:chartSpace>')
    return xml.encode("utf-8")


def default_chart(kind: str = "col", style: str = "") -> dict:
    """The starting data of a new chart (한글's own default: 4 categories, 3 series; other kinds get fitting data)."""
    cats = ["항목 1", "항목 2", "항목 3", "항목 4"]
    data = [[4.3, 2.5, 3.5, 4.5], [2.4, 4.4, 1.8, 2.8], [2, 2, 3, 5]]
    series = [{"name": f"계열 {k + 1}", "values": list(v), "color": None} for k, v in enumerate(data)]
    if kind in ("pie", "doughnut"):
        series = series[:1]
    elif kind == "scatter":
        cats = ["0.7", "1.8", "2.6", "3.2", "4.1"]
        series = [{"name": "Y 값 1", "values": [2.7, 3.2, 0.8, 2.0, 3.6], "color": None},
                  {"name": "Y 값 2", "values": [1.0, 1.9, 2.8, 3.4, 2.2], "color": None}]
    elif kind == "bubble":
        cats = ["1", "2", "3", "4"]
        series = [{"name": "Y 값 1", "values": [2.7, 3.2, 1.8, 2.9], "sizes": [10, 24, 8, 16], "color": None},
                  {"name": "Y 값 2", "values": [1.2, 2.1, 3.3, 1.4], "sizes": [14, 6, 20, 9], "color": None}]
    elif kind == "stock":
        cats = ["1일", "2일", "3일", "4일", "5일"]
        series = [{"name": "고가", "values": [112, 118, 115, 121, 124], "color": None},
                  {"name": "저가", "values": [104, 108, 106, 112, 115], "color": None},
                  {"name": "종가", "values": [108, 114, 109, 118, 121], "color": None}]
    elif kind == "radar":
        cats = ["항목 1", "항목 2", "항목 3", "항목 4", "항목 5"]
        series = [{"name": "계열 1", "values": [4, 3, 5, 2, 4], "color": None},
                  {"name": "계열 2", "values": [2, 4, 3, 5, 3], "color": None}]
    chart = {"type": kind, "style": style or CH.DEFAULT_STYLE.get(kind, ""), "grouping": "clustered", "title": "",
             "legend": "r", "labels": False, "categories": cats, "series": series, "readonlyType": False,
             "xTitle": "", "yTitle": ""}
    return CH.normalize(chart)
