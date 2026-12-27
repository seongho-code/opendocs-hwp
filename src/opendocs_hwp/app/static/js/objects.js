// Objects (pictures and drawing shapes) on the editor: selection with eight handles, moving by dragging or with
// the arrow keys, the properties dialog (개체 속성: 글자처럼 취급, 배치, 크기, 위치, 선, 채우기), and the shape tools
// (선, 사각형, 타원, 글상자) that draw by dragging on the page.
//
// An object is selected when the selection covers exactly that one item (as with pictures, see pictures.js), so
// Delete/Backspace, typing and copy/cut need no special case. Positions of floating objects are offsets from their
// reference (pos.vertRelTo / horzRelTo) as in the file; layout.js gives every drawn entry its `home`, the position
// with zero offsets and top/left alignment, so a drag only has to set the offsets from there.
//
// New shapes follow the new-control protocol (app/common.py, app/objects.py).

import { TEXT_DIRS, textDirOf, turnLists } from './textdir.js';
import * as M from './model.js';
import * as U from './units.js';
import { flatten, indexLines, matApply } from './layout.js';
import { CAPTION_SIDES } from './objects2.js';
import { pictureRows } from './picfxdlg.js';

export const MM = 7200 / 25.4; // HWPUNIT per mm
const MIN_SIZE = 150; // HWPUNIT
const HANDLES = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'];
const GRAB = 7; // CSS px around a handle or an outline that grab it
const NUDGE = Math.round(MM); // arrow keys move a floating object by 1 mm
const OBJ_KINDS = new Set(['picture', 'shape', 'ole']);
const DEFAULT_W = Math.round(30 * MM);
const DEFAULT_H = Math.round(20 * MM);

export const WRAP_LABELS = [['SQUARE', '어울림'], ['TOP_AND_BOTTOM', '자리 차지'], ['BEHIND_TEXT', '글 뒤로'],
  ['IN_FRONT_OF_TEXT', '글 앞으로']];
const FLOW_LABELS = [['BOTH_SIDES', '양쪽'], ['LEFT_ONLY', '왼쪽'], ['RIGHT_ONLY', '오른쪽'], ['LARGEST_ONLY', '넓은 쪽']];
const V_REL = [['PARA', '문단'], ['PAGE', '쪽'], ['PAPER', '종이']];
const H_REL = [['COLUMN', '단'], ['PARA', '문단'], ['PAGE', '쪽'], ['PAPER', '종이']];
const V_ALIGN = [['TOP', '위'], ['CENTER', '가운데'], ['BOTTOM', '아래']];
const H_ALIGN = [['LEFT', '왼쪽'], ['CENTER', '가운데'], ['RIGHT', '오른쪽']];
const LINE_STYLES = [['SOLID', '실선'], ['DOT', '파선'], ['DASH', '점선'], ['DASH_DOT', '일점쇄선'],
  ['DASH_DOT_DOT', '이점쇄선'], ['LONG_DASH', '긴 파선'], ['CIRCLE', '원형 점선']];
const STYLE_TYPES = new Set(['rect', 'ellipse', 'line', 'arc', 'polygon', 'curve', 'connectLine', 'textart']);
// Extra rows of the properties dialog: functions (editor, item, rows) => {read(q) -> patch} (see draw3.js)
export const dialogHooks = [];
// A new object id (what connect lines refer to)
export const newOid = () => 1000000 + Math.floor(Math.random() * 2000000000);
export const TOOLS = { line: '선', rect: '사각형', ellipse: '타원', textbox: '글상자' };

const ROT_GAP = 22; // CSS px between the top edge of the frame and the rotate handle
const rotHandlePoint = (r, s) => ({ x: r.x + r.w / 2, y: r.y - ROT_GAP / s });

const handlePoint = (r, h) => ({
  x: h.includes('w') ? r.x : h.includes('e') ? r.x + r.w : r.x + r.w / 2,
  y: h.includes('n') ? r.y : h.includes('s') ? r.y + r.h : r.y + r.h / 2,
});

// A shape scaled by (kw, kh): its matrix maps its own coordinates into the (resized) box.
function scaleShape(shape, kw, kh) {
  if (!shape) return shape;
  const m = shape.m || [1, 0, 0, 0, 1, 0];
  return { ...shape, m: [m[0] * kw, m[1] * kw, m[2] * kw, m[3] * kh, m[4] * kh, m[5] * kh] };
}

// Bounding box of a w x h rectangle turned by `angle` degrees.
export function rotBBox([w, h], angle) {
  const th = angle * Math.PI / 180;
  const c = Math.abs(Math.cos(th));
  const s = Math.abs(Math.sin(th));
  return [Math.round(w * c + h * s), Math.round(w * s + h * c)];
}

// The matrix that maps an object's own coordinates (size `orig`) into its bounding box when it is scaled to `cur`,
// flipped, turned by `angle` (clockwise, degrees) about its centre and centred in the box (same as app/objects.py).
export function turnMatrix(cur, orig, angle, flipH, flipV) {
  const [cw, ch] = cur;
  const [W, H] = rotBBox(cur, angle);
  const sx = orig[0] ? cw / orig[0] : 1;
  const sy = orig[1] ? ch / orig[1] : 1;
  const th = angle * Math.PI / 180;
  const c = Math.cos(th);
  const s = Math.sin(th);
  const fx = flipH ? -1 : 1;
  const fy = flipV ? -1 : 1;
  // T(W/2, H/2) · R · F · T(-cw/2, -ch/2) · S
  const a = c * fx;
  const b = -s * fy;
  const d = s * fx;
  const e = c * fy;
  const tx = W / 2 - (a * cw / 2 + b * ch / 2);
  const ty = H / 2 - (d * cw / 2 + e * ch / 2);
  return { m: [a * sx, b * sy, tx, d * sx, e * sy, ty], size: [W, H] };
}

