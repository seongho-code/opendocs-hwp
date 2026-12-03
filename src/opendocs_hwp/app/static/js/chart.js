// Charts (차트) and OLE objects in the editor: drawing a chart from its data as SVG, the 차트 데이터 dialog (type, title,
// legend, data labels and the data table) and 차트 넣기.
//
// A chart is an object item of `kind: 'ole'` with `chart: {type, grouping, title, legend, labels, categories, series,
// readonlyType, legacy}` (see app/ole.py and opendocs_hwp/chart.py). Objects of this kind are laid out and selected like
// pictures (layout.js emits them as 'picture' entries), so moving, resizing and placing needs no code here; this file
// draws them (`renderOleEntry`, called by render.js) and edits the data. Other OLE objects draw their preview picture
// (`item.src`, made by the server from the object's metafile or bitmap).
//
// New charts follow the new-control protocol (app/common.py): `tmp`, `cs`, `kind: 'ole'`, `c: "~<tmp>"`, `inline: true`,
// `chart`.

import * as M from './model.js';
import { flatten } from './layout.js';
import { fontStack } from './fonts.js';

export const PALETTE = ['#4472c4', '#ed7d31', '#a5a5a5', '#ffc000', '#5b9bd5', '#70ad47', '#264478', '#9e480e', '#636363', '#997300'];
export const CHART_TYPES = [['col', '세로 막대'], ['bar', '가로 막대'], ['line', '꺾은선'], ['area', '영역'], ['pie', '원형'], ['doughnut', '도넛']];
const LEGENDS = [['', '없음'], ['r', '오른쪽'], ['l', '왼쪽'], ['t', '위'], ['b', '아래']];
const DEFAULT_W = 32250; // 113.8 mm, 한글's default chart size
const DEFAULT_H = 18750;
const MAX_ROWS = 500;
const MAX_COLS = 50;

