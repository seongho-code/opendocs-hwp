// Table structure operations: pure functions on a table item
// ({rows, cols, width, height, lists: [cells..., captions...]}), each returning a
// new item (cells that did not change are kept as the same objects).
// A cell is a paragraph list {key|tmp, row, col, rowSpan, colSpan, width, height,
// margin, borderFill, vAlign, header, paragraphs}; a cell made here has a tmp
// and no key, the server creates it on saving (see app/common.py).

import { newTmp } from './model.js';

export const MIN_HEIGHT = 282; // 1 mm, the height of an empty row 한글 starts with
export const DEFAULT_IN_MARGIN = [510, 510, 141, 141];

export const cellList = t => (t.lists || []).filter(l => !l.caption);
export const captionLists = t => (t.lists || []).filter(l => l.caption);

export const sum = (a, from, n) => {
  let s = 0;
  for (let i = from; i < from + n; i++) s += a[i] || 0;
  return s;
};

// Column boundaries from the cell widths (as the layout reads them).
export function colWidths(t) {
  const cols = t.cols;
  const cells = cellList(t);
  const xb = new Array(cols + 1).fill(null);
  xb[0] = 0;
  for (let changed = true; changed;) {
    changed = false;
    for (const c of cells) {
      const a = c.col;
      const b = Math.min(c.col + c.colSpan, cols);
      if (xb[a] !== null && xb[b] === null) { xb[b] = xb[a] + c.width; changed = true; }
      else if (xb[b] !== null && xb[a] === null) { xb[a] = xb[b] - c.width; changed = true; }
    }
  }
  if (xb[cols] === null) {
    let last = 0;
    for (let k = 0; k <= cols; k++) if (xb[k] !== null) last = k;
    xb[cols] = Math.max(xb[last] + (cols - last) * 1000, t.width || 0);
  }
  for (let k = 1; k < cols; k++) {
    if (xb[k] !== null) continue;
    let p = k - 1;
    while (xb[p] === null) p -= 1;
    let n = k + 1;
    while (xb[n] === null) n += 1;
    xb[k] = xb[p] + (xb[n] - xb[p]) * (k - p) / (n - p);
  }
  const out = [];
  for (let k = 0; k < cols; k++) out.push(Math.max(Math.round(xb[k + 1]) - Math.round(xb[k]), 1));
  return out;
}

// Row heights from the stored cell heights.
export function rowHeights(t) {
  const rh = new Array(t.rows).fill(0);
  const cells = cellList(t);
  for (const c of cells) if (c.rowSpan === 1) rh[c.row] = Math.max(rh[c.row], c.height || 0);
  for (const c of cells) {
    if (c.rowSpan === 1) continue;
    const have = sum(rh, c.row, c.rowSpan);
    const zero = [];
    for (let r = c.row; r < c.row + c.rowSpan; r++) if (!rh[r]) zero.push(r);
    if (have < (c.height || 0)) {
      if (zero.length) for (const r of zero) rh[r] = ((c.height || 0) - have) / zero.length;
      else rh[c.row + c.rowSpan - 1] += (c.height || 0) - have;
    }
  }
  return rh.map(h => Math.max(Math.round(h), MIN_HEIGHT));
}

export function gridOf(t) {
  const cells = cellList(t);
  const owner = Array.from({ length: t.rows }, () => new Array(t.cols).fill(null));
  for (const c of cells) {
    for (let r = c.row; r < Math.min(c.row + c.rowSpan, t.rows); r++) {
      for (let q = c.col; q < Math.min(c.col + c.colSpan, t.cols); q++) owner[r][q] = c;
    }
  }
  return { cells, owner, colW: colWidths(t), rowH: rowHeights(t) };
}

export function cellAt(t, row, col) {
  return cellList(t).find(c => row >= c.row && row < c.row + c.rowSpan && col >= c.col && col < c.col + c.colSpan) || null;
}

