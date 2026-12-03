"""Dev tool: our line positions against the line segments 한글 stored (no image needed).

For every pair of neighbouring lines of one list (the body, a cell, a header ...) that both carry a stored line
segment and sit on the same page, 한글's own distance is ``vpos2 - vpos1`` and ours is ``y2 - y1``. The residual
``ours - stored`` (HWPUNIT, positive = we put the second line too low) shows where our layout drifts: after tables,
after objects, around paragraph spacing. ``--top N`` keeps the N worst pairs of every file.

A second block compares every line with the stored one directly: ``x`` (ours - stored seg.x) for lines that carry a
stored segment.

Usage (repository root)::

    python tests/lineseg_compare.py SAMPLES_DIR [FILE ...] [--json out.json] [--top N] [--only NAME]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

JS = r"""(async () => {
  const L = await import('./js/layout.js');
  const idx = L.indexLines(editor.layout);
  const out = [];
  editor.layout.pages.forEach((page, pn) => {
    for (const r of page.idx.lines) {
      const ln = r.line;
      out.push([pn, String(r.list), r.pi, r.li, r.zone || 'body', r.depth || 0, r.y, r.x,
        ln.stored ? 1 : 0, ln.vpos ?? null, ln.height, ln.ascent, ln.descent, ln.start, ln.x0]);
    }
  });
  return out;
})()"""


def analyse(rows: list) -> list:
    # rows: page, list, pi, li, zone, depth, y, x, stored, vpos, height, ascent, descent, start, x0
    by_list: dict = {}
    for r in rows:
        by_list.setdefault((r[0], r[1]), []).append(r)
    pairs = []
    for (pg, lst), rs in by_list.items():
        rs.sort(key=lambda r: (r[2], r[3]))
        for a, b in zip(rs, rs[1:]):
            if not (a[8] and b[8]) or a[9] is None or b[9] is None:
                continue
            if b[9] < a[9] or b[4] != a[4]:
                continue
            pairs.append({"page": pg, "list": lst, "zone": a[4], "depth": a[5], "pi": a[2], "li": a[3],
                          "same": a[2] == b[2], "stored": b[9] - a[9], "ours": round(b[6] - a[6]),
                          "res": round(b[6] - a[6]) - (b[9] - a[9]), "pi2": b[2], "li2": b[3]})
    return pairs


def summarise(pairs: list) -> dict:
    n = len(pairs)
    nz = [p for p in pairs if not p["same"]]
    return {"pairs": n, "off_1pt": sum(1 for p in pairs if abs(p["res"]) > 100),
            "para_pairs": len(nz), "para_off_1pt": sum(1 for p in nz if abs(p["res"]) > 100),
            "mean_abs_res": round(sum(abs(p["res"]) for p in pairs) / n, 1) if n else 0,
            "sum_res": sum(p["res"] for p in pairs)}


# Second mode (``--measure``): the editor lays every paragraph out itself (options.useStored = false); our line that
# starts where a stored segment starts is compared with it: height (= height + spacing), baseline, text height.
JS_MEASURE = r"""(async () => {
  const L = await import('./js/layout.js');
  L.options.useStored = false;
  editor.update();
  L.indexLines(editor.layout);
  const out = [];
  editor.layout.pages.forEach((page, pn) => {
    for (const r of page.idx.lines) {
      const ln = r.line, p = r.L.p, segs = p.lines;
      if (!segs) continue;
      const k = segs.findIndex(s => s.start === ln.start);
      const s = k >= 0 ? segs[k] : null;
      out.push({pg: pn, list: String(r.list), pi: r.pi, li: r.li, zone: r.zone || 'body', depth: r.depth || 0, y: r.y,
        ours: [ln.height, ln.ascent, ln.descent, ln.text, ln.x0], n: r.L.lines.length, nseg: segs.length,
        seg: s && [s.vpos, s.height, s.baseline, s.textHeight, s.spacing, s.x, s.width],
        before: r.L.before, after: r.L.after, lt: r.L.ps.lineType, lv: r.L.ps.lineValue});
    }
  });
  L.options.useStored = true;
  editor.update();
  return out;
})()"""


def measure(rows: list) -> dict:
    """Mean errors (HWPUNIT, ours - stored) of matching lines, by line spacing type."""
    stats: dict = {}
    for r in rows:
        if r["seg"] is None or r["n"] != r["nseg"]:
            continue
        vpos, h, base, th, sp, sx, sw = r["seg"]
        oh, oa, od, ot, ox = r["ours"]
        d = stats.setdefault(r["lt"], {"n": 0, "h": 0, "habs": 0, "base": 0, "text": 0})
        d["n"] += 1
        d["h"] += oh - (h + sp)
        d["habs"] += abs(oh - (h + sp))
        d["base"] += oa - base
        d["text"] += ot - th
    for d in stats.values():
        for k in ("h", "habs", "base", "text"):
            d[k] = round(d[k] / d["n"], 1)
    return stats


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--measure", action="store_true")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--json")
    ap.add_argument("--top", type=int, default=0)
    ap.add_argument("--only", action="append", default=[])
    args = ap.parse_args(argv)
    from preview_compare import Renderer
    files = []
    for p in map(Path, args.paths):
        files += sorted(p.rglob("*.hw*")) if p.is_dir() else [p]
    files = [f for f in files if f.suffix in (".hwp", ".hwpx") and (not args.only or any(o in f.name for o in args.only))]
    r = Renderer()
    res = {}
    try:
        for f in files:
            try:
                r.page_one(f)
                if args.measure:
                    rows = r.chrome.js(JS_MEASURE)
                    res[f.name] = {"rows": rows, "stats": measure(rows)}
                    print(f"{f.name:50s} {res[f.name]['stats']}", flush=True)
                    continue
                pairs = analyse(r.chrome.js(JS))
                s = summarise(pairs)
                s["worst"] = sorted(pairs, key=lambda p: -abs(p["res"]))[:args.top] if args.top else []
                res[f.name] = s
                print(f"{f.name:50s} pairs {s['pairs']:4d} off>1pt {s['off_1pt']:3d} para-pairs {s['para_pairs']:4d} "
                      f"off {s['para_off_1pt']:3d} mean|res| {s['mean_abs_res']}", flush=True)
            except Exception as exc:
                res[f.name] = {"error": str(exc)}
                print(f"{f.name:50s} ERROR {exc}", flush=True)
    finally:
        r.close()
    if args.json:
        Path(args.json).write_text(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    os.environ.setdefault("OPENDOCS_HWP_CACHE", tempfile.mkdtemp(prefix="opendocs-cache-"))
    sys.exit(main())