const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = s => String(s).replace(/[&<>"']/g, c => ESC[c]);
const r1 = v => Math.round(v * 10) / 10;

const seriesColor = (chart, k) => chart.series[k]?.color || PALETTE[k % PALETTE.length];

// A number as text for axes and labels: at most 6 significant digits, no trailing zeros.
export function fmt(v) {
  if (v === null || v === undefined || !Number.isFinite(v)) return '';
  const s = String(Number(v.toPrecision(6)));
  return s.includes('e') ? v.toExponential(2) : s;
}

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

function valueRange(chart) {
  const stacked = chart.grouping === 'stacked' && ['col', 'bar', 'area', 'line'].includes(chart.type);
  let lo = 0;
  let hi = 0;
  const n = chart.categories.length;
  if (stacked) {
    for (let i = 0; i < n; i++) {
      let pos = 0;
      let neg = 0;
      for (const s of chart.series) { const v = s.values[i] || 0; if (v >= 0) pos += v; else neg += v; }
      hi = Math.max(hi, pos);
      lo = Math.min(lo, neg);
    }
  } else {
    for (const s of chart.series) for (const v of s.values) if (typeof v === 'number') { hi = Math.max(hi, v); lo = Math.min(lo, v); }
  }
  return [lo, hi];
}

// The chart as SVG elements in a w x h box (units: HWPUNIT, 1000 = 10 pt), origin at the box's top left.
export function chartSvg(chart, w, h, family = fontStack('')) {
  const FS = 1000; // base font size
  const font = (size, extra = '') => `style="font-family:${esc(family)};font-size:${size}px" ${extra}`;
  let s = '';
  const pad = Math.min(w, h) * 0.03;
  let x0 = pad;
  let y0 = pad;
  let x1 = w - pad;
  let y1 = h - pad;
  const pie = chart.type === 'pie' || chart.type === 'doughnut';
  const n = chart.categories.length;

  if (chart.title) {
    const lines = chart.title.split('\n');
    lines.forEach((t, i) => { s += `<text x="${r1(w / 2)}" y="${r1(y0 + 1300 + i * 1500)}" text-anchor="middle" ${font(1400, 'font-weight="bold" fill="#000"')}>${esc(t)}</text>`; });
    y0 += 1500 * lines.length + 500;
  }
  // legend
  const entries = pie ? chart.categories.map((c, i) => [c, PALETTE[i % PALETTE.length]]) : chart.series.map((sr, k) => [sr.name, seriesColor(chart, k)]);
  if (chart.legend && entries.length) {
    const lw = Math.min(w * 0.3, Math.max(...entries.map(([t]) => [...String(t)].length * 640)) + 1500);
    const lh = entries.length * 1500;
    const entry = (t, color, x, y) => `<rect x="${r1(x)}" y="${r1(y - 700)}" width="600" height="600" fill="${color}"/>` +
      `<text x="${r1(x + 850)}" y="${r1(y - 150)}" ${font(FS, 'fill="#000"')}>${esc(t)}</text>`;
    if (chart.legend === 'r' || chart.legend === 'l') {
      const lx = chart.legend === 'r' ? x1 - lw : x0;
      let ly = y0 + (y1 - y0 - lh) / 2 + 1000;
      for (const [t, c] of entries) { s += entry(t, c, lx + 300, ly); ly += 1500; }
      if (chart.legend === 'r') x1 -= lw + 300; else x0 += lw + 300;
    } else {
      const widths = entries.map(([t]) => [...String(t)].length * 640 + 1700);
      const total = widths.reduce((a, b) => a + b, 0);
      let lx = x0 + Math.max(0, (x1 - x0 - total) / 2);
      const ly = chart.legend === 't' ? y0 + 1000 : y1 - 400;
      entries.forEach(([t, c], i) => { s += entry(t, c, lx, ly); lx += widths[i]; });
      if (chart.legend === 't') y0 += 1700; else y1 -= 1700;
    }
  }
  if (pie) return s + pieSvg(chart, x0, y0, x1, y1, font, FS);

  // axes
  const horizontal = chart.type === 'bar';
  const [lo, hi] = valueRange(chart);
  const sc = niceScale(lo, hi, 5);
  const ticks = [];
  for (let v = sc.min; v <= sc.max + sc.step / 1e6; v += sc.step) ticks.push(Math.abs(v) < sc.step / 1e6 ? 0 : v);
  const labelW = Math.max(...ticks.map(v => fmt(v).length)) * 560 + 300;
  const catW = Math.max(0, ...chart.categories.map(c => [...String(c)].length)) * 560 + 300;
  const xt = chart.xTitle ? 1500 : 0;
  const yt = chart.yTitle ? 1500 : 0;
  let px0;
  let py1;
  if (horizontal) { px0 = x0 + catW + yt; py1 = y1 - 1500 - xt; } else { px0 = x0 + labelW + yt; py1 = y1 - 1500 - xt; }
  const px1 = x1 - 400;
  const py0 = y0 + 300;
  if (px1 - px0 < 500 || py1 - py0 < 500) return s;
  const pw = px1 - px0;
  const ph = py1 - py0;
  const val = v => (horizontal ? px0 + (v - sc.min) / (sc.max - sc.min) * pw : py1 - (v - sc.min) / (sc.max - sc.min) * ph);
  const band = (horizontal ? ph : pw) / Math.max(n, 1);
  const catPos = i => (chart.type === 'area' && n > 1 ? (i / (n - 1)) * pw : (i + 0.5) * band);
  // grid and value axis labels
  for (const v of ticks) {
    const p = val(v);
    if (horizontal) {
      s += `<line x1="${r1(p)}" y1="${r1(py0)}" x2="${r1(p)}" y2="${r1(py1)}" stroke="#d9d9d9" stroke-width="10"/>`;
      s += `<text x="${r1(p)}" y="${r1(py1 + 1200)}" text-anchor="middle" ${font(900, 'fill="#333"')}>${esc(fmt(v))}</text>`;
    } else {
      s += `<line x1="${r1(px0)}" y1="${r1(p)}" x2="${r1(px1)}" y2="${r1(p)}" stroke="#d9d9d9" stroke-width="10"/>`;
      s += `<text x="${r1(px0 - 150)}" y="${r1(p + 300)}" text-anchor="end" ${font(900, 'fill="#333"')}>${esc(fmt(v))}</text>`;
    }
  }
  // series
  const nser = chart.series.length;
  const stacked = chart.grouping === 'stacked';
  const labelTxt = (v, x, y, anchor = 'middle') => (chart.labels && typeof v === 'number'
    ? `<text x="${r1(x)}" y="${r1(y)}" text-anchor="${anchor}" ${font(900, 'fill="#222"')}>${esc(fmt(v))}</text>` : '');
  const acc = Array(n).fill(0);
  const accNeg = Array(n).fill(0);
  chart.series.forEach((sr, k) => {
    const color = seriesColor(chart, k);
    if (chart.type === 'col' || chart.type === 'bar') {
      const bw = stacked ? band / 2.5 : band / (nser + 1.5);
      sr.values.forEach((v, i) => {
        if (typeof v !== 'number') return;
        let a = 0;
        let b = v;
        if (stacked) { if (v >= 0) { a = acc[i]; b = a + v; acc[i] = b; } else { a = accNeg[i]; b = a + v; accNeg[i] = b; } }
        if (horizontal) {
          // the first category is at the bottom, and so is the first series of a group
          const yy = py1 - (i + 1) * band + (stacked ? (band - bw) / 2 : (band - bw * nser) / 2 + (nser - 1 - k) * bw);
          const xa = val(Math.min(a, b));
          const xb = val(Math.max(a, b));
          s += `<rect x="${r1(xa)}" y="${r1(yy)}" width="${r1(xb - xa)}" height="${r1(bw)}" fill="${color}"/>`;
          s += labelTxt(v, stacked ? (xa + xb) / 2 : xb + 100, yy + bw / 2 + 300, stacked ? 'middle' : 'start');
        } else {
          const off = stacked ? (band - bw) / 2 : (band - bw * nser) / 2 + k * bw;
          const xx = px0 + i * band + off;
          const ya = val(Math.max(a, b));
          const yb = val(Math.min(a, b));
          s += `<rect x="${r1(xx)}" y="${r1(ya)}" width="${r1(bw)}" height="${r1(yb - ya)}" fill="${color}"/>`;
          s += labelTxt(v, stacked ? xx + bw / 2 : xx + bw / 2, stacked ? (ya + yb) / 2 + 300 : ya - 150);
        }
      });
    } else {
      const pts = [];
      sr.values.forEach((v, i) => {
        if (typeof v !== 'number') return;
        let top = v;
        if (stacked) { acc[i] += v; top = acc[i]; }
        pts.push([px0 + catPos(i), val(top), v, i]);
      });
      if (chart.type === 'area') {
        if (pts.length > 1) {
          const base = val(Math.max(sc.min, Math.min(0, sc.max)));
          const d = `M${r1(pts[0][0])} ${r1(base)}` + pts.map(p => `L${r1(p[0])} ${r1(p[1])}`).join('') + `L${r1(pts[pts.length - 1][0])} ${r1(base)}Z`;
          s += `<path d="${d}" fill="${color}" fill-opacity="0.75" stroke="${color}" stroke-width="20"/>`;
        }
      } else {
        if (pts.length > 1) s += `<polyline points="${pts.map(p => `${r1(p[0])},${r1(p[1])}`).join(' ')}" fill="none" stroke="${color}" stroke-width="40" stroke-linejoin="round"/>`;
        for (const p of pts) s += `<circle cx="${r1(p[0])}" cy="${r1(p[1])}" r="110" fill="${color}"/>`;
      }
      for (const p of pts) s += labelTxt(p[2], p[0], p[1] - 220);
    }
  });
  // axes and category labels
  const zero = val(Math.max(sc.min, Math.min(0, sc.max)));
  if (horizontal) {
    s += `<line x1="${r1(zero)}" y1="${r1(py0)}" x2="${r1(zero)}" y2="${r1(py1)}" stroke="#555" stroke-width="14"/>`;
    s += `<line x1="${r1(px0)}" y1="${r1(py1)}" x2="${r1(px1)}" y2="${r1(py1)}" stroke="#555" stroke-width="14"/>`;
    chart.categories.forEach((c, i) => { s += `<text x="${r1(px0 - 150)}" y="${r1(py1 - (i + 0.5) * band + 300)}" text-anchor="end" ${font(900, 'fill="#333"')}>${esc(c)}</text>`; });
  } else {
    s += `<line x1="${r1(px0)}" y1="${r1(py0)}" x2="${r1(px0)}" y2="${r1(py1)}" stroke="#555" stroke-width="14"/>`;
    s += `<line x1="${r1(px0)}" y1="${r1(zero)}" x2="${r1(px1)}" y2="${r1(zero)}" stroke="#555" stroke-width="14"/>`;
    const every = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(pw / 1700))));
    chart.categories.forEach((c, i) => {
      if (i % every === 0) s += `<text x="${r1(px0 + catPos(i))}" y="${r1(py1 + 1200)}" text-anchor="middle" ${font(900, 'fill="#333"')}>${esc(c)}</text>`;
    });
  }
  if (chart.xTitle) s += `<text x="${r1((px0 + px1) / 2)}" y="${r1(y1 - 300)}" text-anchor="middle" ${font(1000, 'fill="#000"')}>${esc(horizontal ? chart.yTitle || chart.xTitle : chart.xTitle)}</text>`;
  if (chart.yTitle) s += `<text transform="translate(${r1(x0 + 700)} ${r1((py0 + py1) / 2)}) rotate(-90)" text-anchor="middle" ${font(1000, 'fill="#000"')}>${esc(chart.yTitle)}</text>`;
  return s;
}

