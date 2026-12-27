// Charts (차트) and OLE objects in the editor: drawing a chart from its data as SVG, the 차트 데이터 dialog (type, title,
// legend, data labels and the data table) and 차트 넣기.
//
// A chart is an object item of `kind: 'ole'` with `chart: {type, grouping, is3d, view3d, title, legend, labels,
// categories, series, link, readonlyType, legacy}` (see app/ole.py and opendocs_hwp/chart.py). Objects of this kind are laid out and selected like
// pictures (layout.js emits them as 'picture' entries), so moving, resizing and placing needs no code here; this file
// draws them (`renderOleEntry`, called by render.js) and edits the data. Other OLE objects draw their preview picture
// (`item.src`, made by the server from the object's metafile or bitmap).
//
// New charts follow the new-control protocol (app/common.py): `tmp`, `cs`, `kind: 'ole'`, `c: "~<tmp>"`, `inline: true`,
// `chart`.

import * as M from './model.js';
import { flatten } from './layout.js';
import { fontStack } from './fonts.js';
import { openChartFormatDialog } from './chartfmt.js';

import { chartSvg, PALETTE, PALETTES, fmt, niceScale, normChart } from './chartsvg.js';
import { defaultView } from './chart3d.js';
import { inventory, findTable, linkData, applyData, replaceItem, newTableId, cellValue } from './chartlink.js';

export { chartSvg, PALETTE, PALETTES, fmt, niceScale };
// [value, label, type, style]: the kinds of the 종류 list
export const CHART_KINDS = [
  ['col', '세로 막대', 'col', ''], ['bar', '가로 막대', 'bar', ''], ['line', '꺾은선', 'line', ''], ['area', '영역', 'area', ''],
  ['pie', '원형', 'pie', ''], ['doughnut', '도넛', 'doughnut', ''],
  ['scatter:marker', '분산형 (표식만)', 'scatter', 'marker'], ['scatter:lineMarker', '분산형 (직선·표식)', 'scatter', 'lineMarker'],
  ['scatter:smoothMarker', '분산형 (곡선·표식)', 'scatter', 'smoothMarker'], ['scatter:line', '분산형 (직선)', 'scatter', 'line'],
  ['scatter:smooth', '분산형 (곡선)', 'scatter', 'smooth'],
  ['radar', '방사형', 'radar', 'standard'], ['radar:marker', '방사형 (표식)', 'radar', 'marker'], ['radar:filled', '방사형 (채움)', 'radar', 'filled'],
  ['bubble', '거품형', 'bubble', ''], ['stock', '주식형 (고가·저가·종가)', 'stock', ''], ['combo', '콤보 (막대+꺾은선)', 'col', ''],
];
export const CHART_TYPES = CHART_KINDS.map(([v, l]) => [v, l]);
export const TYPES_3D = ['col', 'bar', 'line', 'area', 'pie']; // kinds with a 3-D form
const SHAPES = [['box', '상자'], ['cylinder', '원통'], ['cone', '원뿔'], ['coneToMax', '원뿔 (최댓값까지)'], ['pyramid', '피라미드'], ['pyramidToMax', '피라미드 (최댓값까지)']];
const LEGENDS = [['', '없음'], ['r', '오른쪽'], ['l', '왼쪽'], ['t', '위'], ['b', '아래'], ['tr', '오른쪽 위']];
const DEFAULT_W = 32250; // 113.8 mm, 한글's default chart size
const DEFAULT_H = 18750;
const MAX_ROWS = 500;
const MAX_COLS = 50;

const r1 = v => Math.round(v * 10) / 10;

