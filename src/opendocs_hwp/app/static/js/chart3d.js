// 3-D charts as SVG (입체 차트): columns and bars (boxes, cylinders, cones, pyramids), line ribbons, areas, a tilted pie and
// a surface, projected from the chart's view (c:view3D). No DOM (tests/chart_check.mjs runs it with node); only paths, lines
// and text, so the screen, the print pages and the PDF are the same drawing. chartsvg.js draws the title and the legend and
// calls chart3dSvg for the rest.
//
// The scene is a box: x to the right, y up, z away from the viewer. A point is turned (rotY, then rotX) and seen in
// perspective, or, with right angle axes (rAngAx), the front stays flat and the depth goes up and to the side.

import { valueScale, formatNumber, fmt, tw, seriesColor, pointColor, labelText, esc, PALETTE, AXIS_GREY } from './chartsvg.js';

const r1 = v => Math.round(v * 10) / 10;
const rad = d => (d * Math.PI) / 180;
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const finite = (v, fallback) => (typeof v === 'number' && Number.isFinite(v) ? v : fallback);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);

export const VIEW_DEFAULTS = {
  col: { rotX: 15, rotY: 20, rAngAx: true, perspective: 30, depthPercent: 100, hPercent: null },
  pie: { rotX: 30, rotY: 0, rAngAx: false, perspective: 30, depthPercent: 100, hPercent: null },
  surface: { rotX: 15, rotY: 20, rAngAx: false, perspective: 30, depthPercent: 100, hPercent: null },
};
export const defaultView = kind => ({ ...(VIEW_DEFAULTS[kind] || VIEW_DEFAULTS.col) });

// The view of a chart with every value in range (a damaged or odd one gets the default).
export function viewOf(chart) {
  const d = defaultView(chart.type);
  const v = chart.view3d || {};
  return {
    rotX: clamp(finite(v.rotX, d.rotX), -90, 90),
    rotY: clamp(finite(v.rotY, d.rotY), -360, 360),
    rAngAx: typeof v.rAngAx === 'boolean' ? v.rAngAx : d.rAngAx,
    perspective: clamp(finite(v.perspective, d.perspective), 0, 240),
    depthPercent: clamp(finite(v.depthPercent, d.depthPercent), 20, 2000),
    hPercent: typeof v.hPercent === 'number' && Number.isFinite(v.hPercent) ? clamp(v.hPercent, 5, 500) : null,
  };
}

// `color` darker (f < 1) or lighter (f > 1).
export function shade(color, f) {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(color || '');
  if (!m) return color;
  const part = h => {
    const c = parseInt(h, 16);
    return Math.round(clamp(f <= 1 ? c * f : c + (255 - c) * (f - 1), 0, 255)).toString(16).padStart(2, '0');
  };
  return `#${part(m[1])}${part(m[2])}${part(m[3])}`;
}

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];

// The view of a box W x H x D: {project(p) -> [X, Y] (screen, y down), eye (a point in scene coordinates)}.
export function projector(view, W, H, D) {
  const c = [W / 2, H / 2, D / 2];
  if (view.rAngAx) {
    let ry = ((view.rotY % 360) + 540) % 360 - 180;
    ry = clamp(ry, -90, 90);
    const kx = Math.sin(rad(ry));
    const ky = Math.sin(rad(view.rotX));
    return { project: p => [p[0] + p[2] * kx, -(p[1] + p[2] * ky)], eye: [c[0] + kx * 1e9, c[1] + ky * 1e9, c[2] - 1e9], kx, ky };
  }
  const ry = rad(view.rotY);
  const rx = rad(view.rotX);
  const half = Math.hypot(W, H, D) / 2 || 1;
  const fov = Math.min(view.perspective / 2, 120);
  const dist = fov >= 1 ? Math.max(half / Math.tan(rad(fov) / 2), half * 1.2) : 1e9;
  const project = p => {
    const [x, y, z] = sub(p, c);
    const X = x * Math.cos(ry) + z * Math.sin(ry);
    const z1 = -x * Math.sin(ry) + z * Math.cos(ry);
    const Y = y * Math.cos(rx) + z1 * Math.sin(rx);
    const Z = -y * Math.sin(rx) + z1 * Math.cos(rx);
    const f = fov >= 1 ? dist / (dist + Z) : 1;
    return [X * f, -Y * f];
  };
  // the camera (0, 0, -dist) turned back into scene coordinates
  const ey = dist * Math.sin(rx);
  const ez1 = -dist * Math.cos(rx);
  return { project, eye: [c[0] - ez1 * Math.sin(ry), c[1] + ey, c[2] + ez1 * Math.cos(ry)], kx: Math.sin(ry), ky: Math.sin(rx) };
}

// The projector scaled and moved so that the box fills the rectangle (x, y, w, h).
function fitted(view, W, H, D, x, y, w, h) {
  const p = projector(view, W, H, D);
  const corners = [];
  for (const a of [0, W]) for (const b of [0, H]) for (const c of [0, D]) corners.push(p.project([a, b, c]));
  const xs = corners.map(q => q[0]);
  const ys = corners.map(q => q[1]);
  const bw = Math.max(...xs) - Math.min(...xs) || 1;
  const bh = Math.max(...ys) - Math.min(...ys) || 1;
  const s = Math.min(w / bw, h / bh);
  const ox = x + (w - bw * s) / 2 - Math.min(...xs) * s;
  const oy = y + (h - bh * s) / 2 - Math.min(...ys) * s;
  const P = q => { const [X, Y] = p.project(q); return [ox + X * s, oy + Y * s]; };
  P.eye = p.eye;
  P.kx = p.kx;
  P.ky = p.ky;
  P.scale = s;
  return P;
}