// The item with the editor's changes applied: {inline, pos, outMargin, width, height, line, fill, angle, flipH, flipV,
// crop, zOrder}.
export function patchItem(old, patch) {
  const item = { ...old };
  if ('inline' in patch) item.inline = patch.inline;
  if (patch.pos) item.pos = { ...(old.pos || {}), ...patch.pos };
  if (patch.outMargin) item.outMargin = patch.outMargin;
  if (patch.width !== undefined || patch.height !== undefined) {
    const w = Math.max(patch.width ?? old.width, 0);
    const h = Math.max(patch.height ?? old.height, 0);
    item.width = w;
    item.height = h;
    const kw = old.width ? w / old.width : 1;
    const kh = old.height ? h / old.height : 1;
    if (item.shape) item.shape = scaleShape(old.shape, kw, kh);
    if (old.m) item.m = scaleShape({ m: old.m }, kw, kh).m;
    if (old.cur) item.cur = [Math.round(old.cur[0] * kw), Math.round(old.cur[1] * kh)];
  }
  if ('angle' in patch || 'flipH' in patch || 'flipV' in patch) {
    const angle = ((Math.round(patch.angle ?? old.angle ?? 0) % 360) + 360) % 360;
    const flipH = patch.flipH ?? !!old.flipH;
    const flipV = patch.flipV ?? !!old.flipV;
    const cur = (old.angle ? old.cur : null) || old.cur || [old.width, old.height];
    const orig = old.shape ? old.shape.orig : old.orig || cur;
    const { m, size } = turnMatrix(cur, orig, angle, flipH, flipV);
    Object.assign(item, { angle, flipH, flipV, cur: [...cur], width: size[0], height: size[1] });
    if (item.shape) item.shape = { ...item.shape, m };
    else item.m = m;
  }
  if ('crop' in patch) item.crop = patch.crop;
  if ('textDir' in patch) item.lists = turnLists(old, patch.textDir, k => patch.textList === null || patch.textList === undefined || k === patch.textList);
  if (patch.pic) Object.assign(item, patch.pic); // adjustments and effects of a picture (picfxdlg.js)
  if ('shadow' in patch) {
    const sh = { ...item.shape };
    if (patch.shadow) sh.shadow = patch.shadow;
    else delete sh.shadow;
    item.shape = sh;
  }
  if (patch.shapeSet) item.shape = { ...item.shape, ...patch.shapeSet }; // geometry replaced by the editor (draw3.js)
  if ('zOrder' in patch) {
    item.zOrder = patch.zOrder;
    item.zSet = true;
  }
  if ('line' in patch || 'fill' in patch) {
    const sh = { ...item.shape };
    for (const k of ['line', 'fill']) {
      if (!(k in patch)) continue;
      if (patch[k]) sh[k] = patch[k];
      else delete sh[k];
    }
    item.shape = sh;
  }
  return item;
}

