"""Cell zones (셀 영역) while the editor changes a table (app/cellzones.py): the zones are on the model's cells, move
with them through the operations of static/js/tables*.js (run with node, as in the browser) and are written back as
zone records by both adapters, also when an earlier save is undone."""

from __future__ import annotations

import copy
import io
import json
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import cellzones as CZ
from opendocs_hwp.app.common import EditError
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx import namespaces as ns
from opendocs_hwp.hwpx.archive import HwpxPackage
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_e2e import Page, chrome  # noqa: F401  (a fixture)
from test_editor_tables import FORMATS, check, open_doc, save, server, tables_of  # noqa: F401 - server is a fixture

HP = f"{{{ns.HP}}}"
STATIC = Path(__file__).parent.parent / "src" / "opendocs_hwp" / "app" / "static" / "js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")
YELLOW, GREEN = "#FFFF00", "#00FF00"

# Applies [name, ...args] operations of the editor to the first table of a model; a split makes a second table.
SCRIPT = f"""
import fs from 'node:fs';
import * as T from '{(STATIC / "tables.js").as_uri()}';
import * as T2 from '{(STATIC / "tables2.js").as_uri()}';
import * as X from '{(STATIC / "tables3.js").as_uri()}';
const {{ model, ops }} = JSON.parse(fs.readFileSync(0, 'utf8'));
// as Editor.borderFillWith: an equal border fill is used again
const same = f => JSON.stringify([Object.entries(f.sides).sort(), f.fill]);
const host = {{ doc: model, borderFillWith(id, {{ sides }}) {{
  const want = {{ ...model.borderFills[id], sides: {{ ...model.borderFills[id].sides, ...sides }} }};
  const found = Object.keys(model.borderFills).find(k => same(model.borderFills[k]) === same(want));
  if (found) return +found;
  const next = Math.max(...Object.keys(model.borderFills).map(Number)) + 1;
  model.borderFills[next] = {{ ...want, id: next, base: id }};
  return next;
}} }};
const paras = model.sections[0].paragraphs;
const at = paras.findIndex(p => p.items.some(i => i.kind === 'table'));
const item = paras[at].items.findIndex(i => i.kind === 'table');
let t = paras[at].items[item];
for (const [name, ...a] of ops) {{
  if (name === 'insertRow' || name === 'insertCol') t = T[name](t, a[0], a[1]);
  else if (name === 'deleteRows' || name === 'deleteCols') t = T[name](t, a[0], a[1]);
  else if (name === 'merge') t = T.mergeCells(t, {{ r0: a[0], c0: a[1], r1: a[2], c1: a[3] }}).table;
  else if (name === 'split') t = T.splitCell(t, T.cellAt(t, a[0], a[1]), a[2], a[3]).table;
  else if (name === 'turn') t = X.turnTable(t, a[0], null, host).table;
  else if (name === 'sort') t = T2.sortRows(t, {{ r0: 0, c0: 0, r1: t.rows - 1, c1: t.cols - 1 }}, a[0]).table;
  else if (name === 'splitTable') {{
    const cut = T2.splitTableAt(t, a[0]);
    t = cut.top;
    delete cut.bottom.c;
    paras.splice(at + 1, 0, {{ ...paras[at], key: undefined, tmp: 'np', lines: null, items: [cut.bottom] }});
  }} else if (name === 'joinTable') {{
    const i = paras.findIndex((p, k) => k > at && p.items.some(x => x.kind === 'table'));
    t = T2.joinTables(t, paras[i].items.find(x => x.kind === 'table'));
    paras.splice(i, 1);
  }} else throw new Error(name);
}}
paras[at] = {{ ...paras[at], items: paras[at].items.map((x, k) => (k === item ? t : x)) }};
process.stdout.write(JSON.stringify(model));
"""


