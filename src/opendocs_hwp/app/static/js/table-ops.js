// Table editing, round 2, on the Editor prototype: resizing (keys; the mouse is in table-resize.js), equal cell
// sizes, 표 나누기 / 표 붙이기, 줄/칸 개수, block formulas, sorting, 문자열 ↔ 표, and applying the 표/셀 속성
// dialog (tableprops.js). The pure parts are in tables2.js.

import * as M from './model.js';
import * as T from './tables.js';
import * as T2 from './tables2.js';
import { caretRect, layoutTable } from './layout.js';

const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
export const SEPARATORS = { tab: '\t', comma: ',', space: ' ' };

const methods = {
  // ----------------------------------------------------------- helpers --

  // The row heights in effect (as laid out: a row is at least as tall as its text).
  displayedRows(table) {
    const L = layoutTable(table, this.env);
    return L.yb.slice(1).map((y, i) => Math.max(Math.round(y - L.yb[i]), T.MIN_HEIGHT));
  },

  // Put `table` in place of the one at `parent` (placement or size changes drop the cached lines of the
  // paragraph) and keep the cell block; `extra` is a list of further changes of the same paragraph list.
  commitTableKeep(parent, table, { lines = false } = {}) {
    const paras = M.paragraphsOf(this.doc, parent.list).slice();
    const p = paras[parent.para];
    const items = p.items.slice();
    items[parent.item] = table;
    paras[parent.para] = { ...p, items, ...(lines ? { lines: null } : {}) };
    this.commitKeepBlock(M.withList(this.doc, parent.list, paras));
  },

  // --------------------------------------------------------- resizing --

  // Move a column or row border by `delta` (page units). axis 'col' | 'row', k the boundary (1..count).
  // `swap` flips the mode: columns trade with their neighbour by default, rows grow the table by default.
  resizeBoundary(ctrl, axis, k, delta, { swap = false } = {}) {
    const found = this.tableByKey(ctrl);
    if (!found) return false;
    const t = found.table;
    let next;
    if (axis === 'col') next = T2.resizeColumn(t, k, delta, swap ? 'only' : 'trade');
    else next = T2.resizeRow(t, k, delta, swap ? 'trade' : 'only', this.displayedRows(t));
    if (!next) return false;
    this.commitTableKeep(found.parent, next, { lines: true });
    return true;
  },

  // Keys in a cell block: Ctrl/⌘+arrow moves the block's right (←→) or bottom (↑↓) border by 1 mm (the table keeps
  // its width when columns are resized, grows when rows are), Alt+arrow does the other thing, with Shift 0.1 mm.
  resizeBlock(dir, { swap = false, fine = false } = {}) {
    const cr = this.cellRect();
    if (!cr) return false;
    const step = fine ? T2.FINE_STEP : T2.STEP;
    const sign = dir === 'right' || dir === 'down' ? 1 : -1;
    const axis = dir === 'left' || dir === 'right' ? 'col' : 'row';
    const k = axis === 'col' ? cr.rect.c1 + 1 : cr.rect.r1 + 1;
    const block = this.cellSel;
    const ok = this.resizeBoundary(cr.table.c, axis, k, sign * step, { swap });
    if (ok && block) {
      this.cellSel = block;
      this.paintSelection();
    }
    return ok;
  },

  // W: the columns of the block get the same width, H: the rows the same height.
  equalizeWidths() {
    const cr = this.cellRect();
    if (!cr) return false;
    const next = T2.equalWidths(cr.table, cr.rect.c0, cr.rect.c1);
    if (!next) return false;
    this.commitTableKeep(cr.parent, next, { lines: true });
    return true;
  },

  equalizeHeights() {
    const cr = this.cellRect();
    if (!cr) return false;
    const next = T2.equalHeights(cr.table, cr.rect.r0, cr.rect.r1, this.displayedRows(cr.table));
    if (!next) return false;
    this.commitTableKeep(cr.parent, next, { lines: true });
    return true;
  },

  // 줄/칸 개수 정하기
  setTableGrid(rows, cols) {
    const cr = this.cellRect();
    if (!cr) return false;
    rows = Math.max(1, Math.min(Math.floor(rows), 100));
    cols = Math.max(1, Math.min(Math.floor(cols), 40));
    const next = T2.setGrid(cr.table, rows, cols);
    if (!next || (next.rows === cr.table.rows && next.cols === cr.table.cols)) return false;
    this.commitTable(cr.parent, next, Math.min(cr.rect.r0, next.rows - 1), Math.min(cr.rect.c0, next.cols - 1));
    return true;
  },

  // ----------------------------------------------------- split and join --

  // 표 나누기: the table is cut above the row of the caret cell (or the first row of the block). Returns true or
  // a message.
  splitTable() {
    const cr = this.cellRect();
    if (!cr) return '표 안에서만 나눌 수 있습니다.';
    const row = cr.rect.r0;
    if (row === 0) return '첫째 줄 위에서는 나눌 수 없습니다. 나눌 줄을 고르세요.';
    const cut = T2.splitTableAt(cr.table, row);
    if (!cut) return '세로로 합쳐진 셀이 걸쳐 있는 곳에서는 나눌 수 없습니다.';
    const paras = M.paragraphsOf(this.doc, cr.parent.list).slice();
    const p = paras[cr.parent.para];
    const items = p.items.slice();
    items[cr.parent.item] = cut.top;
    const next = { ps: p.ps, st: p.st, pageBreak: false, columnBreak: false, ecs: p.ecs, items: [cut.bottom], tmp: M.newTmp() };
    paras.splice(cr.parent.para, 1, { ...p, items, lines: null }, next);
    const doc = M.withList(this.doc, cr.parent.list, paras);
    const pos = this.firstPos(`${cut.bottom.c}:0`, doc);
    this.cellSel = null;
    this.commit(doc, { anchor: pos, focus: pos });
    return true;
  },

  // The table (and its place) right below the one at `parent`, with only empty paragraphs between.
  tableBelow(parent) {
    const paras = M.paragraphsOf(this.doc, parent.list);
    for (let i = parent.para + 1; i < paras.length; i++) {
      const items = paras[i].items.filter(it => !('t' in it) || it.t);
      if (!items.length) continue;
      if (items.length === 1 && items[0].kind === 'table') return { para: i, table: items[0], item: paras[i].items.indexOf(items[0]) };
      return null;
    }
    return null;
  },

  // 표 붙이기: the table below (see tableBelow) is appended to this one. Returns true or a message.
  joinTable() {
    const cr = this.cellRect();
    if (!cr) return '표 안에서만 붙일 수 있습니다.';
    const below = this.tableBelow(cr.parent);
    if (!below) return '아래에 붙일 표가 없습니다.';
    if (below.table.cols !== cr.table.cols) return '칸 수가 같은 표끼리만 붙일 수 있습니다.';
    const joined = T2.joinTables(cr.table, below.table);
    const paras = M.paragraphsOf(this.doc, cr.parent.list).slice();
    const p = paras[cr.parent.para];
    const items = p.items.slice();
    items[cr.parent.item] = joined;
    paras.splice(cr.parent.para, below.para - cr.parent.para + 1, { ...p, items, lines: null });
    const doc = M.withList(this.doc, cr.parent.list, paras);
    const cell = T.cellAt(joined, cr.table.rows, 0);
    const pos = this.firstPos(`${joined.c}:${T.listIndex(joined, cell)}`, doc);
    this.cellSel = null;
    this.commit(doc, { anchor: pos, focus: pos });
    return true;
  },

  // ---------------------------------------------------- formulas, sort --

  // Block sum / average / product ('sum' | 'avg' | 'prod'). Returns true or a message.
  calcBlock(op) {
    const cr = this.cellRect();
    if (!cr) return '표 안에서만 계산할 수 있습니다.';
    const plan = T2.calcPlan(cr.table, cr.rect, op);
    if (plan.error) return plan.error;
    this.commitTableKeep(cr.parent, T2.writeCells(cr.table, plan.writes));
    return true;
  },

  // Sort the rows of the block by grid column `col`. Returns true or a message.
  sortBlock(col, opts) {
    const cr = this.cellRect();
    if (!cr) return '표 안에서만 정렬할 수 있습니다.';
    const r = T2.sortRows(cr.table, cr.rect, col ?? cr.rect.c0, opts);
    if (r.error) return r.error;
    if (r.table !== cr.table) this.commitTableKeep(cr.parent, r.table);
    return true;
  },

  // -------------------------------------------------- text <-> table --

  // A new table of `rows` (arrays of item lists, one per cell) sized for the text column at `pos`.
  tableFromRows(doc, pos, rows) {
    const cols = Math.max(...rows.map(r => r.length), 1);
    const p = M.paragraphsOf(doc, pos.list)[pos.para];
    const box = caretRect(this.layout, pos);
    const avail = box && !box.vert ? box.rec.cx1 - box.rec.cx0 : 42520;
    const width = Math.max(Math.floor(avail) - 566, cols * 600);
    const st = (doc.styles || [])[0];
    const okShape = id => doc.charShapes[id] && !doc.charShapes[id].gap;
    const like = {
      ps: st && doc.paraShapes[st.paraShape] && !doc.paraShapes[st.paraShape].gap ? st.paraShape : p.ps,
      st: st ? st.id : p.st,
      ecs: st && okShape(st.charShape) ? st.charShape : p.ecs,
    };
    let table = T.makeTable({ rows: rows.length, cols, width, borderFill: this.plainBorderFill(), like, cs: p.ecs });
    table = {
      ...table,
      lists: table.lists.map(c => {
        const items = rows[c.row][c.col] || [];
        return { ...c, paragraphs: [{ ...c.paragraphs[0], items }] };
      }),
    };
    const L = layoutTable(table, this.env);
    const heights = L.yb.slice(1).map((y, i) => Math.max(Math.round(y - L.yb[i]), T.MIN_HEIGHT));
    return { ...table, height: heights.reduce((s, h) => s + h, 0), lists: table.lists.map(c => ({ ...c, height: heights[c.row] })) };
  },

  // 문자열을 표로: each selected paragraph is a row, cut into cells at `sep` ('tab' | 'comma' | 'space' or a
  // character). Returns true or a message.
  textToTable(sep = 'tab') {
    if (this.cellSel) return '셀 블록이 아니라 글을 블록으로 지정하세요.';
    const ch = SEPARATORS[sep] ?? (typeof sep === 'string' && sep.length === 1 ? sep : null);
    if (!ch) return '나눌 글자를 하나 지정하세요.';
    const [s, e] = M.orderedSel(this.sel);
    if (s.list !== e.list) return '한 목록 안의 글만 표로 만들 수 있습니다.';
    const paras = M.paragraphsOf(this.doc, s.list);
    const picked = paras.slice(s.para, e.para + 1);
    if (picked.some(p => p.items.some(it => !('t' in it)))) return '표나 그림 같은 개체가 있는 문단은 표로 만들 수 없습니다.';
    const collapse = ch === ' ';
    const rows = picked.map(p => {
      const cells = [[]];
      for (const it of p.items) {
        const parts = it.t.split(ch);
        parts.forEach((part, i) => {
          if (i > 0) cells.push([]);
          if (part) cells[cells.length - 1].push({ t: part, cs: it.cs });
        });
      }
      if (!collapse) return cells;
      const kept = cells.filter(c => c.length);
      return kept.length ? kept : [[]];
    });
    const table = this.tableFromRows(this.doc, { list: s.list, para: s.para, off: 0 }, rows.map(r => (r.length ? r : [[]])));
    const out = paras.slice();
    out.splice(s.para, picked.length, { ...picked[0], items: [table], lines: null });
    const doc = M.withList(this.doc, s.list, out);
    const pos = this.firstPos(`${table.c}:0`, doc);
    this.cellSel = null;
    this.commit(doc, { anchor: pos, focus: pos });
    return true;
  },

  // 표를 문자열로: each row becomes a paragraph, its cells joined by `sep`. Returns true or a message.
  tableToText(sep = 'tab') {
    const cr = this.cellRect();
    if (!cr) return '표 안에서만 바꿀 수 있습니다.';
    const ch = SEPARATORS[sep] ?? (typeof sep === 'string' && sep.length === 1 ? sep : null);
    if (!ch) return '구분할 글자를 하나 지정하세요.';
    const t = cr.table;
    const paras = M.paragraphsOf(this.doc, cr.parent.list).slice();
    const p = paras[cr.parent.para];
    if (!p.items.every(it => it === t || ('t' in it && !it.t))) return '표가 다른 내용과 한 문단에 있어 바꿀 수 없습니다.';
    const cells = T.cellList(t);
    if (cells.some(c => c.paragraphs.some(q => q.items.some(it => !('t' in it))))) return '셀 안에 개체가 있어 바꿀 수 없습니다.';
    const lines = [];
    for (let r = 0; r < t.rows; r++) {
      let items = [];
      const row = cells.filter(c => c.row === r).sort((a, b) => a.col - b.col);
      row.forEach((c, i) => {
        const cs = c.paragraphs[0].items[0]?.cs ?? p.ecs;
        if (i > 0) items.push({ t: ch, cs });
        c.paragraphs.forEach((q, k) => {
          if (k > 0) items.push({ t: ' ', cs });
          items.push(...q.items);
        });
      });
      lines.push(M.mergeItems(items));
    }
    const made = lines.map((items, i) => (i === 0 ? { ...p, items, lines: null }
      : { ps: p.ps, st: p.st, pageBreak: false, columnBreak: false, ecs: p.ecs, items, tmp: M.newTmp() }));
    paras.splice(cr.parent.para, 1, ...made);
    const doc = M.withList(this.doc, cr.parent.list, paras);
    const pos = { list: cr.parent.list, para: cr.parent.para, off: 0 };
    this.cellSel = null;
    this.commit(doc, { anchor: pos, focus: pos });
    return true;
  },

  // --------------------------------------------------------- properties --

  // The cells the properties dialog changes: those of the block (or the caret cell).
  propsTarget() {
    const cr = this.cellRect();
    if (!cr) return null;
    return { ...cr, cells: T.cellsIn(cr.table, cr.rect) };
  },

  // Apply what the 표/셀 속성 dialog changed (one undo step):
  // {table: {width, height, inline, pos, outMargin, inMargin, pageBreak, repeatHeader},
  //  cell: {vAlign, textDir, margin, oneLine, protect, name, header}, cellSize: {width, height},
  //  borders: {top, bottom, left, right, insideH, insideV, diagonal: {slash, backSlash, line}}, fill: color | null}
  // Missing parts stay as they are. Returns true or a message.
  applyTableProps(patch) {
    const cr = this.cellRect();
    if (!cr) return '표 안에서만 쓸 수 있습니다.';
    let t = cr.table;
    const rect = T.expandRect(t, cr.rect);
    const inRect = c => c.row >= rect.r0 && c.row + c.rowSpan - 1 <= rect.r1 && c.col >= rect.c0 && c.col + c.colSpan - 1 <= rect.c1;
    let lines = false;
    const tp = patch.table || {};
    if (tp.width || tp.height) {
      t = T2.scaleTo(t, tp.width, tp.height);
      lines = true;
    }
    const plain = {};
    for (const k of ['inline', 'outMargin', 'inMargin', 'pageBreak', 'repeatHeader']) if (k in tp) plain[k] = tp[k];
    if (tp.pos) plain.pos = { ...(t.pos || {}), ...tp.pos };
    if (Object.keys(plain).length) {
      t = { ...t, ...plain };
      lines = true;
    }
    const cp = patch.cell || {};
    if (Object.keys(cp).length) t = this.mapCells(t, c => (inRect(c) ? { ...c, ...cp } : c));
    if ('textDir' in cp) { // the lines of a turned cell are measured again
      t = this.mapCells(t, c => (inRect(c) ? { ...c, paragraphs: c.paragraphs.map(p => ({ ...p, lines: null })) } : c));
      lines = true;
    }
    const size = patch.cellSize;
    if (size) {
      const one = T.cellList(t).find(inRect);
      if (size.width && one.width !== size.width) t = T2.resizeColumn(t, one.col + one.colSpan, size.width - one.width, 'trade') || t;
      if (size.height) {
        const now = T.rowHeights(t).slice(one.row, one.row + one.rowSpan).reduce((a, b) => a + b, 0);
        if (now !== size.height) t = T2.resizeRow(t, one.row + one.rowSpan, size.height - now, 'only') || t;
      }
      lines = true;
    }
    if (patch.borders) t = this.bordered(t, rect, patch.borders);
    if ('fill' in patch && patch.fill !== undefined) {
      t = this.mapCells(t, c => (inRect(c) ? { ...c, borderFill: this.borderFillWith(c.borderFill, { fill: patch.fill }) } : c));
    }
    if (t === cr.table) return true;
    this.commitTableKeep(cr.parent, t, { lines });
    return true;
  },

  // `t` with the border lines of `spec` drawn around and inside the block `rect` (and on the facing sides of its
  // neighbours): spec keys top, bottom, left, right, insideH, insideV are {type, width, color} (parts may be
  // missing); spec.diagonal is {slash, backSlash, line}.
  bordered(t, rect, spec) {
    const line = v => (v.type === 'NONE' ? { type: 'NONE' } : { ...v });
    const edge = (c, side) => {
      if (side === 'top') return c.row === rect.r0 ? 'top' : 'insideH';
      if (side === 'bottom') return c.row + c.rowSpan - 1 === rect.r1 ? 'bottom' : 'insideH';
      if (side === 'left') return c.col === rect.c0 ? 'left' : 'insideV';
      return c.col + c.colSpan - 1 === rect.c1 ? 'right' : 'insideV';
    };
    const rowsHit = c => c.row <= rect.r1 && c.row + c.rowSpan - 1 >= rect.r0;
    const colsHit = c => c.col <= rect.c1 && c.col + c.colSpan - 1 >= rect.c0;
    return this.mapCells(t, c => {
      const sides = {};
      const inside = c.row >= rect.r0 && c.row + c.rowSpan - 1 <= rect.r1 && c.col >= rect.c0 && c.col + c.colSpan - 1 <= rect.c1;
      const want = (side, key) => { if (spec[key]) sides[side] = line(spec[key]); };
      let change = null;
      if (inside) {
        for (const side of ['top', 'bottom', 'left', 'right']) want(side, edge(c, side));
        if (spec.diagonal) {
          change = { diag: {} };
          if ('slash' in spec.diagonal) change.diag.slash = spec.diagonal.slash;
          if ('backSlash' in spec.diagonal) change.diag.backSlash = spec.diagonal.backSlash;
          if (spec.diagonal.line) sides.diagonal = line(spec.diagonal.line);
        }
      } else {
        if (rowsHit(c) && c.col + c.colSpan === rect.c0) want('right', 'left');
        if (rowsHit(c) && c.col === rect.c1 + 1) want('left', 'right');
        if (colsHit(c) && c.row + c.rowSpan === rect.r0) want('bottom', 'top');
        if (colsHit(c) && c.row === rect.r1 + 1) want('top', 'bottom');
      }
      if (!Object.keys(sides).length && !change) return c;
      if (!this.doc.borderFills[c.borderFill]) return c;
      const id = this.borderFillWith(c.borderFill, { sides, ...(change || {}) });
      return id === c.borderFill ? c : { ...c, borderFill: id };
    });
  },
};

