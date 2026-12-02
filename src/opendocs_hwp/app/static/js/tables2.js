// Table operations of round 2 (pure functions on a table item, see tables.js): resizing, equal sizes,
// splitting and joining, block formulas, sorting. Each returns a new table (or a plan / {error}).

import { newTmp } from './model.js';
import * as T from './tables.js';

export const MIN_COL = 200; // HWPUNIT, the narrowest column a drag or a key may leave
export const STEP = 283; // 1 mm: one key press of Ctrl+arrow
export const FINE_STEP = 28; // 0.1 mm

const { cellList, sum } = T;

// ------------------------------------------------------------ geometry --

// The table with the cell widths from `colW` (column widths); heights stay as they are.
export function withWidths(t, colW) {
  const mapped = new Map();
  for (const c of cellList(t)) {
    const width = sum(colW, c.col, c.colSpan);
    mapped.set(c, width === c.width ? c : { ...c, width });
  }
  return { ...t, width: sum(colW, 0, colW.length), lists: t.lists.map(l => mapped.get(l) || l) };
}

// The table with the cell heights from `rowH` (row heights); widths stay as they are.
export function withHeights(t, rowH) {
  const mapped = new Map();
  for (const c of cellList(t)) {
    const height = c.rowSpan > 1 ? sum(rowH, c.row, c.rowSpan) : rowH[c.row];
    mapped.set(c, height === c.height ? c : { ...c, height });
  }
  return { ...t, height: sum(rowH, 0, rowH.length), lists: t.lists.map(l => mapped.get(l) || l) };
}

// Move the border at column boundary `k` (1..cols; cols is the right edge of the table) by `delta`.
// mode 'trade': the two columns beside it give and take (the table keeps its width; at the right edge the
// last column grows); 'only': just the column to its left changes and the table grows or shrinks.
export function resizeColumn(t, k, delta, mode = 'trade') {
  if (!(k >= 1 && k <= t.cols)) return null;
  const colW = T.colWidths(t);
  let d = Math.round(delta);
  if (mode === 'trade' && k < t.cols) {
    d = Math.max(MIN_COL - colW[k - 1], Math.min(d, colW[k] - MIN_COL));
    colW[k - 1] += d;
    colW[k] -= d;
  } else {
    d = Math.max(d, MIN_COL - colW[k - 1]);
    colW[k - 1] += d;
  }
  return d ? withWidths(t, colW) : null;
}

// Move the border at row boundary `k` (1..rows) by `delta`. `shown` are the heights as laid out (a row is at least
// as tall as its text); the rows the border touches start from those, all other rows keep their stored height.
// mode 'only': the row above changes and the table grows or shrinks; 'trade': the row below gives and takes.
export function resizeRow(t, k, delta, mode = 'only', shown = null) {
  if (!(k >= 1 && k <= t.rows)) return null;
  const stored = T.rowHeights(t);
  const rowH = stored.slice();
  const eff = i => Math.max(stored[i], shown ? shown[i] : 0);
  rowH[k - 1] = eff(k - 1);
  let d = Math.round(delta);
  if (mode === 'trade' && k < t.rows) {
    rowH[k] = eff(k);
    d = Math.max(T.MIN_HEIGHT - rowH[k - 1], Math.min(d, rowH[k] - T.MIN_HEIGHT));
    rowH[k - 1] += d;
    rowH[k] -= d;
  } else {
    d = Math.max(d, T.MIN_HEIGHT - rowH[k - 1]);
    rowH[k - 1] += d;
  }
  return d ? withHeights(t, rowH) : null;
}

// Columns c0..c1 get the same width (their total stays).
export function equalWidths(t, c0, c1) {
  const colW = T.colWidths(t);
  const n = c1 - c0 + 1;
  if (n < 2) return null;
  const total = sum(colW, c0, n);
  const each = Math.floor(total / n);
  for (let q = c0; q <= c1; q++) colW[q] = q === c1 ? total - each * (n - 1) : each;
  return withWidths(t, colW);
}

export function equalHeights(t, r0, r1, shown = null) {
  const stored = T.rowHeights(t);
  const rowH = stored.map((h, i) => (i >= r0 && i <= r1 && shown ? Math.max(h, shown[i]) : h));
  const n = r1 - r0 + 1;
  if (n < 2) return null;
  const total = sum(rowH, r0, n);
  const each = Math.floor(total / n);
  for (let r = r0; r <= r1; r++) rowH[r] = r === r1 ? total - each * (n - 1) : each;
  return withHeights(t, rowH);
}