function pieSvg(chart, x0, y0, x1, y1, font, FS) {
  const values = (chart.series[0]?.values || []).map(v => (typeof v === 'number' && v > 0 ? v : 0));
  const total = values.reduce((a, b) => a + b, 0);
  const cx = (x0 + x1) / 2;
  const cy = (y0 + y1) / 2;
  const r = Math.max(0, Math.min(x1 - x0, y1 - y0) / 2 - 300);
  if (!total || r <= 0) return '';
  let s = '';
  let a = -Math.PI / 2;
  const hole = chart.type === 'doughnut' ? r * 0.5 : 0;
  values.forEach((v, i) => {
    if (!v) return;
    const da = (v / total) * Math.PI * 2;
    const b = a + da;
    const color = chart.series[0].pointColors?.[i] || PALETTE[i % PALETTE.length];
    const P = (rad, ang) => `${r1(cx + rad * Math.cos(ang))} ${r1(cy + rad * Math.sin(ang))}`;
    const big = da > Math.PI ? 1 : 0;
    if (da >= Math.PI * 2 - 1e-6) {
      s += hole ? `<path d="M${P(r, 0)}A${r} ${r} 0 1 1 ${P(r, Math.PI)}A${r} ${r} 0 1 1 ${P(r, 0)}ZM${P(hole, 0)}A${hole} ${hole} 0 1 0 ${P(hole, Math.PI)}A${hole} ${hole} 0 1 0 ${P(hole, 0)}Z" fill-rule="evenodd" fill="${color}" stroke="#fff" stroke-width="20"/>`
        : `<circle cx="${r1(cx)}" cy="${r1(cy)}" r="${r1(r)}" fill="${color}" stroke="#fff" stroke-width="20"/>`;
    } else if (hole) {
      s += `<path d="M${P(r, a)}A${r} ${r} 0 ${big} 1 ${P(r, b)}L${P(hole, b)}A${hole} ${hole} 0 ${big} 0 ${P(hole, a)}Z" fill="${color}" stroke="#fff" stroke-width="20"/>`;
    } else {
      s += `<path d="M${r1(cx)} ${r1(cy)}L${P(r, a)}A${r} ${r} 0 ${big} 1 ${P(r, b)}Z" fill="${color}" stroke="#fff" stroke-width="20"/>`;
    }
    if (chart.labels) {
      const mid = (a + b) / 2;
      const rr = hole ? (r + hole) / 2 : r * 0.65;
      s += `<text x="${r1(cx + rr * Math.cos(mid))}" y="${r1(cy + rr * Math.sin(mid) + 300)}" text-anchor="middle" ${font(FS * 0.9, 'fill="#fff"')}>${esc(fmt(Math.round(v / total * 1000) / 10))}%</text>`;
    }
    a = b;
  });
  return s;
}