const methods = {
  // ----------------------------------------------------------- selection --

  // {item, list, para, off, index} when the selection is exactly one picture or shape.
  selectedObject(sel = this.sel, doc = this.doc) {
    if (M.collapsed(sel)) return null;
    const [s, e] = M.orderedSel(sel);
    if (s.list !== e.list || s.para !== e.para || e.off - s.off !== 1) return null;
    const hit = M.itemAt(M.paraAt(doc, s), s.off);
    if (!hit || !OBJ_KINDS.has(hit.it.kind) || hit.start !== s.off) return null;
    return { item: hit.it, list: s.list, para: s.para, off: s.off, index: hit.index };
  },

  selectObject(ctrl) {
    return this.selectPicture(ctrl);
  },

  // Where the object is drawn: {pageIndex, x, y, w, h, home, item} in page units.
  objectRect(ctrl) {
    for (let i = 0; i < this.layout.pages.length; i++) {
      for (const e of flatten(this.layout.pages[i], this.env)) {
        if ((e.k === 'picture' || e.k === 'shape') && e.item?.c === ctrl) {
          return { pageIndex: i, x: e.x, y: e.y, w: e.w, h: e.h, home: e.home, item: e.item, grow: e.grow };
        }
      }
    }
    return null;
  },

  pictureRect(ctrl) {
    return this.objectRect(ctrl);
  },

  // Distance (CSS px) from a point to the outline of an entry, or 0 inside a solid one; null when far.
  objectHit(e, x, y, u) {
    const inside = x >= e.x && x <= e.x + e.w && y >= e.y && y <= e.y + e.h;
    if (e.k === 'picture') return inside ? 0 : null;
    const sh = e.item.shape;
    const slack = GRAB * u;
    if ((sh?.type === 'line' || sh?.type === 'connectLine') && sh.points) {
      const m = sh.m || [1, 0, 0, 0, 1, 0];
      const [ax, ay] = matApply(m, sh.points[0][0], sh.points[0][1]);
      const [bx, by] = matApply(m, sh.points[1][0], sh.points[1][1]);
      const px = bx - ax;
      const py = by - ay;
      const len = px * px + py * py;
      const t = len ? Math.max(0, Math.min(1, ((x - e.x - ax) * px + (y - e.y - ay) * py) / len)) : 0;
      const d = Math.hypot(x - e.x - ax - t * px, y - e.y - ay - t * py);
      return d <= slack ? d : null;
    }
    if (e.item.lists?.length) {
      // a text box: its inside belongs to the text; the object is taken by its outline
      const near = x >= e.x - slack && x <= e.x + e.w + slack && y >= e.y - slack && y <= e.y + e.h + slack;
      if (!near) return null;
      const edge = Math.min(Math.abs(x - e.x), Math.abs(x - e.x - e.w), Math.abs(y - e.y), Math.abs(y - e.y - e.h));
      return edge <= slack ? edge : null;
    }
    return inside ? 0 : null;
  },

  // The topmost object under a client point: {item, pageIndex, rect}.
  objectAt(clientX, clientY) {
    const s = this.scale();
    for (let i = 0; i < this.pageEls.length; i++) {
      const r = this.pageEls[i].getBoundingClientRect();
      if (clientX < r.left - GRAB || clientX > r.right + GRAB || clientY < r.top - GRAB || clientY > r.bottom + GRAB) continue;
      const x = (clientX - r.left) / s;
      const y = (clientY - r.top) / s;
      let found = null;
      for (const e of flatten(this.layout.pages[i], this.env)) {
        if ((e.k === 'picture' || e.k === 'shape') && e.item?.c && this.objectHit(e, x, y, 1 / s) !== null) found = e;
      }
      return found ? { item: found.item, pageIndex: i, rect: { ...found, pageIndex: i } } : null;
    }
    return null;
  },

  pictureAt(clientX, clientY) {
    const hit = this.objectAt(clientX, clientY);
    return hit && hit.item.kind === 'picture' ? hit : null;
  },

  // The handle of the selected object under a client point: one of HANDLES, 'rot' (the rotate handle above the
  // frame) or null. Turned objects have no resize handles.
  handleAt(rect, clientX, clientY) {
    const r = this.pageEls[rect.pageIndex].getBoundingClientRect();
    const s = this.scale();
    const near = p => Math.abs(r.left + p.x * s - clientX) <= GRAB && Math.abs(r.top + p.y * s - clientY) <= GRAB;
    if (rect.item?.kind !== 'ole' && near(rotHandlePoint(rect, s))) return 'rot';
    if (rect.item?.angle) return null;
    for (const h of HANDLES) {
      if (near(handlePoint(rect, h))) return h;
    }
    return null;
  },

  // Called first by the editor's mousedown. True when the object code took the click.
  pictureMouseDown(e) {
    if (this.tool) {
      this.beginDraw(e);
      return true;
    }
    const sel = this.selectedObject();
    if (sel && sel.item.c) {
      const rect = this.objectRect(sel.item.c);
      const handle = rect && this.handleAt(rect, e.clientX, e.clientY);
      if (handle === 'rot') {
        this.beginRotate(sel.item, rect, e);
        return true;
      }
      if (handle) {
        if ((this.cropMode || e.altKey) && this.canCrop(sel.item)) this.beginCrop(sel.item, rect, handle, e);
        else this.beginResize(sel.item, rect, handle, e);
        return true;
      }
    }
    const hit = this.objectAt(e.clientX, e.clientY);
    if (!hit || e.shiftKey) return false;
    this.selectObject(hit.item.c);
    if (e.detail >= 2) {
      this.openObjectDialog();
      return true;
    }
    if (!hit.item.inline && hit.rect.home) this.beginMove(hit.item, hit.rect, e);
    return true;
  },

  // -------------------------------------------------------------- moving --

  beginMove(item, rect, e) {
    const drag = { mode: 'move', ctrl: item.c, rect, startX: e.clientX, startY: e.clientY, dx: 0, dy: 0, moved: false };
    this.objDrag = drag;
    const move = ev => {
      if (!drag.moved && Math.hypot(ev.clientX - drag.startX, ev.clientY - drag.startY) < 3) return;
      drag.moved = true;
      const s = this.scale();
      const page = this.layout.pages[rect.pageIndex];
      // the object stays on its page
      // 격자에 맞춤 (보기 > 격자): the top left corner goes to the nearest grid point
      const gx = this.snapGrid(rect.x + (ev.clientX - drag.startX) / s) - rect.x;
      const gy = this.snapGrid(rect.y + (ev.clientY - drag.startY) / s) - rect.y;
      drag.dx = Math.min(Math.max(gx, -rect.x), page.width - rect.w - rect.x);
      // (an object already past the bottom, such as a text box grown over it, is not pulled back by the move)
      drag.dy = Math.min(Math.max(gy, -rect.y), Math.max(page.height - rect.h - rect.y, 0));
      this.paintSelection();
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      this.objDrag = null;
      if (drag.moved && (drag.dx || drag.dy)) this.placeObject(item.c, rect, rect.x + drag.dx, rect.y + drag.dy);
      else this.paintSelection();
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  },

  // The patch (offsets from `home`, top/left aligned) that puts the object's top-left at (x, y) in page units.
  offsetsFor(rect, x, y) {
    if (!rect.home) return null;
    return { vertAlign: 'TOP', horzAlign: 'LEFT', horzOffset: Math.round(x - rect.home[0]), vertOffset: Math.round(y - rect.home[1]) };
  },

  placeObject(ctrl, rect, x, y) {
    const pos = this.offsetsFor(rect, x, y);
    return pos ? this.setObject(ctrl, { pos }) : false;
  },

  // Arrow keys, Escape and Alt+Enter for objects and tools. True when the key was used.
  objectKey(e) {
    if (e.key === 'Escape' && this.tool) {
      e.preventDefault();
      this.setTool(null);
      return true;
    }
    const sel = this.selectedObject();
    if (!sel) {
      if (e.key === 'Escape' && M.collapsed(this.sel)) {
        const owner = this.shapeOf(this.sel.focus.list) && (this.caretChainBox?.() || this.shapeOf(this.sel.focus.list));
        if (owner) {
          e.preventDefault();
          this.selectObject(owner);
          return true;
        }
      }
      return false;
    }
    if (e.altKey && e.key === 'Enter') {
      e.preventDefault();
      this.openObjectDialog();
      return true;
    }
    const dir = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (!dir || sel.item.inline || e.metaKey || e.ctrlKey || e.shiftKey) return false;
    const rect = sel.item.c && this.objectRect(sel.item.c);
    if (!rect || !rect.home) return false;
    e.preventDefault();
    const step = e.altKey ? 1 : NUDGE;
    this.placeObject(sel.item.c, rect, rect.x + dir[0] * step, rect.y + dir[1] * step);
    return true;
  },

  // The key of the text box (a shape) that holds the list, or null.
  shapeOf(list) {
    const info = M.indexOf(this.doc).lists.get(list);
    const ctrl = info?.parent?.ctrl;
    if (!ctrl) return null;
    const at = M.indexOf(this.doc).ctrls.get(ctrl);
    const it = at && M.paragraphsOf(this.doc, at.list)[at.para].items[at.item];
    return it?.kind === 'shape' ? ctrl : null;
  },

  // -------------------------------------------------------------- resize --

  beginResize(item, rect, handle, e) {
    const corner = handle.length === 2;
    const keep = item.kind === 'picture' || item.kind === 'ole' ? !e.shiftKey : e.shiftKey;
    const drag = { mode: 'resize', ctrl: item.c, rect, handle, startX: e.clientX, startY: e.clientY, x: rect.x, y: rect.y,
      w: rect.w, h: rect.h, width: item.width, height: item.height };
    this.objDrag = drag;
    const move = ev => {
      const s = this.scale();
      const dx = (ev.clientX - drag.startX) / s;
      const dy = (ev.clientY - drag.startY) / s;
      let w = rect.w;
      let h = rect.h;
      if (handle.includes('e')) w = rect.w + dx;
      else if (handle.includes('w')) w = rect.w - dx;
      if (handle.includes('s')) h = rect.h + dy;
      else if (handle.includes('n')) h = rect.h - dy;
      if (!(corner && keep)) {
        // the moving edges go to the grid (보기 > 격자); a corner that keeps the aspect ratio does not
        if (handle.includes('e')) w = this.snapGrid(rect.x + rect.w + dx) - rect.x;
        else if (handle.includes('w')) w = rect.x + rect.w - this.snapGrid(rect.x + dx);
        if (handle.includes('s')) h = this.snapGrid(rect.y + rect.h + dy) - rect.y;
        else if (handle.includes('n')) h = rect.y + rect.h - this.snapGrid(rect.y + dy);
      }
      if (corner && keep && rect.w && rect.h) {
        // keep the aspect ratio: follow the bigger relative change
        const k = Math.max(w / rect.w, h / rect.h);
        w = rect.w * k;
        h = rect.h * k;
      }
      const horz = handle.includes('e') || handle.includes('w');
      const vert = handle.includes('n') || handle.includes('s');
      drag.w = horz ? Math.max(w, MIN_SIZE) : rect.w;
      drag.h = vert ? Math.max(h, MIN_SIZE) : rect.h;
      drag.x = handle.includes('w') ? rect.x + rect.w - drag.w : rect.x;
      drag.y = handle.includes('n') ? rect.y + rect.h - drag.h : rect.y;
      this.paintSelection();
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      this.objDrag = null;
      // sizes in the item's own units (the drawn size is the item's size)
      const kw = rect.w ? drag.width / rect.w : 1;
      const kh = rect.h ? drag.height / rect.h : 1;
      const width = Math.round(drag.w * kw);
      // a text box grown to fit its text takes the dragged height as it is, and keeps its own when only the sides move
      const height = rect.grow ? (/[ns]/.test(handle) ? Math.round(drag.h) : drag.height) : Math.round(drag.h * kh);
      if ((width === drag.width && height === drag.height) || (drag.w === rect.w && drag.h === rect.h)) {
        this.paintSelection();
        return;
      }
      const patch = { width, height };
      if (!item.inline && rect.home && (handle.includes('w') || handle.includes('n'))) patch.pos = this.offsetsFor(rect, drag.x, drag.y);
      this.setObject(drag.ctrl, patch);
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  },

  // Change an object of the document (one undo step); the cached line layout of its paragraph is dropped.
  setObject(ctrl, patch) {
    const at = M.indexOf(this.doc).ctrls.get(ctrl);
    if (!at) return false;
    const p = M.paragraphsOf(this.doc, at.list)[at.para];
    const items = p.items.slice();
    const was = items[at.item];
    if ('textDir' in patch && was.shape?.text?.link) {
      this.toast?.('연결된 글상자의 글자 방향은 바꿀 수 없습니다. 먼저 연결을 끊으세요.', 'error');
      patch = { ...patch };
      delete patch.textDir;
      if (!Object.keys(patch).length) return false;
    }
    items[at.item] = patchItem(items[at.item], patch);
    this.commit(M.withPara(this.doc, at.list, at.para, { ...p, items, lines: null }), this.sel);
    this.warnSmallChart(ctrl, was, patch);
    return true;
  },

  // [관찰: 한글 뷰어] 한글 lays an old-format chart out again for its new box; at 50 % of the saved size only the legend was drawn.
  // A short, non-blocking warning when such a chart gets smaller than 60 % of the size it had when it was opened or last saved.
  warnSmallChart(ctrl, was, patch) {
    if (!was || was.kind !== 'ole' || !was.chart || !was.chart.legacy || !this.toast) return;
    this.legacyChartSize = this.legacyChartSize || new Map();
    const base = this.legacyChartSize.get(ctrl) || { width: was.width, height: was.height };
    this.legacyChartSize.set(ctrl, base);
    const w = patch.width ?? was.width;
    const h = patch.height ?? was.height;
    if (w < base.width * 0.6 || h < base.height * 0.6) this.toast('구형 한글 차트를 이렇게 작게 줄이면 한글에서 그림 영역이 보이지 않을 수 있습니다.', 'warn');
  },

  resizePicture(ctrl, width, height) {
    return this.setObject(ctrl, { width: Math.max(1, width), height: Math.max(1, height) });
  },

  // Overlay of page `i`: the shape being drawn, the frame and handles of the selected object (and the drag).
  pictureHandles(i) {
    let s = '';
    const d = this.drawing;
    if (d && d.pageIndex === i) {
      const x = Math.min(d.x0, d.x1);
      const y = Math.min(d.y0, d.y1);
      const w = Math.abs(d.x1 - d.x0);
      const h = Math.abs(d.y1 - d.y0);
      if (d.kind === 'line') s += `<line class="draw-preview" x1="${d.x0}" y1="${d.y0}" x2="${d.x1}" y2="${d.y1}"/>`;
      else if (d.kind === 'ellipse') s += `<ellipse class="draw-preview" cx="${x + w / 2}" cy="${y + h / 2}" rx="${w / 2}" ry="${h / 2}"/>`;
      else s += `<rect class="draw-preview" x="${x}" y="${y}" width="${w}" height="${h}"/>`;
    }
    const sel = this.selectedObject();
    if (!sel || !sel.item.c) return s;
    const rect = this.objectRect(sel.item.c);
    if (!rect || rect.pageIndex !== i) return s;
    const u = 1 / this.scale(); // page units per CSS px
    let { x, y, w, h } = rect;
    const d2 = this.objDrag;
    if (d2?.mode === 'resize' || d2?.mode === 'crop') ({ x, y, w, h } = d2);
    else if (d2?.mode === 'move') { x += d2.dx; y += d2.dy; }
    const item = sel.item;
    const angle = d2?.mode === 'rotate' ? d2.angle : item.angle || 0;
    const cls = `pic-frame${d2 ? ' dragging' : ''}`;
    if (angle || d2?.mode === 'rotate') {
      // the outline of the turned object: its unturned size about the centre of the box
      const [cw, ch] = item.cur || [w, h];
      const cx = x + w / 2;
      const cy = y + h / 2;
      const th = angle * Math.PI / 180;
      const pts = [[-cw / 2, -ch / 2], [cw / 2, -ch / 2], [cw / 2, ch / 2], [-cw / 2, ch / 2]]
        .map(([px, py]) => `${cx + px * Math.cos(th) - py * Math.sin(th)},${cy + px * Math.sin(th) + py * Math.cos(th)}`);
      s += `<polygon class="${cls}" points="${pts.join(' ')}"/>`;
    }
    if (!angle) s += `<rect class="${cls}" x="${x}" y="${y}" width="${w}" height="${h}"/>`;
    else s += `<rect class="pic-frame box" x="${x}" y="${y}" width="${w}" height="${h}"/>`;
    const size = 8 * u;
    if (!angle) {
      const crop = this.cropMode && this.canCrop(item);
      for (const hd of HANDLES) {
        const p = handlePoint({ x, y, w, h }, hd);
        s += `<rect class="pic-handle${crop ? ' crop' : ''}" data-handle="${hd}" x="${p.x - size / 2}" y="${p.y - size / 2}" width="${size}" height="${size}"/>`;
      }
    }
    if (item.kind === 'ole') return s;
    const rp = rotHandlePoint({ x, y, w, h }, this.scale());
    s += `<line class="rot-stem" x1="${x + w / 2}" y1="${y}" x2="${rp.x}" y2="${rp.y}"/>` +
      `<circle class="rot-handle" data-handle="rot" cx="${rp.x}" cy="${rp.y}" r="${size / 2 + 0.5 * u}"/>`;
    return s;
  },

  // ---------------------------------------------------------- shape tools --

  // Choose the shape tool ('line' | 'rect' | 'ellipse' | 'textbox') or null.
  setTool(kind) {
    this.tool = kind || null;
    this.drawing = null;
    this.pagesEl.classList.toggle('drawing-tool', !!this.tool);
    this.onToolChange?.(this.tool);
    this.paintSelection();
  },

  // Page units at a client point: {pageIndex, x, y} (clamped to the page) or null.
  pagePoint(clientX, clientY) {
    const s = this.scale();
    for (let i = 0; i < this.pageEls.length; i++) {
      const r = this.pageEls[i].getBoundingClientRect();
      if (clientY < r.top || clientY > r.bottom) continue;
      const page = this.layout.pages[i];
      return { pageIndex: i, x: Math.min(Math.max((clientX - r.left) / s, 0), page.width), y: Math.min(Math.max((clientY - r.top) / s, 0), page.height) };
    }
    return null;
  },

  beginDraw(e) {
    const p = this.pagePoint(e.clientX, e.clientY);
    if (!p) return;
    const kind = this.tool;
    const d = { kind, pageIndex: p.pageIndex, x0: this.snapGrid(p.x), y0: this.snapGrid(p.y), x1: this.snapGrid(p.x), y1: this.snapGrid(p.y) };
    this.drawing = d;
    const move = ev => {
      const q = this.pagePoint(ev.clientX, ev.clientY);
      if (!q || q.pageIndex !== d.pageIndex) {
        // keep to the page where the drag started
        const r = this.pageEls[d.pageIndex].getBoundingClientRect();
        const s = this.scale();
        const page = this.layout.pages[d.pageIndex];
        d.x1 = this.snapGrid(Math.min(Math.max((ev.clientX - r.left) / s, 0), page.width));
        d.y1 = this.snapGrid(Math.min(Math.max((ev.clientY - r.top) / s, 0), page.height));
      } else {
        d.x1 = this.snapGrid(q.x);
        d.y1 = this.snapGrid(q.y);
      }
      this.paintSelection();
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      this.drawing = null;
      this.finishDraw(d);
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
    this.paintSelection();
  },

  finishDraw(d) {
    let w = Math.abs(d.x1 - d.x0);
    let h = Math.abs(d.y1 - d.y0);
    const click = w < MM && h < MM; // a click makes the default size
    const page = this.layout.pages[d.pageIndex];
    if (click) {
      w = DEFAULT_W;
      h = d.kind === 'line' ? 0 : DEFAULT_H;
    } else if (d.kind !== 'line') {
      w = Math.max(w, MIN_SIZE);
      h = Math.max(h, MIN_SIZE);
    }
    let x = click ? d.x0 : Math.min(d.x0, d.x1);
    let y = click ? d.y0 : Math.min(d.y0, d.y1);
    x = Math.max(0, Math.min(x, page.width - w));
    y = Math.max(0, Math.min(y, page.height - h));
    this.insertShape(d.kind, { pageIndex: d.pageIndex, x, y, w: Math.round(w), h: Math.round(h),
      flipX: !click && d.x1 < d.x0, flipY: !click && d.y1 < d.y0 });
  },

  // Insert a shape at a place on a page (page units), anchored to the paragraph there; selects it (a text box:
  // the caret goes into its text).
  insertShape(kind, { pageIndex, x, y, w, h, flipX = false, flipY = false }) {
    const pos = this.hitPage(pageIndex, x, y);
    const info = pos && M.indexOf(this.doc).lists.get(pos.list);
    this.setTool(null);
    if (!pos || !info) {
      this.toast?.('여기에는 도형을 넣을 수 없습니다.', 'error');
      return null;
    }
    const doc = this.doc;
    const at = { list: pos.list, para: pos.para, off: M.canonical(M.paraAt(doc, pos), pos.off) };
    const rec = (indexLines(this.layout).byPara.get(`${at.list}#${at.para}`) || [])[0];
    const g = this.layout.pages[pageIndex].g;
    let place;
    if (rec && rec.pageIndex === pageIndex && rec.ptop !== null && rec.ptop !== undefined) {
      place = { vertRelTo: 'PARA', horzRelTo: 'COLUMN', vertOffset: Math.round(y - rec.ptop), horzOffset: Math.round(x - rec.cx0) };
    } else {
      place = { vertRelTo: 'PAGE', horzRelTo: 'PAGE', vertOffset: Math.round(y - g.body.y), horzOffset: Math.round(x - g.body.x) };
    }
    const tmp = M.newTmp();
    const type = kind === 'textbox' ? 'rect' : kind;
    const line = { color: '#000000', width: 33, style: 'SOLID' }; // 0.12 mm, as 한글 draws
    const shape = { type, orig: [w, h], m: [1, 0, 0, 0, 1, 0], line };
    if (type === 'rect') Object.assign(shape, { box: [0, 0, w, h], radius: 0, fill: { color: '#FFFFFF' } });
    else if (type === 'ellipse') Object.assign(shape, { ellipse: [w / 2, h / 2, w / 2, h / 2], fill: { color: '#FFFFFF' } });
    else shape.points = [[flipX ? w : 0, flipY ? h : 0], [flipX ? 0 : w, flipY ? 0 : h]];
    const cs = this.typingShape(doc, at);
    const item = {
      tmp, c: `~${tmp}`, cs, kind: 'shape', inline: false, width: w, height: h, zOrder: this.nextZ(), outMargin: [0, 0, 0, 0],
      oid: newOid(),
      pos: { ...place, vertAlign: 'TOP', horzAlign: 'LEFT', flowWithText: true, allowOverlap: false, textWrap: 'IN_FRONT_OF_TEXT',
        textFlow: 'BOTH_SIDES' },
      shape,
    };
    if (kind === 'textbox') {
      const st = (doc.styles || [])[0];
      const okShape = id => doc.charShapes[id] && !doc.charShapes[id].gap;
      const base = M.paraAt(doc, at);
      const like = {
        ps: st && doc.paraShapes[st.paraShape] && !doc.paraShapes[st.paraShape].gap ? st.paraShape : base.ps,
        st: st ? st.id : base.st,
        ecs: st && okShape(st.charShape) ? st.charShape : cs,
      };
      shape.text = { list: 0, margin: [283, 283, 283, 283] };
      item.lists = [{ tmp: M.newTmp(), vAlign: 'CENTER',
        paragraphs: [{ ps: like.ps, st: like.st, pageBreak: false, columnBreak: false, ecs: like.ecs, items: [], tmp: M.newTmp() }] }];
    }
    const r = M.insertChunks(doc, at, [[item]]);
    if (kind === 'textbox') {
      const caret = this.firstPos(`${item.c}:0`, r.doc);
      this.commit(r.doc, { anchor: caret, focus: caret });
    } else {
      this.commit(r.doc, { anchor: at, focus: { ...at, off: at.off + 1 } });
    }
    return item.c;
  },

  // ------------------------------------------------------------- dialog --

  openObjectDialog() {
    const sel = this.selectedObject();
    if (!sel) return null;
    return openObjectDialog(this, sel.item);
  },

  // the 개체 속성 item of the right-click menu (contextmenu.js)
  onObjectProperties() {
    return this.openObjectDialog();
  },
};

export function installObjects(Editor) {
  Object.assign(Editor.prototype, methods);
}

// -------------------------------------------------------------- dialog --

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

const mm = U.fromUnitsFine; // lengths in the dialog are in the unit of 환경 설정 (js/units.js)
const unitsOf = U.toUnits;

function select(id, options, value) {
  const s = h('select', { id });
  const list = options.some(o => o[0] === value) ? options : [...options, [value, value]];
  for (const [v, label] of list) s.append(h('option', { value: v, text: label }));
  s.value = value;
  return s;
}

// Crop margins of a picture in HWPUNIT at its current scale: {l, r, t, b}.
function cropMargins(item) {
  const [cl, ct, cr, cb] = item.crop;
  const [dw, dh] = item.imgDim;
  const sx = item.width / (cr - cl);
  const sy = item.height / (cb - ct);
  return { l: cl * sx, r: (dw - cr) * sx, t: ct * sy, b: (dh - cb) * sy, sx, sy };
}

const num = (id, value, extra = {}) => h('input', { id, type: 'number', value: String(value), step: 'any', class: 'num', ...extra });
const row = (label, ...controls) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);

export function openObjectDialog(editor, item) {
  document.getElementById('object-dialog')?.remove();
  const pos = item.pos || {};
  const sh = item.shape;
  const styled = item.kind === 'shape' && sh && STYLE_TYPES.has(sh.type);
  const line = sh?.line || null;
  const fill = sh?.fill || null;
  const initial = {
    w: mm(item.width), h: mm(item.height), voff: mm(pos.vertOffset || 0), hoff: mm(pos.horzOffset || 0),
    m: (item.outMargin || [0, 0, 0, 0]).map(mm), lw: mm(line?.width ?? 33),
  };
  const rows = [
    row('글자처럼 취급', h('input', { id: 'od-inline', type: 'checkbox', checked: !!item.inline })),
    row('본문과의 배치', select('od-wrap', WRAP_LABELS, pos.textWrap || 'TOP_AND_BOTTOM')),
    row('본문 흐름', select('od-flow', FLOW_LABELS, pos.textFlow || 'BOTH_SIDES')),
    row(U.tr('너비 (mm)'), num('od-w', initial.w, { min: 0 })),
    row(U.tr('높이 (mm)'), num('od-h', initial.h, { min: 0 }), h('label', { class: 'inline' },
      h('input', { id: 'od-ratio', type: 'checkbox', checked: item.kind === 'picture' }), ' 비율 고정')),
    row('세로 위치', select('od-vrel', V_REL, pos.vertRelTo || 'PARA'), select('od-valign', V_ALIGN, pos.vertAlign || 'TOP')),
    row(U.tr('세로 간격 (mm)'), num('od-voff', initial.voff)),
    row('가로 위치', select('od-hrel', H_REL, pos.horzRelTo || 'COLUMN'), select('od-halign', H_ALIGN, pos.horzAlign || 'LEFT')),
    row(U.tr('가로 간격 (mm)'), num('od-hoff', initial.hoff)),
    row(U.tr('바깥 여백 (mm)'), h('span', { class: 'checks' }, ...['왼', '오', '위', '아래'].map((name, k) =>
      h('label', { class: 'inline' }, name, num(`od-m${k}`, initial.m[k], { min: 0, class: 'num small' }))))),
  ];
  const turned0 = !!item.angle;
  rows.push(row('회전각 (도, 시계 방향)', num('od-angle', item.angle || 0, { min: 0, max: 359, step: 1, class: 'num small' }),
    h('label', { class: 'inline' }, h('input', { id: 'od-flipH', type: 'checkbox', checked: !!item.flipH }), ' 좌우 대칭'),
    h('label', { class: 'inline' }, h('input', { id: 'od-flipV', type: 'checkbox', checked: !!item.flipV }), ' 상하 대칭')));
  const cropInfo = editor.canCrop?.(item) ? cropMargins(item) : null;
  if (cropInfo) {
    rows.push(row(U.tr('자르기 (mm)'), h('span', { class: 'checks' }, ...[['왼', 'l'], ['오른', 'r'], ['위', 't'], ['아래', 'b']].map(([name, k]) =>
      h('label', { class: 'inline' }, name, num(`od-crop-${k}`, mm(cropInfo[k]), { min: 0, class: 'num small' }))))));
  }
  if (item.kind === 'picture' || item.kind === 'shape') {
    const cap = item.caption;
    rows.push(
      row('캡션', select('od-cap-side', [['', '없음'], ...CAPTION_SIDES], cap?.side || ''),
        h('label', { class: 'inline' }, '간격', num('od-cap-gap', mm(cap?.gap ?? 850), { min: 0, class: 'num small' })),
        h('label', { class: 'inline' }, '폭', num('od-cap-width', mm(cap?.width ?? 8504), { min: 0, class: 'num small' }))),
    );
  }
  rows.push(row('그리는 순서', h('span', { class: 'checks' }, ...[['front', '맨 앞으로'], ['forward', '앞으로'], ['backward', '뒤로'], ['back', '맨 뒤로']].map(([how, label]) =>
    h('button', { type: 'button', class: 'zbtn', 'data-z': how, text: label })))));
  if (styled) {
    rows.push(
      row('선', h('label', { class: 'inline' }, h('input', { id: 'od-line-on', type: 'checkbox', checked: !!line }), ' 선 있음'),
        h('input', { id: 'od-line-color', type: 'color', value: (line?.color || '#000000').toLowerCase() })),
      row(U.tr('선 굵기 (mm)'), num('od-line-width', initial.lw, { min: 0, step: 'any' }), select('od-line-style', LINE_STYLES, line?.style || 'SOLID')),
    );
    if (sh.type !== 'line') {
      const solid = !fill || (fill.color && !fill.gradient && !fill.image);
      rows.push(row('채우기', h('label', { class: 'inline' }, h('input', { id: 'od-fill-on', type: 'checkbox', checked: !!fill, disabled: !solid }), ' 색 채우기'),
        h('input', { id: 'od-fill-color', type: 'color', value: (fill?.color || '#ffffff').toLowerCase(), disabled: !solid })));
    }
  }
  const extras = styled ? dialogHooks.map(hook => hook(editor, item, rows)).filter(Boolean) : [];
  const picUi = item.kind === 'picture' && 'bright' in item ? pictureRows(editor, item, rows) : null;
  const textList = item.kind === 'shape' ? (item.lists || []).find(l => !l.caption) : null;
  if (textList) rows.push(row('글자 방향', select('od-textdir', TEXT_DIRS, textDirOf(textList))));
  const dlg = h('dialog', { id: 'object-dialog', class: 'fmt-dialog' });
  const form = h('form', { method: 'dialog' }, h('h2', { text: item.kind === 'picture' ? '그림 속성' : '개체 속성' }),
    h('div', { class: 'grid' }, ...rows),
    h('div', { class: 'buttons' }, h('button', { type: 'button', id: 'object-dialog-cancel', text: '취소' }),
      h('button', { type: 'submit', id: 'object-dialog-ok', class: 'primary', text: '설정' })));
  dlg.append(form);
  document.body.append(dlg);
  const q = id => dlg.querySelector(`#${id}`);
  const changed = (id, was) => Number(q(id).value) !== was; // an untouched field keeps the file's exact value

  const sync = () => {
    const inline = q('od-inline').checked;
    q('od-w').disabled = q('od-h').disabled = turned0;
    if (q('od-cap-side')) q('od-cap-gap').disabled = q('od-cap-width').disabled = !q('od-cap-side').value; // not for OLE
    for (const id of ['od-vrel', 'od-valign', 'od-voff', 'od-hrel', 'od-halign', 'od-hoff', 'od-wrap', 'od-flow']) q(id).disabled = inline;
    if (styled) {
      q('od-line-color').disabled = q('od-line-width').disabled = q('od-line-style').disabled = !q('od-line-on').checked;
      if (q('od-fill-color') && !q('od-fill-on').disabled) q('od-fill-color').disabled = !q('od-fill-on').checked;
    }
  };
  dlg.addEventListener('change', e => {
    const ratio = item.height ? item.width / item.height : 0;
    if (q('od-ratio').checked && ratio && (e.target.id === 'od-w' || e.target.id === 'od-h')) {
      if (e.target.id === 'od-w') q('od-h').value = String(Number((Number(q('od-w').value) / ratio).toFixed(2)));
      else q('od-w').value = String(Number((Number(q('od-h').value) * ratio).toFixed(2)));
    }
    sync();
  });
  sync();
  picUi?.wire(q);

  form.addEventListener('submit', ev => {
    ev.preventDefault();
    try {
      const patch = {};
      const inline = q('od-inline').checked;
      if (inline !== !!item.inline) patch.inline = inline;
      const p = {};
      const same = (id, was) => q(id).value === was;
      if (!inline) {
        if (!same('od-wrap', pos.textWrap || 'TOP_AND_BOTTOM')) p.textWrap = q('od-wrap').value;
        if (!same('od-flow', pos.textFlow || 'BOTH_SIDES')) p.textFlow = q('od-flow').value;
        for (const [id, key, was] of [['od-vrel', 'vertRelTo', pos.vertRelTo || 'PARA'], ['od-valign', 'vertAlign', pos.vertAlign || 'TOP'],
          ['od-hrel', 'horzRelTo', pos.horzRelTo || 'COLUMN'], ['od-halign', 'horzAlign', pos.horzAlign || 'LEFT']]) {
          if (!same(id, was)) p[key] = q(id).value;
        }
        if (changed('od-voff', initial.voff)) p.vertOffset = unitsOf(q('od-voff').value);
        if (changed('od-hoff', initial.hoff)) p.horzOffset = unitsOf(q('od-hoff').value);
      }
      if (Object.keys(p).length) patch.pos = p;
      const cropped = cropInfo && ['l', 'r', 't', 'b'].some(k => changed(`od-crop-${k}`, mm(cropInfo[k])));
      if (!turned0 && !cropped) {
        if (changed('od-w', initial.w)) patch.width = unitsOf(q('od-w').value);
        if (changed('od-h', initial.h)) patch.height = unitsOf(q('od-h').value);
      }
      if ([0, 1, 2, 3].some(k => changed(`od-m${k}`, initial.m[k]))) {
        patch.outMargin = [0, 1, 2, 3].map(k => changed(`od-m${k}`, initial.m[k]) ? unitsOf(q(`od-m${k}`).value) : (item.outMargin || [0, 0, 0, 0])[k]);
      }
      if (styled) {
        if (!q('od-line-on').checked) {
          if (line) patch.line = null;
        } else {
          const color = q('od-line-color').value.toUpperCase();
          const width = changed('od-line-width', initial.lw) ? unitsOf(q('od-line-width').value) : (line?.width ?? 33);
          const style = q('od-line-style').value;
          if (!line || line.color.toUpperCase() !== color || line.width !== width || line.style !== style) patch.line = { color, width, style };
        }
        if (q('od-fill-on') && !q('od-fill-on').disabled) {
          const nf = q('od-fill-on').checked ? { color: q('od-fill-color').value.toUpperCase() } : null;
          const same3 = nf ? fill && fill.color && fill.color.toUpperCase() === nf.color : !fill;
          if (!same3) patch.fill = nf;
        }
      }
      if (textList && q('od-textdir').value !== textDirOf(textList)) patch.textDir = q('od-textdir').value;
      for (const x of extras) Object.assign(patch, x.read(q, patch));
      if (picUi) Object.assign(patch, picUi.read(q));
      if (Object.keys(patch).length) editor.setObject(item.c, patch);
      const angle = Math.round(Number(q('od-angle').value) || 0);
      const turn = {};
      if (((angle % 360) + 360) % 360 !== (item.angle || 0)) turn.angle = ((angle % 360) + 360) % 360;
      if (q('od-flipH').checked !== !!item.flipH) turn.flipH = q('od-flipH').checked;
      if (q('od-flipV').checked !== !!item.flipV) turn.flipV = q('od-flipV').checked;
      if (cropped) {
        const mg = k => (changed(`od-crop-${k}`, mm(cropInfo[k])) ? unitsOf(q(`od-crop-${k}`).value) : cropInfo[k]);
        const [cl, ct, cr, cb] = item.crop;
        const [dw, dh] = item.imgDim;
        const keep = (k, was) => (changed(`od-crop-${k}`, mm(cropInfo[k])) ? null : was);
        editor.cropPicture(item, [keep('l', cl) ?? Math.round(mg('l') / cropInfo.sx), keep('t', ct) ?? Math.round(mg('t') / cropInfo.sy),
          keep('r', cr) ?? dw - Math.round(mg('r') / cropInfo.sx), keep('b', cb) ?? dh - Math.round(mg('b') / cropInfo.sy)]);
      }
      if (Object.keys(turn).length) editor.rotateObject(item.c, turn);
      if (q('od-cap-side')) {
        const side = q('od-cap-side').value;
        const was = item.caption;
        if (!side && was) editor.setCaption(item.c, null);
        else if (side && (!was || was.side !== side || changed('od-cap-gap', mm(was.gap)) || changed('od-cap-width', mm(was.width)))) {
          editor.setCaption(item.c, { side, gap: changed('od-cap-gap', mm(was?.gap ?? 850)) ? unitsOf(q('od-cap-gap').value) : was?.gap ?? 850,
            width: changed('od-cap-width', mm(was?.width ?? 8504)) ? unitsOf(q('od-cap-width').value) : was?.width ?? 8504 });
        }
      }
    } finally {
      dlg.close();
    }
  });
  for (const b of dlg.querySelectorAll('button.zbtn')) b.addEventListener('click', () => editor.moveZ(item.c, b.dataset.z));
  q('object-dialog-cancel').addEventListener('click', () => dlg.close());
  dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
  dlg.showModal();
  q('od-inline').focus();
  return dlg;
}

// The toolbar buttons of the shape tools and the object properties.
export function setupObjectUi(editor, { toast }) {
  editor.toast = toast;
  const buttons = new Map();
  for (const kind of Object.keys(TOOLS)) {
    const b = document.getElementById(`sb-${kind}`);
    if (!b) continue;
    buttons.set(kind, b);
    b.addEventListener('mousedown', e => e.preventDefault());
    b.addEventListener('click', () => {
      editor.setTool(editor.tool === kind ? null : kind);
      editor.focus();
    });
  }
  editor.onToolChange = tool => {
    for (const [kind, b] of buttons) b.setAttribute('aria-pressed', String(kind === tool));
  };
  const props = document.getElementById('sb-props');
  if (props) {
    props.addEventListener('mousedown', e => e.preventDefault());
    props.addEventListener('click', () => {
      if (!editor.openObjectDialog()) toast('속성을 볼 그림이나 도형을 먼저 선택하세요.', 'error');
    });
  }
}