export function listIndex(t, cell) {
  return (t.lists || []).indexOf(cell);
}

// The table with `cells` (in row-major order, before the captions), sizes
// recomputed from the column widths and row heights.
export function finish(t, cells, colW, rowH) {
  const fitted = cells.map(c => {
    const width = sum(colW, c.col, c.colSpan);
    const height = c.rowSpan > 1 ? sum(rowH, c.row, c.rowSpan) : rowH[c.row];
    return width === c.width && height === c.height ? c : { ...c, width, height };
  });
  fitted.sort((a, b) => a.row - b.row || a.col - b.col);
  const out = { ...t, rows: rowH.length, cols: colW.length, width: sum(colW, 0, colW.length),
    height: sum(rowH, 0, rowH.length), lists: [...fitted, ...captionLists(t)] };
  if (t.caption) out.caption = { ...t.caption, list: fitted.length };
  return out;
}

function blankParas(ref) {
  const p = ref?.paragraphs?.[0];
  const like = p || { ps: 0, st: 0, ecs: 0 };
  return [{ ps: like.ps, st: like.st, pageBreak: false, columnBreak: false, ecs: like.ecs, items: [], tmp: newTmp() }];
}

function newCell(ref, row, col, rowSpan, colSpan, width, height, header = false) {
  return { tmp: newTmp(), row, col, rowSpan, colSpan, width, height, margin: ref?.margin ?? null,
    borderFill: ref?.borderFill ?? 1, vAlign: ref?.vAlign ?? 'CENTER', header, paragraphs: blankParas(ref) };
}

// Cell zones (셀 영역) ride on the cells as `zones: [[zone, borderFill], ...]` (app/cellzones.py), so they follow them
// through every edit. A cell inserted inside a zone's rectangle joins it; a new cell of a table with zones always
// says which ones it is in, [] included.
const hasZones = t => cellList(t).some(c => c.zones);

function stampZones(cells, added) {
  const boxes = new Map();
  for (const c of cells) {
    for (const z of c.zones || []) {
      const b = boxes.get(`${z}`) || { z, r0: Infinity, c0: Infinity, r1: 0, c1: 0 };
      boxes.set(`${z}`, b);
      b.r0 = Math.min(b.r0, c.row);
      b.c0 = Math.min(b.c0, c.col);
      b.r1 = Math.max(b.r1, c.row + c.rowSpan);
      b.c1 = Math.max(b.c1, c.col + c.colSpan);
    }
  }
  if (!boxes.size) return;
  for (const c of added) {
    c.zones = [...boxes.values()].filter(b => c.row >= b.r0 && c.row + c.rowSpan <= b.r1 && c.col >= b.c0 && c.col + c.colSpan <= b.c1)
      .map(b => b.z);
  }
}

// The zones of a table as drawn: {r0, c0, r1, c1 (inclusive), bf}, in the order they lie over each other; the same
// rectangles the server writes (cover in app/cellzones.py).
export function zoneRects(cells) {
  const members = new Map();
  for (const c of cells) {
    for (const z of c.zones || []) {
      if (!members.has(`${z}`)) members.set(`${z}`, { z, mine: [] });
      members.get(`${z}`).mine.push(c);
    }
  }
  const out = [];
  for (const { z: [, bf], mine } of [...members.values()].sort((a, b) => a.z[0] - b.z[0] || a.z[1] - b.z[1])) {
    const rows = new Map(); // row -> its columns
    for (const c of mine) {
      for (let r = c.row; r < c.row + c.rowSpan; r++) {
        if (!rows.has(r)) rows.set(r, []);
        for (let q = c.col; q < c.col + c.colSpan; q++) rows.get(r).push(q);
      }
    }
    let open = new Map();
    for (const r of [...rows.keys()].sort((a, b) => a - b)) {
      const runs = [];
      for (const q of rows.get(r).sort((a, b) => a - b)) {
        const last = runs[runs.length - 1];
        if (last && q === last[1] + 1) last[1] = q;
        else runs.push([q, q]);
      }
      const now = new Map();
      for (const [c0, c1] of runs) { // a run repeated from the row above makes that rectangle taller
        let rect = open.get(`${c0},${c1}`);
        if (rect && rect.r1 === r - 1) rect.r1 = r;
        else out.push(rect = { r0: r, c0, r1: r, c1, bf });
        now.set(`${c0},${c1}`, rect);
      }
      open = now;
    }
  }
  return out;
}