// Called by render.js for a picture entry of an OLE item: the chart, or null to draw the preview picture.
export function renderOleEntry(e, ctx) {
  const it = e.item;
  if (!it?.chart || !it.chart.series?.length || !it.chart.categories?.length) return null;
  const id = `${ctx.prefix}chart${ctx.n++}`;
  ctx.defs += `<clipPath id="${id}"><rect x="${r1(e.x)}" y="${r1(e.y)}" width="${r1(e.w)}" height="${r1(e.h)}"/></clipPath>`;
  return `<g class="chart" clip-path="url(#${id})"><rect x="${r1(e.x)}" y="${r1(e.y)}" width="${r1(e.w)}" height="${r1(e.h)}" fill="#fff"/>` +
    `<g transform="translate(${r1(e.x)} ${r1(e.y)})">${chartSvg(it.chart, e.w, e.h)}</g></g>`;
}

// ------------------------------------------------------------------ editor --

const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (v === true) el.setAttribute(k, '');
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids) el.append(kid);
  return el;
};

const cloneChart = c => JSON.parse(JSON.stringify(c));

export function defaultChart(type = 'col') {
  const pie = type === 'pie' || type === 'doughnut';
  const data = [[4.3, 2.5, 3.5, 4.5], [2.4, 4.4, 1.8, 2.8], [2, 2, 3, 5]];
  return {
    type, grouping: 'clustered', title: '', legend: 'r', labels: false, readonlyType: false, xTitle: '', yTitle: '',
    categories: ['항목 1', '항목 2', '항목 3', '항목 4'],
    series: (pie ? data.slice(0, 1) : data).map((values, k) => ({ name: `계열 ${k + 1}`, values, color: null })),
  };
}

