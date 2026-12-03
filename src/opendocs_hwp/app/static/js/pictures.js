// Pictures on the editor: inserting (file picker, paste, drop), selecting a
// picture with the mouse (handles on the overlay), resizing by dragging a corner.
//
// A picture is selected when the selection covers exactly that one item, so
// Delete/Backspace, typing, copy/cut and the arrow keys need no special case.
// The bytes are uploaded to the server first (POST /api/doc/<id>/bin, see
// app/pictures.py); the picture item then refers to the temporary id in `src`
// and follows the new-control protocol (app/common.py): `tmp`, `kind`, `cs`,
// size and position fields, and the client-only `c: "~<tmp>"`.

import * as M from './model.js';
import { caretRect, flatten } from './layout.js';

const PX = 96 / 7200; // CSS px per HWPUNIT at 100%
const PX_PER_IMAGE_PIXEL = 75; // 96 dpi: 7200 / 96 HWPUNIT per image pixel
const MIN_SIZE = 300; // HWPUNIT
const HANDLES = ['nw', 'ne', 'sw', 'se'];
const GRAB = 7; // CSS px around a handle that grab it

export const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/bmp'];
export const isImageFile = f => IMAGE_TYPES.includes(f.type) || /\.(png|jpe?g|gif|bmp)$/i.test(f.name || '');

const handlePoint = (r, h) => ({ x: h.includes('w') ? r.x : r.x + r.w, y: h.includes('n') ? r.y : r.y + r.h });

