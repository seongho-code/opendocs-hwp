// Table editing on the editor: inserting a table, cell-block selection (like
// 한글's F5), rows/columns, merge/split, cell colors and borders. Installed on
// the Editor prototype (see installTableEditing); the structure operations
// themselves are the pure functions of tables.js.

import * as M from './model.js';
import * as T from './tables.js';
import { caretRect, indexLines, layoutTable } from './layout.js';

const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const SIDES = ['left', 'right', 'top', 'bottom', 'diagonal'];
const LINE = { type: 'SOLID', width: 0.12, color: '#000000' };

const sideKey = s => `${s.type}/${s.width}/${s.color}`;
const NO_DIAG = { slash: false, backSlash: false };
const diagKey = d => `${d?.slash ? 1 : 0}${d?.backSlash ? 1 : 0}`;
const imageKey = img => (img ? `#img:${img.src}/${img.mode}/${img.bright || 0}/${img.contrast || 0}/${img.effect || 'REAL_PIC'}` : '');
const fillKey = (sides, fill, diag) => `${SIDES.map(k => sideKey(sides[k])).join('|')}#${fill || ''}#${diagKey(diag)}`;

const methods = {
  // ------------------------------------------------------------ context --

  // The innermost table around `pos`: {table, k, cell, parent, listId}.
  tableCtx(pos = this.sel.focus) {
    const idx = M.indexOf(this.doc);
    let info = idx.lists.get(pos.list);
    while (info && info.parent) {
      const { list, para, item, k } = info.parent;
      const owner = idx.lists.get(list).paragraphs[para].items[item];
      if (owner.kind === 'table' && !owner.lists[k].caption) {
        return { table: owner, k, cell: owner.lists[k], parent: info.parent, listId: info.id };
      }
      info = idx.lists.get(list);
    }
    return null;
  },

  tableByKey(ctrl, doc = this.doc) {
    const at = M.indexOf(doc).ctrls.get(ctrl);
    if (!at) return null;
    const parent = { list: at.list, para: at.para, item: at.item };
    return { table: M.paragraphsOf(doc, at.list)[at.para].items[at.item], parent };
  },

  // The table and the cell rectangle the table commands work on: the cell
  // block, or the cell holding the caret.
  cellRect() {
    if (this.cellSel) {
      const found = this.tableByKey(this.cellSel.ctrl);
      if (!found) return null;
      const { a, f } = this.cellSel;
      const rect = T.expandRect(found.table, { r0: Math.min(a.row, f.row), c0: Math.min(a.col, f.col),
        r1: Math.max(a.row, f.row), c1: Math.max(a.col, f.col) });
      return { ...found, rect, block: true };
    }
    const ctx = this.tableCtx();
    if (!ctx) return null;
    const c = ctx.cell;
    return { table: ctx.table, parent: ctx.parent, rect: { r0: c.row, c0: c.col, r1: c.row + c.rowSpan - 1, c1: c.col + c.colSpan - 1 }, block: false };
  },

  tableState() {
    const cr = this.cellRect();
    if (!cr) return { inTable: false, block: false, canMerge: false, canSplit: false };
    const cells = T.cellsIn(cr.table, cr.rect);
    return { inTable: true, block: !!this.cellSel, canMerge: cells.length > 1, canSplit: cells.length === 1 };
  },

  // The document with `table` in place of the table item at `parent`.
  withTable(doc, parent, table) {
    const paras = M.paragraphsOf(doc, parent.list).slice();
    const p = paras[parent.para];
    const items = p.items.slice();
    items[parent.item] = table;
    paras[parent.para] = { ...p, items };
    return M.withList(doc, parent.list, paras);
  },

  // Commit `table` and put the caret at the start of cell (row, col).
  commitTable(parent, table, row, col) {
    const doc = this.withTable(this.doc, parent, table);
    const cell = T.cellAt(table, Math.min(row, table.rows - 1), Math.min(col, table.cols - 1));
    const pos = this.firstPos(`${table.c}:${T.listIndex(table, cell)}`, doc);
    this.cellSel = null;
    this.commit(doc, { anchor: pos, focus: pos });
  },

  // An edit that leaves the cell block as it is.
  commitKeepBlock(doc) {
    const block = this.cellSel;
    this.commit(doc, this.sel);
    if (block) {
      this.cellSel = block;
      this.paintSelection();
    }
  },

  mapCells(table, fn) {
    return { ...table, lists: table.lists.map(l => (l.caption ? l : fn(l))) };
  },

  // ----------------------------------------------------- border fills --
  //
  // Like character shapes: never changed, derived. A new entry is appended to
  // doc.borderFills ({id, base, sides, fill}); the server adds them on saving.

  borderFillWith(baseId, change) {
    const table = this.doc.borderFills;
    const base = table[baseId];
    if (!base) return baseId;
    const sides = {};
    for (const k of SIDES) sides[k] = { type: 'NONE', width: 0.1, color: '#000000', ...base.sides[k], ...(change.sides?.[k] || {}) };
    const fill = 'fill' in change ? change.fill : base.fill ?? null;
    const diag = { ...NO_DIAG, ...(base.diag || {}), ...(change.diag || {}) };
    // a picture fill stays unless the change sets another fill or picture (the file's own picture fills are kept)
    const image = 'image' in change ? change.image : 'fill' in change ? null : base.image ?? null;
    const want = fillKey(sides, fill, diag) + imageKey(image);
    let max = 0;
    for (const e of Object.values(table)) {
      max = Math.max(max, e.id);
      if (!e.gradient && fillKey(e.sides, e.fill, e.diag) + imageKey(e.image) === want) return e.id;
    }
    const id = max + 1;
    table[id] = { id, base: baseId, sides, fill, diag, ...(image ? { image: { ...image } } : {}) };
    return id;
  },

  // A border fill with solid thin lines on the four sides and no background.
  plainBorderFill() {
    const table = this.doc.borderFills;
    const ids = Object.keys(table).map(Number).sort((a, b) => a - b);
    for (const id of ids) {
      const e = table[id];
      if (e.gradient || e.image || e.fill) continue;
      if (['left', 'right', 'top', 'bottom'].every(k => sideKey(e.sides[k]) === sideKey(LINE))) return id;
    }
    const line = { ...LINE };
    return this.borderFillWith(ids[0] || 1, { sides: { left: line, right: line, top: line, bottom: line }, fill: null });
  },

  // ---------------------------------------------------------- inserting --

  insertTable(rows, cols) {
    rows = Math.max(1, Math.min(Math.floor(rows), 100));
    cols = Math.max(1, Math.min(Math.floor(cols), 40));
    const { doc, pos } = this.withoutSelection();
    const paras = M.paragraphsOf(doc, pos.list);
    const p = paras[pos.para];
    const box = this.sel.focus.list === pos.list ? caretRect(this.layout, this.strip(this.sel.focus)) : null;
    const avail = box ? box.rec.cx1 - box.rec.cx0 : 42520;
    const width = Math.max(Math.floor(avail) - 566, cols * 600);
    const st = (doc.styles || [])[0];
    const okShape = id => doc.charShapes[id] && !doc.charShapes[id].gap;
    const like = {
      ps: st && doc.paraShapes[st.paraShape] && !doc.paraShapes[st.paraShape].gap ? st.paraShape : p.ps,
      st: st ? st.id : p.st,
      ecs: st && okShape(st.charShape) ? st.charShape : M.shapeAt(p, pos.off),
    };
    let table = T.makeTable({ rows, cols, width, borderFill: this.plainBorderFill(), like, cs: M.shapeAt(p, pos.off) });
    // rows as tall as their (empty) text needs, which is what 한글 stores
    const L = layoutTable(table, this.env);
    const heights = L.yb.slice(1).map((y, i) => Math.max(Math.round(y - L.yb[i]), T.MIN_HEIGHT));
    table = { ...table, height: heights.reduce((s, h) => s + h, 0),
      lists: table.lists.map(c => ({ ...c, height: heights[c.row] })) };
    const [head, tail] = M.splitPara(p, pos.off);
    let out;
    if (!head.items.length) {
      out = [{ ...head, items: [table] }, tail];
    } else {
      const own = { ps: p.ps, st: p.st, pageBreak: false, columnBreak: false, ecs: p.ecs, items: [table], tmp: M.newTmp() };
      out = [head, own, tail];
    }
    const next = [...paras.slice(0, pos.para), ...out, ...paras.slice(pos.para + 1)];
    const where = M.withList(doc, pos.list, next);
    const caret = this.firstPos(`${table.c}:0`, where);
    this.cellSel = null;
    this.commit(where, { anchor: caret, focus: caret });
  },

  // --------------------------------------------------------- structure --

  addRow(below = true) {
    const cr = this.cellRect();
    if (!cr) return false;
    const { rect } = cr;
    const at = below ? rect.r1 + 1 : rect.r0;
    const table = T.insertRow(cr.table, at, below ? rect.r1 : rect.r0);
    this.commitTable(cr.parent, table, at, rect.c0);
    return true;
  },

  addColumn(right = true) {
    const cr = this.cellRect();
    if (!cr) return false;
    const { rect } = cr;
    const at = right ? rect.c1 + 1 : rect.c0;
    const table = T.insertCol(cr.table, at, right ? rect.c1 : rect.c0);
    this.commitTable(cr.parent, table, rect.r0, at);
    return true;
  },

  addRows(count, below = true) {
    for (let i = 0; i < count; i++) if (!this.addRow(below)) return false;
    return true;
  },

  addColumns(count, right = true) {
    for (let i = 0; i < count; i++) if (!this.addColumn(right)) return false;
    return true;
  },

  removeRows() {
    const cr = this.cellRect();
    if (!cr) return false;
    const table = T.deleteRows(cr.table, cr.rect.r0, cr.rect.r1);
    if (!table) return this.removeTable();
    this.commitTable(cr.parent, table, cr.rect.r0, cr.rect.c0);
    return true;
  },

  removeColumns() {
    const cr = this.cellRect();
    if (!cr) return false;
    const table = T.deleteCols(cr.table, cr.rect.c0, cr.rect.c1);
    if (!table) return this.removeTable();
    this.commitTable(cr.parent, table, cr.rect.r0, cr.rect.c0);
    return true;
  },

  mergeCells() {
    const cr = this.cellRect();
    if (!cr) return false;
    const r = T.mergeCells(cr.table, cr.rect);
    if (!r) return false;
    this.commitTable(cr.parent, r.table, r.anchor.row, r.anchor.col);
    return true;
  },

  splitCell(rows, cols) {
    const cr = this.cellRect();
    if (!cr) return false;
    const cells = T.cellsIn(cr.table, cr.rect);
    if (cells.length !== 1 || (rows < 2 && cols < 2)) return false;
    rows = Math.max(1, Math.min(Math.floor(rows), 50));
    cols = Math.max(1, Math.min(Math.floor(cols), 30));
    const r = T.splitCell(cr.table, cells[0], rows, cols);
    this.commitTable(cr.parent, r.table, r.anchor.row, r.anchor.col);
    return true;
  },

  removeTable() {
    const cr = this.cellRect();
    if (!cr) return false;
    const { parent } = cr;
    const paras = M.paragraphsOf(this.doc, parent.list).slice();
    const p = paras[parent.para];
    const off = M.offsetOfItem(p, parent.item);
    paras[parent.para] = { ...p, items: p.items.filter((_, i) => i !== parent.item) };
    const doc = M.withList(this.doc, parent.list, paras);
    const pos = { list: parent.list, para: parent.para, off: Math.min(off, M.paraLen(paras[parent.para])) };
    this.cellSel = null;
    this.commit(doc, { anchor: pos, focus: pos });
    return true;
  },

  clearCells() {
    const cr = this.cellRect();
    if (!cr) return false;
    const gone = new Set(T.cellsIn(cr.table, cr.rect));
    const table = this.mapCells(cr.table, c => {
      if (!gone.has(c)) return c;
      const first = c.paragraphs[0];
      return { ...c, paragraphs: [{ ...first, items: [] }] };
    });
    this.commitKeepBlock(this.withTable(this.doc, cr.parent, table));
    return true;
  },

  // Background color of the selected cells (null: none).
  setCellFill(color) {
    const cr = this.cellRect();
    if (!cr) return false;
    const chosen = new Set(T.cellsIn(cr.table, cr.rect));
    const table = this.mapCells(cr.table, c => (chosen.has(c) ? { ...c, borderFill: this.borderFillWith(c.borderFill, { fill: color }) } : c));
    this.commitKeepBlock(this.withTable(this.doc, cr.parent, table));
    return true;
  },

  // Lines on all four sides of the selected cells (and the facing sides of their neighbours).
  setCellBorders(on) {
    const cr = this.cellRect();
    if (!cr) return false;
    const { rect } = cr;
    const chosen = new Set(T.cellsIn(cr.table, rect));
    const rowsHit = c => c.row <= rect.r1 && c.row + c.rowSpan - 1 >= rect.r0;
    const colsHit = c => c.col <= rect.c1 && c.col + c.colSpan - 1 >= rect.c0;
    const line = old => (on ? (old.type === 'NONE' ? { ...LINE } : { type: old.type }) : { type: 'NONE' });
    const table = this.mapCells(cr.table, c => {
      const sides = [];
      if (chosen.has(c)) sides.push('left', 'right', 'top', 'bottom');
      else {
        if (rowsHit(c) && c.col + c.colSpan === rect.c0) sides.push('right');
        if (rowsHit(c) && c.col === rect.c1 + 1) sides.push('left');
        if (colsHit(c) && c.row + c.rowSpan === rect.r0) sides.push('bottom');
        if (colsHit(c) && c.row === rect.r1 + 1) sides.push('top');
      }
      if (!sides.length) return c;
      const base = this.doc.borderFills[c.borderFill];
      if (!base) return c;
      const change = {};
      for (const s of sides) change[s] = line(base.sides[s]);
      return { ...c, borderFill: this.borderFillWith(c.borderFill, { sides: change }) };
    });
    this.commitKeepBlock(this.withTable(this.doc, cr.parent, table));
    return true;
  },

  // --------------------------------------------------------- cell block --

  startCellSel(whole = false) {
    const ctx = this.tableCtx();
    if (!ctx) return false;
    const c = ctx.cell;
    this.cellSel = whole
      ? { ctrl: ctx.table.c, a: { row: 0, col: 0 }, f: { row: ctx.table.rows - 1, col: ctx.table.cols - 1 } }
      : { ctrl: ctx.table.c, a: { row: c.row, col: c.col }, f: { row: c.row, col: c.col } };
    this.sel = { anchor: this.sel.anchor, focus: this.sel.anchor };
    this.paintSelection();
    this.onChange(this);
    return true;
  },

  endCellSel() {
    if (!this.cellSel) return;
    this.cellSel = null;
    this.paintSelection();
    this.onChange(this);
  },

  // F5: the cell, then the whole table, then back to the caret.
  cycleCellSel() {
    if (!this.cellSel) return this.startCellSel(false);
    const found = this.tableByKey(this.cellSel.ctrl);
    const { a, f } = this.cellSel;
    const whole = found && a.row === 0 && a.col === 0 && f.row === found.table.rows - 1 && f.col === found.table.cols - 1;
    if (whole) {
      this.endCellSel();
      return true;
    }
    this.cellSel = { ...this.cellSel, a: { row: 0, col: 0 }, f: { row: found.table.rows - 1, col: found.table.cols - 1 } };
    this.paintSelection();
    this.onChange(this);
    return true;
  },

  // Both ends in different cells of one table → a cell block, else null.
  crossCells(anchor, pos) {
    const idx = M.indexOf(this.doc);
    const chain = list => {
      const out = [];
      let info = idx.lists.get(list);
      while (info && info.parent) {
        const { list: pl, para, item, k, ctrl } = info.parent;
        const owner = idx.lists.get(pl).paragraphs[para].items[item];
        if (owner.kind === 'table' && !owner.lists[k].caption) out.push({ ctrl, k, owner });
        info = idx.lists.get(pl);
      }
      return out;
    };
    const mine = chain(anchor.list);
    const there = chain(pos.list);
    for (const a of mine) {
      const b = there.find(x => x.ctrl === a.ctrl);
      if (!b) continue;
      if (a.k === b.k) return null;
      const ca = a.owner.lists[a.k];
      const cb = a.owner.lists[b.k];
      return { ctrl: a.ctrl, a: { row: ca.row, col: ca.col }, f: { row: cb.row, col: cb.col } };
    }
    return null;
  },

  // Extend the selection to `pos`: into a cell block when it reaches another cell.
  extendTo(pos) {
    const cross = this.crossCells(this.sel.anchor, pos);
    if (cross) {
      this.cellSel = cross;
      this.sel = { anchor: this.sel.anchor, focus: this.sel.anchor };
      this.pending = null;
      this.paintSelection();
      this.onChange(this);
      return;
    }
    this.setSel(this.sel.anchor, this.clamp(pos));
  },

  // The cell the cell block's focus moves to: one step from its edge.
  stepCell(dir, extend) {
    const found = this.tableByKey(this.cellSel.ctrl);
    if (!found) return;
    const t = found.table;
    const { a, f } = this.cellSel;
    const cur = T.cellAt(t, f.row, f.col) || { row: f.row, col: f.col, rowSpan: 1, colSpan: 1 };
    let row = f.row;
    let col = f.col;
    if (dir === 'down') row = cur.row + cur.rowSpan;
    else if (dir === 'up') row = cur.row - 1;
    else if (dir === 'right') col = cur.col + cur.colSpan;
    else col = cur.col - 1;
    row = Math.max(0, Math.min(row, t.rows - 1));
    col = Math.max(0, Math.min(col, t.cols - 1));
    const to = { row, col };
    this.cellSel = { ctrl: this.cellSel.ctrl, a: extend ? a : to, f: to };
    this.paintSelection();
    this.onChange(this);
  },

  // Keys that act on tables. True when handled.
  tableKey(e) {
    const mod = isMac ? e.metaKey : e.ctrlKey;
    const k = e.key;
    if (k === 'F5' && !mod && !e.altKey) {
      if (!this.tableCtx()) return false;
      e.preventDefault();
      this.cycleCellSel();
      return true;
    }
    if (e.altKey && !mod && k === 'Insert' && this.tableCtx()) {
      e.preventDefault();
      this.onDialog('addrowcol');
      return true;
    }
    if (e.altKey && !mod && k === 'Delete' && this.tableCtx() && (!isMac || this.cellSel)) {
      e.preventDefault();
      this.onDialog('delrowcol');
      return true;
    }
    if (mod && !e.shiftKey && !e.altKey && k === 'Enter' && this.tableCtx()) {
      e.preventDefault();
      this.addRow(true);
      return true;
    }
    if (!this.cellSel) return false;
    const arrows = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right' };
    if (arrows[k] && !mod) {
      e.preventDefault();
      this.stepCell(arrows[k], e.shiftKey);
      return true;
    }
    if (k === 'Escape') {
      e.preventDefault();
      this.endCellSel();
      return true;
    }
    if (!mod && !e.altKey && (k === 'm' || k === 'M')) {
      e.preventDefault();
      this.mergeCells();
      return true;
    }
    if (!mod && !e.altKey && (k === 's' || k === 'S')) {
      e.preventDefault();
      if (this.tableState().canSplit) this.onDialog('split');
      return true;
    }
    if ((k === 'Delete' || k === 'Backspace') && !mod && !e.altKey) {
      e.preventDefault();
      this.clearCells();
      return true;
    }
    if (mod || e.altKey || (k.length > 1 && k !== 'Enter' && k !== 'Tab' && k !== 'Process')) return false;
    this.cellSel = null; // typing leaves the block; the key goes to the caret cell
    this.paintSelection();
    return false;
  },

  // Highlight rectangles of the cell block (page coordinates, see paintSelection).
  cellSelRects() {
    const cr = this.cellRect();
    if (!cr) return [];
    const { cells } = indexLines(this.layout);
    const out = [];
    for (const c of T.cellsIn(cr.table, cr.rect)) {
      for (const e of cells.get(`${cr.table.c}:${T.listIndex(cr.table, c)}`) || []) {
        out.push({ pageIndex: e.pageIndex, x: e.x, y: e.y, w: e.w, h: e.h, cell: true });
      }
    }
    return out;
  },

  // ------------------------------------------------- formatting targets --

  // Ranges the character/paragraph formatting applies to: the selection, or
  // all the text of the cell block's cells.
  formatTargets() {
    if (this.cellSel) {
      const cr = this.cellRect();
      if (cr) {
        return T.cellsIn(cr.table, cr.rect).map(c => {
          const list = `${cr.table.c}:${T.listIndex(cr.table, c)}`;
          const last = c.paragraphs.length - 1;
          return { list, s: { list, para: 0, off: 0 }, e: { list, para: last, off: M.paraLen(c.paragraphs[last]) } };
        });
      }
    }
    const [s, e] = M.orderedSel(this.sel);
    return [{ list: s.list, s, e }];
  },
};

export function installTableEditing(Editor) {
  Object.assign(Editor.prototype, methods);
}