// A new chart item (new-control protocol) with character shape `cs`, inline at the default size.
export function newChartItem(cs, chart) {
  const tmp = M.newTmp();
  return {
    tmp, c: `~${tmp}`, cs, kind: 'ole', inline: true, width: DEFAULT_W, height: DEFAULT_H,
    zOrder: 0, outMargin: [0, 0, 0, 0], className: '한글 차트',
    pos: { vertRelTo: 'PARA', vertAlign: 'TOP', horzRelTo: 'COLUMN', horzAlign: 'LEFT', vertOffset: 0, horzOffset: 0,
      flowWithText: true, textWrap: 'TOP_AND_BOTTOM' },
    chart: cloneChart(chart),
  };
}

const methods = {
  // {item, list, para, off, index} when the selection is exactly one chart.
  selectedChart() {
    const sel = this.selectedObject?.();
    return sel && sel.item.kind === 'ole' && sel.item.chart ? sel : null;
  },

  // The chart `ctrl` with a new model (one undo step).
  setChart(ctrl, chart) {
    const at = M.indexOf(this.doc).ctrls.get(ctrl);
    if (!at) return false;
    const p = M.paragraphsOf(this.doc, at.list)[at.para];
    const items = p.items.slice();
    items[at.item] = { ...items[at.item], chart: cloneChart(chart) };
    this.commit(M.withPara(this.doc, at.list, at.para, { ...p, items, lines: null }), this.sel);
    return true;
  },

  // Insert a new chart at the caret (replacing the selection); the chart ends up selected.
  insertChart(chart) {
    const { doc, pos } = this.withoutSelection();
    const item = newChartItem(this.typingShape(doc, pos), chart);
    const r = M.insertChunks(doc, pos, [[item]]);
    const start = { list: pos.list, para: pos.para, off: pos.off };
    this.commit(r.doc, { anchor: start, focus: { ...start, off: start.off + 1 } });
    return item;
  },

  // The 차트 dialog: edits the selected chart, or makes a new one at the caret.
  openChartDialog(type = 'col') {
    const sel = this.selectedChart();
    return openChartDialog(this, sel ? sel.item : null, type);
  },
};