// Called by render.js for a picture entry of an OLE item: the chart, or null to draw the preview picture.
export function renderOleEntry(e, ctx) {
  const it = e.item;
  if (!it?.chart || !it.chart.series?.length || !it.chart.categories?.length) return null;
  const id = `${ctx.prefix}chart${ctx.n++}`;
  ctx.defs += `<clipPath id="${id}"><rect x="${r1(e.x)}" y="${r1(e.y)}" width="${r1(e.w)}" height="${r1(e.h)}"/></clipPath>`;
  return `<g class="chart" clip-path="url(#${id})"><rect x="${r1(e.x)}" y="${r1(e.y)}" width="${r1(e.w)}" height="${r1(e.h)}" fill="#fff"/>` +
    `<g transform="translate(${r1(e.x)} ${r1(e.y)})">${chartSvg(it.chart, e.w, e.h, fontStack(''))}</g></g>`;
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

  // {linked, table: the table item or null} of a chart model.
  chartLinkState(chart) {
    return { linked: !!chart?.link, table: chart?.link ? findTable(this.doc, chart.link.table) : null };
  },

  // 표와 연결 끊기 of the selected chart (the data stay).
  unlinkChart() {
    const sel = this.selectedChart();
    if (!sel || !sel.item.chart.link || this.readOnly) return false;
    return this.setChart(sel.item.c, { ...sel.item.chart, link: null });
  },

  // 표에서 새로 고침 of the selected chart. -> true or a message
  refreshChart() {
    const sel = this.selectedChart();
    if (!sel || !sel.item.chart.link || this.readOnly) return false;
    const table = findTable(this.doc, sel.item.chart.link.table);
    const data = table && linkData(table, sel.item.chart.link);
    if (!data) {
      const message = table ? '연결한 범위에 읽을 데이터가 없습니다.' : '연결한 표를 찾을 수 없습니다.';
      this.onNotice?.(message);
      return message;
    }
    return this.setChart(sel.item.c, applyData(sel.item.chart, data));
  },

  // The tables of the body a chart can be linked to: [{c, label}].
  linkableTables() {
    return inventory(this.doc).tables.filter(t => /^s\d+$/.test(M.indexOf(this.doc).ctrls.get(t.c)?.list || '') && t.rows >= 2 && t.cols >= 2)
      .map((t, i) => {
        const first = t.lists.map(cellValue).map(s => s.trim()).find(Boolean) || '';
        return { c: t.c, label: `표 ${i + 1} (${t.rows}줄 ${t.cols}칸)${first ? ` ${first.slice(0, 20)}` : ''}` };
      });
  },

  // `chart` linked to the whole table of control `tableCtrl`, with its data, set on the chart `ctrl` (one undo step).
  linkChart(ctrl, chart, tableCtrl, byRow) {
    const at = M.indexOf(this.doc).ctrls.get(tableCtrl);
    if (!at || this.readOnly) return false;
    const table = M.paragraphsOf(this.doc, at.list)[at.para].items[at.item];
    const tid = table.tid || newTableId(new Set(inventory(this.doc).tables.map(t => t.tid)));
    const link = { table: tid, r0: 0, c0: 0, r1: table.rows - 1, c1: table.cols - 1, byRow: !!byRow };
    const data = linkData(table, link);
    if (!data) return false;
    const linked = applyData({ ...chart, link }, data);
    let doc = table.tid ? this.doc : replaceItem(this.doc, tableCtrl, it => ({ ...it, tid }));
    doc = replaceItem(doc, ctrl, it => ({ ...it, chart: cloneChart(linked) }));
    this.commit(doc, this.sel);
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
  // The 차트 모양 dialog of the selected chart.
  openChartFormat() {
    const sel = this.selectedChart();
    return sel ? openChartFormatDialog(this, sel.item) : null;
  },

  // 계열과 항목 바꾸기 of the selected chart (one undo step).
  swapChartData() {
    const sel = this.selectedChart();
    if (!sel || sel.item.chart.legacy || sel.item.chart.link || sel.item.chart.readonlyType || ['pie', 'doughnut', 'stock', 'bubble'].includes(sel.item.chart.type)) return false;
    return this.setChart(sel.item.c, swapRowsColumns(sel.item.chart));
  },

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

// The kind list value of a model.
export function kindValue(c) {
  if (c.type === 'col' && c.series.some(s => s.kind && s.kind !== 'col')) return 'combo';
  if (c.type === 'scatter') return `scatter:${c.style || 'lineMarker'}`;
  if (c.type === 'radar') return c.style && c.style !== 'standard' ? `radar:${c.style}` : 'radar';
  return c.type;
}

// The chart made 3-D or flat again; data, names and colours stay.
export function set3D(chart, on) {
  const c = cloneChart(chart);
  if (on === !!c.is3d) return c;
  if (on) {
    if (!TYPES_3D.includes(c.type)) return c;
    const combo = c.series.some(s => s.kind && s.kind !== c.type);
    c.series.forEach(s => { delete s.axis; if (combo || s.kind) s.kind = c.type; });
    if (c.axes) delete c.axes.val2;
    c.is3d = true;
    c.view3d = defaultView(c.type);
    c.shape = c.type === 'col' || c.type === 'bar' ? 'box' : null;
    c.gapDepth = null;
    c.overlap = null;
    if (c.type === 'line') c.grouping = 'clustered';
    if (c.type === 'pie') { c.series = c.series.slice(0, 1); c.view3d.rotY = c.firstSliceAng || 0; c.firstSliceAng = null; }
    else if (c.labelOpts) c.labelOpts.pos = '';
  } else {
    if (c.type === 'pie') c.firstSliceAng = Math.round(((c.view3d?.rotY || 0) % 360 + 360) % 360);
    c.is3d = false;
    c.view3d = null;
    c.shape = null;
    c.gapDepth = null;
    if (c.grouping === 'standard') c.grouping = 'clustered';
    if ((c.type === 'col' || c.type === 'bar') && c.grouping !== 'clustered') c.overlap = 100;
  }
  return c;
}

// The model turned into the kind `value` of CHART_KINDS: the data are kept where they fit the kind.
export function convertKind(chart, value) {
  const c = cloneChart(chart);
  const [, , type, style] = CHART_KINDS.find(k => k[0] === value) || [value, '', value, ''];
  const n = c.categories.length;
  c.type = type;
  c.style = style;
  if (value !== 'combo') c.series.forEach(s => { delete s.axis; });
  if (!['col', 'bar', 'line', 'area'].includes(type)) { c.grouping = 'clustered'; c.series.forEach(s => { delete s.kind; }); }
  if (type === 'pie' || type === 'doughnut') c.series = c.series.slice(0, 1);
  if (type === 'scatter' || type === 'bubble') {
    if (!c.categories.every(x => String(x).trim() !== '' && Number.isFinite(Number(x)))) c.categories = c.categories.map((_, i) => String(i + 1));
    if (type === 'bubble') c.series.forEach(s => { s.sizes = s.sizes && s.sizes.length === n ? s.sizes : s.values.map(v => (v === null ? null : Math.abs(v))); });
  } else c.series.forEach(s => { delete s.sizes; delete s.xs; });
  if (type === 'stock' && (c.series.length < 3 || c.series.length > 4)) {
    const d = defaultChart('stock');
    c.series = d.series;
    c.categories = d.categories;
  }
  if (value === 'combo') c.series.forEach((s, k) => { s.kind = k === c.series.length - 1 && c.series.length > 1 ? 'line' : 'col'; });
  else if (['col', 'bar', 'line', 'area'].includes(type)) c.series.forEach(s => { s.kind = type; });
  c.axes = defaultAxesFor(c, chart);
  if (c.is3d) {
    if (value === 'combo' || !TYPES_3D.includes(type)) return set3D(c, false);
    if (type === 'line') c.grouping = 'clustered';
    else if (c.grouping === 'standard' && type !== 'col' && type !== 'bar') c.grouping = 'clustered';
    c.shape = type === 'col' || type === 'bar' ? c.shape || 'box' : null;
    if ((type === 'pie') !== (chart.type === 'pie')) c.view3d = defaultView(type);
    if (type !== 'pie' && c.labelOpts) c.labelOpts.pos = '';
  }
  return c;
}

// The axes of a converted chart: the old settings carried over for the roles that stay.
function defaultAxesFor(c, old) {
  if (c.type === 'pie' || c.type === 'doughnut') return {};
  const base = { min: null, max: null, major: null, minor: null, numFmt: null, reverse: false, log: false, gridMajor: false, gridMinor: false, line: true, hidden: false, majorTick: 'out', minorTick: 'none', labelPos: 'nextTo', size: null };
  const sec = c.series.some(s => s.axis === 'secondary');
  const out = { cat: { ...base }, val: { ...base, gridMajor: true } };
  if (sec) out.val2 = { ...base };
  const xy = t => t === 'scatter' || t === 'bubble';
  for (const role of Object.keys(out)) if (old.axes?.[role] && xy(old.type) === xy(c.type)) out[role] = { ...old.axes[role] };
  return out;
}

export function defaultChart(type = 'col', style = '') {
  const cats = ['항목 1', '항목 2', '항목 3', '항목 4'];
  const data = [[4.3, 2.5, 3.5, 4.5], [2.4, 4.4, 1.8, 2.8], [2, 2, 3, 5]];
  let categories = cats;
  let series = data.map((values, k) => ({ name: `계열 ${k + 1}`, values, color: null }));
  if (type === 'pie' || type === 'doughnut') series = series.slice(0, 1);
  else if (type === 'scatter') { categories = ['0.7', '1.8', '2.6', '3.2', '4.1']; series = [{ name: 'Y 값 1', values: [2.7, 3.2, 0.8, 2, 3.6], color: null }, { name: 'Y 값 2', values: [1, 1.9, 2.8, 3.4, 2.2], color: null }]; }
  else if (type === 'bubble') { categories = ['1', '2', '3', '4']; series = [{ name: 'Y 값 1', values: [2.7, 3.2, 1.8, 2.9], sizes: [10, 24, 8, 16], color: null }, { name: 'Y 값 2', values: [1.2, 2.1, 3.3, 1.4], sizes: [14, 6, 20, 9], color: null }]; }
  else if (type === 'stock') { categories = ['1일', '2일', '3일', '4일', '5일']; series = [{ name: '고가', values: [112, 118, 115, 121, 124], color: null }, { name: '저가', values: [104, 108, 106, 112, 115], color: null }, { name: '종가', values: [108, 114, 109, 118, 121], color: null }]; }
  else if (type === 'radar') { categories = ['항목 1', '항목 2', '항목 3', '항목 4', '항목 5']; series = [{ name: '계열 1', values: [4, 3, 5, 2, 4], color: null }, { name: '계열 2', values: [2, 4, 3, 5, 3], color: null }]; }
  const c = { type, style: style || (type === 'scatter' ? 'lineMarker' : type === 'radar' ? 'standard' : ''), grouping: 'clustered', title: '', legend: 'r', labels: false, readonlyType: false, xTitle: '', yTitle: '', categories, series };
  return normChart({ ...c, axes: defaultAxesFor(c, {}) });
}

// The text of a paste (a 한글 table, a spreadsheet or plain tab-separated text) as rows of cells.
export function parseTsv(text) {
  const rows = String(text).replace(/\r\n?/g, '\n').replace(/\n+$/, '').split('\n').map(r => r.split('\t'));
  return rows.length === 1 && rows[0].length === 1 && rows[0][0] === '' ? [] : rows;
}

// The data table turned: series become categories and the other way round (names and values; colours are not carried).
export function swapRowsColumns(chart) {
  const c = cloneChart(chart);
  return {
    ...c, categories: c.series.map(s => s.name),
    series: c.categories.map((name, i) => ({ name, values: c.series.map(s => (s.values[i] === undefined ? null : s.values[i])), color: null })),
  };
}

export function openChartDialog(editor, item, type = 'col') {
  document.getElementById('chart-dialog')?.remove();
  const orig = item ? item.chart : defaultChart(type);
  let legacy = !!orig.legacy; // until the user converts it
  let model = cloneChart(orig);
  let locked = !!(orig.readonlyType && item);
  const readOnly = !!editor.readOnly;
  let link = orig.link || null;
  const tables = item ? editor.linkableTables() : [];
  let connectTo = null; // a table chosen in this dialog (it gets an id when the dialog is applied)
  const tableNow = () => {
    if (!link) return null;
    if (!connectTo) return findTable(editor.doc, link.table);
    const at = M.indexOf(editor.doc).ctrls.get(connectTo);
    return at ? M.paragraphsOf(editor.doc, at.list)[at.para].items[at.item] : null;
  };
  const fed = () => !!tableNow(); // the data come from the table and are edited there
  const typeSel = h('select', { id: 'ch-type', disabled: locked });
  for (const [v, label] of CHART_TYPES) typeSel.append(h('option', { value: v, text: label }));
  if (!CHART_TYPES.some(([v]) => v === kindValue(model))) typeSel.append(h('option', { value: kindValue(model), text: model.type === 'other' ? '기타' : model.type }));
  typeSel.value = kindValue(model);
  const stacked = h('input', { id: 'ch-stacked', type: 'checkbox' });
  stacked.checked = model.grouping === 'stacked' || model.grouping === 'percent';
  const percent = h('input', { id: 'ch-percent', type: 'checkbox' });
  percent.checked = model.grouping === 'percent';
  const solid = h('input', { id: 'ch-3d', type: 'checkbox' });
  solid.checked = !!model.is3d;
  const depth = h('input', { id: 'ch-depth', type: 'checkbox' });
  depth.checked = model.grouping === 'standard';
  const shape = h('select', { id: 'ch-shape' });
  for (const [v, label] of SHAPES) shape.append(h('option', { value: v, text: label }));
  shape.value = model.shape || 'box';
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
  const swap = h('button', { type: 'button', id: 'ch-swap', text: '행/열 바꾸기', title: '계열과 항목을 서로 바꿉니다' });
  const bubble = () => model.type === 'bubble';
  const isPie = () => model.type === 'pie' || model.type === 'doughnut';

  // the table inputs write straight into `model`; structure changes redraw the table
  function readInputs() {
    model.categories = [...table.querySelectorAll('input.ch-cat')].map(i => i.value);
    const names = [...table.querySelectorAll('input.ch-name')].map(i => i.value);
    model.series.forEach((s, k) => {
      s.name = names[k] ?? s.name;
      s.values = [...table.querySelectorAll(`input.ch-val[data-col="${k}"]`)].map(i => i.value);
      if (bubble()) s.sizes = [...table.querySelectorAll(`input.ch-size[data-col="${k}"]`)].map(i => i.value);
    });
  }
  const linkNote = h('p', { class: 'ch-note', id: 'ch-link-note' });
  const unlink = h('button', { type: 'button', id: 'ch-unlink', text: '표와 연결 끊기' });
  const refreshData = h('button', { type: 'button', id: 'ch-refresh', text: '새로 고침' });
  const pick = h('select', { id: 'ch-link-table', 'aria-label': '연결할 표' });
  for (const t of tables) pick.append(h('option', { value: t.c, text: t.label }));
  const pickBy = h('select', { id: 'ch-link-by', 'aria-label': '계열의 방향' }, h('option', { value: 'col', text: '열마다 한 계열' }), h('option', { value: 'row', text: '줄마다 한 계열' }));
  const connect = h('button', { type: 'button', id: 'ch-link', text: '표와 연결' });
  const linkRow = h('div', { class: 'ch-tools', id: 'ch-link-row' }, unlink, refreshData, pick, pickBy, connect);
  // the data of the linked table, into the model
  function pull() {
    const t = tableNow();
    const data = t && linkData(t, link);
    if (data) model = applyData(model, data);
    return !!data;
  }
  function numeric() {
    const out = cloneChart(model);
    out.series.forEach(s => {
      s.values = s.values.map(v => (typeof v === 'number' || v === null ? v : parseNumber(v)));
      if (s.sizes) s.sizes = s.sizes.map(v => (typeof v === 'number' || v === null ? v : parseNumber(v)));
    });
    return out;
  }
  function collect() {
    let chart = numeric();
    chart.grouping = stacked.checked && !stacked.disabled ? (percent.checked ? 'percent' : 'stacked')
      : depth.checked && !depth.disabled ? 'standard' : 'clustered';
    if (locked) chart.grouping = model.grouping;
    if (chart.is3d && !shape.disabled) chart.shape = shape.value;
    chart.title = title.value;
    chart.legend = legend.value;
    chart.labels = labels.checked;
    chart.xTitle = xTitle.value;
    chart.yTitle = yTitle.value;
    if (isPie() && chart.series.length > 1) chart.series = chart.series.slice(0, 1);
    // stacking sets the bars' overlap with it (100 %); clustered bars go back to 0
    if (item && !chart.is3d && chart.grouping !== orig.grouping && ['col', 'bar'].includes(chart.type)) chart.overlap = chart.grouping === 'clustered' ? 0 : 100;
    if (link || orig.link) chart.link = link;
    return chart;
  }
  function refresh() {
    let chart;
    try { chart = collect(); err.textContent = ''; } catch (e) { err.textContent = e.message; chart = null; }
    if (chart) {
      const W = 3600;
      const H = 2200;
      preview.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W * 10} ${H * 10}" width="${W / 8}" height="${H / 8}">` +
        `<rect width="${W * 10}" height="${H * 10}" fill="#fff" stroke="#ccc" stroke-width="20"/>${chartSvg(chart, W * 10, H * 10)}</svg>`;
    }
    const canStack = ['col', 'bar', 'line', 'area'].includes(model.type) && !(model.is3d && model.type === 'line');
    stacked.disabled = legacy || !canStack || locked;
    percent.disabled = stacked.disabled || !stacked.checked;
    if (!stacked.checked) percent.checked = false;
    solid.disabled = legacy || locked || !TYPES_3D.includes(model.type) || kindValue(model) === 'combo';
    solid.checked = !!model.is3d;
    const bars = model.is3d && (model.type === 'col' || model.type === 'bar');
    depth.disabled = !bars || locked || stacked.checked;
    if (stacked.checked) depth.checked = false;
    depth.parentElement.hidden = !bars;
    shape.disabled = !bars || locked;
    shapeRow.hidden = !bars;
    // the link row
    const table = tableNow();
    linkNote.hidden = !link;
    linkNote.textContent = !link ? '' : table ? '표와 연결된 차트입니다. 데이터는 표에서 고치면 따라 바뀝니다.' : '연결한 표를 찾을 수 없습니다(지워졌습니다). 데이터는 그대로 있습니다.';
    linkRow.hidden = !item || legacy || readOnly;
    unlink.hidden = !link;
    refreshData.hidden = !table;
    pick.hidden = pickBy.hidden = connect.hidden = !!table || !tables.length || locked;
  }
  function build() {
    table.textContent = '';
    const xy = model.type === 'scatter' || model.type === 'bubble';
    const head = h('tr', {}, h('th', { text: xy ? 'X 값' : '' }));
    const fixed = legacy || fed(); // the table of values cannot be typed in
    model.series.forEach((s, k) => {
      const name = h('input', { type: 'text', class: 'ch-name', value: s.name, 'aria-label': `계열 ${k + 1} 이름`, disabled: fixed });
      const del = h('button', { type: 'button', class: 'ch-del ch-del-col', 'data-col': String(k), title: '이 계열 지우기', text: '×', disabled: fixed || model.series.length <= 1 });
      head.append(h('th', {}, name, del));
      if (bubble()) head.append(h('th', { text: `${s.name} 크기` }));
    });
    table.append(head);
    model.categories.forEach((c, i) => {
      const tr = h('tr', {}, h('th', {},
        h('input', { type: 'text', class: 'ch-cat', value: c, 'aria-label': `항목 ${i + 1} 이름`, disabled: fixed }),
        h('button', { type: 'button', class: 'ch-del ch-del-row', 'data-row': String(i), title: '이 항목 지우기', text: '×', disabled: fixed || model.categories.length <= 1 })));
      model.series.forEach((s, k) => {
        tr.append(h('td', {}, h('input', {
          type: 'text', inputmode: 'decimal', class: 'ch-val num', 'data-col': String(k), 'data-row': String(i),
          value: s.values[i] === null || s.values[i] === undefined ? '' : String(s.values[i]), disabled: fixed })));
        if (bubble()) tr.append(h('td', {}, h('input', { type: 'text', inputmode: 'decimal', class: 'ch-size num', 'data-col': String(k), 'data-row': String(i),
          value: s.sizes?.[i] === null || s.sizes?.[i] === undefined ? '' : String(s.sizes[i]), disabled: fixed })));
      });
      table.append(tr);
    });
    addRow.disabled = fixed || model.categories.length >= MAX_ROWS;
    addCol.disabled = fixed || model.series.length >= MAX_COLS || isPie() || model.type === 'stock';
    swap.disabled = fixed || locked || isPie() || model.type === 'stock' || bubble();
    refresh();
  }
  table.addEventListener('input', () => { readInputs(); refresh(); });
  table.addEventListener('click', ev => {
    const b = ev.target.closest('button.ch-del');
    if (!b) return;
    readInputs();
    if (b.dataset.col !== undefined) model.series.splice(Number(b.dataset.col), 1);
    else {
      const i = Number(b.dataset.row);
      model.categories.splice(i, 1);
      model.series.forEach(s => { s.values.splice(i, 1); s.sizes?.splice(i, 1); s.xs?.splice(i, 1); });
    }
    build();
  });
  // Paste a block (a 한글 table, a spreadsheet, tab-separated text) at the cell that has the focus: pasting into a name
  // cell fills names, into a category cell the category column onward. The table grows to take the block.
  function pasteBlock(rows, target) {
    readInputs();
    const wide = bubble() ? 2 : 1;
    let r;
    let col;
    if (target.classList.contains('ch-name')) { r = -1; col = [...table.querySelectorAll('input.ch-name')].indexOf(target) * wide; if (col === 0 && rows.length > 1 && rows[0][0].trim() === '') col = -1; } // an empty corner: the block has its own category column
    else if (target.classList.contains('ch-cat')) { r = [...table.querySelectorAll('input.ch-cat')].indexOf(target); col = -1; }
    else { r = Number(target.dataset.row); col = Number(target.dataset.col) * wide + (target.classList.contains('ch-size') ? 1 : 0); }
    const needRows = Math.min(MAX_ROWS, r + rows.length);
    while (model.categories.length < needRows) {
      model.categories.push(`항목 ${model.categories.length + 1}`);
      model.series.forEach(s => { s.values.push(null); s.sizes?.push(null); });
    }
    const width = Math.max(...rows.map(x => x.length));
    const needCols = Math.min(MAX_COLS, Math.ceil((col + width) / wide));
    while (!isPie() && model.type !== 'stock' && model.series.length < needCols) {
      model.series.push({ name: `계열 ${model.series.length + 1}`, values: model.categories.map(() => null), color: null, ...(bubble() ? { sizes: model.categories.map(() => null) } : {}) });
    }
    rows.forEach((row, i) => row.forEach((v, j) => {
      const rr = r + i;
      const cc = col + j;
      const t = v.trim();
      if (rr === -1 && cc === -1) return;
      if (rr === -1) { if (cc % wide === 0 && model.series[cc / wide]) model.series[cc / wide].name = t; return; }
      if (rr >= model.categories.length) return;
      if (cc === -1) { model.categories[rr] = t; return; }
      const s = model.series[Math.floor(cc / wide)];
      if (!s) return;
      if (cc % wide === 1) s.sizes[rr] = t; else s.values[rr] = t;
    }));
    build();
  }
  table.addEventListener('paste', ev => {
    if (legacy || fed()) return;
    const target = ev.target.closest?.('input');
    const rows = parseTsv(ev.clipboardData?.getData('text/plain') || '');
    if (!target || !rows.length || (rows.length === 1 && rows[0].length === 1)) return;
    ev.preventDefault();
    pasteBlock(rows, target);
  });
  swap.addEventListener('click', () => {
    readInputs();
    if (model.categories.length > MAX_COLS || model.series.length > MAX_ROWS) { err.textContent = '행과 열을 바꾸기에는 항목이 너무 많습니다'; return; }
    model = swapRowsColumns(model);
    build();
  });
  addRow.addEventListener('click', () => {
    readInputs();
    model.categories.push(bubble() || model.type === 'scatter' ? String(model.categories.length + 1) : `항목 ${model.categories.length + 1}`);
    model.series.forEach(s => { s.values.push(null); s.sizes?.push(null); });
    build();
  });
  addCol.addEventListener('click', () => {
    readInputs();
    const last = model.series[model.series.length - 1];
    model.series.push({ name: `계열 ${model.series.length + 1}`, values: model.categories.map(() => null), color: null,
      ...(bubble() ? { sizes: model.categories.map(() => null) } : {}), ...(last?.kind ? { kind: last.kind } : {}) });
    build();
  });
  typeSel.addEventListener('input', () => {
    readInputs();
    let base = model;
    try { base = numeric(); } catch { /* text in a value cell: the old data stay as they are */ }
    model = convertKind(base, typeSel.value);
    pull();
    build();
  });
  solid.addEventListener('input', () => {
    readInputs();
    let base = model;
    try { base = collect(); } catch { /* text in a value cell */ }
    model = set3D(base, solid.checked);
    if (!model.is3d) depth.checked = false;
    shape.value = model.shape || 'box';
    pull();
    build();
  });
  unlink.addEventListener('click', () => { link = null; connectTo = null; build(); });
  refreshData.addEventListener('click', () => { if (pull()) build(); else err.textContent = '연결한 범위에 읽을 데이터가 없습니다.'; });
  connect.addEventListener('click', () => {
    const at = M.indexOf(editor.doc).ctrls.get(pick.value);
    if (!at) return;
    const t = M.paragraphsOf(editor.doc, at.list)[at.para].items[at.item];
    readInputs();
    const next = { table: t.tid || 0, r0: 0, c0: 0, r1: t.rows - 1, c1: t.cols - 1, byRow: pickBy.value === 'row' };
    const data = linkData(t, next);
    if (!data) { err.textContent = '이 표에는 차트로 만들 데이터가 없습니다.'; return; }
    try { model = applyData(numeric(), data); } catch { model = applyData(model, data); }
    connectTo = pick.value;
    link = next;
    build();
  });
  for (const el of [stacked, percent, depth, shape, title, legend, labels, xTitle, yTitle]) el.addEventListener('input', refresh);
  const row = (label, ...controls) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);
  const dlg = h('dialog', { id: 'chart-dialog', class: 'fmt-dialog ch-dialog' });
  const shapeRow = row('모양', shape);
  const convert = h('button', { type: 'button', id: 'ch-convert', text: '새 형식으로 바꿔 고치기' });
  const oldNote = legacy ? h('div', { class: 'ch-note', id: 'ch-old-note' },
    h('p', { text: '이 차트는 구형 한글 형식입니다. 고치려면 새 형식(OOXML)으로 바꿉니다. 차트 종류는 읽을 수 없어 세로 막대로 옮기며, 모양이 조금 달라질 수 있습니다. 되돌리기를 하면 원래 차트로 돌아갑니다.' }),
    readOnly ? '' : convert) : '';
  const ok = h('button', { type: 'submit', id: 'chart-dialog-ok', class: 'primary', text: item ? '설정' : '넣기' });
  ok.hidden = legacy || readOnly;
  const form = h('form', { method: 'dialog' }, h('h2', { text: item ? '차트 데이터 편집' : '차트 넣기' }),
    oldNote, linkNote, linkRow,
    h('div', { class: 'grid' },
      row('종류', typeSel, h('label', { class: 'inline' }, stacked, ' 누적'), h('label', { class: 'inline' }, percent, ' 100%'),
        h('label', { class: 'inline' }, solid, ' 3차원'), h('label', { class: 'inline' }, depth, ' 앞뒤 배치')),
      shapeRow,
      row('제목', title),
      row('범례', legend, h('label', { class: 'inline' }, labels, ' 데이터 레이블')),
      row('축 제목', h('label', { class: 'inline' }, 'X', xTitle), h('label', { class: 'inline' }, 'Y', yTitle))),
    h('div', { class: 'ch-tablewrap' }, table), h('div', { class: 'ch-tools' }, addRow, addCol, swap), preview, err,
    h('div', { class: 'buttons' }, h('button', { type: 'button', id: 'chart-dialog-cancel', text: '취소' }), ok));
  dlg.append(form);
  build();
  convert.addEventListener('click', () => {
    legacy = false;
    locked = false;
    const next = normChart(cloneChart(model));
    delete next.legacy;
    next.readonlyType = false;
    next.axes = defaultAxesFor(next, {});
    model = next;
    typeSel.disabled = false;
    oldNote.querySelector('button').remove();
    ok.hidden = false;
    build();
  });
  document.body.append(dlg);
  dlg.pasteBlock = pasteBlock; // the paste handler of the table, for tests that cannot fill the clipboard
  form.addEventListener('submit', ev => {
    ev.preventDefault();
    readInputs();
    let chart;
    try { chart = collect(); } catch (e) { err.textContent = e.message; return; }
    if (legacy || readOnly) return;
    if (item) {
      // data typed over a chart whose table is gone: it is not fed by it any more
      if (chart.link && !tableNow() && !connectTo && JSON.stringify([chart.categories, chart.series.map(s => s.values)]) !== JSON.stringify([orig.categories, orig.series.map(s => s.values)])) chart.link = null;
      if (connectTo) editor.linkChart(item.c, chart, connectTo, link.byRow);
      else if (JSON.stringify(chart) !== JSON.stringify(orig)) editor.setChart(item.c, chart);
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