// Insert a row before row `at` (0..rows), its cells formatted like those of row `ref`.
export function insertRow(t, at, ref) {
  const g = gridOf(t);
  const h = g.rowH[ref];
  const covered = new Array(t.cols).fill(false);
  const cells = g.cells.map(c => {
    if (c.row >= at) return { ...c, row: c.row + 1 };
    if (c.row + c.rowSpan > at) {
      for (let q = c.col; q < c.col + c.colSpan; q++) covered[q] = true;
      return { ...c, rowSpan: c.rowSpan + 1 };
    }
    return c;
  });
  const added = [];
  for (let q = 0; q < t.cols; q++) {
    if (!covered[q]) added.push(newCell(g.owner[ref][q], at, q, 1, 1, g.colW[q], h));
  }
  stampZones(cells, added);
  cells.push(...added);
  const rowH = g.rowH.slice();
  rowH.splice(at, 0, h);
  return finish(t, cells, g.colW, rowH);
}

// Insert a column before column `at` (0..cols), formatted like column `ref`.
// The table keeps its width: every column gets narrower.
export function insertCol(t, at, ref) {
  const g = gridOf(t);
  const total = sum(g.colW, 0, t.cols);
  let colW = g.colW.slice();
  colW.splice(at, 0, g.colW[ref]);
  const grown = sum(colW, 0, colW.length);
  colW = colW.map(w => Math.max(Math.floor(w * total / grown), 1));
  colW[colW.length - 1] += total - sum(colW, 0, colW.length);
  const covered = new Array(t.rows).fill(false);
  const cells = g.cells.map(c => {
    if (c.col >= at) return { ...c, col: c.col + 1 };
    if (c.col + c.colSpan > at) {
      for (let r = c.row; r < c.row + c.rowSpan; r++) covered[r] = true;
      return { ...c, colSpan: c.colSpan + 1 };
    }
    return c;
  });
  const added = [];
  for (let r = 0; r < t.rows; r++) {
    if (covered[r]) continue;
    const refCell = g.owner[r][ref];
    added.push(newCell(refCell, r, at, 1, 1, colW[at], g.rowH[r], !!refCell?.header));
  }
  stampZones(cells, added);
  cells.push(...added);
  return finish(t, cells, colW, g.rowH);
}

// Delete rows r0..r1 (inclusive). Null when no row is left.
export function deleteRows(t, r0, r1) {
  const g = gridOf(t);
  const keep = [];
  for (let r = 0; r < t.rows; r++) if (r < r0 || r > r1) keep.push(r);
  if (!keep.length) return null;
  const before = new Array(t.rows + 1).fill(0);
  for (let r = 0; r < t.rows; r++) before[r + 1] = before[r] + (r < r0 || r > r1 ? 1 : 0);
  const cells = [];
  for (const c of g.cells) {
    const span = before[c.row + c.rowSpan] - before[c.row];
    if (span <= 0) continue;
    cells.push(span === c.rowSpan && before[c.row] === c.row ? c : { ...c, row: before[c.row], rowSpan: span });
  }
  return finish(t, cells, g.colW, keep.map(r => g.rowH[r]));
}

