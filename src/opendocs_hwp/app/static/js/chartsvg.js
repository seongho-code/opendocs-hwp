// Drawing a chart (차트) from its model as SVG, and the small pure helpers around it (number formats, scales, colour
// schemes). No DOM: tests/chart_check.mjs runs it with node. The model is described in opendocs_hwp/chart.py; 3-D charts
// are drawn by chart3d.js.
//
// Units: HWPUNIT, so 100 units = 1 pt. The chart is drawn in a w x h box with its origin at the top left.

import { chart3dSvg, surfaceBands, bandName } from './chart3d.js';

export const PALETTE = ['#4472c4', '#ed7d31', '#a5a5a5', '#ffc000', '#5b9bd5', '#70ad47', '#264478', '#9e480e', '#636363', '#997300'];
// The colour schemes of the 차트 모양 dialog (the same list is in opendocs_hwp/chart.py).
export const PALETTES = {
  기본: PALETTE,
  바다: ['#1b6ca8', '#3fa7d6', '#59cd90', '#fac05e', '#ee6352', '#5c4d7d', '#2a9d8f', '#e9c46a', '#8d99ae', '#355070'],
  숲: ['#2d6a4f', '#52b788', '#95d5b2', '#b08968', '#7f5539', '#d4a373', '#588157', '#a3b18a', '#3a5a40', '#dad7cd'],
  노을: ['#d1495b', '#edae49', '#00798c', '#30638e', '#003d5b', '#f4a259', '#8cb369', '#5b8e7d', '#bc4b51', '#f4e285'],
  흑백: ['#222222', '#555555', '#888888', '#aaaaaa', '#cccccc', '#333333', '#666666', '#999999', '#bbbbbb', '#444444'],
};
export const LINE_KINDS = ['col', 'bar', 'line', 'area'];