const faces = (P, pts, normal) => dot(normal, sub(P.eye, pts[0])) > 0;
const pathOf = (P, pts) => `M${pts.map(p => P(p).map(r1).join(' ')).join('L')}Z`;
const poly = (P, pts, fill, stroke = null, width = 10, extra = '') => `<path d="${pathOf(P, pts)}" fill="${fill}"${stroke ? ` stroke="${stroke}" stroke-width="${r1(width)}" stroke-linejoin="round"` : ''}${extra}/>`;
const line = (P, a, b, color, width = 60) => {
  const p = P(a);
  const q = P(b);
  return `<line x1="${r1(p[0])}" y1="${r1(p[1])}" x2="${r1(q[0])}" y2="${r1(q[1])}" stroke="${color}" stroke-width="${width}"/>`;
};

// How bright the faces of a solid are [관찰: 한글 뷰어]: the front plain, the top darker, the sides darker still.
const FRONT = 1;
const TOP = 0.7;
const SIDE = 0.49;

// The six faces of the box [x0,x1] x [y0,y1] x [z0,z1] with their outward normals; `light` is the shade of each.
function boxFaces(x0, x1, y0, y1, z0, z1) {
  return [
    { pts: [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0]], n: [0, 0, -1], light: FRONT, name: 'front' },
    { pts: [[x1, y0, z1], [x0, y0, z1], [x0, y1, z1], [x1, y1, z1]], n: [0, 0, 1], light: 0.9, name: 'back' },
    { pts: [[x0, y1, z0], [x1, y1, z0], [x1, y1, z1], [x0, y1, z1]], n: [0, 1, 0], light: TOP, name: 'top' },
    { pts: [[x0, y0, z1], [x1, y0, z1], [x1, y0, z0], [x0, y0, z0]], n: [0, -1, 0], light: SIDE, name: 'bottom' },
    { pts: [[x1, y0, z0], [x1, y0, z1], [x1, y1, z1], [x1, y1, z0]], n: [1, 0, 0], light: SIDE, name: 'right' },
    { pts: [[x0, y0, z1], [x0, y0, z0], [x0, y1, z0], [x0, y1, z1]], n: [-1, 0, 0], light: SIDE, name: 'left' },
  ];
}

// Painting order of solids that do not overlap (each {c: [x, y, z]}): the ones farther from the eye along z first, then
// along x, then along y.
function farFirst(P, list) {
  const d = (o, k) => Math.abs(o.c[k] - P.eye[k]);
  return list.sort((a, b) => d(b, 2) - d(a, 2) || d(b, 0) - d(a, 0) || d(b, 1) - d(a, 1));
}

// A column or bar: its cross section spans `cat` (lo, hi) and z, its length runs along the value from `from` to `to`.
// `axis` is 1 (columns) or 0 (horizontal bars). `scaleFrom` / `scaleTo` narrow the ends (cones and pyramids).
function solid(P, { axis, cat, val, z, shape, scaleFrom = 1, scaleTo = 1, fill, stroke, width }) {
  const catAxis = 1 - axis;
  const at = (c, v, zz) => { const p = [0, 0, zz]; p[axis] = v; p[catAxis] = c; return p; };
  const paint = f => (fill === 'none' ? 'none' : shade(fill, f));
  let s = '';
  if (shape === 'box') {
    const lo = Math.min(val[0], val[1]);
    const hi = Math.max(val[0], val[1]);
    const xyz = axis === 1 ? [cat[0], cat[1], lo, hi, z[0], z[1]] : [lo, hi, cat[0], cat[1], z[0], z[1]];
    for (const f of boxFaces(...xyz)) if (faces(P, f.pts, f.n)) s += poly(P, f.pts, paint(f.light), stroke || (fill === 'none' ? '#888' : fill), stroke ? width : 40);
    return s;
  }
  const round = shape === 'cylinder' || shape.startsWith('cone');
  const n = round ? 24 : 4;
  const cc = (cat[0] + cat[1]) / 2;
  const cz = (z[0] + z[1]) / 2;
  const rc = (cat[1] - cat[0]) / 2 * (round ? 1 : Math.SQRT2);
  const rz = (z[1] - z[0]) / 2 * (round ? 1 : Math.SQRT2);
  const ang = k => (round ? 0 : Math.PI / 4) + (k / n) * Math.PI * 2;
  const ring = (v, k) => Array.from({ length: n }, (_, i) => at(cc + rc * k * Math.cos(ang(i)), v, cz + rz * k * Math.sin(ang(i))));
  const a = ring(val[0], scaleFrom);
  const b = ring(val[1], scaleTo);
  const up = val[1] >= val[0] ? 1 : -1;
  // a cap, when the eye is on its outer side
  const cap = (pts, sign, light) => {
    const nv = [0, 0, 0];
    nv[axis] = sign;
    return faces(P, pts, nv) ? poly(P, pts, paint(light), stroke, width) : '';
  };
  const endLight = axis === 1 ? TOP : SIDE;
  if (scaleFrom > 0) s += cap(a, -up, SIDE);
  for (let i = 0; i < n; i++) {
    const j = (i + 1) % n;
    const mid = (ang(i) + ang(i) + (Math.PI * 2) / n) / 2;
    const radial = at(Math.cos(mid) / (rc || 1), 0, Math.sin(mid) / (rz || 1));
    radial[axis] = 0;
    const quad = [a[i], a[j], b[j], b[i]];
    let nv = cross(sub(a[j], a[i]), sub(scaleTo > 0 ? b[i] : b[0], a[i]));
    if (scaleFrom === 0) nv = cross(sub(b[j], b[i]), sub(a[i], b[i]));
    if (dot(nv, radial) < 0) nv = nv.map(v => -v);
    if (dot(nv, sub(P.eye, scaleFrom === 0 ? b[i] : a[i])) <= 0) continue;
    const len = Math.hypot(...radial) || 1;
    const facing = -radial[2] / len; // 1 toward the front
    const sideways = radial[catAxis] / len;
    const f = paint(clamp(0.6 + 0.4 * facing - (axis === 1 ? 0.2 : -0.1) * sideways, SIDE, FRONT));
    s += poly(P, quad, f, stroke || (round ? f : null), stroke ? width : 8);
  }
  if (scaleTo > 0) s += cap(b, up, endLight);
  return s;
}

