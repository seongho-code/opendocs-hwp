// Run by tests/test_editor_chart3d.py with node: the geometry of js/chart3d.js and the data functions of js/chartlink.js.
import fs from 'node:fs';
import * as D from '../src/opendocs_hwp/app/static/js/chartsvg.js';
import * as C from '../src/opendocs_hwp/app/static/js/chart3d.js';
import * as L from '../src/opendocs_hwp/app/static/js/chartlink.js';

const specs = JSON.parse(fs.readFileSync(0, 'utf8'));
const W = 32250;
const H = 18750;
const out = {};

// -- the drawings: nothing garbled, everything inside the box
const look = chart => {
  const svg = D.chartSvg(chart, W, H, 'sans-serif');
  const nums = [];
  for (const m of svg.matchAll(/ d="([^"]*)"/g)) {
    // (arc commands: rx ry turn large sweep x y; only the end points are places)
    const d = m[1].replace(/A[\d.-]+ [\d.-]+ 0 [01] [01] /g, 'L');
    nums.push(...(d.match(/-?[\d.]+(e-?\d+)?/g) || []).map(Number));
  }
  for (const m of svg.matchAll(/<(?:line|text) [^>]*>/g))
    for (const a of m[0].matchAll(/ (?:x|y|x1|y1|x2|y2)="([^"]*)"/g)) nums.push(Number(a[1]));
  return {
    nan: /NaN|undefined|Infinity|\[object/.test(svg), len: svg.length,
    outside: nums.filter(v => !(v > -W * 0.2 && v < W * 1.2)).length,
    paths: (svg.match(/<path /g) || []).length, texts: [...svg.matchAll(/<text [^>]*>([^<]*)<\/text>/g)].map(m => m[1]),
    rim: (svg.match(/data-side="rim"/g) || []).length, cut: (svg.match(/data-side="cut"/g) || []).length,
    series: (svg.split('data-part="series">')[1] || '').split('</g>')[0],
  };
};
out.charts = {};
for (const [name, chart] of specs.charts) {
  try { out.charts[name] = look(chart); } catch (e) { out.charts[name] = { error: String(e.stack) }; }
}

// -- fuzz: odd views, values and shapes of data
let seed = 7;
const rnd = n => { seed = (seed * 48271) % 2147483647; return seed % n; };
const pick = list => list[rnd(list.length)];
const ODD = [0, 1, -1, 5, 90, -90, 180, 359, 1e9, -1e9, NaN, Infinity, null, undefined, 'x', true];
const VALUES = [0, 1, -5, 10.5, 1e14, -1e14, 1e-9, null, NaN, 'abc'];
const bad = [];
for (let round = 0; round < specs.rounds; round++) {
  const base = JSON.parse(JSON.stringify(pick(specs.bases)));
  base.view3d = {};
  for (const key of ['rotX', 'rotY', 'rAngAx', 'perspective', 'depthPercent', 'hPercent']) if (rnd(3)) base.view3d[key] = pick(ODD);
  base.gapWidth = pick(ODD);
  base.gapDepth = pick(ODD);
  const n = pick([0, 1, 1, 2, 3, 7, 40]);
  const m = pick([0, 1, 1, 2, 5]);
  base.categories = Array.from({ length: n }, (_, i) => `c${i}`);
  const like = base.series[0];
  const allSame = rnd(4) === 0 ? pick(VALUES) : undefined;
  base.series = Array.from({ length: m }, (_, k) => ({ ...like, name: `s${k}`, explosion: pick([0, 20, 400, NaN]), values: Array.from({ length: n }, () => (allSame === undefined ? pick(VALUES) : allSame)) }));
  base.labels = !rnd(3);
  try {
    const svg = D.chartSvg(base, pick([W, 300, 0]), pick([H, 200, 0]), 'sans-serif');
    if (/NaN|undefined|Infinity/.test(svg)) bad.push({ round, why: svg.match(/.{60}(NaN|undefined|Infinity).{20}/)[0], base });
  } catch (e) { bad.push({ round, why: String(e.stack), base }); }
  if (bad.length > 3) break;
}
out.fuzz = bad;

