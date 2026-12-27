// Charts that follow a table (표와 연결된 차트). A chart model may carry `link: {table, r0, c0, r1, c1, byRow}`: the
// instance id of a table (`tid` of its item; the files keep it) and the block of cells the data come from. The first row
// and the first column of the block are names, the rest numbers (as 표로 차트 만들기 reads them).
//
// `syncCharts` runs inside editor.commit: a table that the edit changed brings its charts up to date in the same undo step.
// Rows and columns added to or removed from the block are followed by the cells that are in it (their list keys). A table
// that is gone leaves the chart with its data and the link (it works again if the table comes back). No DOM here.

import * as M from './model.js';
import * as T from './tables.js';
import { finalItems } from './trackmodel.js';
import { parseChartNumber } from './tables3.js';

const MAX_SERIES = 50;
const MAX_CATEGORIES = 500;

const clone = v => JSON.parse(JSON.stringify(v));

// ------------------------------------------------------------ what a document holds --

const cache = new WeakMap(); // paragraph -> {tables, charts} of it and the lists below, or null

function scan(p) {
  let found = cache.get(p);
  if (found !== undefined) return found;
  found = null;
  const add = (tables, charts) => {
    if (!tables.length && !charts.length) return;
    found ||= { tables: [], charts: [] };
    for (const t of tables) found.tables.push(t);
    for (const c of charts) found.charts.push(c);
  };
  for (const it of p.items) {
    if ('t' in it) continue;
    if (it.kind === 'table') add([it], []);
    else if (it.kind === 'ole' && it.chart?.link) add([], [it]);
    for (const l of it.lists || []) {
      for (const inner of l.paragraphs) {
        const x = scan(inner);
        if (x) add(x.tables, x.charts);
      }
    }
  }
  cache.set(p, found);
  return found;
}

// {tables, charts}: every table item and every linked chart item of the document, in reading order.
export function inventory(doc) {
  const tables = [];
  const charts = [];
  const visit = paragraphs => {
    for (const p of paragraphs) {
      const x = scan(p);
      if (!x) continue;
      for (const t of x.tables) tables.push(t);
      for (const c of x.charts) charts.push(c);
    }
  };
  for (const s of doc.sections) {
    visit(s.paragraphs);
    for (const mp of s.masterPages || []) visit(mp.paragraphs);
  }
  return { tables, charts };
}

export const findTable = (doc, tid) => (tid ? inventory(doc).tables.find(t => t.tid === tid) || null : null);

// ------------------------------------------------------------------------ data --

const clean = (s, limit) => [...String(s)].filter(ch => ch.charCodeAt(0) >= 32 || ch === '\t').join('').replace(/\s+/g, ' ').trim().slice(0, limit);

// The text of a cell as it reads now (what a tracked change deleted is not part of it).
export const cellValue = c => c.paragraphs.map(p => finalItems(p).filter(i => 't' in i).map(i => i.t).join('')).join('\n');

// The data of the linked block of the table `t`: {categories, series: [{name, values}]}, or null when the block is smaller
// than two rows by two columns. A text that is no number is a gap (null).
export function linkData(t, link) {
  const r = { r0: link.r0, c0: link.c0, r1: Math.min(link.r1, t.rows - 1), c1: Math.min(link.c1, t.cols - 1) };
  const rows = r.r1 - r.r0 + 1;
  const cols = r.c1 - r.c0 + 1;
  if (!(rows >= 2 && cols >= 2)) return null;
  const g = T.gridOf(t);
  const text = (y, q) => {
    const c = g.owner[r.r0 + y][r.c0 + q];
    return c && c.row === r.r0 + y && c.col === r.c0 + q ? cellValue(c) : ''; // (the rest of a merged cell is empty)
  };
  const value = (y, q) => {
    const v = parseChartNumber(text(y, q));
    return v === null || Math.abs(v) >= 1e15 ? null : v;
  };
  const down = Math.min(rows - 1, link.byRow ? MAX_SERIES : MAX_CATEGORIES);
  const across = Math.min(cols - 1, link.byRow ? MAX_CATEGORIES : MAX_SERIES);
  const rowNames = Array.from({ length: down }, (_, y) => clean(text(y + 1, 0), 100));
  const colNames = Array.from({ length: across }, (_, q) => clean(text(0, q + 1), 100));
  const [catNames, serNames] = link.byRow ? [colNames, rowNames] : [rowNames, colNames];
  return {
    categories: catNames.map((s, i) => s || `항목 ${i + 1}`),
    series: serNames.map((s, k) => ({ name: s || `계열 ${k + 1}`, values: catNames.map((_, i) => (link.byRow ? value(k + 1, i + 1) : value(i + 1, k + 1))) })),
  };
}