// The table scaled to `width` x `height` (null: keep that one).
export function scaleTo(t, width, height) {
  const rowH = T.rowHeights(t);
  let out = t;
  if (width && width !== t.width) {
    const colW = T.colWidths(t);
    const total = sum(colW, 0, colW.length);
    const next = colW.map(w => Math.max(Math.round(w * width / total), 1));
    next[next.length - 1] = Math.max(width - sum(next, 0, next.length - 1), 1);
    out = withWidths(out, next);
  }
  if (height && height !== t.height) {
    const total = sum(rowH, 0, rowH.length);
    const next = rowH.map(h => Math.max(Math.round(h * height / total), T.MIN_HEIGHT));
    next[next.length - 1] = Math.max(height - sum(next, 0, next.length - 1), T.MIN_HEIGHT);
    out = withHeights(out, next);
  }
  return out;
}

// 줄/칸 개수 정하기: rows and columns are added or removed at the end.
export function setGrid(t, rows, cols) {
  let out = t;
  while (out.rows < rows) out = T.insertRow(out, out.rows, out.rows - 1);
  while (out.cols < cols) out = T.insertCol(out, out.cols, out.cols - 1);
  if (out.rows > rows) out = T.deleteRows(out, rows, out.rows - 1);
  if (out && out.cols > cols) out = T.deleteCols(out, cols, out.cols - 1);
  return out;
}

// ------------------------------------------------------- split and join --

const fresh = (c, dRow) => {
  const { key, ...rest } = c;
  return { ...rest, tmp: newTmp(), row: c.row - dRow };
};

// Cut the table before row `row` into {top, bottom}; null when a cell reaches over the cut.
export function splitTableAt(t, row) {
  if (!(row >= 1 && row < t.rows)) return null;
  const cells = cellList(t);
  if (cells.some(c => c.row < row && c.row + c.rowSpan > row)) return null;
  const rowH = T.rowHeights(t);
  const top = cells.filter(c => c.row < row);
  const bottom = cells.filter(c => c.row >= row).map(c => fresh(c, row));
  const topT = { ...t, rows: row, height: sum(rowH, 0, row), lists: [...top, ...T.captionLists(t)] };
  if (t.caption) topT.caption = { ...t.caption, list: top.length };
  const tmp = newTmp();
  const { caption, key, ...rest } = t;
  const bottomT = { ...rest, tmp, c: `~${tmp}`, rows: t.rows - row, height: sum(rowH, row, t.rows - row), lists: bottom };
  return { top: topT, bottom: bottomT };
}

// `b` appended below `a` (same number of columns; b takes a's column widths). The cells of b are new.
export function joinTables(a, b) {
  if (a.cols !== b.cols) return null;
  const colW = T.colWidths(a);
  const bb = withWidths(b, colW);
  const rowH = [...T.rowHeights(a), ...T.rowHeights(bb)];
  const cells = [...cellList(a), ...cellList(bb).map(c => fresh({ ...c, row: c.row + a.rows }, 0))];
  return T.finish(a, cells, colW, rowH);
}

// ------------------------------------------------------------- numbers --

export const cellText = c => c.paragraphs.map(p => p.items.filter(i => 't' in i).map(i => i.t).join('')).join('\n');

// A number written in a cell ("1,234.5", "-3", "(7)"), or null.
export function parseNumber(text) {
  let s = String(text).replace(/[\s,]/g, '');
  if (/^\(.*\)$/.test(s)) s = `-${s.slice(1, -1)}`;
  return /^[+-]?(\d+\.?\d*|\.\d+)$/.test(s) ? Number(s) : null;
}

export function formatNumber(n) {
  const r = Math.round(n * 1e6) / 1e6;
  return String(Object.is(r, -0) ? 0 : r);
}

// The cell with its text replaced (the first paragraph is kept, the others go).
export function withText(c, text) {
  const first = c.paragraphs[0];
  const cs = first.items.find(i => 't' in i)?.cs ?? first.ecs ?? 0;
  return { ...c, paragraphs: [{ ...first, items: text ? [{ t: text, cs }] : [] }] };
}

export const OPS = {
  sum: { label: '합계', run: v => v.reduce((a, b) => a + b, 0) },
  avg: { label: '평균', run: v => v.reduce((a, b) => a + b, 0) / v.length },
  prod: { label: '곱', run: v => v.reduce((a, b) => a * b, 1) },
};