function parseNumber(text) {
  const t = String(text).trim().replace(/,/g, '');
  if (t === '') return null;
  const v = Number(t);
  if (!Number.isFinite(v)) throw new Error(`숫자가 아닌 값이 있습니다: ${text}`);
  return v;
}

export function openChartDialog(editor, item, type = 'col') {
  document.getElementById('chart-dialog')?.remove();
  const orig = item ? item.chart : defaultChart(type);
  const legacy = !!orig.legacy;
  const model = cloneChart(orig);
  const typeSel = h('select', { id: 'ch-type', disabled: orig.readonlyType && !!item });
  for (const [v, label] of CHART_TYPES) typeSel.append(h('option', { value: v, text: label }));
  if (!CHART_TYPES.some(([v]) => v === model.type)) typeSel.append(h('option', { value: model.type, text: model.type === 'other' ? '기타' : model.type }));
  typeSel.value = model.type;
  const stacked = h('input', { id: 'ch-stacked', type: 'checkbox' });
  stacked.checked = model.grouping === 'stacked';
  const title = h('textarea', { id: 'ch-title', rows: '1', class: 'ch-title' });
  title.value = model.title || '';
  const legend = h('select', { id: 'ch-legend' });
  for (const [v, label] of LEGENDS) legend.append(h('option', { value: v, text: label }));
  legend.value = model.legend || '';
  const labels = h('input', { id: 'ch-labels', type: 'checkbox' });
  labels.checked = !!model.labels;
  const xTitle = h('input', { id: 'ch-xtitle', type: 'text', value: model.xTitle || '', class: 'ch-axis' });
  const yTitle = h('input', { id: 'ch-ytitle', type: 'text', value: model.yTitle || '', class: 'ch-axis' });
  const table = h('table', { id: 'ch-table', class: 'ch-table' });
  const preview = h('div', { id: 'ch-preview', class: 'ch-preview' });
  const err = h('div', { id: 'ch-error', class: 'dlg-error', role: 'alert' });
  const addRow = h('button', { type: 'button', id: 'ch-add-row', text: '항목 추가' });
  const addCol = h('button', { type: 'button', id: 'ch-add-col', text: '계열 추가' });

  // the table inputs write straight into `model`; structure changes redraw the table
  function readInputs() {
    model.categories = [...table.querySelectorAll('input.ch-cat')].map(i => i.value);
    const names = [...table.querySelectorAll('input.ch-name')].map(i => i.value);
    model.series.forEach((s, k) => {
      s.name = names[k] ?? s.name;
      s.values = [...table.querySelectorAll(`input.ch-val[data-col="${k}"]`)].map(i => i.value);
    });
  }
  function numeric() {
    const out = cloneChart(model);
    out.series.forEach(s => { s.values = s.values.map(v => (typeof v === 'number' || v === null ? v : parseNumber(v))); });
    return out;
  }
  function refresh() {
    let chart;
    try { chart = numeric(); err.textContent = ''; } catch (e) { err.textContent = e.message; chart = null; }
    if (chart) {
      chart.type = typeSel.value;
      chart.grouping = stacked.checked ? 'stacked' : 'clustered';
      chart.title = title.value;
      chart.legend = legend.value;
      chart.labels = labels.checked;
      chart.xTitle = xTitle.value;
      chart.yTitle = yTitle.value;
      if ((chart.type === 'pie' || chart.type === 'doughnut') && chart.series.length > 1) chart.series = chart.series.slice(0, 1);
      const W = 3600;
      const H = 2200;
      preview.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W * 10} ${H * 10}" width="${W / 8}" height="${H / 8}">` +
        `<rect width="${W * 10}" height="${H * 10}" fill="#fff" stroke="#ccc" stroke-width="20"/>${chartSvg(chart, W * 10, H * 10)}</svg>`;
    }
    stacked.disabled = legacy || ['pie', 'doughnut', 'other'].includes(typeSel.value) || (orig.readonlyType && !!item);
  }
  function build() {
    table.textContent = '';
    const head = h('tr', {}, h('th', { text: '' }));
    model.series.forEach((s, k) => {
      const name = h('input', { type: 'text', class: 'ch-name', value: s.name, 'aria-label': `계열 ${k + 1} 이름`, disabled: legacy });
      const del = h('button', { type: 'button', class: 'ch-del ch-del-col', 'data-col': String(k), title: '이 계열 지우기', text: '×', disabled: legacy || model.series.length <= 1 });
      head.append(h('th', {}, name, del));
    });
    table.append(head);
    model.categories.forEach((c, i) => {
      const tr = h('tr', {}, h('th', {},
        h('input', { type: 'text', class: 'ch-cat', value: c, 'aria-label': `항목 ${i + 1} 이름`, disabled: legacy }),
        h('button', { type: 'button', class: 'ch-del ch-del-row', 'data-row': String(i), title: '이 항목 지우기', text: '×', disabled: legacy || model.categories.length <= 1 })));
      model.series.forEach((s, k) => tr.append(h('td', {}, h('input', {
        type: 'text', inputmode: 'decimal', class: 'ch-val num', 'data-col': String(k), 'data-row': String(i),
        value: s.values[i] === null || s.values[i] === undefined ? '' : String(s.values[i]), disabled: legacy }))));
      table.append(tr);
    });
    addRow.disabled = legacy || model.categories.length >= MAX_ROWS;
    addCol.disabled = legacy || model.series.length >= MAX_COLS || ['pie', 'doughnut'].includes(typeSel.value);
    refresh();
  }
  build();
  table.addEventListener('input', () => { readInputs(); refresh(); });
  table.addEventListener('click', ev => {
    const b = ev.target.closest('button.ch-del');
    if (!b) return;
    readInputs();
    if (b.dataset.col !== undefined) model.series.splice(Number(b.dataset.col), 1);
    else {
      const i = Number(b.dataset.row);
      model.categories.splice(i, 1);
      model.series.forEach(s => s.values.splice(i, 1));
    }
    build();
  });
  addRow.addEventListener('click', () => {
    readInputs();
    model.categories.push(`항목 ${model.categories.length + 1}`);
    model.series.forEach(s => s.values.push(null));
    build();
  });
  addCol.addEventListener('click', () => {
    readInputs();
    model.series.push({ name: `계열 ${model.series.length + 1}`, values: model.categories.map(() => null), color: null });
    build();
  });
  for (const el of [typeSel, stacked, title, legend, labels, xTitle, yTitle]) {
    el.addEventListener('input', () => {
      if (el === typeSel) {
        const pie = ['pie', 'doughnut'].includes(typeSel.value);
        if (pie && model.series.length > 1) { readInputs(); model.series = model.series.slice(0, 1); build(); return; }
        addCol.disabled = legacy || pie;
      }
      refresh();
    });
  }
  const row = (label, ...controls) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);
  const dlg = h('dialog', { id: 'chart-dialog', class: 'fmt-dialog ch-dialog' });
  const form = h('form', { method: 'dialog' }, h('h2', { text: item ? '차트 데이터 편집' : '차트 넣기' }),
    legacy ? h('p', { class: 'ch-note', text: '이 차트는 구형 한글 형식입니다. 데이터를 볼 수만 있고 고칠 수 없습니다.' }) : '',
    h('div', { class: 'grid' },
      row('종류', typeSel, h('label', { class: 'inline' }, stacked, ' 누적')),
      row('제목', title),
      row('범례', legend, h('label', { class: 'inline' }, labels, ' 데이터 레이블')),
      row('축 제목', h('label', { class: 'inline' }, 'X', xTitle), h('label', { class: 'inline' }, 'Y', yTitle))),
    h('div', { class: 'ch-tablewrap' }, table), h('div', { class: 'ch-tools' }, addRow, addCol), preview, err,
    h('div', { class: 'buttons' }, h('button', { type: 'button', id: 'chart-dialog-cancel', text: '취소' }),
      legacy ? '' : h('button', { type: 'submit', id: 'chart-dialog-ok', class: 'primary', text: item ? '설정' : '넣기' })));
  dlg.append(form);
  document.body.append(dlg);
  form.addEventListener('submit', ev => {
    ev.preventDefault();
    readInputs();
    let chart;
    try { chart = numeric(); } catch (e) { err.textContent = e.message; return; }
    chart.type = typeSel.value;
    chart.grouping = stacked.checked && !stacked.disabled ? 'stacked' : 'clustered';
    chart.title = title.value;
    chart.legend = legend.value;
    chart.labels = labels.checked;
    chart.xTitle = xTitle.value;
    chart.yTitle = yTitle.value;
    if (['pie', 'doughnut'].includes(chart.type) && chart.series.length > 1) chart.series = chart.series.slice(0, 1);
    if (item) {
      if (JSON.stringify(chart) !== JSON.stringify(orig)) editor.setChart(item.c, chart);
    } else {
      editor.insertChart(chart);
    }
    dlg.close();
  });
  dlg.querySelector('#chart-dialog-cancel').addEventListener('click', () => dlg.close());
  dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
  dlg.showModal();
  title.focus();
  return dlg;
}