// -- the projector
const front = C.projector({ rAngAx: true, rotX: 20, rotY: 30 }, 100, 100, 100);
out.oblique = [front.project([10, 20, 0]), front.project([10, 20, 50])];
const persp = C.projector({ rAngAx: false, rotX: 0, rotY: 0, perspective: 60 }, 100, 100, 100);
const width = z => persp.project([100, 0, z])[0] - persp.project([0, 0, z])[0];
out.perspective = [width(0), width(100), persp.eye[2] < 0];
const flat = C.projector({ rAngAx: false, rotX: 0, rotY: 0, perspective: 0 }, 100, 100, 100);
out.parallel = [flat.project([100, 0, 0])[0] - flat.project([0, 0, 0])[0], flat.project([100, 0, 100])[0] - flat.project([0, 0, 100])[0]];
out.view = C.viewOf({ type: 'col', view3d: { rotX: NaN, rotY: 1e9, rAngAx: 'x', perspective: -5, depthPercent: 1e9, hPercent: Infinity } });
out.shade = [C.shade('#804020', 0.5), C.shade('#804020', 2), C.shade('none', 0.5)];

// -- the data of a linked table
const cell = (row, col, text, extra = {}) => ({ key: `k${row}.${col}`, row, col, rowSpan: 1, colSpan: 1, paragraphs: [{ items: text ? [{ t: text }] : [] }], ...extra });
const table = (rows, shift = 0) => ({ kind: 'table', rows: rows.length, cols: rows[0].length, lists: rows.flatMap((r, y) => r.map((t, x) => cell(y, x, t))) });
const t = table([['', '서울', '부산'], ['1월', '1,234', '45%'], ['2월', 'abc', '₩3,000원'], ['', '(5)', '']]);
const link = { table: 1, r0: 0, c0: 0, r1: 3, c1: 2, byRow: false };
out.data = L.linkData(t, link);
out.byRow = L.linkData(t, { ...link, byRow: true });
out.beyond = L.linkData(t, { ...link, r1: 999, c1: 999 }).categories.length;
out.small = L.linkData(t, { ...link, r1: 0 });
const merged = table([['', 'A', 'B'], ['x', '1', '2']]);
merged.lists = merged.lists.filter(c => !(c.row === 1 && c.col === 2));
merged.lists.find(c => c.row === 1 && c.col === 1).colSpan = 2;
out.merged = L.linkData(merged, { table: 1, r0: 0, c0: 0, r1: 1, c1: 2, byRow: false }).series.map(s => s.values);
const chart = specs.styled;
const applied = L.applyData(chart, { categories: ['가', '나'], series: [{ name: '계열 2', values: [1, 2] }, { name: '새것', values: [3, null] }] });
out.applied = { series: applied.series.map(s => [s.name, s.color, s.values]), categories: applied.categories, same: chart.series.length };
out.pie = L.applyData({ ...chart, type: 'pie' }, { categories: ['a'], series: [{ name: 'x', values: [1] }, { name: 'y', values: [2] }] }).series.length;
out.stock = L.applyData({ ...chart, type: 'stock' }, { categories: ['a'], series: [{ name: 'x', values: [1] }] }) .series.length;
const xy = L.applyData({ ...chart, type: 'bubble' }, { categories: ['1,000', 'b'], series: [{ name: 'x', values: [-4, null] }] });
out.xy = [xy.categories, xy.series[0].sizes];
// rows added and removed inside and at the edges of the block
const keyed = list => ({ rows: list.length, cols: 2, lists: list.flatMap((k, y) => [0, 1].map(x => ({ key: `${k}.${x}`, row: y, col: x, rowSpan: 1, colSpan: 1 }))) });
const before = keyed(['h', 'a', 'b', 'c', 'z']);
const whole = { r0: 0, c0: 0, r1: 4, c1: 1 };
const part = { r0: 1, c0: 0, r1: 3, c1: 1 };
out.follow = [
  L.followBlock(before, keyed(['h', 'a', 'n', 'b', 'c', 'z']), whole).r1, // inserted inside
  L.followBlock(before, keyed(['h', 'a', 'b', 'c', 'z', 'n']), whole).r1, // appended at the table's end
  L.followBlock(before, keyed(['h', 'a', 'c', 'z']), whole).r1, // removed
  L.followBlock(before, keyed(['n', 'h', 'a', 'b', 'c', 'z']), part), // inserted above a block
  L.followBlock(before, keyed(['h', 'a', 'b', 'c', 'n', 'z']), part), // inserted right below a block: not part of it
  L.followBlock(before, keyed(['q', 'r']), part), // nothing of the block is left: as it was
];
const used = new Set([1, 2, 3]);
out.newId = L.newTableId(used) > 3;
console.log(JSON.stringify(out));