export function deleteCols(t, c0, c1) {
  const g = gridOf(t);
  const keep = [];
  for (let q = 0; q < t.cols; q++) if (q < c0 || q > c1) keep.push(q);
  if (!keep.length) return null;
  const before = new Array(t.cols + 1).fill(0);
  for (let q = 0; q < t.cols; q++) before[q + 1] = before[q] + (q < c0 || q > c1 ? 1 : 0);
  const cells = [];
  for (const c of g.cells) {
    const span = before[c.col + c.colSpan] - before[c.col];
    if (span <= 0) continue;
    cells.push(span === c.colSpan && before[c.col] === c.col ? c : { ...c, col: before[c.col], colSpan: span });
  }
  return finish(t, cells, keep.map(q => g.colW[q]), g.rowH);
}

// Grow the rectangle {r0, c0, r1, c1} until it cuts no cell in two.
export function expandRect(t, rect) {
  const cells = cellList(t);
  const out = { ...rect };
  for (let changed = true; changed;) {
    changed = false;
    for (const c of cells) {
      const hit = c.row <= out.r1 && c.row + c.rowSpan - 1 >= out.r0 && c.col <= out.c1 && c.col + c.colSpan - 1 >= out.c0;
      if (!hit) continue;
      if (c.row < out.r0) { out.r0 = c.row; changed = true; }
      if (c.col < out.c0) { out.c0 = c.col; changed = true; }
      if (c.row + c.rowSpan - 1 > out.r1) { out.r1 = c.row + c.rowSpan - 1; changed = true; }
      if (c.col + c.colSpan - 1 > out.c1) { out.c1 = c.col + c.colSpan - 1; changed = true; }
    }
  }
  return out;
}

export function cellsIn(t, rect) {
  const r = expandRect(t, rect);
  return cellList(t).filter(c => c.row >= r.r0 && c.row + c.rowSpan - 1 <= r.r1 && c.col >= r.c0 && c.col + c.colSpan - 1 <= r.c1);
}

const isEmptyPara = p => !p.items.length;

// Merge the cells of the rectangle into the one at its top-left corner; the
// text of the others follows the first one's, empty paragraphs are dropped.
export function mergeCells(t, rect) {
  const r = expandRect(t, rect);
  const inside = cellsIn(t, r);
  if (inside.length < 2) return null;
  const g = gridOf(t);
  const anchor = g.owner[r.r0][r.c0];
  const ordered = inside.slice().sort((a, b) => a.row - b.row || a.col - b.col);
  let paragraphs = [];
  for (const c of ordered) paragraphs.push(...c.paragraphs.filter(p => !isEmptyPara(p)));
  if (!paragraphs.length) paragraphs = anchor.paragraphs.slice(0, 1);
  const merged = { ...anchor, rowSpan: r.r1 - r.r0 + 1, colSpan: r.c1 - r.c0 + 1, paragraphs };
  const gone = new Set(inside);
  const cells = g.cells.filter(c => !gone.has(c));
  cells.push(merged);
  return { table: finish(t, cells, g.colW, g.rowH), anchor: merged };
}