const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = s => String(s).replace(/[&<>"']/g, c => ESC[c]);
const r1 = v => Math.round(v * 10) / 10;
const PT = 100;
// What 한글 draws when the chart part says nothing about it [관찰: 한글 뷰어]: a thin grey frame round the chart, and axis
// lines, tick marks and major gridlines in the same grey. (opendocs_hwp/chart_picture.py has the same values.)
export const AXIS_GREY = '#868686';
const DASH = { solid: '', dot: '1 3', dash: '4 3', lgDash: '8 3', dashDot: '4 3 1 3', lgDashDot: '8 3 1 3', lgDashDotDot: '8 3 1 3 1 3', sysDash: '3 1', sysDot: '1 1', sysDashDot: '3 1 1 1', sysDashDotDot: '3 1 1 1 1 1' };

// A number as text for axes and labels: at most 6 significant digits, no trailing zeros.
export function fmt(v) {
  if (v === null || v === undefined || !Number.isFinite(v)) return '';
  const s = String(Number(v.toPrecision(6)));
  return s.includes('e') ? v.toExponential(2) : s;
}

// ---------------------------------------------------------------- number formats --

function sections(code) {
  const out = [];
  let cur = '';
  let quote = false;
  for (let i = 0; i < code.length; i++) {
    const c = code[i];
    if (c === '"') quote = !quote;
    if (c === ';' && !quote) { out.push(cur); cur = ''; } else cur += c;
  }
  out.push(cur);
  return out;
}

// An Excel / 한글 number format code ("0.0", "#,##0", "0%", '"₩"#,##0', "0.00E+00") applied to a number. Dates, times and
// text sections are not understood: those show the number as General.
export function formatNumber(v, code) {
  if (v === null || v === undefined || !Number.isFinite(v)) return '';
  if (!code || code === 'General') return fmt(v);
  const parts = sections(code);
  let sec = parts[0];
  let val = v;
  if (parts.length > 1 && v < 0) { sec = parts[1]; val = -v; }
  if (parts.length > 2 && v === 0) sec = parts[2];
  const stripped = sec.replace(/"[^"]*"|\[[^\]]*\]|\\./g, '');
  if (/[ymdhsAP]/.test(stripped.replace(/E[+-]/gi, '')) && !/[0#?]/.test(stripped)) return fmt(v);
  let pre = '';
  let post = '';
  let pat = '';
  let state = 0; // 0 before the digits, 1 in them, 2 after
  let percent = 0;
  let sci = null;
  for (let i = 0; i < sec.length; i++) {
    const c = sec[i];
    let lit = null;
    if (c === '"') { const j = sec.indexOf('"', i + 1); lit = sec.slice(i + 1, j < 0 ? sec.length : j); i = j < 0 ? sec.length : j; }
    else if (c === '\\') { lit = sec[++i] || ''; }
    else if (c === '[') { const j = sec.indexOf(']', i); i = j < 0 ? sec.length : j; continue; }
    else if (c === '_') { lit = ' '; i++; }
    else if (c === '*') { i++; continue; }
    if (lit === null && state < 2 && (c === '0' || c === '#' || c === '?' || ((c === '.' || c === ',') && state === 1) || (c === '.' && state === 0))) {
      state = 1; pat += c; continue;
    }
    if (lit === null && (c === 'E' || c === 'e') && state === 1 && /[+-]/.test(sec[i + 1] || '')) {
      const m = /^[Ee][+-]0+/.exec(sec.slice(i));
      if (m) { sci = m[0]; i += m[0].length - 1; state = 2; continue; }
    }
    if (c === '%' && lit === null) percent++;
    const text = lit !== null ? lit : c;
    if (state === 0) pre += text; else { state = 2; post += text; }
  }
  if (!pat) return fmt(v);
  val *= 100 ** percent;
  const trailing = /,+$/.exec(pat);
  if (trailing) { val /= 1000 ** trailing[0].length; pat = pat.slice(0, -trailing[0].length); }
  const thousands = pat.slice(0, pat.includes('.') ? pat.indexOf('.') : undefined).includes(',');
  const [ip, fp = ''] = pat.replace(/,/g, '').split('.');
  const minInt = (ip.match(/0/g) || []).length;
  const decimals = fp.length;
  const minDec = (fp.match(/0/g) || []).length;
  let body;
  if (sci) {
    const exp = val === 0 ? 0 : Math.floor(Math.log10(Math.abs(val)));
    const mant = (val / 10 ** exp).toFixed(decimals);
    const digits = (sci.match(/0/g) || []).length;
    body = `${mant}E${exp < 0 ? '-' : sci[1] === '+' ? '+' : ''}${String(Math.abs(exp)).padStart(digits, '0')}`;
  } else {
    let s = Math.abs(val).toFixed(decimals);
    let [i2, f2 = ''] = s.split('.');
    while (f2.length > minDec && f2.endsWith('0')) f2 = f2.slice(0, -1);
    i2 = i2.padStart(minInt, '0');
    if (minInt === 0 && i2 === '0' && ip.length) i2 = f2 ? '' : '0';
    if (thousands) i2 = i2.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    body = f2 ? `${i2}.${f2}` : i2;
    if (val < 0 && Number(s) !== 0) pre = `-${pre}`;
  }
  return pre + body + post;
}

// ---------------------------------------------------------------- scales --

// "Nice" axis: {min, max, step} covering [lo, hi] with about `want` steps.
export function niceScale(lo, hi, want = 5) {
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return { min: 0, max: 1, step: 0.2 };
  if (lo === hi) { if (lo === 0) hi = 1; else if (lo > 0) lo = 0; else hi = 0; }
  const raw = (hi - lo) / want;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const f = raw / mag;
  const step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * mag;
  return { min: Math.floor(lo / step + 1e-9) * step, max: Math.ceil(hi / step - 1e-9) * step, step };
}

const AX = { min: null, max: null, major: null, minor: null, numFmt: null, reverse: false, log: false, gridMajor: false, gridMinor: false,
  line: true, hidden: false, majorTick: 'out', minorTick: 'none', labelPos: 'nextTo', size: null };

// The scale of a value axis for data in [lo, hi]. `ax` is the model of the axis (min, max, major, log, reverse...),
// `zero` says the axis starts at zero when the data allow it (bars, areas). pos(v) is 0 at the start of the axis, 1 at its end.
export function valueScale(lo, hi, ax = {}, { zero = true, want = 5, pad = false } = {}) {
  ax = { ...AX, ...ax };
  let min;
  let max;
  let step;
  let ticks = [];
  let minor = [];
  if (ax.log) {
    const pos = lo > 0 ? lo : Math.min(1, hi > 0 ? hi / 1000 : 1); // zero and below have no place on a log axis
    min = ax.min > 0 ? ax.min : 10 ** Math.floor(Math.log10(pos));
    max = ax.max > 0 ? ax.max : 10 ** Math.ceil(Math.log10(Math.max(hi, min * 10)));
    if (max <= min) max = min * 10;
    for (let e = Math.ceil(Math.log10(min) - 1e-9); 10 ** e <= max * (1 + 1e-9); e++) ticks.push(10 ** e);
    for (let e = Math.floor(Math.log10(min)); 10 ** e <= max; e++) for (let m = 2; m < 10; m++) { const v = m * 10 ** e; if (v > min && v < max) minor.push(v); }
    const span = Math.log10(max / min);
    const f = v => Math.log10(Math.max(v, min * 1e-6) / min) / span;
    return finish({ min, max, step: 10, ticks, minor, f, log: true }, ax);
  }
  if (!Number.isFinite(lo)) lo = 0;
  if (!Number.isFinite(hi)) hi = 1;
  if (zero && lo > 0) lo = 0;
  if (zero && hi < 0) hi = 0;
  if (!zero && lo > 0 && lo < hi * 5 / 6) lo = 0; // Excel's rule: keep zero unless the data are far from it
  if (pad) { // a 2-D value axis keeps some room beyond the data: 5 % of the range, then up to the next unit [관찰]
    const room = (Math.max(hi, 0) - Math.min(lo, 0)) * 0.05;
    if (hi > 0) hi += room;
    if (lo < 0) lo -= room;
  }
  if (ax.min !== null && ax.max !== null) { min = ax.min; max = ax.max; step = ax.major || niceScale(min, max, want).step; }
  else {
    const n = niceScale(ax.min !== null ? ax.min : lo, ax.max !== null ? ax.max : hi, want);
    step = ax.major || n.step;
    min = ax.min !== null ? ax.min : Math.floor(lo / step + 1e-9) * step;
    max = ax.max !== null ? ax.max : Math.ceil(hi / step - 1e-9) * step;
    if (max <= min) max = min + step;
  }
  if (!(step > 0)) step = (max - min) / want || 1;
  const count = Math.min(200, Math.round((max - min) / step));
  for (let i = 0; i <= count; i++) { const v = min + i * step; ticks.push(Math.abs(v) < step * 1e-9 ? 0 : Number(v.toPrecision(12))); }
  const ms = ax.minor || (ax.gridMinor || ax.minorTick !== 'none' ? step / 5 : 0);
  if (ms > 0 && (max - min) / ms <= 400) for (let v = min; v <= max + ms * 1e-6; v += ms) { const q = Number(v.toPrecision(12)); if (!ticks.includes(q)) minor.push(q); }
  const f = v => (v - min) / (max - min);
  return finish({ min, max, step, ticks, minor, f, log: false }, ax);
}

function finish(sc, ax) {
  sc.pos = v => { const t = sc.f(v); return ax.reverse ? 1 - t : t; };
  sc.reverse = !!ax.reverse;
  return sc;
}

// ---------------------------------------------------------------- the model --

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);

// The model with every field there (an older or hand-made model is as good as one read from a file).
export function normChart(c) {
  const kind = c.type || 'col';
  const out = { ...c, type: kind };
  out.style = c.style || (kind === 'scatter' ? 'lineMarker' : kind === 'radar' ? 'standard' : '');
  out.grouping = c.grouping || 'clustered';
  out.categories = c.categories || [];
  out.legend = c.legend || '';
  out.labelOpts = { value: true, percent: false, category: false, series: false, pos: '', ...(c.labelOpts || {}) };
  out.axes = c.axes || {};
  out.chartArea = { fill: null, line: null, lineWidth: null, dash: null, ...(c.chartArea || {}) };
  out.plotArea = { fill: null, line: null, lineWidth: null, dash: null, ...(c.plotArea || {}) };
  out.series = (c.series || []).map((s, k) => ({ ...s, kind: LINE_KINDS.includes(kind) ? (LINE_KINDS.includes(s.kind) ? s.kind : kind) : kind, name: s.name ?? `계열 ${k + 1}` }));
  return out;
}

export const seriesColor = (chart, k) => {
  const c = chart.series[k]?.color;
  return c && c !== 'none' ? c : PALETTE[k % PALETTE.length];
};
export const pointColor = (chart, s, i) => s.pointColors?.[i] || PALETTE[i % PALETTE.length];

export function tw(text, fs) {
  let w = 0;
  for (const ch of String(text)) w += ch.codePointAt(0) > 0x2e7f ? fs : fs * 0.56;
  return w;
}

const dashAttr = (dash, width) => {
  const d = DASH[dash];
  return d ? ` stroke-dasharray="${d.split(' ').map(x => r1(Number(x) * Math.max(width, 100) / 2)).join(' ')}"` : '';
};

// ---------------------------------------------------------------- markers --

function markerSvg(sym, cx, cy, size, fill, stroke) {
  const r = size / 2;
  const f = `fill="${fill}" stroke="${stroke}" stroke-width="${r1(Math.max(size / 10, 15))}"`;
  switch (sym) {
    case 'none': return '';
    case 'square': return `<rect x="${r1(cx - r)}" y="${r1(cy - r)}" width="${r1(size)}" height="${r1(size)}" ${f}/>`;
    case 'diamond': return `<path d="M${r1(cx)} ${r1(cy - r * 1.2)}L${r1(cx + r * 1.2)} ${r1(cy)}L${r1(cx)} ${r1(cy + r * 1.2)}L${r1(cx - r * 1.2)} ${r1(cy)}Z" ${f}/>`;
    case 'triangle': return `<path d="M${r1(cx)} ${r1(cy - r)}L${r1(cx + r)} ${r1(cy + r * 0.8)}L${r1(cx - r)} ${r1(cy + r * 0.8)}Z" ${f}/>`;
    case 'x': return `<path d="M${r1(cx - r)} ${r1(cy - r)}L${r1(cx + r)} ${r1(cy + r)}M${r1(cx + r)} ${r1(cy - r)}L${r1(cx - r)} ${r1(cy + r)}" fill="none" stroke="${stroke}" stroke-width="${r1(Math.max(size / 6, 20))}"/>`;
    case 'plus': return `<path d="M${r1(cx - r)} ${r1(cy)}L${r1(cx + r)} ${r1(cy)}M${r1(cx)} ${r1(cy - r)}L${r1(cx)} ${r1(cy + r)}" fill="none" stroke="${stroke}" stroke-width="${r1(Math.max(size / 6, 20))}"/>`;
    case 'star': return `<path d="M${r1(cx - r)} ${r1(cy)}L${r1(cx + r)} ${r1(cy)}M${r1(cx)} ${r1(cy - r)}L${r1(cx)} ${r1(cy + r)}M${r1(cx - r * 0.7)} ${r1(cy - r * 0.7)}L${r1(cx + r * 0.7)} ${r1(cy + r * 0.7)}" fill="none" stroke="${stroke}" stroke-width="${r1(Math.max(size / 8, 20))}"/>`;
    case 'dash': return `<rect x="${r1(cx - r)}" y="${r1(cy - size / 8)}" width="${r1(size)}" height="${r1(size / 4)}" ${f}/>`;
    case 'dot': return `<circle cx="${r1(cx)}" cy="${r1(cy)}" r="${r1(r / 2)}" ${f}/>`;
    default: return `<circle cx="${r1(cx)}" cy="${r1(cy)}" r="${r1(r)}" ${f}/>`;
  }
}

// A smooth path through the points (Catmull-Rom as cubic Beziers).
function smoothPath(pts) {
  if (pts.length < 3) return `M${pts.map(p => `${r1(p[0])} ${r1(p[1])}`).join('L')}`;
  let d = `M${r1(pts[0][0])} ${r1(pts[0][1])}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const p3 = pts[Math.min(pts.length - 1, i + 2)];
    d += `C${r1(p1[0] + (p2[0] - p0[0]) / 6)} ${r1(p1[1] + (p2[1] - p0[1]) / 6)} ${r1(p2[0] - (p3[0] - p1[0]) / 6)} ${r1(p2[1] - (p3[1] - p1[1]) / 6)} ${r1(p2[0])} ${r1(p2[1])}`;
  }
  return d;
}

// ---------------------------------------------------------------- the chart --

// The chart as SVG elements in a w x h box (units: HWPUNIT, 1000 = 10 pt), origin at the box's top left.
export function chartSvg(model, w, h, family = 'sans-serif') {
  const chart = normChart(model);
  const font = (size, extra = '') => `style="font-family:${esc(family)};font-size:${r1(size)}px" ${extra}`;
  const text = (t, x, y, size, anchor = 'middle', fill = '#000', extra = '') =>
    `<text x="${r1(x)}" y="${r1(y)}" text-anchor="${anchor}" ${font(size, `fill="${fill}" ${extra}`)}>${esc(t)}</text>`;
  const pad = Math.min(w, h) * 0.03;
  let s = '';
  // chart area
  const ca = chart.chartArea;
  const caFill = ca.fill === 'none' ? 'none' : ca.fill || '#fff';
  const caLine = ca.line || AXIS_GREY;
  const caW = ca.lineWidth === null ? 0.75 : ca.lineWidth;
  s += `<rect data-part="chart-area" x="0" y="0" width="${r1(w)}" height="${r1(h)}" fill="${caFill}"` +
    (caLine !== 'none' && caW > 0 ? ` stroke="${caLine}" stroke-width="${r1(caW * PT)}"${dashAttr(ca.dash, caW * PT)}` : '') + '/>';
  let x0 = pad;
  let y0 = pad;
  let x1 = w - pad;
  let y1 = h - pad;
  const kind = chart.type;
  const pie = kind === 'pie' || kind === 'doughnut';
  const n = chart.categories.length;
  const ts = (chart.titleSize || 14) * PT;
  if (chart.title) {
    const lines = chart.title.split('\n');
    lines.forEach((t, i) => { s += text(t, w / 2, y0 + ts * 0.95 + i * ts * 1.15, ts, 'middle', '#000', 'font-weight="bold" data-part="title"'); });
    y0 += ts * 1.15 * lines.length + ts * 0.3;
  }
  // legend
  const entries = [];
  if (kind === 'surface') surfaceBands(chart).forEach(b => entries.push({ t: bandName(b), color: b.color, kind: 'area' }));
  else if (pie) chart.categories.forEach((c, i) => entries.push({ t: c, color: pointColor(chart, chart.series[0] || {}, i), kind: 'area' }));
  else chart.series.forEach((sr, k) => entries.push({ t: sr.name, color: seriesColor(chart, k), kind: chart.is3d && sr.kind === 'line' ? 'area' : sr.kind, marker: sr.marker, line: kind === 'scatter' || kind === 'radar' && chart.style !== 'filled' || kind === 'stock' ? 'line' : null }));
  // (stacked areas are listed from the top one down, as they lie) [관찰]
  if (kind === 'area' && (chart.grouping === 'stacked' || chart.grouping === 'percent')) entries.reverse();
  const ls = (chart.legendSize || 10) * PT;
  let plotBox = null;
  if (chart.legend && entries.length) {
    const lh = ls * 1.5;
    const iconW = ls * 1.5;
    const lw = Math.min(w * 0.34, Math.max(...entries.map(e => tw(e.t, ls))) + iconW + ls);
    const icon = (e, x, y) => {
      if (e.kind === 'line' || e.line) return `<path d="M${r1(x)} ${r1(y - ls * 0.3)}h${r1(ls * 1.2)}" stroke="${e.color}" stroke-width="${r1(ls * 0.18)}" fill="none"/>` + markerSvg(e.marker && e.marker !== 'none' ? e.marker : 'circle', x + ls * 0.6, y - ls * 0.3, ls * 0.5, e.color, e.color);
      return `<rect x="${r1(x)}" y="${r1(y - ls * 0.75)}" width="${r1(ls * 0.7)}" height="${r1(ls * 0.7)}" fill="${e.color}"/>`;
    };
    const entry = (e, x, y) => icon(e, x, y) + text(e.t, x + iconW, y, ls, 'start', '#000');
    const over = chart.legendOverlay;
    if (chart.legend === 'r' || chart.legend === 'l' || chart.legend === 'tr') {
      const lx = chart.legend === 'l' ? x0 : x1 - lw;
      let ly = chart.legend === 'tr' ? y0 + lh : y0 + (y1 - y0 - lh * entries.length) / 2 + lh * 0.8;
      s += `<g data-part="legend">`;
      for (const e of entries) { s += entry(e, lx + ls * 0.3, ly); ly += lh; }
      s += '</g>';
      if (!over) { if (chart.legend === 'l') x0 += lw + ls * 0.4; else x1 -= lw + ls * 0.4; }
    } else {
      const widths = entries.map(e => tw(e.t, ls) + iconW + ls);
      const total = widths.reduce((a, b) => a + b, 0);
      let lx = x0 + Math.max(0, (x1 - x0 - total) / 2);
      const ly = chart.legend === 't' ? y0 + lh * 0.8 : y1 - lh * 0.3;
      s += `<g data-part="legend">`;
      entries.forEach((e, i) => { s += entry(e, lx, ly); lx += widths[i]; });
      s += '</g>';
      if (!over) { if (chart.legend === 't') y0 += lh * 1.1; else y1 -= lh * 1.1; }
    }
  }
  plotBox = { x0, y0, x1, y1 };
  const pa = chart.plotArea;
  const paFill = pa.fill && pa.fill !== 'none' ? pa.fill : null;
  const paLine = pa.line && pa.line !== 'none' ? pa.line : null;
  const frame = (x, y, ww, hh) => ((paFill || paLine) && ww > 0 && hh > 0
    ? `<rect data-part="plot-area" x="${r1(x)}" y="${r1(y)}" width="${r1(ww)}" height="${r1(hh)}" fill="${paFill || 'none'}"${paLine ? ` stroke="${paLine}" stroke-width="${r1((pa.lineWidth || 0.75) * PT)}"${dashAttr(pa.dash, (pa.lineWidth || 0.75) * PT)}` : ''}/>` : '');
  const ctx = { chart, font, text, frame, plotBox, family };
  if (kind === 'surface' || (chart.is3d && (pie || LINE_KINDS.includes(kind)))) return s + chart3dSvg(ctx, x0, y0, x1, y1);
  if (pie) return s + pieSvg(ctx, x0, y0, x1, y1);
  if (kind === 'radar') return s + radarSvg(ctx, x0, y0, x1, y1);
  return s + cartesianSvg(ctx);
}

// The text of one data label.
export function labelText(chart, sr, i, v, total) {
  const o = chart.labelOpts;
  const parts = [];
  if (o.series) parts.push(sr.name);
  if (o.category) parts.push(chart.categories[i] ?? '');
  if (o.value && v !== null && v !== undefined) parts.push(fmt(v));
  if (o.percent && total) parts.push(`${fmt(Math.round(v / total * 1000) / 10)}%`);
  return parts.join(', ');
}

function pieSvg(ctx, x0, y0, x1, y1) {
  const { chart, font, text } = ctx;
  const sr = chart.series[0] || { values: [] };
  const values = (sr.values || []).map(v => (typeof v === 'number' && v > 0 ? v : 0));
  const total = values.reduce((a, b) => a + b, 0);
  const cx = (x0 + x1) / 2;
  const cy = (y0 + y1) / 2;
  const maxExp = Math.max(0, sr.explosion || 0, ...(sr.pointExplosion || []));
  const lblMargin = chart.labels && chart.labelOpts.pos === 'outEnd' ? 1800 : 300;
  const r = Math.max(0, Math.min(x1 - x0, y1 - y0) / 2 - lblMargin) / (1 + maxExp / 100);
  if (!total || r <= 0) return '';
  let s = ctx.frame(x0, y0, x1 - x0, y1 - y0);
  s += '<g data-part="series">';
  const start = ((chart.firstSliceAng || 0) - 90) * Math.PI / 180;
  let a = start;
  const hole = chart.type === 'doughnut' ? r * ((chart.holeSize ?? 50) / 100) : 0;
  const border = sr.lineWidth === null || sr.lineWidth === undefined ? 0.2 : sr.lineWidth;
  const bc = sr.line && sr.line !== 'none' ? sr.line : '#fff';
  values.forEach((v, i) => {
    if (!v) return;
    const da = (v / total) * Math.PI * 2;
    const b = a + da;
    const mid = (a + b) / 2;
    const color = pointColor(chart, sr, i);
    const ex = (sr.explosion || 0) / 100 * r;
    const ox = ex * Math.cos(mid);
    const oy = ex * Math.sin(mid);
    const P = (rad, ang) => `${r1(cx + ox + rad * Math.cos(ang))} ${r1(cy + oy + rad * Math.sin(ang))}`;
    const big = da > Math.PI ? 1 : 0;
    const stroke = `stroke="${bc}" stroke-width="${r1(border * PT)}"${dashAttr(sr.dash, border * PT)}`;
    if (da >= Math.PI * 2 - 1e-6) {
      s += hole ? `<path d="M${P(r, 0)}A${r1(r)} ${r1(r)} 0 1 1 ${P(r, Math.PI)}A${r1(r)} ${r1(r)} 0 1 1 ${P(r, 0)}ZM${P(hole, 0)}A${r1(hole)} ${r1(hole)} 0 1 0 ${P(hole, Math.PI)}A${r1(hole)} ${r1(hole)} 0 1 0 ${P(hole, 0)}Z" fill-rule="evenodd" fill="${color}" ${stroke}/>`
        : `<circle cx="${r1(cx + ox)}" cy="${r1(cy + oy)}" r="${r1(r)}" fill="${color}" ${stroke}/>`;
    } else if (hole) {
      s += `<path d="M${P(r, a)}A${r1(r)} ${r1(r)} 0 ${big} 1 ${P(r, b)}L${P(hole, b)}A${r1(hole)} ${r1(hole)} 0 ${big} 0 ${P(hole, a)}Z" fill="${color}" ${stroke}/>`;
    } else {
      s += `<path d="M${r1(cx + ox)} ${r1(cy + oy)}L${P(r, a)}A${r1(r)} ${r1(r)} 0 ${big} 1 ${P(r, b)}Z" fill="${color}" ${stroke}/>`;
    }
    a = b;
  });
  s += '</g>';
  if (chart.labels) {
    const o = chart.labelOpts;
    const want = o.pos || '';
    a = start;
    s += '<g data-part="labels">';
    values.forEach((v, i) => {
      if (!v) return;
      const da = (v / total) * Math.PI * 2;
      const mid = a + da / 2;
      a += da;
      const t = labelText(chart, sr, i, v, total) || '';
      if (!t) return;
      const ex = (sr.explosion || 0) / 100 * r;
      let pos = want;
      if (pos === 'bestFit') pos = da > 0.5 ? '' : 'outEnd';
      const rr = hole ? (r + hole) / 2 : pos === 'outEnd' ? r * 1.12 : pos === 'ctr' ? r * 0.62 : r * 0.82; // unset: near the edge
      s += text(t, cx + (rr + ex) * Math.cos(mid), cy + (rr + ex) * Math.sin(mid) + 300, 900, 'middle', '#000');
    });
    s += '</g>';
  }
  return s;
}

function radarSvg(ctx, x0, y0, x1, y1) {
  const { chart, text } = ctx;
  const n = Math.max(chart.categories.length, 3);
  const cx = (x0 + x1) / 2;
  const cy = (y0 + y1) / 2;
  const lab = 1500;
  const r = Math.max(0, Math.min(x1 - x0, y1 - y0) / 2 - lab);
  if (r <= 0) return '';
  const ax = { ...AX, ...(chart.axes.val || {}) };
  const all = chart.series.flatMap(sr => sr.values.filter(v => typeof v === 'number'));
  const sc = valueScale(Math.min(0, ...all), Math.max(...all, 0), ax, { zero: true });
  const ang = i => -Math.PI / 2 + (i / n) * Math.PI * 2;
  const P = (i, f) => [cx + r * f * Math.cos(ang(i)), cy + r * f * Math.sin(ang(i))];
  let s = ctx.frame(x0, y0, x1 - x0, y1 - y0);
  if (!ax.hidden) {
    if (ax.gridMajor !== false) for (const v of sc.ticks) {
      const f = sc.pos(v);
      if (f <= 0) continue;
      s += `<polygon points="${Array.from({ length: n }, (_, i) => P(i, f).map(r1).join(',')).join(' ')}" fill="none" stroke="${AXIS_GREY}" stroke-width="60"/>`;
    }
    for (let i = 0; i < n; i++) s += `<line x1="${r1(cx)}" y1="${r1(cy)}" x2="${r1(P(i, 1)[0])}" y2="${r1(P(i, 1)[1])}" stroke="${AXIS_GREY}" stroke-width="60"/>`;
    if (ax.labelPos !== 'none') for (const v of sc.ticks) s += text(formatNumber(v, ax.numFmt), cx - 100, cy - r * sc.pos(v) + 300, (ax.size || 9) * PT, 'end', '#333');
  }
  chart.categories.forEach((c, i) => {
    const [px, py] = P(i, 1.0);
    const dx = Math.cos(ang(i));
    s += text(c, px + dx * 250, py + Math.sin(ang(i)) * 300 + 300, 900, Math.abs(dx) < 0.2 ? 'middle' : dx > 0 ? 'start' : 'end', '#333');
  });
  s += '<g data-part="series">';
  chart.series.forEach((sr, k) => {
    const color = seriesColor(chart, k);
    const pts = sr.values.map((v, i) => P(i, typeof v === 'number' ? sc.pos(v) : 0));
    if (pts.length < 2) return;
    const lw = (sr.lineWidth === null || sr.lineWidth === undefined ? 2 : sr.lineWidth) * PT;
    const d = `M${pts.map(p => `${r1(p[0])} ${r1(p[1])}`).join('L')}Z`;
    if (chart.style === 'filled') s += `<path d="${d}" fill="${color}" fill-opacity="0.5" stroke="${sr.line && sr.line !== 'none' ? sr.line : color}" stroke-width="${r1(lw / 2)}"${dashAttr(sr.dash, lw)}/>`;
    else if (lw > 0) s += `<path d="${d}" fill="none" stroke="${color}" stroke-width="${r1(lw)}" stroke-linejoin="round"${dashAttr(sr.dash, lw)}/>`;
    const sym = sr.marker || (chart.style === 'marker' ? 'circle' : 'none');
    for (const p of pts) s += markerSvg(sym, p[0], p[1], (sr.markerSize || 5) * PT, color, color);
    if (chart.labels) sr.values.forEach((v, i) => { if (typeof v === 'number') s += text(labelText(chart, sr, i, v, 0), pts[i][0], pts[i][1] - 200, 900, 'middle', '#222'); });
  });
  return s + '</g>';
}

// The categories as numbers for a scatter / bubble chart (a name that is no number is its position).
const xValues = (xs, n) => Array.from({ length: n }, (_, i) => { const v = Number(xs?.[i]); return xs?.[i] !== '' && xs?.[i] !== undefined && Number.isFinite(v) ? v : i + 1; });

function cartesianSvg(ctx) {
  const { chart, text, font } = ctx;
  const { x0, y0, x1, y1 } = ctx.plotBox;
  const kind = chart.type;
  const n = chart.categories.length;
  const xy = kind === 'scatter' || kind === 'bubble';
  const horizontal = kind === 'bar';
  const stock = kind === 'stock';
  const catAx = { ...AX, ...(chart.axes.cat || {}) };
  const valAx = { ...AX, gridMajor: true, ...(chart.axes.val || {}) };
  if (!chart.axes.val) valAx.gridMajor = true;
  const hasSecond = chart.series.some(sr => sr.axis === 'secondary');
  const val2Ax = { ...AX, ...(chart.axes.val2 || {}) };
  const group = sr => (sr.axis === 'secondary' && hasSecond ? 2 : 1);
  const stackMode = chart.grouping === 'stacked' || chart.grouping === 'percent';
  const percent = chart.grouping === 'percent';
  // x values of a scatter chart
  const xs = xy ? chart.series.map(sr => xValues(sr.xs || chart.categories, n)) : null;
  // ---- data ranges per axis group
  const ranges = { 1: [Infinity, -Infinity], 2: [Infinity, -Infinity] };
  const stackOf = {}; // [group][kind][i] -> {pos, neg}
  const stacked = (sr) => stackMode && (sr.kind === 'col' || sr.kind === 'bar' || sr.kind === 'area' || (sr.kind === 'line' && kind === 'line'));
  const totals = Array(n).fill(0);
  chart.series.forEach(sr => { if (stacked(sr)) sr.values.forEach((v, i) => { totals[i] += Math.abs(num(v) || 0); }); });
  chart.series.forEach((sr, k) => {
    const g = group(sr);
    const rg = ranges[g];
    if (stock) { sr.values.forEach(v => { if (num(v) !== null) { rg[0] = Math.min(rg[0], v); rg[1] = Math.max(rg[1], v); } }); return; }
    if (stacked(sr)) {
      const key = `${g}-${sr.kind}`;
      const st = (stackOf[key] ||= Array.from({ length: n }, () => ({ pos: 0, neg: 0 })));
      sr.values.forEach((v, i) => {
        const x = num(v) || 0;
        const val = percent ? (totals[i] ? x / totals[i] : 0) : x;
        if (val >= 0) st[i].pos += val; else st[i].neg += val;
        rg[0] = Math.min(rg[0], st[i].neg, 0);
        rg[1] = Math.max(rg[1], st[i].pos, 0);
      });
      return;
    }
    sr.values.forEach(v => { if (num(v) !== null) { rg[0] = Math.min(rg[0], v); rg[1] = Math.max(rg[1], v); } });
    if (kind === 'bubble') return;
  });
  for (const g of [1, 2]) if (!Number.isFinite(ranges[g][0])) ranges[g] = [0, 1];
  const barLike = chart.series.some(sr => sr.kind === 'col' || sr.kind === 'bar' || sr.kind === 'area');
  const scale = (g, ax) => valueScale(ranges[g][0], ranges[g][1], ax, { zero: barLike || stackMode, want: 5, pad: !percent && !ax.log });
  const sc1 = scale(1, valAx);
  const sc2 = hasSecond ? scale(2, val2Ax) : null;
  const valCode = (ax, sc) => (ax.numFmt && ax.numFmt !== 'General' ? ax.numFmt : percent && sc === sc1 ? '0%' : null);
  let xsc = null;
  if (xy) {
    const all = xs.flat();
    xsc = valueScale(Math.min(...all), Math.max(...all), catAx, { zero: false, want: 6 });
  }
  // ---- margins
  const lsz = (ax) => (ax.size || 9) * PT;
  const labelW = (sc, ax, code) => (ax.hidden || ax.labelPos === 'none' ? 0 : Math.max(...sc.ticks.map(v => tw(formatNumber(v, code), lsz(ax)))) + 300);
  const catW = Math.max(0, ...chart.categories.map(c => tw(c, lsz(catAx)))) + 300;
  const xt = chart.xTitle ? 1500 : 0;
  const yt = chart.yTitle ? 1500 : 0;
  const y2t = chart.y2Title && hasSecond ? 1500 : 0;
  const rowH = lsz(catAx) * 1.5;
  let px0;
  let px1;
  let py0;
  let py1;
  if (horizontal) {
    px0 = x0 + (catAx.hidden || catAx.labelPos === 'none' ? 0 : catW) + yt;
    py1 = y1 - (valAx.hidden || valAx.labelPos === 'none' ? 0 : lsz(valAx) * 1.5) - xt;
    px1 = x1 - 400;
    py0 = y0 + 300 + (hasSecond ? lsz(val2Ax) * 1.5 + y2t : 0);
  } else if (xy) {
    px0 = x0 + labelW(sc1, valAx, valCode(valAx, sc1)) + yt;
    py1 = y1 - (catAx.hidden || catAx.labelPos === 'none' ? 0 : lsz(catAx) * 1.5) - xt;
    px1 = x1 - 500 - (hasSecond ? labelW(sc2, val2Ax, valCode(val2Ax, sc2)) + y2t : 0);
    py0 = y0 + 300;
  } else {
    px0 = x0 + labelW(sc1, valAx, valCode(valAx, sc1)) + yt;
    py1 = y1 - (catAx.hidden || catAx.labelPos === 'none' ? 0 : rowH) - xt;
    px1 = x1 - 400 - (hasSecond ? labelW(sc2, val2Ax, valCode(val2Ax, sc2)) + y2t : 0);
    py0 = y0 + 300;
  }
  if (px1 - px0 < 500 || py1 - py0 < 500) return '';
  const pw = px1 - px0;
  const ph = py1 - py0;
  let s = ctx.frame(px0, py0, pw, ph);
  // ---- geometry
  const allArea = chart.series.length > 0 && chart.series.every(sr => sr.kind === 'area');
  const band = (horizontal ? ph : pw) / Math.max(n, 1);
  const catFrac = i => {
    const t = allArea && n > 1 ? i / (n - 1) : (i + 0.5) / Math.max(n, 1);
    return catAx.reverse ? 1 - t : t;
  };
  const catPx = i => (horizontal ? py1 - catFrac(i) * ph : px0 + catFrac(i) * pw);
  const valPx = (v, sc) => (horizontal ? px0 + sc.pos(v) * pw : py1 - sc.pos(v) * ph);
  const pt = (i, v, sc) => (horizontal ? [valPx(v, sc), catPx(i)] : [catPx(i), valPx(v, sc)]);
  const scaleOf = sr => (group(sr) === 2 ? sc2 : sc1);
  const zeroOf = sc => valPx(Math.max(sc.min, Math.min(0, sc.max)), sc);
  // ---- grid
  const gridLine = (a, b, c, d, color, w) => `<line x1="${r1(a)}" y1="${r1(b)}" x2="${r1(c)}" y2="${r1(d)}" stroke="${color}" stroke-width="${w}"/>`;
  s += '<g data-part="grid">';
  const grid = (sc, ax, horizVal) => {
    if (ax.hidden && !ax.gridMajor && !ax.gridMinor) return;
    const draw = (vals, color) => { for (const v of vals) { const p = horizVal ? px0 + sc.pos(v) * pw : py1 - sc.pos(v) * ph; s += horizVal ? gridLine(p, py0, p, py1, color, 10) : gridLine(px0, p, px1, p, color, 60); } };
    if (ax.gridMinor) draw(sc.minor, '#ececec');
    if (ax.gridMajor) draw(sc.ticks, AXIS_GREY);
  };
  grid(sc1, valAx, horizontal);
  if (xy) grid(xsc, { ...catAx, gridMajor: catAx.gridMajor, gridMinor: catAx.gridMinor }, true);
  else if (catAx.gridMajor) for (let i = 0; i <= n; i++) {
    const t = i / Math.max(n, 1);
    const f = catAx.reverse ? 1 - t : t;
    s += horizontal ? gridLine(px0, py1 - f * ph, px1, py1 - f * ph, AXIS_GREY, 60) : gridLine(px0 + f * pw, py0, px0 + f * pw, py1, AXIS_GREY, 60);
  }
  s += '</g>';
  // ---- series
  const labelAt = (sr, i, v, x, y, pos, extra = {}) => {
    if (!chart.labels) return '';
    const t = labelText(chart, sr, i, v, extra.total || 0);
    return t ? text(t, x, y, 900, extra.anchor || 'middle', '#222') : '';
  };
  const lpos = chart.labelOpts.pos;
  const acc = {};
  const barSeries = g => chart.series.map((sr, k) => [sr, k]).filter(([sr]) => (sr.kind === 'col' || sr.kind === 'bar') && group(sr) === g);
  const gapW = (chart.gapWidth ?? 150) / 100;
  const ovl = (chart.overlap ?? (stackMode ? 100 : 0)) / 100;
  let labels = '';
  s += '<g data-part="series">';
  // areas first, then bars, then lines (the order Excel draws combined charts in)
  const order = chart.series.map((sr, k) => k).sort((a, b) => ['area', 'col', 'bar', 'line'].indexOf(chart.series[a].kind) - ['area', 'col', 'bar', 'line'].indexOf(chart.series[b].kind));
  if (stock) order.length = 0;
  for (const k of order) {
    const sr = chart.series[k];
    const g = group(sr);
    const sc = scaleOf(sr);
    const color = seriesColor(chart, k);
    const lw = (sr.lineWidth === null || sr.lineWidth === undefined ? (sr.kind === 'line' ? 2 : 0) : sr.lineWidth) * PT;
    if (sr.kind === 'col' || sr.kind === 'bar') {
      const bars = barSeries(g);
      const nb = bars.length;
      const j = bars.findIndex(([, kk]) => kk === k);
      // stacked bars follow the overlap too: 한글 shifts each series sideways when it is not 100 %
      const unit = band / (nb - (nb - 1) * ovl + gapW);
      const groupW = unit * (nb - (nb - 1) * ovl);
      const key = `${g}-${sr.kind}`;
      const st = (acc[key] ||= Array.from({ length: n }, () => ({ pos: 0, neg: 0 })));
      sr.values.forEach((v, i) => {
        if (num(v) === null) return;
        let a = 0;
        let b = v;
        if (stackMode) {
          const val = percent ? (totals[i] ? v / totals[i] : 0) : v;
          if (val >= 0) { a = st[i].pos; b = a + val; st[i].pos = b; } else { a = st[i].neg; b = a + val; st[i].neg = b; }
        }
        const off = (band - groupW) / 2 + j * unit * (1 - ovl);
        const fill = sr.pointColors?.[i] || (sr.color === 'none' ? 'none' : color);
        const stroke = sr.line && sr.line !== 'none' ? ` stroke="${sr.line}" stroke-width="${r1((sr.lineWidth || 0.75) * PT)}"${dashAttr(sr.dash, (sr.lineWidth || 0.75) * PT)}` : '';
        const p = lpos || (stackMode ? 'ctr' : 'outEnd');
        if (horizontal) {
          const ya = py0 + (catAx.reverse ? i : n - 1 - i) * band + (catAx.reverse ? off : band - off - unit);
          const xa = valPx(Math.min(a, b), sc);
          const xb = valPx(Math.max(a, b), sc);
          s += `<rect x="${r1(Math.min(xa, xb))}" y="${r1(ya)}" width="${r1(Math.abs(xb - xa))}" height="${r1(unit)}" fill="${fill}"${stroke}/>`;
          const lo = Math.min(xa, xb);
          const hi = Math.max(xa, xb);
          const at = p === 'ctr' ? [(xa + xb) / 2, 'middle'] : p === 'inBase' ? (v >= 0 ? [lo + 100, 'start'] : [hi - 100, 'end'])
            : p === 'inEnd' ? (v >= 0 ? [hi - 100, 'end'] : [lo + 100, 'start']) : (v >= 0 ? [hi + 100, 'start'] : [lo - 100, 'end']);
          labels += labelAt(sr, i, v, at[0], ya + unit / 2 + 300, p, { anchor: at[1], total: totals[i] });
        } else {
          const xx = px0 + (catAx.reverse ? n - 1 - i : i) * band + off;
          const ya = valPx(Math.max(a, b), sc);
          const yb = valPx(Math.min(a, b), sc);
          s += `<rect x="${r1(xx)}" y="${r1(Math.min(ya, yb))}" width="${r1(unit)}" height="${r1(Math.abs(yb - ya))}" fill="${fill}"${stroke}/>`;
          const top = Math.min(ya, yb);
          const bot = Math.max(ya, yb);
          const ly = p === 'ctr' ? (ya + yb) / 2 + 300 : p === 'inBase' ? (v >= 0 ? bot - 150 : top + 450) : p === 'inEnd' ? (v >= 0 ? top + 450 : bot - 150) : (v >= 0 ? top - 150 : bot + 450);
          labels += labelAt(sr, i, v, xx + unit / 2, ly, p, { total: totals[i] });
        }
      });
    } else if (sr.kind === 'area') {
      const key = `${g}-area`;
      const st = (acc[key] ||= Array.from({ length: n }, () => ({ pos: 0, neg: 0 })));
      const tops = [];
      const bases = [];
      sr.values.forEach((v, i) => {
        const x = num(v) || 0;
        const val = percent ? (totals[i] ? x / totals[i] : 0) : x;
        const a = stackMode ? st[i].pos : 0;
        const b = a + val;
        if (stackMode) st[i].pos = b;
        tops.push(pt(i, b, sc));
        bases.push(pt(i, a, sc));
      });
      if (tops.length > 1) {
        const base = stackMode ? bases : tops.map((_, i) => pt(i, Math.max(sc.min, Math.min(0, sc.max)), sc));
        const d = `M${tops.map(p => `${r1(p[0])} ${r1(p[1])}`).join('L')}L${base.slice().reverse().map(p => `${r1(p[0])} ${r1(p[1])}`).join('L')}Z`;
        const stroke = sr.line && sr.line !== 'none' ? ` stroke="${sr.line}" stroke-width="${r1((sr.lineWidth || 0.75) * PT)}"${dashAttr(sr.dash, (sr.lineWidth || 0.75) * PT)}` : '';
        s += `<path d="${d}" fill="${sr.color === 'none' ? 'none' : color}" fill-opacity="${stackMode ? 1 : 0.75}"${stroke}/>`;
      }
      tops.forEach((p, i) => { if (num(sr.values[i]) !== null) labels += labelAt(sr, i, sr.values[i], p[0], p[1] + (stackMode ? 450 : -150), '', { total: totals[i] }); });
    } else if (sr.kind === 'line') {
      const key = `${g}-line`;
      const st = (acc[key] ||= Array.from({ length: n }, () => ({ pos: 0, neg: 0 })));
      const pts = [];
      sr.values.forEach((v, i) => {
        if (num(v) === null) return;
        let top = v;
        if (stackMode && kind === 'line') { const val = percent ? (totals[i] ? v / totals[i] : 0) : v; st[i].pos += val; top = st[i].pos; }
        pts.push([...pt(i, top, sc), v, i]);
      });
      s += lineSeries(sr, pts, color, lw, sr.smooth === true, sr.marker || 'circle', (sr.markerSize || 5) * PT);
      for (const p of pts) labels += labelAt(sr, p[3], p[2], p[0], p[1] + (lpos === 'b' ? 500 : lpos === 'ctr' ? 300 : -200), lpos, { anchor: lpos === 'l' ? 'end' : lpos === 'r' ? 'start' : 'middle' });
    }
  }
  if (xy) {
    const maxSize = kind === 'bubble' ? Math.max(1e-9, ...chart.series.flatMap(sr => (sr.sizes || sr.values).filter(v => num(v) !== null))) : 1;
    chart.series.forEach((sr, k) => {
      const color = seriesColor(chart, k);
      const sc = scaleOf(sr);
      const pts = [];
      sr.values.forEach((v, i) => {
        if (num(v) === null) return;
        pts.push([px0 + xsc.pos(xs[k][i]) * pw, valPx(v, sc), v, i, (sr.sizes || sr.values)[i]]);
      });
      if (kind === 'bubble') {
        const maxR = Math.min(pw, ph) / 8 * ((chart.bubbleScale ?? 100) / 100);
        for (const p of pts) {
          const sz = num(p[4]);
          if (sz === null || sz < 0) continue;
          const r = maxR * Math.sqrt(sz / maxSize);
          s += `<circle cx="${r1(p[0])}" cy="${r1(p[1])}" r="${r1(r)}" fill="${sr.color === 'none' ? 'none' : color}" fill-opacity="0.6" stroke="${sr.line && sr.line !== 'none' ? sr.line : color}" stroke-width="${r1((sr.lineWidth ?? 0.75) * PT)}"/>`;
          labels += labelAt(sr, p[3], sz, p[0], p[1] + 300, '');
        }
      } else {
        const style = chart.style;
        const lines = (style === 'lineMarker' || style === 'line' || style === 'smoothMarker' || style === 'smooth') && sr.lineWidth !== 0;
        const smooth = sr.smooth !== null && sr.smooth !== undefined ? sr.smooth : style === 'smooth' || style === 'smoothMarker';
        const marker = sr.marker || (style === 'line' || style === 'smooth' ? 'none' : 'circle');
        const lw = (sr.lineWidth ?? 2) * PT;
        s += lineSeries(sr, pts, color, lines ? lw : 0, smooth, marker, (sr.markerSize || 5) * PT);
        for (const p of pts) labels += labelAt(sr, p[3], p[2], p[0], p[1] - 200, '');
      }
    });
  }
  if (stock) {
    const [hi, lo, cl] = chart.series.length === 4 ? [1, 2, 3] : [0, 1, 2];
    const op = chart.series.length === 4 ? 0 : -1;
    const bw = Math.min(band * 0.5, 900);
    for (let i = 0; i < n; i++) {
      const v = k => num(chart.series[k]?.values[i]);
      const H = v(hi);
      const L = v(lo);
      const Cc = v(cl);
      if (H === null || L === null) continue;
      const x = catPx(i);
      s += `<line x1="${r1(x)}" y1="${r1(valPx(H, sc1))}" x2="${r1(x)}" y2="${r1(valPx(L, sc1))}" stroke="#000" stroke-width="20"/>`;
      if (op >= 0 && v(op) !== null && Cc !== null) {
        const o = v(op);
        const up = Cc >= o;
        const ya = valPx(Math.max(o, Cc), sc1);
        const yb = valPx(Math.min(o, Cc), sc1);
        s += `<rect x="${r1(x - bw / 2)}" y="${r1(ya)}" width="${r1(bw)}" height="${r1(Math.max(yb - ya, 10))}" fill="${up ? '#fff' : '#000'}" stroke="#000" stroke-width="20"/>`;
      } else if (Cc !== null) {
        s += `<line x1="${r1(x)}" y1="${r1(valPx(Cc, sc1))}" x2="${r1(x + bw / 2)}" y2="${r1(valPx(Cc, sc1))}" stroke="#000" stroke-width="40"/>`;
      }
    }
  }
  s += `</g><g data-part="labels">${labels}</g>`;
  // ---- axes: lines, ticks, labels, titles
  s += '<g data-part="axes">';
  const axisLineColor = AXIS_GREY;
  const tickLen = 120;
  const tick = (kindT, x, y, horiz, inward) => {
    if (kindT === 'none') return '';
    const out = kindT === 'out' || kindT === 'cross' ? tickLen : 0;
    const inn = kindT === 'in' || kindT === 'cross' ? tickLen : 0;
    return horiz ? gridLine(x, y - inn * inward, x, y + out * inward, axisLineColor, 60) : gridLine(x - out * inward, y, x + inn * inward, y, axisLineColor, 60);
  };
  const lbl = (ax) => lsz(ax);
  // value axis
  const drawVal = (sc, ax, g) => {
    if (ax.hidden) return '';
    let o = '';
    const code = valCode(ax, sc);
    if (horizontal) {
      const yy = g === 2 ? py0 : py1;
      if (ax.line) o += gridLine(px0, yy, px1, yy, axisLineColor, 75);
      for (const v of sc.ticks) {
        const p = px0 + sc.pos(v) * pw;
        o += tick(ax.majorTick, p, yy, true, g === 2 ? -1 : 1);
        if (ax.labelPos !== 'none') o += text(formatNumber(v, code), p, g === 2 ? py0 - 150 : py1 + lbl(ax) * 1.25, lbl(ax), 'middle', '#333', 'data-part="tick-label"');
      }
      for (const v of sc.minor) o += tick(ax.minorTick, px0 + sc.pos(v) * pw, yy, true, g === 2 ? -1 : 1);
    } else {
      const xx = g === 2 ? px1 : px0;
      if (ax.line) o += gridLine(xx, py0, xx, py1, axisLineColor, 75);
      for (const v of sc.ticks) {
        const p = py1 - sc.pos(v) * ph;
        o += tick(ax.majorTick, xx, p, false, g === 2 ? -1 : 1);
        if (ax.labelPos !== 'none') o += text(formatNumber(v, code), g === 2 ? xx + 150 : xx - 150, p + lbl(ax) * 0.33, lbl(ax), g === 2 ? 'start' : 'end', '#333', 'data-part="tick-label"');
      }
      for (const v of sc.minor) o += tick(ax.minorTick, xx, py1 - sc.pos(v) * ph, false, g === 2 ? -1 : 1);
    }
    return o;
  };
  s += drawVal(sc1, valAx, 1);
  if (sc2) s += drawVal(sc2, val2Ax, 2);
  // category axis (or the x axis of a scatter chart)
  if (xy) {
    if (!catAx.hidden) {
      const code = catAx.numFmt && catAx.numFmt !== 'General' ? catAx.numFmt : null;
      const yy = catAx.labelPos === 'high' ? py0 : py1;
      if (catAx.line) s += gridLine(px0, py1, px1, py1, axisLineColor, 75);
      for (const v of xsc.ticks) {
        const p = px0 + xsc.pos(v) * pw;
        s += tick(catAx.majorTick, p, py1, true, 1);
        if (catAx.labelPos !== 'none') s += text(formatNumber(v, code), p, catAx.labelPos === 'high' ? py0 - 150 : yy + lbl(catAx) * 1.25, lbl(catAx), 'middle', '#333', 'data-part="tick-label"');
      }
    }
  } else if (!catAx.hidden) {
    const z1 = zeroOf(sc1);
    const lowSide = catAx.labelPos === 'low';
    const highSide = catAx.labelPos === 'high';
    if (horizontal) {
      if (catAx.line) s += gridLine(z1, py0, z1, py1, axisLineColor, 75);
      const every = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(ph / (lbl(catAx) * 1.4)))));
      for (let i = 0; i <= n; i++) {
        const t = i / Math.max(n, 1);
        const p = py1 - (catAx.reverse ? 1 - t : t) * ph;
        s += tick(catAx.majorTick, z1, p, false, 1);
      }
      chart.categories.forEach((c, i) => {
        if (catAx.labelPos === 'none' || i % every) return;
        const xx = highSide ? px1 + 150 : lowSide ? px0 - 150 : z1 - 150;
        s += text(c, xx, catPx(i) + lbl(catAx) * 0.33, lbl(catAx), highSide ? 'start' : 'end', '#333', 'data-part="tick-label"');
      });
    } else {
      if (catAx.line) s += gridLine(px0, z1, px1, z1, axisLineColor, 75);
      for (let i = 0; i <= n; i++) {
        const t = allArea && n > 1 ? i / (n - 1) : i / Math.max(n, 1);
        if (i > n - (allArea && n > 1 ? 0 : 0)) continue;
        s += tick(catAx.majorTick, px0 + (catAx.reverse ? 1 - t : t) * pw, z1, true, 1);
      }
      const every = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(pw / (Math.max(1, ...chart.categories.map(c => tw(c, lbl(catAx)))) + 300)))));
      chart.categories.forEach((c, i) => {
        if (catAx.labelPos === 'none' || i % every) return;
        const yy = highSide ? py0 - 150 : lowSide ? py1 + lbl(catAx) * 1.25 : z1 + lbl(catAx) * 1.25;
        s += text(c, catPx(i), yy, lbl(catAx), 'middle', '#333', 'data-part="tick-label"');
      });
    }
  }
  // titles
  const titleSize = 1000;
  if (chart.xTitle) s += text(chart.xTitle, (px0 + px1) / 2, y1 - 300, titleSize, 'middle', '#000', 'data-part="axis-title"');
  if (chart.yTitle) s += `<text transform="translate(${r1(x0 + 700)} ${r1((py0 + py1) / 2)}) rotate(-90)" text-anchor="middle" ${font(titleSize, 'fill="#000" data-part="axis-title"')}>${esc(chart.yTitle)}</text>`;
  if (chart.y2Title && hasSecond) {
    if (horizontal) s += text(chart.y2Title, (px0 + px1) / 2, y0 + 700, titleSize, 'middle', '#000', 'data-part="axis-title"');
    else s += `<text transform="translate(${r1(x1 - 500)} ${r1((py0 + py1) / 2)}) rotate(90)" text-anchor="middle" ${font(titleSize, 'fill="#000" data-part="axis-title"')}>${esc(chart.y2Title)}</text>`;
  }
  s += '</g>';
  return s;
}

function lineSeries(sr, pts, color, lw, smooth, marker, msize) {
  let s = '';
  if (pts.length > 1 && lw > 0) {
    const d = smooth ? smoothPath(pts) : `M${pts.map(p => `${r1(p[0])} ${r1(p[1])}`).join('L')}`;
    s += `<path d="${d}" fill="none" stroke="${color}" stroke-width="${r1(lw)}" stroke-linejoin="round" stroke-linecap="round"${dashAttr(sr.dash, lw)}/>`;
  }
  for (const p of pts) s += markerSvg(marker === 'auto' ? 'circle' : marker, p[0], p[1], msize, color, color);
  return s;
}