// The value labels, gridlines and axes of the walls of a cartesian 3-D chart.
function valueAxisCode(valAx, percent) {
  return valAx.numFmt && valAx.numFmt !== 'General' ? valAx.numFmt : percent ? '0%' : null;
}

// The values of the series as drawn: {sc, percent, stacked, segments[k][i] = [from, to] or null}.
function stackValues(chart, valAx) {
  const n = chart.categories.length;
  const percent = chart.grouping === 'percent';
  const stacked = chart.grouping === 'stacked' || percent;
  const totals = Array(n).fill(0);
  if (stacked) for (const sr of chart.series) sr.values.forEach((v, i) => { if (i < n) totals[i] += Math.abs(num(v) || 0); });
  const acc = Array.from({ length: n }, () => ({ pos: 0, neg: 0 }));
  let lo = Infinity;
  let hi = -Infinity;
  const segments = chart.series.map(sr => Array.from({ length: n }, (_, i) => {
    const v = num(sr.values[i]);
    if (v === null) return null;
    let from = 0;
    let to = v;
    if (stacked) {
      const x = percent ? (totals[i] ? v / totals[i] : 0) : v;
      const side = x >= 0 ? 'pos' : 'neg';
      from = acc[i][side];
      to = from + x;
      acc[i][side] = to;
    }
    lo = Math.min(lo, from, to);
    hi = Math.max(hi, from, to);
    return [from, to, v];
  }));
  if (!Number.isFinite(lo)) { lo = 0; hi = 1; }
  const sc = valueScale(lo, hi, valAx, { zero: true, want: 5 });
  return { sc, percent, stacked, segments, totals };
}

const AX = { min: null, max: null, major: null, minor: null, numFmt: null, reverse: false, log: false, gridMajor: false, gridMinor: false,
  line: true, hidden: false, majorTick: 'out', minorTick: 'none', labelPos: 'nextTo', size: null };

const shows = ax => !ax.hidden && ax.labelPos !== 'none';