// Split `cell` into rows × cols cells. The cell's text stays in the first
// piece. Where the cell is not wide (tall) enough, rows (columns) are added
// to the whole table: the cells of the other rows span the new ones.
export function splitCell(t, cell, rows, cols) {
  const g = gridOf(t);
  let colW = g.colW.slice();
  let rowH = g.rowH.slice();
  let cells = g.cells.slice();
  let target = cell;
  const swap = (from, to) => {
    cells = cells.map(c => (c === from ? to : c));
    if (target === from) target = to;
  };
  if (cols > target.colSpan) {
    const extra = cols - target.colSpan;
    const gc = target.col + target.colSpan - 1;
    const part = Math.max(Math.floor(colW[gc] / (extra + 1)), 1);
    const pieces = [];
    for (let i = 0; i <= extra; i++) pieces.push(part);
    pieces[extra] = Math.max(colW[gc] - part * extra, 1);
    colW.splice(gc, 1, ...pieces);
    cells = cells.map(c => {
      if (c.col > gc) return { ...c, col: c.col + extra };
      if (c.col <= gc && c.col + c.colSpan > gc) return { ...c, colSpan: c.colSpan + extra };
      return c;
    });
    target = cells.find(c => c.paragraphs === cell.paragraphs && c.row === cell.row);
  }
  if (rows > target.rowSpan) {
    const extra = rows - target.rowSpan;
    const gr = target.row + target.rowSpan - 1;
    const part = Math.max(Math.floor(rowH[gr] / (extra + 1)), MIN_HEIGHT);
    const pieces = [];
    for (let i = 0; i <= extra; i++) pieces.push(part);
    pieces[extra] = Math.max(rowH[gr] - part * extra, MIN_HEIGHT);
    rowH.splice(gr, 1, ...pieces);
    cells = cells.map(c => {
      if (c.row > gr) return { ...c, row: c.row + extra };
      if (c.row <= gr && c.row + c.rowSpan > gr) return { ...c, rowSpan: c.rowSpan + extra };
      return c;
    });
    target = cells.find(c => c.paragraphs === cell.paragraphs && c.col === target.col);
  }
  const groups = (n, k) => {
    const base = Math.floor(n / k);
    const rest = n % k;
    const out = [];
    let at = 0;
    for (let i = 0; i < k; i++) {
      const size = base + (i < rest ? 1 : 0);
      out.push([at, size]);
      at += size;
    }
    return out;
  };
  const rowGroups = groups(target.rowSpan, rows);
  const colGroups = groups(target.colSpan, cols);
  const keep = cells.filter(c => c !== target);
  let first = null;
  rowGroups.forEach(([ro, rs], i) => {
    colGroups.forEach(([co, cs], j) => {
      const row = target.row + ro;
      const col = target.col + co;
      if (!i && !j) {
        first = { ...target, rowSpan: rs, colSpan: cs };
        keep.push(first);
      } else {
        const piece = newCell(target, row, col, rs, cs, sum(colW, col, cs), sum(rowH, row, rs));
        if (hasZones(t)) piece.zones = target.zones || []; // the pieces are where the cell was
        keep.push(piece);
      }
    });
  });
  return { table: finish(t, keep, colW, rowH), anchor: first };
}

// A new table of rows × cols cells in `width`; `like` gives the paragraph shape
// ({ps, st, ecs}) of the cell paragraphs and `borderFill` the cells' border fill.
export function makeTable({ rows, cols, width, borderFill, like, cs = 0, rowHeight = MIN_HEIGHT }) {
  const colW = [];
  const base = Math.floor(width / cols);
  for (let q = 0; q < cols; q++) colW.push(q === cols - 1 ? width - base * (cols - 1) : base);
  const cells = [];
  for (let r = 0; r < rows; r++) {
    for (let q = 0; q < cols; q++) {
      cells.push({
        tmp: newTmp(), row: r, col: q, rowSpan: 1, colSpan: 1, width: colW[q], height: rowHeight, margin: null,
        borderFill, vAlign: 'CENTER', header: false,
        paragraphs: [{ ps: like.ps, st: like.st, pageBreak: false, columnBreak: false, ecs: like.ecs, items: [], tmp: newTmp() }],
      });
    }
  }
  const tmp = newTmp();
  return {
    tmp, c: `~${tmp}`, cs, kind: 'table', rows, cols, width, height: rowHeight * rows, inline: false, zOrder: 0,
    cellSpacing: 0, inMargin: DEFAULT_IN_MARGIN.slice(), borderFill, pageBreak: 'CELL', repeatHeader: true,
    pos: { vertRelTo: 'PARA', vertAlign: 'TOP', horzRelTo: 'COLUMN', horzAlign: 'LEFT', vertOffset: 0, horzOffset: 0,
      flowWithText: true, textWrap: 'TOP_AND_BOTTOM' },
    outMargin: [283, 283, 283, 283], lists: cells,
  };
}