// Block formula: where the results go and what they say. A block of several rows gets one result per column in
// the row below it; a one-row block (or a column with no room below) gets one result in the cell to its right.
// -> {writes: [{cell, text}]} or {error}.
export function calcPlan(t, rect, op) {
  const r = T.expandRect(t, rect);
  const g = T.gridOf(t);
  const rows = r.r1 - r.r0 + 1;
  const cols = r.c1 - r.c0 + 1;
  if (rows * cols < 2) return { error: '계산할 셀을 두 개 이상 블록으로 지정하세요.' };
  const numbers = cells => {
    const out = [];
    for (const c of new Set(cells)) {
      const n = parseNumber(cellText(c));
      if (n !== null) out.push(n);
    }
    return out;
  };
  const writes = [];
  const put = (cell, values) => {
    if (cell && values.length) writes.push({ cell, text: formatNumber(OPS[op].run(values)) });
  };
  const below = r.r1 + 1 < t.rows;
  const right = r.c1 + 1 < t.cols;
  if (rows > 1 && below) {
    for (let q = r.c0; q <= r.c1; q++) {
      const cells = [];
      for (let y = r.r0; y <= r.r1; y++) cells.push(g.owner[y][q]);
      if (q === r.c0 || g.owner[r.r1 + 1][q] !== g.owner[r.r1 + 1][q - 1]) put(g.owner[r.r1 + 1][q], numbers(cells));
    }
  } else if (right) {
    const cells = [];
    for (let y = r.r0; y <= r.r1; y++) for (let q = r.c0; q <= r.c1; q++) cells.push(g.owner[y][q]);
    put(g.owner[r.r1][r.c1 + 1], numbers(cells));
  } else {
    return { error: '결과를 넣을 칸이 블록의 아래나 오른쪽에 없습니다.' };
  }
  if (!writes.length) return { error: '블록에 계산할 숫자가 없습니다.' };
  return { writes };
}

// The table with each {cell, text} of `writes` written into its cell.
export function writeCells(t, writes) {
  const by = new Map(writes.map(w => [w.cell, w.text]));
  return { ...t, lists: t.lists.map(l => (by.has(l) ? withText(l, by.get(l)) : l)) };
}

// ------------------------------------------------------------- sorting --

// Sort the rows of the block by the text of column `col` (a grid column inside the block). Only the contents
// move. Numbers compare as numbers (text that is no number goes last); `numeric` false compares as text.
// -> {table} or {error}.
export function sortRows(t, rect, col, { descending = false, numeric = true } = {}) {
  const r = T.expandRect(t, rect);
  if (r.r1 === r.r0) return { error: '정렬하려면 줄이 두 개 이상 필요합니다.' };
  if (col < r.c0 || col > r.c1) return { error: '기준 칸이 블록 밖에 있습니다.' };
  const g = T.gridOf(t);
  const lines = [];
  for (let y = r.r0; y <= r.r1; y++) {
    const cells = [];
    for (let q = r.c0; q <= r.c1; q++) {
      const c = g.owner[y][q];
      if (c.rowSpan > 1) return { error: '세로로 합쳐진 셀이 있어 정렬할 수 없습니다.' };
      if (c.col === q || q === r.c0) cells.push(c);
    }
    lines.push(cells);
  }
  const shape = line => line.map(c => c.colSpan).join(',');
  if (lines.some(l => shape(l) !== shape(lines[0]))) return { error: '줄마다 합쳐진 칸의 모양이 달라 정렬할 수 없습니다.' };
  const at = lines[0].findIndex(c => col >= c.col && col < c.col + c.colSpan);
  const keys = lines.map(l => cellText(l[at]).trim());
  const order = lines.map((_, i) => i);
  const cmp = (a, b) => {
    let v;
    if (numeric) {
      const x = parseNumber(keys[a]);
      const y = parseNumber(keys[b]);
      if (x === null || y === null) return x === null && y === null ? 0 : x === null ? 1 : -1; // text last
      v = x - y;
    } else {
      v = keys[a].localeCompare(keys[b], 'ko');
    }
    return descending ? -v : v;
  };
  order.sort((a, b) => cmp(a, b) || a - b);
  if (order.every((v, i) => v === i)) return { table: t };
  const moved = new Map();
  order.forEach((from, to) => lines[to].forEach((c, j) => moved.set(c, { ...c, paragraphs: lines[from][j].paragraphs })));
  return { table: { ...t, lists: t.lists.map(l => moved.get(l) || l) } };
}