// Columns, bars, lines and areas in a box with floor and walls.
function cartesian3d(ctx, x0, y0, x1, y1) {
  const { chart, text, font } = ctx;
  const view = viewOf(chart);
  const kind = chart.type;
  const n = chart.categories.length;
  const m = chart.series.length;
  if (!n || !m) return '';
  const horizontal = kind === 'bar';
  const catAx = { ...AX, ...(chart.axes.cat || {}) };
  const valAx = { ...AX, gridMajor: true, ...(chart.axes.val || {}) };
  if (!chart.axes.val) valAx.gridMajor = true;
  const bars = kind === 'col' || kind === 'bar';
  const data = stackValues(chart, valAx);
  const { sc, percent, stacked } = data;
  const rows = kind === 'line' || (kind === 'area' && !stacked) || (bars && chart.grouping === 'standard') ? m : 1;
  const code = valueAxisCode(valAx, percent);
  const fs = ax => (ax.size || 9) * 100;
  const valLabels = shows(valAx) ? sc.ticks.map(v => formatNumber(v, code)) : [];
  const catLabels = shows(catAx) ? chart.categories : [];
  const widest = (list, size) => Math.max(0, ...list.map(t => tw(t, size)));
  const serNames = rows > 1 ? chart.series.map(sr => sr.name) : [];
  const xt = chart.xTitle ? 1500 : 0;
  const yt = chart.yTitle ? 1500 : 0;
  const left = yt + (horizontal ? widest(catLabels, fs(catAx)) : widest(valLabels, fs(valAx))) + 300;
  const right = serNames.length ? Math.min((x1 - x0) * 0.2, widest(serNames, 900) + 300) : 300;
  const bottom = xt + fs(horizontal ? valAx : catAx) * 1.5 + 100;
  const box = [x0 + left, y0 + 300, x1 - x0 - left - right, y1 - y0 - 300 - bottom];
  const [bx, by, aw, ah] = box;
  if (aw < 500 || ah < 500) return '';
  // -- the size of the scene
  const nbars = bars && !stacked && rows === 1 ? m : 1;
  const gapW = finite(chart.gapWidth, 150) / 100;
  const gapD = finite(chart.gapDepth, 150) / 100;
  const dp = view.depthPercent / 100;
  const unit = 1 / (n * (nbars + gapW)); // the width of one bar, as a part of the category axis
  const rowDepth = bars ? unit * (1 + gapD) * dp : (0.8 / n) * dp;
  const cD = Math.min(1.5, rows * rowDepth); // the depth as a part of the category axis
  const along = horizontal ? ah : aw;
  const hw = view.hPercent !== null ? view.hPercent / 100 : ah / aw;
  let W;
  let H;
  let D;
  if (view.rAngAx) {
    const p = projector(view, 1, 1, 1);
    const kx = Math.abs(p.kx);
    const ky = Math.abs(p.ky);
    const L = along / (1 + cD * (horizontal ? ky : kx));
    D = cD * L;
    W = horizontal ? Math.max(aw - D * kx, aw * 0.2) : L;
    H = horizontal ? L : Math.max(ah - D * ky, ah * 0.2);
  } else {
    W = 1000;
    H = 1000 * hw;
    D = cD * (horizontal ? H : W);
  }
  const P = fitted(view, W, H, D, bx, by, aw, ah);
  const len = horizontal ? H : W; // the category axis
  const vlen = horizontal ? W : H; // the value axis
  const rowD = D / rows;
  const axis = horizontal ? 0 : 1;
  const catAxisNo = 1 - axis;
  const at = (c, v, z) => { const p = [0, 0, z]; p[axis] = v; p[catAxisNo] = c; return p; };
  const vpos = v => sc.pos(v) * vlen;
  const cpos = t => (catAx.reverse ? 1 - t : t) * len; // t: 0..1 along the category axis
  const zero = vpos(Math.max(sc.min, Math.min(0, sc.max)));
  // -- walls: the faces of the box that are behind the data as the eye sees them
  const nearZ = P.eye[2] < D / 2 ? 0 : D;
  const farZ = D - nearZ;
  const nearX = P.eye[0] > W / 2 ? W : 0;
  const farX = W - nearX;
  const floorY = P.eye[1] > 0 ? 0 : H;
  const pa = chart.plotArea;
  const wall = pa.fill && pa.fill !== 'none' ? pa.fill : null; // (한글 fills neither walls nor floor on its own) [관찰]
  const edge = pa.line && pa.line !== 'none' ? pa.line : null;
  let s = '<g data-part="walls">';
  s += poly(P, [[0, 0, farZ], [W, 0, farZ], [W, H, farZ], [0, H, farZ]], wall || 'none', edge);
  s += poly(P, [[farX, 0, 0], [farX, 0, D], [farX, H, D], [farX, H, 0]], wall ? shade(wall, 0.94) : 'none', edge);
  s += poly(P, [[0, floorY, 0], [W, floorY, 0], [W, floorY, D], [0, floorY, D]], wall ? shade(wall, 0.88) : 'none', edge || AXIS_GREY, 60);
  s += '</g><g data-part="grid">';
  const gridAt = (v, color) => {
    const p = vpos(v);
    if (horizontal) return line(P, [p, 0, farZ], [p, H, farZ], color) + line(P, [p, floorY, 0], [p, floorY, D], color);
    return line(P, [0, p, farZ], [W, p, farZ], color) + line(P, [farX, p, 0], [farX, p, D], color);
  };
  if (valAx.gridMinor) for (const v of sc.minor) s += gridAt(v, '#ececec');
  if (valAx.gridMajor) for (const v of sc.ticks) s += gridAt(v, AXIS_GREY);
  if (catAx.gridMajor) for (let i = 0; i <= n; i++) {
    const c = cpos(i / n);
    s += horizontal ? line(P, [0, c, farZ], [W, c, farZ], AXIS_GREY) + line(P, [farX, c, 0], [farX, c, D], AXIS_GREY)
      : line(P, [c, 0, farZ], [c, H, farZ], AXIS_GREY) + line(P, [c, floorY, 0], [c, floorY, D], AXIS_GREY);
  }
  s += '</g>';
  // -- the data
  let labels = '';
  const label = (sr, i, v, p, dy = -150) => {
    if (!chart.labels) return '';
    const t = labelText(chart, sr, i, v, data.totals[i] || 0);
    if (!t) return '';
    const q = P(p);
    return text(t, q[0], q[1] + dy, 900, 'middle', '#222');
  };
  s += '<g data-part="series">';
  if (bars) {
    const u = len * unit;
    const group = u * nbars;
    const depth = rowD / (1 + gapD);
    const items = [];
    chart.series.forEach((sr, k) => {
      const row = rows > 1 ? k : 0;
      const j = nbars > 1 ? k : 0;
      data.segments[k].forEach((seg, i) => {
        if (!seg) return;
        const start = (i / n) * len + (len / n - group) / 2 + j * u;
        const cat = catAx.reverse ? [len - start - u, len - start] : [start, start + u];
        const z = [row * rowD + (rowD - depth) / 2, row * rowD + (rowD + depth) / 2];
        const from = stacked ? vpos(seg[0]) : zero;
        const to = vpos(seg[1]);
        const shape = sr.shape || chart.shape || 'box';
        let scaleFrom = 1;
        let scaleTo = 1;
        if (shape === 'cone' || shape === 'pyramid') scaleTo = 0;
        else if (shape.endsWith('ToMax')) {
          const total = (seg[1] >= 0 ? sc.max : sc.min) - 0 || 1;
          scaleFrom = stacked ? clamp(1 - seg[0] / total, 0, 1) : 1;
          scaleTo = clamp(1 - seg[1] / total, 0, 1);
        }
        const fill = sr.pointColors?.[i] || (sr.color === 'none' ? 'none' : seriesColor(chart, k));
        const stroke = sr.line && sr.line !== 'none' ? sr.line : null;
        const c = at((cat[0] + cat[1]) / 2, (from + to) / 2, (z[0] + z[1]) / 2);
        items.push({ c, svg: () => solid(P, { axis, cat, val: [from, to], z, shape, scaleFrom, scaleTo, fill, stroke, width: (sr.lineWidth || 0.75) * 100 }) });
        const mid = at((cat[0] + cat[1]) / 2, stacked ? (from + to) / 2 : to, z[0]);
        labels += label(sr, i, seg[2], mid, stacked || horizontal ? 300 : -150);
      });
    });
    s += farFirst(P, items).map(o => o.svg()).join('');
  } else {
    const xOf = i => (kind === 'area' ? cpos(n > 1 ? i / (n - 1) : 0.5) : cpos((i + 0.5) / n));
    const depth = kind === 'area' && !stacked ? rowD / (1 + Math.min(gapD, 1) * 0.5) : rows > 1 ? rowD / (1 + gapD * 0.6) : rowD * 0.8;
    const order = chart.series.map((_, k) => k);
    if (rows > 1) order.sort((a, b) => Math.abs((b + 0.5) * rowD - P.eye[2]) - Math.abs((a + 0.5) * rowD - P.eye[2]));
    for (const k of order) {
      const sr = chart.series[k];
      const row = rows > 1 ? k : 0;
      const z0 = row * rowD + (rowD - depth) / 2;
      const z1 = z0 + depth;
      const color = seriesColor(chart, k);
      const paint = f => (sr.color === 'none' ? 'none' : shade(color, f));
      const stroke = sr.line && sr.line !== 'none' ? sr.line : color;
      // a sheet from point a to point b (in [x, y]), seen from above or below
      const ribbon = (a, b) => {
        const pts = [[a[0], a[1], z0], [b[0], b[1], z0], [b[0], b[1], z1], [a[0], a[1], z1]];
        let nv = cross(sub(pts[1], pts[0]), sub(pts[3], pts[0]));
        if (nv[1] < 0) nv = nv.map(v => -v);
        const above = dot(nv, sub(P.eye, pts[0])) > 0;
        const tilt = Math.abs(nv[1]) / (Math.hypot(...nv) || 1);
        return { above, svg: poly(P, pts, paint(above ? TOP : SIDE + 0.1 * tilt), stroke, 40) };
      };
      const nearer = (a, b) => Math.abs((b[0][0] + b[1][0]) / 2 - P.eye[0]) - Math.abs((a[0][0] + a[1][0]) / 2 - P.eye[0]);
      if (kind === 'line') {
        const runs = [[]];
        data.segments[k].forEach((seg, i) => {
          if (!seg) { runs.push([]); return; }
          runs[runs.length - 1].push([xOf(i), vpos(seg[1]), i, seg[2]]);
        });
        const segs = [];
        for (const run of runs) {
          if (run.length === 1) segs.push([[run[0][0] - len / n / 6, run[0][1]], [run[0][0] + len / n / 6, run[0][1]]]);
          for (let i = 0; i + 1 < run.length; i++) segs.push([run[i], run[i + 1]]);
          for (const q of run) labels += label(sr, q[2], q[3], [q[0], q[1], z0]);
        }
        s += segs.sort(nearer).map(([a, b]) => ribbon(a, b).svg).join('');
      } else {
        const tops = [];
        const bases = [];
        for (let i = 0; i < n; i++) {
          const seg = data.segments[k][i];
          // (a gap counts as zero: an area has no hole)
          const before = stacked ? data.segments.slice(0, k).map(r => r[i]).filter(Boolean).pop()?.[1] ?? 0 : 0;
          tops.push([xOf(i), seg ? vpos(seg[1]) : vpos(before)]);
          bases.push([xOf(i), stacked ? vpos(seg ? seg[0] : before) : zero]);
        }
        if (n === 1) { // one category: a slab as wide as a column
          const half = len / 5;
          tops.splice(0, 1, [tops[0][0] - half, tops[0][1]], [tops[0][0] + half, tops[0][1]]);
          bases.splice(0, 1, [bases[0][0] - half, bases[0][1]], [bases[0][0] + half, bases[0][1]]);
        }
        const segs = [];
        for (let i = 0; i + 1 < tops.length; i++) segs.push([tops[i], tops[i + 1]]);
        s += segs.sort(nearer).map(([a, b]) => ribbon(a, b)).filter(r => r.above === P.eye[1] > 0).map(r => r.svg).join('');
        for (const [i, sign] of [[0, -1], [tops.length - 1, 1]]) {
          const e = i === 0 ? tops[0][0] <= tops[tops.length - 1][0] : tops[0][0] > tops[tops.length - 1][0];
          const nv = [i === 0 ? (e ? -1 : 1) : (e ? -sign : sign), 0, 0];
          const pts = [[bases[i][0], bases[i][1], z0], [bases[i][0], bases[i][1], z1], [tops[i][0], tops[i][1], z1], [tops[i][0], tops[i][1], z0]];
          if (faces(P, pts, nv)) s += poly(P, pts, paint(SIDE), stroke, 40);
        }
        const front = nearZ === 0 ? z0 : z1;
        s += poly(P, [...tops, ...bases.slice().reverse()].map(([x, y]) => [x, y, front]), paint(FRONT), stroke, 40);
        data.segments[k].forEach((seg, i) => { if (seg) labels += label(sr, i, seg[2], [xOf(i), vpos(seg[1]), front], stacked ? 450 : -150); });
      }
    }
  }
  s += `</g><g data-part="labels">${labels}</g>`;
  // -- axes and their labels
  s += '<g data-part="axes">';
  const axisColor = AXIS_GREY;
  const tickText = (t, p, dx, dy, size, anchor) => { const q = P(p); return text(t, q[0] + dx, q[1] + dy, size, anchor, '#333', 'data-part="tick-label"'); };
  const sideOfFar = farX === 0 ? -1 : 1; // the labels of the upright axis go outward from the side wall
  if (!valAx.hidden) {
    if (horizontal) {
      if (valAx.line) s += line(P, [0, floorY, nearZ], [W, floorY, nearZ], axisColor, 75);
      if (valAx.labelPos !== 'none') for (const v of sc.ticks) s += tickText(formatNumber(v, code), [vpos(v), 0, nearZ], 0, fs(valAx) * 1.25, fs(valAx), 'middle');
    } else {
      if (valAx.line) s += line(P, [farX, 0, nearZ], [farX, H, nearZ], axisColor, 75);
      if (valAx.labelPos !== 'none') for (const v of sc.ticks) s += tickText(formatNumber(v, code), [farX, vpos(v), nearZ], sideOfFar * 150, fs(valAx) * 0.33, fs(valAx), sideOfFar < 0 ? 'end' : 'start');
    }
  }
  if (!catAx.hidden) {
    const names = chart.categories;
    const pos = i => (kind === 'area' ? (n > 1 ? cpos(i / (n - 1)) : cpos(0.5)) : cpos((i + 0.5) / n));
    if (horizontal) {
      const base = farX;
      if (catAx.line) s += line(P, [zero, floorY, nearZ], [zero, H, nearZ], axisColor, 75);
      const every = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(ah / (fs(catAx) * 1.4)))));
      if (catAx.labelPos !== 'none') names.forEach((c, i) => { if (!(i % every)) s += tickText(c, [base, pos(i), nearZ], sideOfFar * 150, fs(catAx) * 0.33, fs(catAx), sideOfFar < 0 ? 'end' : 'start'); });
    } else {
      if (catAx.line) s += line(P, [0, floorY, nearZ], [W, floorY, nearZ], axisColor, 75);
      const every = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(aw / (widest(names, fs(catAx)) + 300)))));
      if (catAx.labelPos !== 'none') names.forEach((c, i) => { if (!(i % every)) s += tickText(c, [pos(i), 0, nearZ], 0, fs(catAx) * 1.25, fs(catAx), 'middle'); });
    }
  }
  if (serNames.length) {
    const out = nearX === 0 ? -1 : 1;
    serNames.forEach((name, k) => { s += tickText(name, [nearX, floorY, (k + 0.5) * rowD], out * 150, 600, 900, out < 0 ? 'end' : 'start'); });
  }
  if (chart.xTitle) s += text(chart.xTitle, bx + aw / 2, y1 - 300, 1000, 'middle', '#000', 'data-part="axis-title"');
  if (chart.yTitle) s += `<text transform="translate(${r1(x0 + 700)} ${r1(by + ah / 2)}) rotate(-90)" text-anchor="middle" ${font(1000, 'fill="#000" data-part="axis-title"')}>${esc(chart.yTitle)}</text>`;
  return s + '</g>';
}

