// Objects, round 2: rotating (handle, angle), flipping, cropping pictures, captions and the drawing order
// (z-order). Installed on the Editor prototype next to objects.js, whose setObject/patchItem do the committing.
//
//   rotation  item.angle (degrees, clockwise), item.flipH/flipV, item.cur (the size before rotation); width and
//             height of a turned object are its bounding box (that is what layout and 어울림 use).
//   crop      item.crop = [left, top, right, bottom] in image units inside item.imgDim; the picture shows that part
//             stretched over its box, and cropping shrinks the box so the scale stays (as 한글 does).
//   caption   item.caption = {side, width, gap, list} and item.lists[list] = {caption: true, paragraphs}.
//   z-order   item.zOrder (+ zSet once the user changed it, see app/objects.py).

import * as M from './model.js';
import { MM, rotBBox } from './objects.js';

const MIN_SIZE = 150;
const SNAP = 15; // degrees, with Shift
export const CAPTION_SIDES = [['TOP', '위'], ['BOTTOM', '아래'], ['LEFT', '왼쪽'], ['RIGHT', '오른쪽']];
const LABELS = { picture: '그림', shape: '그림', table: '표' };
const NUM_TYPES = { picture: 'PICTURE', shape: 'PICTURE', table: 'TABLE' };

const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), Math.max(lo, hi));