export function installCharts(Editor) {
  const proto = Editor.prototype;
  Object.assign(proto, methods);

  // double-click on a chart opens its data dialog (other objects keep the properties dialog)
  const props = proto.openObjectDialog;
  proto.openObjectDialog = function (...args) {
    const sel = this.selectedChart();
    if (sel && this.chartDialogWanted) { this.chartDialogWanted = false; this.openChartDialog(); return true; }
    return props.call(this, ...args);
  };
  const mouse = proto.pictureMouseDown;
  proto.pictureMouseDown = function (e) {
    this.chartDialogWanted = e.detail >= 2;
    try { return mouse.call(this, e); } finally { this.chartDialogWanted = false; }
  };

  const objectKey = proto.objectKey;
  proto.objectKey = function (e) {
    if (this.selectedChart() && e.key === 'Enter' && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      this.openChartDialog();
      return true;
    }
    return objectKey.call(this, e);
  };

  // the rotate handle makes no sense for OLE objects
  const handleAt = proto.handleAt;
  proto.handleAt = function (rect, cx, cy) {
    const hit = handleAt.call(this, rect, cx, cy);
    return hit === 'rot' && rect.item?.kind === 'ole' ? null : hit;
  };
}

// The toolbar button.
export function setupChartUi(editor) {
  const b = document.getElementById('tb-chart');
  if (!b) return;
  b.addEventListener('mousedown', e => e.preventDefault());
  b.addEventListener('click', () => { editor.openChartDialog(); });
}

export { flatten };