// ---------------------------------------------------------------- pie --

function pie3d(ctx, x0, y0, x1, y1) {
  const { chart, text } = ctx;
  const view = viewOf(chart);
  const sr = chart.series[0] || { values: [] };
  const values = (sr.values || []).map(v => (num(v) !== null && v > 0 ? v : 0));
  const total = values.reduce((a, b) => a + b, 0);
  if (!total) return '';
  const tilt = rad(clamp(view.rotX, 10, 90));
  const sq = Math.sin(tilt); // the disc seen from above the edge: an ellipse this much as high as wide
  const th = Math.min(0.6, 0.22 * (view.hPercent !== null ? view.hPercent / 100 : 1) * (view.depthPercent / 100)) * Math.cos(tilt);
  const explode = Math.max(0, finite(sr.explosion, 0)) / 100;
  const room = chart.labels && chart.labelOpts.pos === 'outEnd' ? 1500 : 300;
  const R = Math.max(0, Math.min((x1 - x0) / 2 - room, (y1 - y0 - room * 2) / (2 * sq + th))) / (1 + explode);
  if (R <= 0) return '';
  const T = R * th;
  const cx = (x0 + x1) / 2;
  const cy = (y0 + y1) / 2 - T / 2;
  const start = rad((((view.rotY % 360) + 360) % 360) - 90);
  const slices = [];
  let a = start;
  values.forEach((v, i) => {
    if (!v) return;
    const b = a + (v / total) * Math.PI * 2;
    const mid = (a + b) / 2;
    slices.push({ a, b, mid, v, i, ox: explode * R * Math.cos(mid), oy: explode * R * Math.sin(mid) * sq });
    a = b;
  });
  const pt = (s, ang, dy = 0, r = R) => `${r1(cx + s.ox + r * Math.cos(ang))} ${r1(cy + s.oy + r * Math.sin(ang) * sq + dy)}`;
  const color = s => pointColor(chart, sr, s.i);
  const border = sr.line && sr.line !== 'none' ? ` stroke="${sr.line}" stroke-width="${r1((sr.lineWidth || 0.75) * 100)}"` : ' stroke="#fff" stroke-width="15"';
  const arc = (s, from, to, dy, sweep) => `A${r1(R)} ${r1(R * sq)} 0 ${Math.abs(to - from) > Math.PI ? 1 : 0} ${sweep} ${pt(s, to, dy)}`;
  // the parts of a slice's rim that face the viewer: its angles with sin > 0
  const front = s => {
    const out = [];
    const turn = Math.PI * 2;
    for (let k = Math.floor(s.a / turn) - 1; k * turn <= s.b; k++) {
      const lo = Math.max(s.a, k * turn);
      const hi = Math.min(s.b, k * turn + Math.PI);
      if (hi - lo > 1e-6) out.push([lo, hi]);
    }
    return out;
  };
  const wall = s => front(s).map(([lo, hi]) => `<path data-side="rim" d="M${pt(s, lo)}${arc(s, lo, hi, 0, 1)}L${pt(s, hi, T)}${arc(s, hi, lo, T, 0)}Z" fill="${shade(color(s), 0.55)}"${border}/>`).join('');
  const cut = (s, ang) => `<path data-side="cut" d="M${pt(s, ang, 0, 0)}L${pt(s, ang)}L${pt(s, ang, T)}L${pt(s, ang, T, 0)}Z" fill="${shade(color(s), SIDE)}"${border}/>`;
  const cuts = s => (s.b - s.a >= Math.PI * 2 - 1e-6 ? '' : (Math.cos(s.a) < 0 ? cut(s, s.a) : '') + (Math.cos(s.b) > 0 ? cut(s, s.b) : ''));
  const top = s => (s.b - s.a >= Math.PI * 2 - 1e-6
    ? `<path d="M${pt(s, 0)}A${r1(R)} ${r1(R * sq)} 0 1 1 ${pt(s, Math.PI)}A${r1(R)} ${r1(R * sq)} 0 1 1 ${pt(s, 0)}Z" fill="${color(s)}"${border}/>`
    : `<path d="M${pt(s, s.a, 0, 0)}L${pt(s, s.a)}${arc(s, s.a, s.b, 0, 1)}Z" fill="${color(s)}"${border}/>`);
  let out = ctx.frame(x0, y0, x1 - x0, y1 - y0) + '<g data-part="series">';
  if (explode > 0) out += slices.slice().sort((p, q) => Math.sin(p.mid) - Math.sin(q.mid)).map(s => cuts(s) + wall(s) + top(s)).join('');
  else out += slices.map(wall).join('') + slices.map(top).join('');
  out += '</g>';
  if (chart.labels) {
    out += '<g data-part="labels">';
    for (const s of slices) {
      const t = labelText(chart, sr, s.i, s.v, total);
      if (!t) continue;
      let pos = chart.labelOpts.pos || '';
      if (pos === 'bestFit') pos = s.b - s.a > 0.5 ? '' : 'outEnd';
      const k = pos === 'outEnd' ? 1.15 : pos === 'ctr' ? 0.6 : 0.82; // unset: near the edge
      const below = pos === 'outEnd' && Math.sin(s.mid) > 0 ? T : 0;
      out += text(t, cx + s.ox + R * k * Math.cos(s.mid), cy + s.oy + R * k * Math.sin(s.mid) * sq + below + 300, 900, 'middle', '#000');
    }
    out += '</g>';
  }
  return out;
}