def edit(model: dict, *ops: list) -> dict:
    run = subprocess.run([NODE, "--input-type=module", "-e", SCRIPT], input=json.dumps({"model": model, "ops": list(ops)}),
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr[-2000:]
    out = json.loads(run.stdout)
    out["borderFills"] = {int(k): v for k, v in out["borderFills"].items()}
    return out


def make(hwp: bool, zones: list[tuple], rows: int = 4, cols: int = 4, merge: tuple | None = None) -> bytes:
    """A document with one table of texts "r.c" and the zones (r0, c0, r1, c1, colour)."""
    d = HwpxDocument()
    d.add_paragraph("앞")
    d.add_table(rows, cols, data=[[f"{r}.{c}" for c in range(cols)] for r in range(rows)])
    a = load(d.to_bytes())
    model = a.export()
    base = tables_of(model)[0]["borderFill"]
    ids = {}
    for colour in dict.fromkeys(z[4] for z in zones):
        ids[colour] = max(model["borderFills"]) + 1
        model["borderFills"][ids[colour]] = {**copy.deepcopy(model["borderFills"][base]), "id": ids[colour],
                                             "base": base, "fill": colour}
    if merge:  # (row, col, rowSpan, colSpan) made before the zones exist
        r, c, rs, cs = merge
        t = tables_of(model)[0]
        cells = {(x["row"], x["col"]): x for x in t["lists"]}
        anchor = cells[r, c]
        for y in range(r, r + rs):
            for q in range(c, c + cs):
                if (y, q) != (r, c):
                    t["lists"].remove(cells[y, q])
        anchor["width"] *= cs
        anchor["height"] *= rs
        anchor["rowSpan"], anchor["colSpan"] = rs, cs
    a.apply(model)
    pkg = HwpxPackage.open(a.to_bytes())
    name = pkg.section_names()[0]
    tbl = next(pkg.xml(name).root.iter(HP + "tbl"))
    holder = ET.Element(HP + "cellzoneList")
    for r0, c0, r1, c1, colour in zones:
        ET.SubElement(holder, HP + "cellzone", {"startRowAddr": str(r0), "startColAddr": str(c0), "endRowAddr": str(r1),
                                               "endColAddr": str(c1), "borderFillIDRef": str(ids[colour])})
    tbl.insert(list(tbl).index(tbl.find(HP + "tr")), holder)
    pkg.mark_dirty(name)
    buf = io.BytesIO()
    pkg.save(buf)
    return hwpx_to_hwp(buf.getvalue()) if hwp else buf.getvalue()


def stored(data: bytes, hwp: bool) -> list[list[tuple]]:
    """The zone records of every table as (r0, c0, r1, c1, colour), read from the file itself."""
    model = load(data).export()
    colour = {k: v["fill"] for k, v in model["borderFills"].items()}
    out = []
    if hwp:
        for rec in HwpFile.open(data).sections[0].records:
            if rec.tag != R.TAG_TABLE:
                continue
            d = rec.data
            pos = 18 + 2 * struct.unpack_from("<H", d, 4)[0]
            n = struct.unpack_from("<H", d, pos + 2)[0]
            assert len(d) >= pos + 4 + 10 * n
            out.append([(*z[:4], colour[z[4]]) for z in (struct.unpack_from("<5H", d, pos + 4 + 10 * i) for i in range(n))])
        return out
    pkg = HwpxPackage.open(data)
    for tbl in pkg.xml(pkg.section_names()[0]).root.iter(HP + "tbl"):
        out.append([(*(int(z.get(k)) for k in ("startRowAddr", "startColAddr", "endRowAddr", "endColAddr")),
                     colour[int(z.get("borderFillIDRef"))]) for z in tbl.iter(HP + "cellzone")])
    return out


def applied(data: bytes, hwp: bool, *ops: list) -> list[list[tuple]]:
    a = load(data)
    a.apply(edit(a.export(), *ops))
    out = a.to_bytes()
    assert [str(i) for i in (validate_hwp if hwp else validate_hwpx)(out) if i.severity == "error"] == []
    return stored(out, hwp)


ZONE = (1, 1, 2, 2, YELLOW)  # rows 1-2, columns 1-2 of 4 x 4


@needs_node
@FORMATS
@pytest.mark.parametrize("ops,want", [
    ([["insertRow", 2, 1]], [(1, 1, 3, 2)]),  # in the middle: inside
    ([["insertRow", 1, 1]], [(2, 1, 3, 2)]),  # above and below: outside
    ([["insertRow", 3, 2]], [(1, 1, 2, 2)]),
    ([["insertCol", 2, 1]], [(1, 1, 2, 3)]),
    ([["insertCol", 0, 0]], [(1, 2, 2, 3)]),
    ([["deleteRows", 0, 0]], [(0, 1, 1, 2)]),
    ([["deleteRows", 2, 2]], [(1, 1, 1, 2)]),  # a border row: the zone shrinks
    ([["deleteCols", 0, 1]], [(1, 0, 2, 0)]),
    ([["deleteRows", 1, 2]], []),  # nothing of it is left
    ([["split", 2, 2, 2, 2]], [(1, 1, 3, 3)]),  # the pieces of a cell of the zone
    ([["split", 0, 0, 1, 2]], [(1, 2, 2, 3)]),
    ([["merge", 1, 1, 2, 2]], [(1, 1, 2, 2)]),
    ([["merge", 0, 0, 1, 1]], [(1, 2, 1, 2), (2, 1, 2, 2)]),  # the merged cell is the one outside: no foreign cell
    ([["turn", "t"]], [(1, 1, 2, 2)]),
    ([["turn", "h"]], [(1, 1, 2, 2)]),
    ([["sort", 0]], [(1, 1, 2, 2)]),
])
def test_zones_follow_the_cells(hwp, ops, want):
    assert applied(make(hwp, [ZONE]), hwp, *ops) == [[(*r, YELLOW) for r in want]]


@needs_node
@FORMATS
def test_overlapping_zones_keep_their_order_and_borders_are_mirrored(hwp):
    data = make(hwp, [(0, 0, 1, 2, YELLOW), (1, 1, 3, 3, GREEN)])
    assert applied(data, hwp, ["insertRow", 1, 0]) == [[(0, 0, 2, 2, YELLOW), (2, 1, 4, 3, GREEN)]]
    assert applied(data, hwp, ["turn", "v"]) == [[(2, 0, 3, 2, YELLOW), (0, 1, 2, 3, GREEN)]]


@needs_node
@FORMATS
def test_merged_cells_partly_covered_and_addresses_outside_the_table(hwp):
    # (0,0)-(1,1) is one cell; the first zone covers part of it, the second reaches past the table, the third misses it
    data = make(hwp, [(1, 1, 1, 2, YELLOW), (3, 2, 9, 9, GREEN), (7, 7, 8, 8, YELLOW)], merge=(0, 0, 2, 2))
    before = stored(data, hwp)
    a = load(data)
    a.apply(a.export())
    assert stored(a.to_bytes(), hwp) == before  # nothing changed: the records stay as they are
    model = a.export()
    tables_of(model)[0]["width"] += 100
    last = [c for c in tables_of(model)[0]["lists"] if c["col"] == 3]
    for c in last:
        c["width"] += 100
    a.apply(model)
    assert stored(a.to_bytes(), hwp) == before  # widths only: the layout is the same
    assert applied(data, hwp, ["insertRow", 4, 3]) == [[(0, 0, 0, 1, YELLOW), (1, 0, 1, 2, YELLOW), (3, 2, 3, 3, GREEN)]]


@needs_node
@FORMATS
def test_split_and_join_tables(hwp):
    data = make(hwp, [ZONE])
    assert applied(data, hwp, ["splitTable", 2]) == [[(1, 1, 1, 2, YELLOW)], [(0, 1, 0, 2, YELLOW)]]
    a = load(data)
    a.apply(edit(a.export(), ["splitTable", 2]))
    a.apply(edit(a.export(), ["joinTable"]))
    # two records of the same zone come back as two: one over each part
    assert stored(a.to_bytes(), hwp) == [[(1, 1, 1, 2, YELLOW), (2, 1, 2, 2, YELLOW)]]


@needs_node
@FORMATS
def test_split_table_keeps_foreign_cells_of_an_l_shape_plain(hwp):
    a = load(make(hwp, [ZONE]))
    a.apply(edit(a.export(), ["merge", 0, 0, 1, 1]))  # leaves an L of (1,2), (2,1), (2,2)
    a.apply(edit(a.export(), ["insertRow", 3, 2], ["splitTable", 2]))
    assert stored(a.to_bytes(), hwp) == [[(1, 2, 1, 2, YELLOW)], [(0, 1, 0, 2, YELLOW)]]


@needs_node
@FORMATS
def test_save_undo_save_brings_the_zones_back(tmp_path, server, hwp):  # noqa: F811
    path = tmp_path / ("z.hwp" if hwp else "z.hwpx")
    path.write_bytes(make(hwp, [ZONE, (0, 0, 0, 0, GREEN)]))
    original = stored(path.read_bytes(), hwp)
    doc = open_doc(server, path)
    start = doc["model"]
    changed = edit(copy.deepcopy(start), ["deleteRows", 0, 1], ["insertCol", 2, 1])
    for c in tables_of(changed)[0]["lists"]:
        c.pop("c", None)
    saved = save(server, doc, changed)
    after = [[(0, 1, 0, 3, YELLOW)]]
    assert stored(path.read_bytes(), hwp) == after
    save(server, doc, start)  # undo: the deleted cells (and the whole second zone) come back
    check(path, hwp)
    assert stored(path.read_bytes(), hwp) == original
    again = copy.deepcopy(changed)  # redo: the cells made before have their keys now
    for c in tables_of(again)[0]["lists"]:
        if c.get("tmp"):
            c["key"] = saved["created"][c.pop("tmp")]
    save(server, doc, again)
    check(path, hwp)
    assert stored(path.read_bytes(), hwp) == after


@FORMATS
def test_a_client_that_knows_no_zones(hwp):
    """A new row without a ``zones`` field joins the zones around it; existing cells that lost theirs leave them."""
    a = load(make(hwp, [ZONE]))
    model = a.export()
    t = tables_of(model)[0]
    for c in t["lists"]:
        if c["row"] >= 2:
            c["row"] += 1
    t["lists"] += [{**{k: v for k, v in c.items() if k not in ("key", "zones")}, "row": 2, "tmp": f"n{c['col']}",
                    "paragraphs": [{"tmp": f"p{c['col']}", "ps": 0, "st": 0, "ecs": 0, "items": []}]}
                   for c in t["lists"] if c["row"] == 1]
    t["rows"] += 1
    a.apply(model)
    assert stored(a.to_bytes(), hwp) == [[(1, 1, 3, 2, YELLOW)]]
    model = a.export()
    for c in tables_of(model)[0]["lists"]:
        c.pop("zones", None)
    t = tables_of(model)[0]
    t["lists"] = [c for c in t["lists"] if c["row"] < 4]
    t["rows"] = 4
    a.apply(model)
    assert stored(a.to_bytes(), hwp) == [[]]


@FORMATS
def test_bad_zones_in_the_model(hwp):
    a = load(make(hwp, [ZONE]))
    model = a.export()
    t = tables_of(model)[0]
    t["lists"] = [c for c in t["lists"] if c["row"] < 3]
    t["rows"] = 3
    for bad in ("x", [[1]], [[0, -1]], [[0, 1.5]], [[0, 1]] * (CZ.MAX_ZONES + 1)):
        broken = copy.deepcopy(model)
        tables_of(broken)[0]["lists"][0]["zones"] = bad
        with pytest.raises(EditError):
            other = load(make(hwp, [ZONE]))
            other.export()
            other.apply(broken)
    for c in t["lists"]:
        if "zones" in c:
            c["zones"].append([9, 999])  # no such border fill: that zone is left out
    a.apply(model)
    assert stored(a.to_bytes(), hwp) == [[(1, 1, 2, 2, YELLOW)]]


def test_inserting_a_document_renumbers_the_zone_fills():
    from opendocs_hwp.app.insertfile import Converter

    class Defs:
        def border(self, i):
            return i + 10

    it = {"kind": "table", "borderFill": 1, "lists": [{"borderFill": 1, "zones": [[0, 2]]}]}
    Converter.remap_borders(type("C", (), {"d": Defs()})(), it)
    assert it["lists"][0]["zones"] == [[0, 12]]


@needs_node
def test_the_browser_draws_the_rectangles_the_server_writes():
    def cell(r, c, zones, cs=1):
        return {"row": r, "col": c, "rowSpan": 1, "colSpan": cs, "zones": zones}

    cells = [cell(0, 0, [[1, 3]], 2), cell(1, 0, [[1, 3], [0, 2]]), cell(1, 1, [[0, 2]]), cell(2, 0, [[0, 2], [1, 3]]),
             cell(2, 1, []), cell(3, 0, [[1, 3]])]
    script = (f"import {{ zoneRects }} from '{(STATIC / 'tables.js').as_uri()}';"
              f"console.log(JSON.stringify(zoneRects({json.dumps(cells)})));")
    run = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert [tuple(z[k] for k in ("r0", "c0", "r1", "c1", "bf")) for z in json.loads(run.stdout)] == CZ.zones_of(
        cells, set(), bool)


@pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")
def test_the_editor_draws_a_zone_and_keeps_it_after_inserting_a_row(server, chrome, tmp_path):  # noqa: F811
    path = tmp_path / "draw.hwpx"
    path.write_bytes(make(False, [ZONE]))
    page = Page(chrome, server, path)
    fill = f'document.querySelectorAll(\'svg rect[fill="{YELLOW}"]\')'
    box = f"[...{fill}].map(r => [+r.getAttribute('width'), +r.getAttribute('height')])"
    (width, height), = chrome.js(box)
    chrome.js("""(() => { const t = editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'table');
        editor.sel = { anchor: editor.firstPos(`${t.c}:9`), focus: editor.firstPos(`${t.c}:9`) }; })()""")
    assert chrome.js("editor.addRow(false)") is not False
    chrome.wait(f"{fill}.length === 1 && +{fill}[0].getAttribute('height') > {height}")
    (wider, taller), = chrome.js(box)
    assert wider == width and taller == pytest.approx(height * 1.5, rel=0.05)
    assert page.errors() == []


def test_cover_takes_exactly_the_cells():
    def cell(r, c, rs=1, cs=1):
        return {"row": r, "col": c, "rowSpan": rs, "colSpan": cs}

    assert CZ.cover([cell(0, 0, 2, 2), cell(0, 2, 2, 1)]) == [(0, 0, 1, 2)]
    assert CZ.cover([cell(0, 0), cell(1, 0), cell(1, 1), cell(3, 0)]) == [(0, 0, 0, 0), (1, 0, 1, 1), (3, 0, 3, 0)]
    cells = [cell(r, c) for r in range(40) for c in range(20) if (r + c) % 2]
    assert len(CZ.zones_of([{**c, "zones": [[0, 1]]} for c in cells], set(), bool)) == CZ.MAX_RECTS