// The chart with the data `data`, its formatting kept (a series keeps the settings of the one with its name, else of the
// one at its place). A chart that cannot take the data (주식형 with another number of series) stays as it is.
export function applyData(chart, data) {
  let series = data.series;
  if (chart.type === 'pie' || chart.type === 'doughnut') series = series.slice(0, 1);
  if (chart.type === 'stock' && series.length !== chart.series.length && ![3, 4].includes(series.length)) return chart;
  const xy = chart.type === 'scatter' || chart.type === 'bubble';
  const categories = xy ? data.categories.map((c, i) => (parseChartNumber(c) === null ? String(i + 1) : String(parseChartNumber(c)))) : data.categories.slice();
  const taken = new Set();
  const byName = series.map(s => {
    const i = chart.series.findIndex((o, j) => o.name === s.name && !taken.has(j));
    if (i >= 0) taken.add(i);
    return i;
  });
  const out = series.map((s, k) => {
    let from = byName[k];
    if (from < 0 && k < chart.series.length && !taken.has(k)) { from = k; taken.add(k); }
    let base;
    if (from >= 0) base = chart.series[from];
    else {
      base = { ...chart.series[chart.series.length - 1] };
      for (const key of ['color', 'line']) base[key] = null;
      delete base.pointColors;
    }
    const entry = { ...base, name: s.name, values: s.values.slice() };
    delete entry.xs;
    if (chart.type === 'bubble') entry.sizes = s.values.map((v, i) => base.sizes?.[i] ?? (v === null ? null : Math.abs(v)));
    if (entry.pointColors) entry.pointColors = entry.pointColors.slice(0, categories.length);
    return entry;
  });
  if (out.length && out.every(s => s.axis === 'secondary')) out.forEach(s => { s.axis = null; });
  const axes = { ...(chart.axes || {}) };
  if (!out.some(s => s.axis === 'secondary')) delete axes.val2;
  return { ...chart, categories, series: out, axes };
}

const sameData = (a, b) => JSON.stringify([a.categories, a.series]) === JSON.stringify([b.categories, b.series]);

// ------------------------------------------------------------- following the block --

const cellId = c => c.key || c.tmp;

// The block of `link` after the rows or columns of the table changed from `before` to `after`.
export function followBlock(before, after, link) {
  if (before.rows === after.rows && before.cols === after.cols) return link;
  const now = new Map(after.lists.map(c => [cellId(c), c]));
  const survivors = before.lists
    .filter(c => c.row >= link.r0 && c.row <= link.r1 && c.col >= link.c0 && c.col <= link.c1)
    .map(c => now.get(cellId(c))).filter(Boolean);
  if (!survivors.length) return link;
  const lo = key => Math.min(...survivors.map(c => c[key]));
  const hi = (key, span) => Math.max(...survivors.map(c => c[key] + c[span] - 1));
  const out = { ...link };
  if (before.rows !== after.rows) {
    out.r0 = link.r0 === 0 ? 0 : lo('row');
    out.r1 = link.r1 >= before.rows - 1 ? after.rows - 1 : hi('row', 'rowSpan');
  }
  if (before.cols !== after.cols) {
    out.c0 = link.c0 === 0 ? 0 : lo('col');
    out.c1 = link.c1 >= before.cols - 1 ? after.cols - 1 : hi('col', 'colSpan');
  }
  return out;
}