// ---------------------------------------------------------------- surface --

// The part of a polygon of {p, v} where (v - limit) * sign >= 0.
function cutValues(poly3, limit, sign) {
  if (!Number.isFinite(limit)) return poly3;
  const out = [];
  poly3.forEach((a, i) => {
    const b = poly3[(i + 1) % poly3.length];
    const da = (a.v - limit) * sign;
    const db = (b.v - limit) * sign;
    if (da >= 0) out.push(a);
    if ((da > 0 && db < 0) || (da < 0 && db > 0)) {
      const t = da / (da - db);
      out.push({ v: limit, p: a.p.map((c, j) => c + (b.p[j] - c) * t) });
    }
  });
  return out;
}

// The value bands of a surface chart: [{from, to, color}] (the legend and the colours of the mesh).
export function surfaceBands(chart) {
  const all = chart.series.flatMap(sr => sr.values.filter(v => num(v) !== null));
  const valAx = { ...AX, ...(chart.axes?.val || {}) };
  const sc = valueScale(all.length ? all.reduce((a, b) => Math.min(a, b)) : 0, all.length ? all.reduce((a, b) => Math.max(a, b)) : 1, valAx, { zero: true, want: 5 });
  const out = [];
  for (let i = 0; i + 1 < sc.ticks.length && i < 50; i++) out.push({ from: sc.ticks[i], to: sc.ticks[i + 1], color: PALETTE[i % PALETTE.length] });
  if (!out.length) out.push({ from: sc.min, to: sc.max, color: PALETTE[0] });
  return out;
}
export const bandName = b => `${fmt(b.from)}-${fmt(b.to)}`;

