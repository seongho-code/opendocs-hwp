// Resizing table columns and rows by dragging their borders (like 한글): the pointer turns into a resize cursor
// over a cell border; dragging shows a guide line and the new size is applied once on release (one undo step).
// Plain drag: a column border trades width with the column beside it (the table keeps its width), a row border
// changes the row above (the table grows); with Shift the two swap. The right/bottom edge of the table always
// resizes the last column/row.

import { indexLines } from './layout.js';

const GRAB = 3; // CSS px around a border that grab it (a click 4 px inside a cell is still a click in the text)

// The border under a page point: {ctrl, axis: 'col' | 'row', k, at (page units), pageIndex, from, to} or null.
// Outer left and top borders are not resizable.
export function borderAt(editor, p) {
  if (!p) return null;
  const tol = GRAB / editor.scale();
  let best = null;
  let bestD = tol;
  const consider = (d, hit) => {
    if (d <= bestD) { best = hit; bestD = d; }
  };
  const { cells } = indexLines(editor.layout);
  for (const [list, entries] of cells) {
    for (const e of entries) {
      if (e.pageIndex !== p.pageIndex) continue;
      const inX = p.x >= e.x - tol && p.x <= e.x + e.w + tol;
      const inY = p.y >= e.y - tol && p.y <= e.y + e.h + tol;
      if (!inX || !inY) continue;
      const k = Number(list.slice(list.lastIndexOf(':') + 1));
      const table = editor.tableByKey(e.ctrl)?.table;
      const cell = table?.lists[k];
      if (!cell) continue;
      const col = { left: cell.col, right: cell.col + cell.colSpan };
      const row = { top: cell.row, bottom: cell.row + cell.rowSpan };
      const mk = (axis, kk, at, from, to) => ({ ctrl: e.ctrl, axis, k: kk, at, pageIndex: p.pageIndex, from, to });
      if (col.left > 0) consider(Math.abs(p.x - e.x), mk('col', col.left, e.x, e.y, e.y + e.h));
      consider(Math.abs(p.x - (e.x + e.w)), mk('col', col.right, e.x + e.w, e.y, e.y + e.h));
      if (row.top > 0) consider(Math.abs(p.y - e.y), mk('row', row.top, e.y, e.x, e.x + e.w));
      consider(Math.abs(p.y - (e.y + e.h)), mk('row', row.bottom, e.y + e.h, e.x, e.x + e.w));
    }
  }
  return best;
}

export function setupTableResize(editor) {
  const root = editor.pagesEl;
  let guide = null;
  let drag = null;
  let pending = null;

  const hover = ev => {
    if (drag || ev.buttons) return;
    if (pending) return;
    pending = requestAnimationFrame(() => {
      pending = null;
      const b = borderAt(editor, editor.pagePoint(ev.clientX, ev.clientY));
      root.style.cursor = b ? (b.axis === 'col' ? 'col-resize' : 'row-resize') : '';
    });
  };
  root.addEventListener('mousemove', hover);
  root.addEventListener('mouseleave', () => { root.style.cursor = ''; });

  const showGuide = () => {
    const s = editor.scale();
    const el = editor.pageEls[drag.border.pageIndex];
    if (!guide) {
      guide = document.createElement('div');
      guide.className = 'tbl-guide';
      el.append(guide);
    }
    const { border, shift } = drag;
    const at = border.at + shift;
    if (border.axis === 'col') {
      Object.assign(guide.style, { left: `${at * s}px`, top: `${border.from * s}px`, width: '0', height: `${(border.to - border.from) * s}px` });
      guide.dataset.axis = 'col';
    } else {
      Object.assign(guide.style, { left: `${border.from * s}px`, top: `${at * s}px`, width: `${(border.to - border.from) * s}px`, height: '0' });
      guide.dataset.axis = 'row';
    }
  };

  const end = () => {
    window.removeEventListener('mousemove', onMove, true);
    window.removeEventListener('mouseup', onUp, true);
    guide?.remove();
    guide = null;
    root.classList.remove('resizing');
  };
  const onMove = ev => {
    if (!drag) return;
    const s = editor.scale();
    const d = drag.border.axis === 'col' ? (ev.clientX - drag.x) / s : (ev.clientY - drag.y) / s;
    drag.shift = d;
    drag.swap = ev.shiftKey;
    showGuide();
  };
  const onUp = ev => {
    const d = drag;
    drag = null;
    end();
    if (!d) return;
    const s = editor.scale();
    const delta = d.border.axis === 'col' ? (ev.clientX - d.x) / s : (ev.clientY - d.y) / s;
    if (Math.abs(delta) < 1) return;
    editor.resizeBoundary(d.border.ctrl, d.border.axis, d.border.k, delta, { swap: ev.shiftKey });
  };

  // Capture: a hit on a border is ours, not the text selection's
  root.addEventListener('mousedown', ev => {
    if (ev.button !== 0 || ev.detail > 1) return;
    const border = borderAt(editor, editor.pagePoint(ev.clientX, ev.clientY));
    if (!border) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    editor.focus();
    drag = { border, x: ev.clientX, y: ev.clientY, shift: 0, swap: ev.shiftKey };
    root.classList.add('resizing');
    window.addEventListener('mousemove', onMove, true);
    window.addEventListener('mouseup', onUp, true);
  }, true);
}