// Wrap the table keys of table-editor.js with the resize / formula keys of a cell block and the chords.
export function installTables2(Editor) {
  Object.assign(Editor.prototype, methods);
  const tableKey = Editor.prototype.tableKey;
  Editor.prototype.tableKey = function (e) {
    if (this.tableKey2(e)) return true;
    return tableKey.call(this, e);
  };
  const furnitureKey = Editor.prototype.furnitureKey;
  // Ctrl+N, A (표 나누기) and Ctrl+N, Z (표 붙이기) after the note chord of furniture.js
  Editor.prototype.furnitureKey = function (e) {
    const chord = this.noteChord && Date.now() - this.noteChord < 2000;
    if (chord && (e.code === 'KeyA' || e.code === 'KeyZ') && !e.altKey && !e.metaKey && !e.ctrlKey && !e.shiftKey && this.tableCtx()) {
      e.preventDefault();
      this.noteChord = 0;
      const r = e.code === 'KeyA' ? this.splitTable() : this.joinTable();
      if (r !== true) this.onNotice?.(r);
      return true;
    }
    return furnitureKey.call(this, e);
  };
  Editor.prototype.tableKey2 = function (e) {
    if (!this.cellSel) return false;
    const mod = isMac ? e.metaKey : e.ctrlKey;
    const k = e.key;
    const dir = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right' }[k];
    if (dir && (mod || e.ctrlKey || e.altKey)) {
      e.preventDefault();
      // Alt swaps what Ctrl does; Shift makes the step fine
      this.resizeBlock(dir, { swap: e.altKey && !mod && !e.ctrlKey, fine: e.shiftKey });
      return true;
    }
    if (mod && e.shiftKey && !e.altKey && ['s', 'a', 'p'].includes(k.toLowerCase())) {
      e.preventDefault();
      const r = this.calcBlock({ s: 'sum', a: 'avg', p: 'prod' }[k.toLowerCase()]);
      if (r !== true) this.onNotice?.(r);
      return true;
    }
    if (!mod && !e.altKey && !e.shiftKey && ['p', 'w', 'h'].includes(k.toLowerCase())) {
      e.preventDefault();
      if (k.toLowerCase() === 'p') this.openTableProps();
      else if (k.toLowerCase() === 'w') this.equalizeWidths();
      else this.equalizeHeights();
      return true;
    }
    return false;
  };
}