function surface3d(ctx, x0, y0, x1, y1) {
  const { chart, text } = ctx;
  const view = viewOf(chart);
  const n = chart.categories.length;
  const m = chart.series.length;
  if (!n || !m) return '';
  const valAx = { ...AX, gridMajor: true, ...(chart.axes.val || {}) };
  const all = chart.series.flatMap(sr => sr.values.filter(v => num(v) !== null));
  const sc = valueScale(all.length ? all.reduce((a, b) => Math.min(a, b)) : 0, all.length ? all.reduce((a, b) => Math.max(a, b)) : 1, valAx, { zero: true, want: 5 });
  const bands = surfaceBands(chart);
  const box = [x0 + 1200, y0 + 300, x1 - x0 - 2400, y1 - y0 - 2000];
  if (box[2] < 500 || box[3] < 500) return '';
  const W = 1000;
  const H = 1000 * (view.hPercent !== null ? view.hPercent / 100 : box[3] / box[2]);
  const D = W * Math.min(1.5, 0.7 * view.depthPercent / 100);
  const P = fitted(view, W, H, D, ...box);
  const farZ = P.eye[2] < D / 2 ? D : 0;
  const farX = P.eye[0] > W / 2 ? 0 : W;
  const floorY = P.eye[1] > 0 ? 0 : H;
  let s = '<g data-part="walls">';
  s += poly(P, [[0, floorY, 0], [W, floorY, 0], [W, floorY, D], [0, floorY, D]], 'none', AXIS_GREY, 60);
  s += '</g><g data-part="grid">';
  if (valAx.gridMajor !== false) for (const v of sc.ticks) s += line(P, [0, sc.pos(v) * H, farZ], [W, sc.pos(v) * H, farZ], AXIS_GREY) + line(P, [farX, sc.pos(v) * H, 0], [farX, sc.pos(v) * H, D], AXIS_GREY);
  s += '</g><g data-part="series">';
  const nx = Math.max(n, 2);
  const nz = Math.max(m, 2);
  const at = (i, k) => {
    const v = num(chart.series[Math.min(k, m - 1)].values[Math.min(i, n - 1)]);
    return { p: [(i / (nx - 1)) * W, sc.pos(v === null ? sc.min : v) * H, (k / (nz - 1)) * D], v: v === null ? sc.min : v };
  };
  // each cell is two triangles, cut at the band limits: every piece has the colour of its values
  const pieces = [];
  const triangle = corners => {
    const lo = Math.min(...corners.map(q => q.v));
    const hi = Math.max(...corners.map(q => q.v));
    for (const [bi, b] of bands.entries()) {
      const from = bi === 0 ? -Infinity : b.from;
      const to = bi === bands.length - 1 ? Infinity : b.to;
      if (hi < from || lo > to || (lo !== hi && (hi <= from || lo >= to))) continue;
      const part = cutValues(cutValues(corners, from, 1), to, -1);
      if (part.length < 3) continue;
      const centre = [0, 1, 2].map(j => part.reduce((a, q) => a + q.p[j], 0) / part.length);
      pieces.push({ pts: part.map(q => q.p), color: b.color, dist: Math.hypot(...sub(centre, P.eye)) });
      if (lo === hi) return;
    }
  };
  // (a surface of very many cells takes every step-th one: the picture cannot show more)
  const step = Math.max(1, Math.ceil(Math.sqrt(((nx - 1) * (nz - 1)) / 1500)));
  for (let k = 0; k + 1 < nz; k += step) for (let i = 0; i + 1 < nx; i += step) {
    const i1 = Math.min(i + step, nx - 1);
    const k1 = Math.min(k + step, nz - 1);
    const c = [at(i, k), at(i1, k), at(i1, k1), at(i, k1)];
    triangle([c[0], c[1], c[2]]);
    triangle([c[0], c[2], c[3]]);
  }
  pieces.sort((a, b) => b.dist - a.dist);
  for (const q of pieces) s += poly(P, q.pts, q.color, shade(q.color, 0.8), 10);
  s += '</g><g data-part="axes">';
  const nearZ = D - farZ;
  const side = farX === 0 ? -1 : 1;
  const tickText = (t, p, dx, dy, anchor) => { const q = P(p); return text(t, q[0] + dx, q[1] + dy, 900, anchor, '#333', 'data-part="tick-label"'); };
  for (const v of sc.ticks) s += tickText(formatNumber(v, valAx.numFmt), [farX, sc.pos(v) * H, nearZ], side * 150, 300, side < 0 ? 'end' : 'start');
  const every = Math.max(1, Math.ceil(n / 8));
  chart.categories.forEach((c, i) => { if (!(i % every)) s += tickText(c, [(i / (nx - 1)) * W, 0, nearZ], 0, 1100, 'middle'); });
  const out = side < 0 ? 1 : -1;
  chart.series.forEach((sr, k) => { s += tickText(sr.name, [farX === 0 ? W : 0, floorY, (k / (nz - 1)) * D], out * 150, 600, out < 0 ? 'end' : 'start'); });
  return s + '</g>';
}

// The 3-D plot of a chart in the rectangle (x0, y0)-(x1, y1) of its box.
export function chart3dSvg(ctx, x0, y0, x1, y1) {
  const kind = ctx.chart.type;
  if (kind === 'pie' || kind === 'doughnut') return pie3d(ctx, x0, y0, x1, y1);
  if (kind === 'surface') return surface3d(ctx, x0, y0, x1, y1);
  return cartesian3d(ctx, x0, y0, x1, y1);
}