// ------------------------------------------------------------------- the commit --

export function newTableId(used) {
  let id;
  do id = 1 + Math.floor(Math.random() * 0x7ffffffe); while (used.has(id));
  return id;
}

// The document with the item of control `c` replaced by fn(item).
export function replaceItem(doc, c, fn) {
  const at = M.indexOf(doc).ctrls.get(c);
  if (!at) return doc;
  const p = M.paragraphsOf(doc, at.list)[at.para];
  const items = p.items.slice();
  items[at.item] = fn(items[at.item]);
  return M.withPara(doc, at.list, at.para, { ...p, items, lines: null });
}

// The id a chart can be linked to `table` with: its own, unless it has none or shares it with another table.
export function ownId(doc, table) {
  const tables = inventory(doc).tables;
  if (table.tid && tables.filter(t => t.tid === table.tid).length < 2) return table.tid;
  return newTableId(new Set(tables.map(t => t.tid)));
}

// Two tables with the same id that a chart is linked to (a copy came in): all but the one that had it before get a new one, and a chart that came
// with a copied table follows the copy.
function distinctIds(before, doc, old, now) {
  const seen = new Map();
  for (const t of now.tables) if (t.tid) seen.set(t.tid, [...(seen.get(t.tid) || []), t]);
  let used = null;
  let next = doc;
  const referenced = new Set(now.charts.map(c => c.chart.link.table));
  for (const [tid, list] of seen) {
    if (list.length < 2 || !referenced.has(tid)) continue; // (ids of a file that no chart uses stay as they are)
    const owner = old.tables.find(t => t.tid === tid)?.c;
    const keep = list.find(t => t.c === owner) || list[0];
    used ||= new Set(seen.keys());
    const added = now.charts.filter(c => c.chart.link.table === tid && !M.indexOf(before).ctrls.has(c.c));
    let first = true;
    for (const t of list) {
      if (t === keep) continue;
      const id = newTableId(used);
      used.add(id);
      next = replaceItem(next, t.c, it => ({ ...it, tid: id }));
      if (first && !M.indexOf(before).ctrls.has(t.c)) {
        for (const c of added) next = replaceItem(next, c.c, it => ({ ...it, chart: { ...it.chart, link: { ...it.chart.link, table: id } } }));
        first = false;
      }
    }
  }
  return next;
}

// {doc, broken}: `doc` (the result of an edit of `before`) with the linked charts brought up to date; `broken` is the
// number of charts whose table this edit removed.
export function syncCharts(before, doc) {
  if (before === doc) return { doc, broken: 0 };
  let now = inventory(doc);
  if (!now.charts.length) return { doc, broken: 0 };
  const old = inventory(before);
  let next = distinctIds(before, doc, old, now);
  if (next !== doc) now = inventory(next);
  const oldTables = new Map(old.tables.filter(t => t.tid).map(t => [t.tid, t]));
  const oldCharts = new Map(old.charts.map(c => [c.c, c]));
  const tables = new Map(now.tables.filter(t => t.tid).map(t => [t.tid, t]));
  let broken = 0;
  for (const item of now.charts) {
    const link = item.chart.link;
    const table = tables.get(link.table);
    const was = oldTables.get(link.table);
    if (!table) { if (was) broken += 1; continue; }
    if (table === was || item.chart.legacy) continue;
    // a chart the edit itself changed (the dialog) has its data already
    const prior = oldCharts.get(item.c);
    if (prior && prior !== item && JSON.stringify(prior.chart.link) !== JSON.stringify(link)) continue;
    const block = was ? followBlock(was, table, link) : link;
    const data = linkData(table, block);
    let chart = block === link ? item.chart : { ...item.chart, link: block };
    if (data) {
      const updated = applyData(chart, data);
      if (!sameData(updated, chart)) chart = updated;
    }
    if (chart !== item.chart && JSON.stringify(chart) !== JSON.stringify(item.chart)) next = replaceItem(next, item.c, it => ({ ...it, chart: clone(chart) }));
  }
  return { doc: next, broken };
}