const methods = {
  // ----------------------------------------------------------- selection --

  // {item, list, para, off, index} when the selection is exactly one picture.
  selectedPicture(sel = this.sel, doc = this.doc) {
    if (M.collapsed(sel)) return null;
    const [s, e] = M.orderedSel(sel);
    if (s.list !== e.list || s.para !== e.para || e.off - s.off !== 1) return null;
    const hit = M.itemAt(M.paraAt(doc, s), s.off);
    if (!hit || hit.it.kind !== 'picture' || hit.start !== s.off) return null;
    return { item: hit.it, list: s.list, para: s.para, off: s.off, index: hit.index };
  },

  selectPicture(ctrl) {
    const at = M.indexOf(this.doc).ctrls.get(ctrl);
    if (!at) return false;
    const p = M.paragraphsOf(this.doc, at.list)[at.para];
    const off = M.offsetOfItem(p, at.item);
    this.setSel({ list: at.list, para: at.para, off }, { list: at.list, para: at.para, off: off + 1 });
    return true;
  },

  // Where the picture is drawn: {pageIndex, x, y, w, h} in page units.
  pictureRect(ctrl) {
    for (let i = 0; i < this.layout.pages.length; i++) {
      for (const e of flatten(this.layout.pages[i], this.env)) {
        if (e.k === 'picture' && e.item?.c === ctrl) return { pageIndex: i, x: e.x, y: e.y, w: e.w, h: e.h };
      }
    }
    return null;
  },

  // The topmost picture under a client point: {item, pageIndex}.
  pictureAt(clientX, clientY) {
    const s = this.scale();
    for (let i = 0; i < this.pageEls.length; i++) {
      const r = this.pageEls[i].getBoundingClientRect();
      if (clientX < r.left || clientX > r.right || clientY < r.top || clientY > r.bottom) continue;
      const x = (clientX - r.left) / s;
      const y = (clientY - r.top) / s;
      let found = null;
      for (const e of flatten(this.layout.pages[i], this.env)) {
        if (e.k === 'picture' && e.item?.c && x >= e.x && x <= e.x + e.w && y >= e.y && y <= e.y + e.h) found = e;
      }
      return found ? { item: found.item, pageIndex: i } : null;
    }
    return null;
  },

  // The handle of the selected picture under a client point.
  handleAt(rect, clientX, clientY) {
    const r = this.pageEls[rect.pageIndex].getBoundingClientRect();
    const s = this.scale();
    for (const h of HANDLES) {
      const p = handlePoint(rect, h);
      if (Math.abs(r.left + p.x * s - clientX) <= GRAB && Math.abs(r.top + p.y * s - clientY) <= GRAB) return h;
    }
    return null;
  },

  // Called first by the editor's mousedown. True when the picture code took the click.
  pictureMouseDown(e) {
    const sel = this.selectedPicture();
    if (sel && sel.item.c) {
      const rect = this.pictureRect(sel.item.c);
      const handle = rect && this.handleAt(rect, e.clientX, e.clientY);
      if (handle) {
        this.beginResize(sel.item, rect, handle, e);
        return true;
      }
    }
    const hit = this.pictureAt(e.clientX, e.clientY);
    if (!hit || e.shiftKey) return false;
    this.selectPicture(hit.item.c);
    return true;
  },

  // -------------------------------------------------------------- resize --

  beginResize(item, rect, handle, e) {
    const drag = { ctrl: item.c, rect, handle, startX: e.clientX, startY: e.clientY, w: rect.w, h: rect.h,
      ratio: rect.w / rect.h, width: item.width, height: item.height };
    this.picDrag = drag;
    const move = ev => {
      const s = this.scale();
      const dx = (ev.clientX - drag.startX) / s;
      const dy = (ev.clientY - drag.startY) / s;
      let w = drag.rect.w + (handle.includes('e') ? dx : -dx);
      let h = drag.rect.h + (handle.includes('s') ? dy : -dy);
      if (!ev.shiftKey) {
        // keep the aspect ratio: follow the bigger relative change
        const k = Math.max(w / drag.rect.w, h / drag.rect.h);
        w = drag.rect.w * k;
        h = drag.rect.h * k;
      }
      drag.w = Math.max(w, MIN_SIZE);
      drag.h = Math.max(h, MIN_SIZE);
      this.paintSelection();
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      this.picDrag = null;
      // sizes in the item's own units (the drawn size is the item's size)
      const width = Math.round(drag.w * drag.width / drag.rect.w);
      const height = Math.round(drag.h * drag.height / drag.rect.h);
      if (width !== drag.width || height !== drag.height) this.resizePicture(drag.ctrl, width, height);
      else this.paintSelection();
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  },

  // The picture `ctrl` at a new size (one undo step); the cached line layout of its paragraph is dropped.
  resizePicture(ctrl, width, height) {
    const at = M.indexOf(this.doc).ctrls.get(ctrl);
    if (!at) return false;
    const p = M.paragraphsOf(this.doc, at.list)[at.para];
    const items = p.items.slice();
    items[at.item] = { ...items[at.item], width: Math.max(1, width), height: Math.max(1, height) };
    this.commit(M.withPara(this.doc, at.list, at.para, { ...p, items, lines: null }), this.sel);
    return true;
  },

  // Overlay of page `i`: frame and corner handles of the selected picture (and the size being dragged).
  pictureHandles(i) {
    const sel = this.selectedPicture();
    if (!sel || !sel.item.c) return '';
    const rect = this.pictureRect(sel.item.c);
    if (!rect || rect.pageIndex !== i) return '';
    const u = 1 / this.scale(); // page units per CSS px
    let { x, y, w, h } = rect;
    const d = this.picDrag;
    if (d) {
      const fx = d.handle.includes('w') ? x + w : x;
      const fy = d.handle.includes('n') ? y + h : y;
      x = d.handle.includes('w') ? fx - d.w : fx;
      y = d.handle.includes('n') ? fy - d.h : fy;
      w = d.w;
      h = d.h;
    }
    let s = `<rect class="pic-frame${d ? ' dragging' : ''}" x="${x}" y="${y}" width="${w}" height="${h}"/>`;
    const size = 8 * u;
    for (const hd of HANDLES) {
      const p = handlePoint({ x, y, w, h }, hd);
      s += `<rect class="pic-handle" data-handle="${hd}" x="${p.x - size / 2}" y="${p.y - size / 2}" width="${size}" height="${size}"/>`;
    }
    return s;
  },

  // ----------------------------------------------------------- inserting --

  // Insert a picture that was uploaded ({id, width, height} in image pixels) at the caret, selected.
  insertPicture(info) {
    const { doc, pos } = this.withoutSelection();
    const box = this.sel.focus.list === pos.list ? caretRect(this.layout, this.strip(this.sel.focus)) : null;
    const maxW = box ? Math.max(box.rec.cx1 - box.rec.cx0, 1000) : 42520;
    const page = box ? this.layout.pages[box.pageIndex] : null;
    const maxH = page ? Math.max(page.g.body.h * 0.9, 1000) : 60000;
    let width = Math.max(1, info.width) * PX_PER_IMAGE_PIXEL;
    let height = Math.max(1, info.height) * PX_PER_IMAGE_PIXEL;
    const k = Math.min(1, maxW / width, maxH / height);
    width = Math.max(1, Math.round(width * k));
    height = Math.max(1, Math.round(height * k));
    const tmp = M.newTmp();
    const item = {
      tmp, c: `~${tmp}`, cs: this.typingShape(doc, pos), kind: 'picture', src: info.id, inline: true, width, height,
      zOrder: this.nextZ(doc), outMargin: [0, 0, 0, 0], angle: 0, flipH: false, flipV: false, cur: [width, height],
      imgDim: [Math.max(1, info.width) * PX_PER_IMAGE_PIXEL, Math.max(1, info.height) * PX_PER_IMAGE_PIXEL],
      crop: [0, 0, Math.max(1, info.width) * PX_PER_IMAGE_PIXEL, Math.max(1, info.height) * PX_PER_IMAGE_PIXEL],
      orig: [width, height], m: [1, 0, 0, 0, 1, 0], bright: 0, contrast: 0, effect: 'REAL_PIC', alpha: 0, fx: {},
      pos: { vertRelTo: 'PARA', vertAlign: 'TOP', horzRelTo: 'COLUMN', horzAlign: 'LEFT', vertOffset: 0, horzOffset: 0,
        flowWithText: true, textWrap: 'SQUARE' },
    };
    const r = M.insertChunks(doc, pos, [[item]]);
    const start = { list: pos.list, para: pos.para, off: pos.off };
    this.commit(r.doc, { anchor: start, focus: { ...start, off: start.off + 1 } });
  },
};

export function installPictures(Editor) {
  Object.assign(Editor.prototype, methods);
}

// The toolbar button, paste and drop. `upload(blob)` posts the bytes and resolves {id, width, height}.
export function setupPictureUi(editor, { upload, toast, button, input }) {
  const insert = async file => {
    if (!file || !isImageFile(file)) {
      toast('PNG, JPEG, GIF, BMP 그림만 넣을 수 있습니다.', 'error');
      return;
    }
    try {
      editor.insertPicture(await upload(file));
    } catch (err) {
      toast(err.message, 'error');
    }
    editor.focus();
  };
  editor.onPasteImage = file => { insert(file); };
  button?.addEventListener('click', () => input?.click());
  input?.addEventListener('change', () => {
    const [file] = input.files;
    input.value = '';
    if (file) insert(file);
  });
  const hasFiles = e => [...(e.dataTransfer?.types || [])].includes('Files');
  editor.pagesEl.addEventListener('dragover', e => {
    if (hasFiles(e)) e.preventDefault();
  });
  editor.pagesEl.addEventListener('drop', e => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    const file = [...e.dataTransfer.files].find(isImageFile);
    if (!file) {
      toast('PNG, JPEG, GIF, BMP 그림만 넣을 수 있습니다.', 'error');
      return;
    }
    const pos = editor.hit(e.clientX, e.clientY);
    if (pos) editor.setSel(pos, pos);
    insert(file);
  });
}