const methods = {
  // ------------------------------------------------------------- z-order --

  // Every picture and shape of the document in drawing order: [{c, z, at, it}].
  objectsInOrder(doc = this.doc) {
    const list = [];
    for (const [c, at] of M.indexOf(doc).ctrls) {
      const it = M.paragraphsOf(doc, at.list)[at.para].items[at.item];
      if (it.kind === 'picture' || it.kind === 'shape') list.push({ c, z: it.zOrder || 0, at, it, i: list.length });
    }
    return list.sort((a, b) => a.z - b.z || a.i - b.i);
  },

  // The zOrder a new object gets: in front of all others.
  nextZ(doc = this.doc) {
    return this.objectsInOrder(doc).reduce((m, o) => Math.max(m, o.z + 1), 1);
  },

  // how: 'front' | 'back' | 'forward' | 'backward'. All objects get explicit consecutive numbers (one undo step).
  moveZ(ctrl, how) {
    const order = this.objectsInOrder();
    const k = order.findIndex(o => o.c === ctrl);
    if (k < 0) return false;
    const [me] = order.splice(k, 1);
    const to = how === 'front' ? order.length : how === 'back' ? 0 : how === 'forward' ? Math.min(k + 1, order.length) : Math.max(k - 1, 0);
    if (to === k) return false;
    order.splice(to, 0, me);
    let doc = this.doc;
    order.forEach((o, rank) => {
      const p = M.paragraphsOf(doc, o.at.list)[o.at.para];
      const items = p.items.slice();
      items[o.at.item] = { ...items[o.at.item], zOrder: rank, zSet: true };
      doc = M.withPara(doc, o.at.list, o.at.para, { ...p, items, lines: null });
    });
    this.commit(doc, this.sel);
    return true;
  },

  // ------------------------------------------------------------ rotation --

  // Turn / flip an object. `r` has any of angle, flipH, flipV. A floating object keeps its centre.
  rotateObject(ctrl, r) {
    const at = M.indexOf(this.doc).ctrls.get(ctrl);
    if (!at) return false;
    const item = M.paragraphsOf(this.doc, at.list)[at.para].items[at.item];
    const angle = r.angle ?? item.angle ?? 0;
    const cur = item.cur || [item.width, item.height];
    const [W, H] = rotBBox(cur, ((Math.round(angle) % 360) + 360) % 360);
    const patch = { ...r };
    const pos = item.pos || {};
    if (!item.inline && (pos.vertAlign || 'TOP') === 'TOP' && (pos.horzAlign || 'LEFT') === 'LEFT') {
      patch.pos = { vertOffset: Math.round((pos.vertOffset || 0) + (item.height - H) / 2),
        horzOffset: Math.round((pos.horzOffset || 0) + (item.width - W) / 2) };
    }
    return this.setObject(ctrl, patch);
  },

  flipObject(ctrl, axis) {
    const at = M.indexOf(this.doc).ctrls.get(ctrl);
    if (!at) return false;
    const item = M.paragraphsOf(this.doc, at.list)[at.para].items[at.item];
    return this.rotateObject(ctrl, axis === 'h' ? { flipH: !item.flipH } : { flipV: !item.flipV });
  },

  // Drag the rotate handle: the angle follows the pointer around the object's centre (Shift snaps to 15 degrees).
  beginRotate(item, rect, e) {
    const page = this.pageEls[rect.pageIndex];
    const at = ev => {
      const r = page.getBoundingClientRect();
      const s = this.scale();
      return Math.atan2((ev.clientX - r.left) / s - (rect.x + rect.w / 2), -((ev.clientY - r.top) / s - (rect.y + rect.h / 2))) * 180 / Math.PI;
    };
    const a0 = at(e);
    const base = item.angle || 0;
    const drag = { mode: 'rotate', ctrl: item.c, rect, angle: base };
    this.objDrag = drag;
    const move = ev => {
      let a = base + at(ev) - a0;
      if (ev.shiftKey) a = Math.round(a / SNAP) * SNAP;
      drag.angle = ((Math.round(a) % 360) + 360) % 360;
      this.paintSelection();
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      this.objDrag = null;
      if (drag.angle !== base) this.rotateObject(item.c, { angle: drag.angle });
      else this.paintSelection();
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  },

  // --------------------------------------------------------------- crop --

  setCropMode(on) {
    this.cropMode = on === undefined ? !this.cropMode : !!on;
    this.pagesEl.classList.toggle('crop-mode', this.cropMode);
    this.paintSelection();
    return this.cropMode;
  },

  canCrop(item) {
    return !!item && item.kind === 'picture' && !!item.crop && !!item.imgDim && !item.angle;
  },

  // Drag a handle in crop mode: the edge moves inwards (or back out), the box shrinks to the visible part.
  beginCrop(item, rect, handle, e) {
    const [cl, ct, cr, cb] = item.crop;
    const [dw, dh] = item.imgDim;
    const sx = item.width / (cr - cl);
    const sy = item.height / (cb - ct);
    const drag = { mode: 'crop', ctrl: item.c, rect, handle, x: rect.x, y: rect.y, w: rect.w, h: rect.h, dl: 0, dr: 0, dt: 0, db: 0 };
    this.objDrag = drag;
    const startX = e.clientX;
    const startY = e.clientY;
    const move = ev => {
      const s = this.scale();
      const dx = (ev.clientX - startX) / s;
      const dy = (ev.clientY - startY) / s;
      drag.dl = handle.includes('w') ? clamp(dx, -cl * sx, rect.w - MIN_SIZE) : 0;
      drag.dr = handle.includes('e') ? clamp(-dx, -(dw - cr) * sx, rect.w - MIN_SIZE - drag.dl) : 0;
      drag.dt = handle.includes('n') ? clamp(dy, -ct * sy, rect.h - MIN_SIZE) : 0;
      drag.db = handle.includes('s') ? clamp(-dy, -(dh - cb) * sy, rect.h - MIN_SIZE - drag.dt) : 0;
      drag.x = rect.x + drag.dl;
      drag.y = rect.y + drag.dt;
      drag.w = rect.w - drag.dl - drag.dr;
      drag.h = rect.h - drag.dt - drag.db;
      this.paintSelection();
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      this.objDrag = null;
      if (!(drag.dl || drag.dr || drag.dt || drag.db)) {
        this.paintSelection();
        return;
      }
      this.cropPicture(item, [Math.round(cl + drag.dl / sx), Math.round(ct + drag.dt / sy), Math.round(cr - drag.dr / sx), Math.round(cb - drag.db / sy)],
        rect, drag.dl, drag.dt);
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  },

  // Show `crop` of the picture; the box follows with the scale of the picture kept. (dl, dt: how far the top left
  // corner moves, to keep the visible part where it was.)
  cropPicture(item, crop, rect = null, dl = 0, dt = 0) {
    const [cl, ct, cr, cb] = item.crop;
    const sx = item.width / (cr - cl);
    const sy = item.height / (cb - ct);
    const [dw, dh] = item.imgDim;
    const c = [clamp(crop[0], 0, dw - 1), clamp(crop[1], 0, dh - 1), clamp(crop[2], 1, dw), clamp(crop[3], 1, dh)];
    if (c[2] <= c[0] || c[3] <= c[1]) return false;
    const patch = { crop: c, width: Math.max(1, Math.round((c[2] - c[0]) * sx)), height: Math.max(1, Math.round((c[3] - c[1]) * sy)) };
    if (!item.inline && rect?.home && (dl || dt)) patch.pos = this.offsetsFor(rect, rect.x + dl, rect.y + dt);
    return this.setObject(item.c, patch);
  },

  // ------------------------------------------------------------ captions --

  // Put, change or (cap === null) remove the caption of a picture, shape or table. {side, width, gap}.
  setCaption(ctrl, cap) {
    const at = M.indexOf(this.doc).ctrls.get(ctrl);
    if (!at) return false;
    const p = M.paragraphsOf(this.doc, at.list)[at.para];
    const item = p.items[at.item];
    if (!NUM_TYPES[item.kind]) return false;
    let next = { ...item };
    if (!cap) {
      if (!item.caption) return false;
      const k = item.caption.list;
      next.lists = (item.lists || []).filter((_, i) => i !== k);
      delete next.caption;
      if (next.shape?.text && next.shape.text.list > k) next.shape = { ...next.shape, text: { ...next.shape.text, list: next.shape.text.list - 1 } };
      if (!next.lists.length) delete next.lists;
    } else if (item.caption) {
      next.caption = { ...item.caption, side: cap.side ?? item.caption.side, width: cap.width ?? item.caption.width, gap: cap.gap ?? item.caption.gap };
      if (next.caption.side === item.caption.side && next.caption.width === item.caption.width && next.caption.gap === item.caption.gap) return false;
    } else {
      const lists = (item.lists || []).slice();
      next.caption = { side: cap.side || 'BOTTOM', width: cap.width ?? 8504, gap: cap.gap ?? 850, list: lists.length };
      lists.push(this.newCaptionList(item, p, at));
      next.lists = lists;
    }
    const items = p.items.slice();
    items[at.item] = next;
    let sel = this.sel;
    if (!cap && item.caption && [sel.anchor, sel.focus].some(pt => pt.list.startsWith(`${ctrl}:${item.caption.list}`))) {
      // the caret was in the caption that goes away: select the object instead
      const off = M.offsetOfItem(p, at.item);
      sel = { anchor: { list: at.list, para: at.para, off }, focus: { list: at.list, para: at.para, off: off + 1 } };
    }
    this.commit(M.withPara(this.doc, at.list, at.para, { ...p, items, lines: null }), sel);
    return true;
  },

  // The paragraph list of a new caption: "그림 1 " / "표 1 " with an automatic number, then room for the text.
  newCaptionList(item, p, at) {
    const doc = this.doc;
    const like = this.styleLike('캡션', p);
    const numType = NUM_TYPES[item.kind];
    let number = 1;
    for (const [, where] of M.indexOf(doc).ctrls) {
      const it = M.paragraphsOf(doc, where.list)[where.para].items[where.item];
      if (it.kind === 'autoNum' && it.numType === numType) number += 1;
    }
    const tmp = M.newTmp();
    const auto = { tmp, c: `~${tmp}`, cs: like.cs, kind: 'autoNum', numType, number, format: 'DIGIT', prefix: '', suffix: '', sup: false };
    return { tmp: M.newTmp(), caption: true, vAlign: 'TOP', paragraphs: [{
      ps: like.ps, st: like.st, pageBreak: false, columnBreak: false, ecs: like.cs, tmp: M.newTmp(),
      items: [{ t: `${LABELS[item.kind]} `, cs: like.cs }, auto, { t: ' ', cs: like.cs }],
    }] };
  },

  // The selected object, or the table the caret is in: {c, item} for the caption commands.
  captionTarget() {
    const sel = this.selectedObject?.();
    if (sel?.item.c) return sel.item;
    // the caret is in a caption: its object
    const info = M.indexOf(this.doc).lists.get(this.sel.focus.list);
    if (info?.parent) {
      const at = M.indexOf(this.doc).ctrls.get(info.parent.ctrl);
      const owner = at && M.paragraphsOf(this.doc, at.list)[at.para].items[at.item];
      if (owner?.lists?.[info.parent.k]?.caption) return owner;
    }
    const cr = this.tableState().inTable ? this.cellRect() : null;
    return cr?.table || null;
  },

  // Add a caption on `side` (or move an existing one there).
  addCaption(side = 'BOTTOM') {
    const item = this.captionTarget();
    if (!item) return false;
    const width = item.caption?.width ?? Math.min(Math.round(30 * MM), item.width || 8504);
    const ok = this.setCaption(item.c, { side, width, gap: item.caption?.gap ?? 850 });
    if (ok && !item.caption) {
      const at = M.indexOf(this.doc).ctrls.get(item.c);
      const now = at && M.paragraphsOf(this.doc, at.list)[at.para].items[at.item];
      const k = now?.caption?.list;
      if (k !== undefined) {
        const caret = this.lastPos(`${item.c}:${k}`);
        this.commit(this.doc, { anchor: caret, focus: caret });
      }
    }
    return ok;
  },

  removeCaption() {
    const item = this.captionTarget();
    return item ? this.setCaption(item.c, null) : false;
  },
};

export function installObjects2(Editor) {
  Object.assign(Editor.prototype, methods);
}
