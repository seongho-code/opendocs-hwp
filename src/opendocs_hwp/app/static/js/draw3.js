// Drawing round 3 in the editor: the 호 (arc), 다각형 (polygon), 곡선 (curve), 연결선 (connect line) and 글맵시
// (text art) tools, rubber-band selection of objects (the 개체 선택 tool, Shift+click), grouping (묶기, G) and
// ungrouping (풀기, U), moving and deleting several objects at once, and the shadow rows of the properties dialog.
//
// Installed on the Editor prototype after objects.js: it wraps beginDraw, insertShape, setTool, pictureMouseDown,
// pictureHandles, objectKey and placeObject. Shapes are made by the new-control protocol (app/objects.py,
// app/shapes3.py); a group is a new `container` shape whose `shape.children` hold the grouped shapes as models
// (their `m` maps their own coordinates into the group's box), and ungrouping makes ordinary shapes from them.

import * as M from './model.js';
import { flatten, indexLines, matApply, matMul } from './layout.js';
import { MM, TOOLS, dialogHooks, newOid, patchItem } from './objects.js';
import { SHADOW_KINDS } from './draw3render.js';
import { END_OPTIONS, END_SIZE_LABELS, endFrom, endValue, endsForType, typeForEnds, withEnds } from './lineends.js';

const MIN_SIZE = 150;
const DEFAULT_W = Math.round(30 * MM);
const DEFAULT_H = Math.round(20 * MM);
const IDENTITY = [1, 0, 0, 0, 1, 0];
// what a selection of several objects can hold
const MULTI = new Set(['shape', 'picture', 'ole']);
// shapes that can be grouped and made from a group (no text, no pictures)
const GROUPABLE = new Set(['rect', 'ellipse', 'line', 'polygon', 'arc', 'curve', 'connectLine', 'textart', 'container']);
const NEEDS_OID = new Set(['rect', 'ellipse', 'line', 'polygon', 'arc', 'curve', 'connectLine', 'textart', 'container']);
export const POLY_TOOLS = new Set(['polygon', 'curve']);
export const ARC_TYPES = [['NORMAL', '호'], ['PIE', '부채꼴'], ['CHORD', '활']];
export const TEXTART_PRESETS = [['PLAIN', '직사각형'], ['ARCH_UP', '위로 굽은 아치'], ['ARCH_DOWN', '아래로 굽은 아치'], ['WAVE', '물결'],
  ['SLANT_UP', '오른쪽으로 기울임'], ['SLANT_DOWN', '왼쪽으로 기울임']];
export const CONNECT_TYPES = [['STRAIGHT_NOARROW', '직선'], ['STRAIGHT_ONEWAY', '직선 화살표'], ['STRAIGHT_BOTH', '직선 양쪽 화살표'],
  ['STROKE_NOARROW', '꺾인 선'], ['STROKE_ONEWAY', '꺾인 화살표'], ['STROKE_BOTH', '꺾인 양쪽 화살표'],
  ['ARC_NOARROW', '곡선'], ['ARC_ONEWAY', '곡선 화살표'], ['ARC_BOTH', '곡선 양쪽 화살표']];
const FONTS = ['함초롬돋움', '함초롬바탕', '맑은 고딕', '굴림', '바탕', '궁서', 'Arial', 'Times New Roman'];
const SIDES = ['TOP', 'LEFT', 'BOTTOM', 'RIGHT']; // connection point numbers

// the four corners a text art preset stretches its text over (same as hwp5/shape_ext.py)
export function textArtCorners(shape, w, h) {
  const shear = Math.floor(w / 5);
  if (shape === 'SLANT_UP') return [[shear, 0], [w, 0], [w - shear, h], [0, h]];
  if (shape === 'SLANT_DOWN') return [[0, 0], [w - shear, 0], [w, h], [shear, h]];
  return [[0, 0], [w, 0], [w, h], [0, h]];
}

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
const row = (label, ...controls) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);
const num = (id, value, extra = {}) => h('input', { id, type: 'number', value: String(value), step: 'any', class: 'num', ...extra });
const mm = v => Number((v / MM).toFixed(2));
const units = v => Math.round(Number(v) * MM);
function select(id, options, value) {
  const s = h('select', { id });
  for (const [v, label] of options) s.append(h('option', { value: v, text: label }));
  s.value = value;
  return s;
}

// The connection points of a rect {x, y, w, h}: top, left, bottom, right.
const sidePoints = r => [[r.x + r.w / 2, r.y], [r.x, r.y + r.h / 2], [r.x + r.w / 2, r.y + r.h], [r.x + r.w, r.y + r.h / 2]];

// Why an object cannot go into a group (null: it can).
function groupRefusal(it) {
  const sh = it.shape;
  if (it.inline) return '글자처럼 취급하는 개체는 묶을 수 없습니다. 개체 속성에서 "글자처럼 취급"을 끄고 묶으세요.';
  if (!(it.kind === 'picture' || (it.kind === 'shape' && sh && GROUPABLE.has(sh.type)))) return '도형, 글상자, 그림만 묶을 수 있습니다.';
  if (it.caption) return '캡션이 있는 개체는 캡션을 지우고 묶으세요.';
  if (it.locked) return '보호된 개체는 묶을 수 없습니다.';
  if (sh?.text?.link || it.dropcap) return '연결된 글상자나 첫 글자 장식은 묶을 수 없습니다.';
  return null;
}

// A paragraph list moved into or out of a group: its paragraphs are the same ones, the list itself is a new one.
function listCopy(l) {
  const { key: _, tmp: __, ...rest } = l;
  return { ...rest, tmp: M.newTmp() };
}

// A shape model with every text box's list number passed through `f` (in the order of the lists).
function renumberText(sh, f) {
  const out = { ...sh };
  if (sh.children) out.children = sh.children.map(c => renumberText(c, f));
  if (sh.text) out.text = { ...sh.text, list: f(sh.text.list) };
  return out;
}

// What the screen draws for an object placed at `at` in a new group; `own`: its lists' numbers in the group.
function childModel(it, at, own) {
  const moved = m => [m[0], m[1], m[2] + at[0], m[3], m[4], m[5] + at[1]];
  if (it.kind === 'picture') {
    const orig = it.orig && it.orig[0] && it.orig[1] ? it.orig : [it.width, it.height];
    const turned = (it.angle || it.flipH || it.flipV) && it.m;
    const m = turned ? it.m : [it.width / orig[0], 0, 0, 0, it.height / orig[1], 0];
    const { lists: _, ...item } = it;
    return { type: 'pic', src: it.src, orig, m: moved(m), ...(it.crop ? { crop: it.crop, imgDim: it.imgDim } : {}), item };
  }
  return { ...renumberText(it.shape, j => own[j]), oid: it.oid, m: moved(it.shape.m || IDENTITY) };
}

// Where an object with the matrix `mat` (own coordinates -> the group's box) stands on its own: its bounding box, the
// matrix into it and, when it is turned or flipped, angle and size before turning (as app/grouping.py place()).
export function placement(mat, [ow, oh], flat = false) {
  const pts = [[0, 0], [ow, 0], [ow, oh], [0, oh]].map(([x, y]) => matApply(mat, x, y));
  const x = Math.min(...pts.map(q => q[0]));
  const y = Math.min(...pts.map(q => q[1]));
  const width = Math.max(Math.round(Math.max(...pts.map(q => q[0])) - x), flat ? 0 : 1);
  const height = Math.max(Math.round(Math.max(...pts.map(q => q[1])) - y), flat ? 0 : 1);
  const [a, b, c, d, e, f] = mat;
  const sx = Math.hypot(a, d);
  const sy = Math.hypot(b, e);
  let angle = 0, flipH = false, flipV = false;
  if (sx > 1e-9 && sy > 1e-9 && Math.abs(a * b + d * e) <= 1e-4 * sx * sy) {
    const flip = a * e - b * d < 0;
    angle = (Math.round((flip ? Math.atan2(-d, -a) : Math.atan2(d, a)) * 180 / Math.PI) + 360) % 360;
    flipH = flip;
    if (angle === 180) [angle, flipH, flipV] = [0, !flip, true];
  }
  return { x, y, width, height, m: [a, b, c - x, d, e, f - y], angle, flipH, flipV, cur: [Math.round(ow * sx), Math.round(oh * sy)] };
}

const key = o => `${o.list}#${String(o.para).padStart(6, '0')}#${String(o.item).padStart(6, '0')}`;

const methods = {
  // ------------------------------------------------------------ helpers --

  // Where a new object at (x, y) on a page goes: {at, place, cs}; null (and a message) when nothing can hold it there.
  placeNew(pageIndex, x, y) {
    const pos = this.hitPage(pageIndex, x, y);
    const info = pos && M.indexOf(this.doc).lists.get(pos.list);
    if (!pos || !info) {
      this.toast?.('여기에는 도형을 넣을 수 없습니다.', 'error');
      return null;
    }
    const at = { list: pos.list, para: pos.para, off: M.canonical(M.paraAt(this.doc, pos), pos.off) };
    const rec = (indexLines(this.layout).byPara.get(`${at.list}#${at.para}`) || [])[0];
    const g = this.layout.pages[pageIndex].g;
    const place = rec && rec.pageIndex === pageIndex && rec.ptop !== null && rec.ptop !== undefined
      ? { vertRelTo: 'PARA', horzRelTo: 'COLUMN', vertOffset: Math.round(y - rec.ptop), horzOffset: Math.round(x - rec.cx0) }
      : { vertRelTo: 'PAGE', horzRelTo: 'PAGE', vertOffset: Math.round(y - g.body.y), horzOffset: Math.round(x - g.body.x) };
    return { at, place, cs: this.typingShape(this.doc, at) };
  },

  // A new floating shape item with the shape model `shape` at the placement `where`.
  newShapeItem(shape, w, h, where) {
    const tmp = M.newTmp();
    return {
      tmp, c: `~${tmp}`, cs: where.cs, kind: 'shape', inline: false, width: w, height: h, zOrder: this.nextZ(), outMargin: [0, 0, 0, 0],
      oid: newOid(),
      pos: { ...where.place, vertAlign: 'TOP', horzAlign: 'LEFT', flowWithText: true, allowOverlap: false, textWrap: 'IN_FRONT_OF_TEXT',
        textFlow: 'BOTH_SIDES' },
      shape,
    };
  },

  // Put a new shape on the page at (x, y) (page units) and select it. Returns the control key or null.
  insertDrawn(shape, { pageIndex, x, y, w, h }) {
    const where = this.placeNew(pageIndex, x, y);
    if (!where) return null;
    const item = this.newShapeItem(shape, w, h, where);
    const r = M.insertChunks(this.doc, where.at, [[item]]);
    this.commit(r.doc, { anchor: where.at, focus: { ...where.at, off: where.at.off + 1 } });
    return item.c;
  },

  // Page units of the pages' entries for shape objects: [{item, pageIndex, x, y, w, h, home}]
  floatingObjects(pageIndex) {
    const out = [];
    for (const e of flatten(this.layout.pages[pageIndex], this.env)) {
      if ((e.k === 'shape' || e.k === 'picture') && e.item?.c && !e.item.inline) out.push({ item: e.item, pageIndex, x: e.x, y: e.y, w: e.w, h: e.h, home: e.home });
    }
    return out;
  },

  // ------------------------------------------------------------ new tools --

  // Arcs and text art are made in a dialog after the box is dragged.
  openNewDialog(kind, box) {
    document.getElementById('draw3-dialog')?.remove();
    const rows = [];
    if (kind === 'arc') {
      rows.push(row('호의 종류', select('d3-arc', ARC_TYPES, 'NORMAL')));
    } else {
      rows.push(row('글', h('input', { id: 'd3-text', type: 'text', value: '글맵시', maxlength: '200', class: 'wide' })),
        row('글꼴', h('input', { id: 'd3-font', type: 'text', value: FONTS[0], list: 'd3-fonts', class: 'wide' }),
          h('datalist', { id: 'd3-fonts' }, ...FONTS.map(f => h('option', { value: f })))),
        row('모양', select('d3-shape', TEXTART_PRESETS, 'PLAIN')),
        row('글꼴 스타일', select('d3-style', [['REGULAR', '보통'], ['BOLD', '굵게'], ['ITALIC', '기울임'], ['BOLD_ITALIC', '굵은 기울임']], 'BOLD')),
        row('정렬', select('d3-align', [['LEFT', '왼쪽'], ['CENTER', '가운데'], ['RIGHT', '오른쪽']], 'CENTER')),
        row('글 색', h('input', { id: 'd3-color', type: 'color', value: '#2f5597' })));
    }
    const dlg = h('dialog', { id: 'draw3-dialog', class: 'fmt-dialog' });
    const form = h('form', { method: 'dialog' }, h('h2', { text: kind === 'arc' ? '호 넣기' : '글맵시 만들기' }),
      h('div', { class: 'grid' }, ...rows),
      h('div', { class: 'buttons' }, h('button', { type: 'button', id: 'draw3-cancel', text: '취소' }),
        h('button', { type: 'submit', id: 'draw3-ok', class: 'primary', text: '넣기' })));
    dlg.append(form);
    document.body.append(dlg);
    const q = id => dlg.querySelector(`#${id}`);
    form.addEventListener('submit', ev => {
      ev.preventDefault();
      if (kind === 'arc') this.insertArc(box, q('d3-arc').value);
      else {
        const text = q('d3-text').value;
        if (!text.trim()) {
          this.toast?.('글맵시에 넣을 글을 입력하세요.', 'error');
          return;
        }
        this.insertTextArt(box, { text, fontName: q('d3-font').value.trim() || FONTS[0], textShape: q('d3-shape').value,
          fontStyle: q('d3-style').value, align: q('d3-align').value, color: q('d3-color').value.toUpperCase() });
      }
      dlg.close();
    });
    q('draw3-cancel').addEventListener('click', () => dlg.close());
    dlg.addEventListener('close', () => { dlg.remove(); this.focus(); });
    dlg.showModal();
    (q('d3-arc') || q('d3-text')).focus();
    return dlg;
  },

  insertArc(box, arcType) {
    const { w, h: hh, flipX, flipY } = box;
    // [관찰] 한글's own arc: centre at a corner of the box, the axis points at the other two corners of the quarter
    const fx = v => (flipX ? w - v : v);
    const fy = v => (flipY ? hh - v : v);
    const arc = [fx(0), fy(0), fx(0), fy(hh), fx(w), fy(0)];
    const shape = { type: 'arc', orig: [w, hh], m: [...IDENTITY], arcType, arc, line: { color: '#000000', width: 33, style: 'SOLID' } };
    if (arcType !== 'NORMAL') shape.fill = { color: '#FFFFFF' };
    return this.insertDrawn(shape, box);
  },

  insertTextArt(box, p) {
    const { w, h: hh } = box;
    const shape = {
      type: 'textart', orig: [w, hh], m: [...IDENTITY], fill: { color: p.color },
      textart: { text: p.text, fontName: p.fontName, fontStyle: p.fontStyle, fontType: 'TTF', textShape: p.textShape, lineSpacing: 120,
        charSpacing: 100, align: p.align, pts: textArtCorners(p.textShape, w, hh) },
    };
    return this.insertDrawn(shape, box);
  },

  // ----------------------------------------------------- polygon and curve --

  beginPoly(e) {
    const p = this.pagePoint(e.clientX, e.clientY);
    if (!p) return;
    let st = this.poly;
    if (st && st.pageIndex !== p.pageIndex) return;
    if (!st) {
      st = { kind: this.tool, pageIndex: p.pageIndex, pts: [], segs: [], cur: [p.x, p.y] };
      this.poly = st;
      this.polyMove = ev => {
        const q = this.pagePoint(ev.clientX, ev.clientY);
        if (q && q.pageIndex === st.pageIndex) {
          st.cur = [q.x, q.y];
          this.paintSelection();
        }
      };
      window.addEventListener('mousemove', this.polyMove);
    }
    if (e.detail >= 2 && st.pts.length) {
      this.finishPoly(); // the double click ends it (its first click already added the last point)
      return;
    }
    st.pts.push([p.x, p.y]);
    if (st.pts.length > 1) st.segs.push(st.kind === 'curve' && !e.shiftKey ? 1 : 0);
    this.paintSelection();
  },

  cancelPoly() {
    if (this.polyMove) window.removeEventListener('mousemove', this.polyMove);
    this.polyMove = null;
    this.poly = null;
  },

  finishPoly() {
    const st = this.poly;
    if (!st) return false;
    // points on top of each other (the click pair of a double click) count once
    const pts = [];
    const segs = [];
    st.pts.forEach((p, k) => {
      const last = pts[pts.length - 1];
      if (last && Math.hypot(last[0] - p[0], last[1] - p[1]) < 30) return;
      if (last) segs.push(st.segs[k - 1]);
      pts.push(p);
    });
    const need = st.kind === 'polygon' ? 3 : 2;
    if (pts.length < need) {
      this.toast?.(st.kind === 'polygon' ? '다각형은 점이 세 개 이상 있어야 합니다.' : '곡선은 점이 두 개 이상 있어야 합니다.', 'error');
      this.setTool(null);
      return false;
    }
    const x0 = Math.min(...pts.map(p => p[0]));
    const y0 = Math.min(...pts.map(p => p[1]));
    const w = Math.max(Math.round(Math.max(...pts.map(p => p[0])) - x0), MIN_SIZE);
    const hh = Math.max(Math.round(Math.max(...pts.map(p => p[1])) - y0), MIN_SIZE);
    const rel = pts.map(p => [Math.min(Math.round(p[0] - x0), w), Math.min(Math.round(p[1] - y0), hh)]);
    const line = { color: '#000000', width: 33, style: 'SOLID' };
    const shape = st.kind === 'polygon'
      ? { type: 'polygon', orig: [w, hh], m: [...IDENTITY], line, fill: { color: '#FFFFFF' }, points: rel, closed: true, honorMatrix: true }
      : { type: 'curve', orig: [w, hh], m: [...IDENTITY], line, points: rel, segs };
    const pageIndex = st.pageIndex;
    this.setTool(null);
    return !!this.insertDrawn(shape, { pageIndex, x: x0, y: y0, w, h: hh });
  },

  // ---------------------------------------------------------- connect lines --

  // The connection point (0 top, 1 left, 2 bottom, 3 right) of a rect {x, y, w, h} nearest to (px, py): [index, x, y].
  connectionPoint(r, px, py) {
    const pts = [[0, r.x + r.w / 2, r.y], [1, r.x, r.y + r.h / 2], [2, r.x + r.w / 2, r.y + r.h], [3, r.x + r.w, r.y + r.h / 2]];
    return pts.sort((a, b) => Math.hypot(a[1] - px, a[2] - py) - Math.hypot(b[1] - px, b[2] - py))[0];
  },

  beginConnect(e) {
    const p = this.pagePoint(e.clientX, e.clientY);
    if (!p) return;
    const from = this.connectTarget(e.clientX, e.clientY);
    const d = { pageIndex: p.pageIndex, a: from ? { item: from.item, pt: this.connectionPoint(from.rect, p.x, p.y) } : null, x0: p.x, y0: p.y, x1: p.x, y1: p.y, over: null };
    this.connecting = d;
    const move = ev => {
      const q = this.pagePoint(ev.clientX, ev.clientY);
      if (!q || q.pageIndex !== d.pageIndex) return;
      d.x1 = q.x;
      d.y1 = q.y;
      const t = this.connectTarget(ev.clientX, ev.clientY);
      d.over = t && t.item !== d.a?.item ? { item: t.item, rect: t.rect, pt: this.connectionPoint(t.rect, q.x, q.y) } : null;
      this.paintSelection();
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      this.connecting = null;
      this.finishConnect(d);
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
    this.paintSelection();
  },

  // The object under a client point that a connect line can attach to: {item, rect} (page units).
  connectTarget(clientX, clientY) {
    const hit = this.objectAt(clientX, clientY);
    if (!hit || !hit.item.oid || hit.item.kind !== 'shape') return null;
    return { item: hit.item, rect: hit.rect };
  },

  finishConnect(d) {
    const A = d.a ? { x: d.a.pt[1], y: d.a.pt[2] } : { x: d.x0, y: d.y0 };
    const B = d.over ? { x: d.over.pt[1], y: d.over.pt[2] } : { x: d.x1, y: d.y1 };
    this.setTool(null);
    if (Math.hypot(B.x - A.x, B.y - A.y) < MM) {
      this.toast?.('연결선은 끌어서 그립니다. 두 개체의 연결점 사이를 끌어 보세요.', 'error');
      return null;
    }
    const x0 = Math.min(A.x, B.x);
    const y0 = Math.min(A.y, B.y);
    const w = Math.round(Math.abs(B.x - A.x));
    const hh = Math.round(Math.abs(B.y - A.y));
    const type = document.getElementById('sb-conn-type')?.value || 'STRAIGHT_ONEWAY';
    const shape = {
      type: 'connectLine', orig: [w, hh], m: [...IDENTITY], connType: type, line: endsForType({ color: '#000000', width: 33, style: 'SOLID' }, type),
      points: [[Math.round(A.x - x0), Math.round(A.y - y0)], [Math.round(B.x - x0), Math.round(B.y - y0)]],
      start: d.a ? { ref: d.a.item.oid, idx: d.a.pt[0] } : null, end: d.over ? { ref: d.over.item.oid, idx: d.over.pt[0] } : null, ctrl: [],
    };
    return this.insertDrawn(shape, { pageIndex: d.pageIndex, x: x0, y: y0, w, h: hh });
  },

  // After an object moved or resized: the connect lines attached to it follow (their end points are recomputed).
  followConnectors(ctrl) {
    const it = this.itemOf(ctrl);
    if (!it?.oid) return;
    const lines = [];
    for (const [c] of M.indexOf(this.doc).ctrls) {
      const k = this.itemOf(c);
      const sh = k?.kind === 'shape' ? k.shape : null;
      if (sh?.type === 'connectLine' && (sh.start?.ref === it.oid || sh.end?.ref === it.oid)) lines.push(k);
    }
    for (const k of lines) this.routeConnector(k);
  },

  itemOf(ctrl) {
    const at = M.indexOf(this.doc).ctrls.get(ctrl);
    return at ? M.paragraphsOf(this.doc, at.list)[at.para].items[at.item] : null;
  },

  // Recompute the end points of a connect line from the objects it is attached to.
  routeConnector(k) {
    const sh = k.shape;
    const ends = this.connectorEnds(k);
    if (!ends) return false;
    const at = (ref, fallback) => {
      if (!ref) return fallback;
      const target = [...M.indexOf(this.doc).ctrls.keys()].map(c => this.itemOf(c)).find(x => x?.oid === ref.ref && x.kind === 'shape');
      const r = target && this.objectRect(target.c);
      if (!r || r.pageIndex !== ends.rect.pageIndex) return fallback;
      return sidePoints(r)[ref.idx % 4];
    };
    return this.setConnectorEnds(k.c, at(sh.start, ends.a), at(sh.end, ends.b));
  },

  // The end points of a connect line in page units: {a, b, rect}.
  connectorEnds(k) {
    const sh = k.shape;
    const rect = this.objectRect(k.c);
    if (!rect || !rect.home) return null;
    const m = sh.m || IDENTITY;
    const page = p => {
      const [x, y] = matApply(m, ...p);
      return [rect.x + x, rect.y + y];
    };
    const [p0, p1] = sh.points || [[0, 0], sh.orig || [rect.w, rect.h]];
    return { a: page(p0), b: page(p1), rect };
  },

  // Put the ends of a connect line at the page points A and B (and, with `refs`, attach them: {start, end}).
  setConnectorEnds(ctrl, A, B, refs = null) {
    const patch = this.connectorPatch(ctrl, A, B, refs);
    return patch ? this.setObject(ctrl, patch) : false;
  },

  connectorPatch(ctrl, A, B, refs = null) {
    const k = this.itemOf(ctrl);
    const ends = k && this.connectorEnds(k);
    if (!ends) return null;
    const near = (p, q) => Math.abs(p[0] - q[0]) < 1 && Math.abs(p[1] - q[1]) < 1;
    const relinked = refs && (JSON.stringify(refs.start) !== JSON.stringify(k.shape.start || null)
      || JSON.stringify(refs.end) !== JSON.stringify(k.shape.end || null));
    if (near(A, ends.a) && near(B, ends.b)) return relinked ? { shapeSet: refs } : null;
    const x0 = Math.min(A[0], B[0]);
    const y0 = Math.min(A[1], B[1]);
    const w = Math.round(Math.abs(B[0] - A[0]));
    const h2 = Math.round(Math.abs(B[1] - A[1]));
    if (!w && !h2) return null;
    const rel = p => [Math.min(Math.max(Math.round(p[0] - x0), 0), w), Math.min(Math.max(Math.round(p[1] - y0), 0), h2)];
    // the new line is given in its own box: no scale or turn left over
    return { width: w, height: h2, pos: this.offsetsFor(ends.rect, x0, y0), ...(k.angle ? { angle: 0, flipH: false, flipV: false } : {}),
      shapeSet: { orig: [w, h2], m: [...IDENTITY], points: [rel(A), rel(B)], ctrl: [], ...(refs || {}) } };
  },

  // The end handle of the selected connect line under a client point: 0 (start), 1 (end) or null.
  endHandleAt(item, clientX, clientY) {
    const ends = item?.shape?.type === 'connectLine' && !item.inline && !item.angle && !this.readOnly && this.connectorEnds(item);
    if (!ends) return null;
    const r = this.pageEls[ends.rect.pageIndex].getBoundingClientRect();
    const s = this.scale();
    const k = [ends.a, ends.b].findIndex(p => Math.hypot(r.left + p[0] * s - clientX, r.top + p[1] * s - clientY) <= 8);
    return k < 0 ? null : k;
  },

  // Drag one end of a connect line; near a connection point of an object it snaps and attaches to it.
  beginEndDrag(item, which, e) {
    const ends = this.connectorEnds(item);
    const d = { ctrl: item.c, which, pageIndex: ends.rect.pageIndex, pts: [ends.a, ends.b], over: null, moved: false };
    this.endDrag = d;
    const move = ev => {
      const q = this.pagePoint(ev.clientX, ev.clientY);
      if (!q || q.pageIndex !== d.pageIndex) return;
      if (!d.moved && Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) < 3) return;
      d.moved = true;
      const t = this.connectTarget(ev.clientX, ev.clientY);
      d.over = t && t.item.c !== item.c ? { item: t.item, rect: t.rect, pt: this.connectionPoint(t.rect, q.x, q.y) } : null;
      d.pts[which] = d.over ? [d.over.pt[1], d.over.pt[2]] : [q.x, q.y];
      this.paintSelection();
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      this.endDrag = null;
      const refs = { start: item.shape.start || null, end: item.shape.end || null };
      refs[which ? 'end' : 'start'] = d.over ? { ref: d.over.item.oid, idx: d.over.pt[0] } : null;
      if (!d.moved || !this.setConnectorEnds(d.ctrl, d.pts[0], d.pts[1], refs)) this.paintSelection();
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  },

  // ------------------------------------------------------- selection of several --

  // The objects of the multi-selection that still exist, as [{c, item, rect}] (page units).
  multiRects() {
    const out = [];
    for (const c of this.multi || []) {
      const rect = this.objectRect(c);
      if (rect) out.push({ c, item: rect.item, rect });
    }
    return out;
  },

  groupState() {
    const sel = this.selectedObject();
    const multi = (this.multi || []).length > 1;
    const single = sel && sel.item.kind === 'shape' && sel.item.shape?.type === 'container';
    if (!multi && !single) return null;
    return { canGroup: multi, canUngroup: !!single && !multi };
  },

  beginRubber(e) {
    const p = this.pagePoint(e.clientX, e.clientY);
    if (!p) return;
    const d = { pageIndex: p.pageIndex, x0: p.x, y0: p.y, x1: p.x, y1: p.y };
    this.rubber = d;
    const move = ev => {
      const q = this.pagePoint(ev.clientX, ev.clientY);
      if (!q || q.pageIndex !== d.pageIndex) return;
      d.x1 = q.x;
      d.y1 = q.y;
      this.paintSelection();
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      this.rubber = null;
      this.setTool(null);
      this.selectInRect(d);
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
    this.paintSelection();
  },

  // Select the floating shapes that touch a rectangle on a page (one: as usual; several: a multi-selection).
  selectInRect(d) {
    const l = Math.min(d.x0, d.x1);
    const r = Math.max(d.x0, d.x1);
    const t = Math.min(d.y0, d.y1);
    const b = Math.max(d.y0, d.y1);
    const found = this.floatingObjects(d.pageIndex).filter(o => o.x <= r && o.x + o.w >= l && o.y <= b && o.y + o.h >= t);
    this.multi = found.length > 1 ? found.map(o => o.item.c) : [];
    if (found.length) this.selectObject(found[found.length - 1].item.c);
    else this.paintSelection();
    return found.length;
  },

  // Move several objects at once (one undo step): [[ctrl, patch], ...].
  setObjects(patches) {
    let doc = this.doc;
    for (const [ctrl, patch] of patches) {
      const at = M.indexOf(doc).ctrls.get(ctrl);
      if (!at) continue;
      const p = M.paragraphsOf(doc, at.list)[at.para];
      const items = p.items.slice();
      items[at.item] = patchItem(items[at.item], patch);
      doc = M.withPara(doc, at.list, at.para, { ...p, items, lines: null });
    }
    this.commit(doc, this.sel);
    return true;
  },

  beginMultiMove(e) {
    const members = this.multiRects().filter(m => !m.item.inline);
    if (!members.length) return false;
    const page = members[0].rect.pageIndex;
    const l = Math.min(...members.map(m => m.rect.x));
    const t = Math.min(...members.map(m => m.rect.y));
    const r = Math.max(...members.map(m => m.rect.x + m.rect.w));
    const b = Math.max(...members.map(m => m.rect.y + m.rect.h));
    const drag = { startX: e.clientX, startY: e.clientY, dx: 0, dy: 0, moved: false };
    this.multiDrag = drag;
    const move = ev => {
      if (!drag.moved && Math.hypot(ev.clientX - drag.startX, ev.clientY - drag.startY) < 3) return;
      drag.moved = true;
      const s = this.scale();
      const pg = this.layout.pages[page];
      drag.dx = Math.min(Math.max((ev.clientX - drag.startX) / s, -l), pg.width - r);
      drag.dy = Math.min(Math.max((ev.clientY - drag.startY) / s, -t), pg.height - b);
      this.paintSelection();
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      this.multiDrag = null;
      if (drag.moved && (drag.dx || drag.dy)) {
        const patches = [];
        for (const m of members) {
          const pos = this.offsetsFor(m.rect, m.rect.x + drag.dx, m.rect.y + drag.dy);
          if (pos) patches.push([m.c, { pos }]);
        }
        this.setObjects(patches);
        for (const m of members) this.followConnectors(m.c);
      } else this.paintSelection();
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
    return true;
  },

  // Delete every object of the multi-selection (one undo step).
  deleteObjects(ctrls) {
    let doc = this.doc;
    const where = new Map();
    for (const c of ctrls) {
      const at = M.indexOf(doc).ctrls.get(c);
      if (at) {
        const k = `${at.list}#${at.para}`;
        if (!where.has(k)) where.set(k, { at, drop: new Set() });
        where.get(k).drop.add(at.item);
      }
    }
    for (const { at, drop } of where.values()) {
      const p = M.paragraphsOf(doc, at.list)[at.para];
      doc = M.withPara(doc, at.list, at.para, { ...p, items: M.mergeItems(p.items.filter((_, i) => !drop.has(i))), lines: null });
    }
    this.multi = [];
    const first = [...where.values()][0].at;
    this.commit(doc, this.caretAt(doc, first));
    return true;
  },

  // A collapsed selection at the item position `at` ({list, para, item}) of `doc` (kept inside the paragraph).
  caretAt(doc, at) {
    const p = M.paragraphsOf(doc, at.list)[at.para];
    const pos = { list: at.list, para: at.para, off: Math.min(M.offsetOfItem(p, Math.min(at.item, p.items.length)), M.paraLen(p)) };
    return { anchor: pos, focus: pos };
  },

  // ------------------------------------------------------------- group / ungroup --

  // Group the objects of the multi-selection into one container shape. Returns its key or null. The objects themselves
  // go to the server as `sources` (it moves their elements, text and picture data as they are: app/grouping.py); the
  // `shape.children` here are what the screen draws.
  groupSelected() {
    const members = this.multiRects();
    if (members.length < 2) {
      this.toast?.('묶을 개체를 Shift를 누른 채 두 개 이상 고르세요.', 'error');
      return null;
    }
    const keys = new Set(members.map(m => m.c));
    for (const m of members) {
      const why = groupRefusal(m.item);
      const at = M.indexOf(this.doc).ctrls.get(m.c);
      if (why || keys.has(at.list.split(':')[0])) {
        this.toast?.(why || '글상자 안의 개체는 그 글상자와 묶을 수 없습니다.', 'error');
        return null;
      }
      if (m.rect.pageIndex !== members[0].rect.pageIndex) {
        this.toast?.('같은 쪽에 있는 개체만 묶을 수 있습니다.', 'error');
        return null;
      }
    }
    const gx = Math.min(...members.map(m => m.rect.x));
    const gy = Math.min(...members.map(m => m.rect.y));
    const W = Math.round(Math.max(...members.map(m => m.rect.x + m.rect.w)) - gx);
    const H = Math.round(Math.max(...members.map(m => m.rect.y + m.rect.h)) - gy);
    const sorted = members.slice().sort((a, b) => (a.item.zOrder || 0) - (b.item.zOrder || 0));
    const host = sorted[0];
    const lists = [];
    const sources = [];
    const children = sorted.map((m, i) => {
      const it = m.item;
      const at = [m.rect.x - gx, m.rect.y - gy];
      const own = (it.lists || []).map(l => {
        lists.push(listCopy(l));
        return lists.length - 1;
      });
      const { lists: _, ...source } = it;
      sources.push(source);
      return { ...childModel(it, at, own), from: i, at, lists: own };
    });
    const tmp = M.newTmp();
    const hostPos = host.item.pos || {};
    const offsets = this.offsetsFor(host.rect, gx, gy) || {};
    const group = {
      tmp, c: `~${tmp}`, cs: host.item.cs, kind: 'shape', inline: false, width: W, height: H, zOrder: this.nextZ(), outMargin: [0, 0, 0, 0],
      oid: newOid(), pos: { ...hostPos, ...offsets, flowWithText: hostPos.flowWithText ?? true, allowOverlap: hostPos.allowOverlap ?? false,
        textWrap: hostPos.textWrap || 'IN_FRONT_OF_TEXT', textFlow: hostPos.textFlow || 'BOTH_SIDES' },
      shape: { type: 'container', orig: [W, H], m: [...IDENTITY], children }, sources,
      ...(lists.length ? { lists } : {}),
    };
    const drops = new Map();
    for (const m of members) {
      const at = M.indexOf(this.doc).ctrls.get(m.c);
      const k = `${at.list}#${at.para}`;
      if (!drops.has(k)) drops.set(k, { at, drop: new Set() });
      drops.get(k).drop.add(at.item);
    }
    let doc = this.doc;
    const hostAt = M.indexOf(doc).ctrls.get(host.c);
    for (const { at, drop } of drops.values()) {
      const p = M.paragraphsOf(doc, at.list)[at.para];
      const items = [];
      p.items.forEach((it, i) => {
        if (at.list === hostAt.list && at.para === hostAt.para && i === hostAt.item) items.push(group);
        else if (!drop.has(i)) items.push(it);
      });
      doc = M.withPara(doc, at.list, at.para, { ...p, items, lines: null });
    }
    this.multi = [];
    this.commit(doc, this.sel);
    this.selectObject(group.c);
    return group.c;
  },

  // Ungroup a container: its children become floating objects at their absolute places. Returns the new keys.
  ungroupSelected() {
    const sel = this.selectedObject();
    const g = sel?.item;
    if (!g || g.kind !== 'shape' || g.shape?.type !== 'container') {
      this.toast?.('풀 묶음 개체를 먼저 고르세요.', 'error');
      return null;
    }
    const ok = list => list.every(c => (GROUPABLE.has(c.type) || c.type === 'pic') && (c.type !== 'container' || ok(c.children || [])));
    if (!ok(g.shape.children || []) || g.caption || g.locked) {
      this.toast?.(g.caption ? '캡션이 있는 묶음은 캡션을 지우고 푸세요.' : g.locked ? '보호된 개체는 풀 수 없습니다.'
        : 'OLE 개체나 알 수 없는 개체가 들어 있는 묶음은 풀 수 없습니다.', 'error');
      return null;
    }
    const rect = this.objectRect(g.c);
    if (!rect || !rect.home) {
      this.toast?.('이 묶음은 풀 수 없습니다.', 'error');
      return null;
    }
    const cm = g.shape.m || IDENTITY;
    const z0 = this.nextZ();
    const made = (g.shape.children || []).map((child, k) => {
      const mat = matMul(cm, child.m || IDENTITY);
      const p = placement(mat, child.orig || [0, 0], child.type === 'line' || child.type === 'connectLine');
      const tmp = M.newTmp();
      // the child's text boxes, in the order the server finds them
      const lists = [];
      const renumbered = renumberText(child, j => {
        lists.push(listCopy(g.lists[j]));
        return lists.length - 1;
      });
      const common = {
        tmp, c: `~${tmp}`, cs: g.cs, inline: false, width: p.width, height: p.height, zOrder: z0 + k, outMargin: [0, 0, 0, 0],
        oid: newOid(), pos: { ...(g.pos || {}), ...this.offsetsFor(rect, rect.x + p.x, rect.y + p.y) },
        ...(p.angle || p.flipH || p.flipV ? { angle: p.angle, flipH: p.flipH, flipV: p.flipV, cur: p.cur } : {}),
      };
      const { oid, from, at, item, lists: _, ...model } = renumbered;
      let made1;
      if (child.type === 'pic') {
        const { c: _c, tmp: _t, pos: _p, angle: _a, flipH: _h, flipV: _v, cur: _u, m: _m, caption: _cap, ...kept } = item || {};
        made1 = { ...kept, ...common, kind: 'picture', src: child.src, orig: child.orig, m: p.m,
          ...(child.crop ? { crop: child.crop, imgDim: child.imgDim } : {}) };
      } else {
        made1 = { ...common, kind: 'shape', shape: { ...model, m: p.m, honorMatrix: true } };
      }
      // `base` is the object as taken out: what is changed before the next save is written on top of it
      made1.origin = { group: g, path: [k], base: { ...made1 } };
      if (lists.length) made1.lists = lists;
      return made1;
    });
    const at = M.indexOf(this.doc).ctrls.get(g.c);
    const p = M.paragraphsOf(this.doc, at.list)[at.para];
    const items = [...p.items.slice(0, at.item), ...made, ...p.items.slice(at.item + 1)];
    const doc = M.withPara(this.doc, at.list, at.para, { ...p, items, lines: null });
    this.multi = made.map(it => it.c);
    this.commit(doc, this.sel);
    if (made.length) this.selectObject(made[made.length - 1].c);
    return made.map(it => it.c);
  },

  // ----------------------------------------------------------------- overlay --

  draw3Overlay(i) {
    let s = '';
    const pc = c => `class="${c}"`;
    const sel = this.selectedObject();
    const ends = sel?.item.shape?.type === 'connectLine' && !sel.item.inline && !sel.item.angle && !this.readOnly && this.connectorEnds(sel.item);
    if (ends && ends.rect.pageIndex === i) {
      const drag = this.endDrag;
      const pts = drag ? drag.pts : [ends.a, ends.b];
      if (drag) s += `<line ${pc('draw-preview')} x1="${pts[0][0]}" y1="${pts[0][1]}" x2="${pts[1][0]}" y2="${pts[1][1]}"/>`;
      if (drag?.over) for (const [x, y] of sidePoints(drag.over.rect)) s += `<circle ${pc('conn-pt')} cx="${x}" cy="${y}" r="${5 / this.scale()}"/>`;
      pts.forEach(([x, y], k) => { s += `<circle ${pc('conn-pt conn-end')} data-end="${k}" cx="${x}" cy="${y}" r="${5 / this.scale()}"/>`; });
    }
    const d = this.poly;
    if (d && d.pageIndex === i) {
      const pts = [...d.pts, d.cur];
      s += `<polyline ${pc('draw-preview')} fill="none" points="${pts.map(p => p.join(',')).join(' ')}"/>`;
      for (const p of d.pts) s += `<circle ${pc('poly-pt')} cx="${p[0]}" cy="${p[1]}" r="${4 / this.scale()}"/>`;
    }
    const c = this.connecting;
    if (c && c.pageIndex === i) {
      const A = c.a ? [c.a.pt[1], c.a.pt[2]] : [c.x0, c.y0];
      const B = c.over ? [c.over.pt[1], c.over.pt[2]] : [c.x1, c.y1];
      s += `<line ${pc('draw-preview')} x1="${A[0]}" y1="${A[1]}" x2="${B[0]}" y2="${B[1]}"/>`;
      const dots = r => [[r.x + r.w / 2, r.y], [r.x, r.y + r.h / 2], [r.x + r.w / 2, r.y + r.h], [r.x + r.w, r.y + r.h / 2]];
      for (const t of [c.over?.rect, c.a ? this.objectRect(c.a.item.c) : null]) {
        if (t && t.pageIndex === i) for (const [x, y] of dots(t)) s += `<circle ${pc('conn-pt')} cx="${x}" cy="${y}" r="${5 / this.scale()}"/>`;
      }
    }
    const r = this.rubber;
    if (r && r.pageIndex === i) {
      s += `<rect ${pc('draw-preview')} x="${Math.min(r.x0, r.x1)}" y="${Math.min(r.y0, r.y1)}" width="${Math.abs(r.x1 - r.x0)}" height="${Math.abs(r.y1 - r.y0)}"/>`;
    }
    if ((this.multi || []).length > 1) {
      const dx = this.multiDrag?.dx || 0;
      const dy = this.multiDrag?.dy || 0;
      for (const m of this.multiRects()) {
        if (m.rect.pageIndex === i) s += `<rect ${pc(`pic-frame multi${this.multiDrag ? ' dragging' : ''}`)} x="${m.rect.x + dx}" y="${m.rect.y + dy}" width="${m.rect.w}" height="${m.rect.h}"/>`;
      }
    }
    return s;
  },
};

export function installDraw3(Editor) {
  Object.assign(TOOLS, { select: '개체 선택', arc: '호', polygon: '다각형', curve: '곡선', connect: '연결선', textart: '글맵시' });
  const proto = Editor.prototype;
  Object.assign(proto, methods);
  const wrap = (name, make) => {
    const base = proto[name];
    proto[name] = make(base);
  };
  wrap('setTool', base => function setTool(kind) {
    if (kind !== this.tool || !kind) this.cancelPoly();
    this.rubber = null;
    this.connecting = null;
    return base.call(this, kind);
  });
  wrap('beginDraw', base => function beginDraw(e) {
    if (POLY_TOOLS.has(this.tool)) return this.beginPoly(e);
    if (this.tool === 'connect') return this.beginConnect(e);
    if (this.tool === 'select') return this.beginRubber(e);
    return base.call(this, e);
  });
  wrap('insertShape', base => function insertShape(kind, box) {
    if (kind === 'arc' || kind === 'textart') {
      this.setTool(null);
      return this.openNewDialog(kind, box);
    }
    return base.call(this, kind, box);
  });
  wrap('pictureMouseDown', base => function pictureMouseDown(e) {
    if (this.tool) return base.call(this, e);
    const selected = this.selectedObject();
    const end = selected && !(this.multi || []).length ? this.endHandleAt(selected.item, e.clientX, e.clientY) : null;
    if (end !== null && !e.shiftKey) {
      this.beginEndDrag(selected.item, end, e);
      return true;
    }
    const hit = this.objectAt(e.clientX, e.clientY);
    const multi = this.multi || [];
    const cur = this.selectedObject();
    // 글자처럼 취급 objects join a selection of objects (the commands leave them out and say so)
    if (hit && e.shiftKey && hit.item.c && MULTI.has(hit.item.kind) && (!hit.item.inline || multi.length || cur)) {
      const set = multi.length ? [...multi] : (cur?.item.c && MULTI.has(cur.item.kind) ? [cur.item.c] : []);
      const k = set.indexOf(hit.item.c);
      if (k >= 0) set.splice(k, 1);
      else set.push(hit.item.c);
      this.multi = set.length > 1 ? set : [];
      if (set.length) this.selectObject(set[set.length - 1]);
      else this.paintSelection();
      return true;
    }
    if (hit && multi.length > 1 && multi.includes(hit.item.c)) {
      this.selectObject(hit.item.c);
      if (e.detail >= 2) {
        this.multi = [];
        this.openObjectDialog();
      } else this.beginMultiMove(e);
      return true;
    }
    if (multi.length) this.multi = [];
    return base.call(this, e);
  });
  wrap('pictureHandles', base => function pictureHandles(i) {
    return base.call(this, i) + this.draw3Overlay(i);
  });
  wrap('placeObject', base => function placeObject(ctrl, rect, x, y) {
    const done = base.call(this, ctrl, rect, x, y);
    if (done) this.followConnectors(ctrl);
    return done;
  });
  wrap('objectKey', base => function objectKey(e) {
    if (this.poly && (e.key === 'Enter' || e.key === 'Escape')) {
      e.preventDefault();
      if (e.key === 'Enter') this.finishPoly();
      else this.setTool(null);
      return true;
    }
    const multi = this.multi || [];
    const plain = !e.metaKey && !e.ctrlKey && !e.altKey;
    if (plain && multi.length > 1) {
      if (e.key === 'g' || e.key === 'G') {
        e.preventDefault();
        this.groupSelected();
        return true;
      }
      if (e.key === 'Delete' || e.key === 'Backspace') {
        e.preventDefault();
        this.deleteObjects(multi);
        return true;
      }
      if (e.key === 'Escape') {
        this.multi = [];
        this.paintSelection();
        return true;
      }
      const dir = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
      if (dir && !e.shiftKey) {
        e.preventDefault();
        const step = Math.round(MM);
        const patches = [];
        for (const m of this.multiRects().filter(m => !m.item.inline)) {
          const pos = this.offsetsFor(m.rect, m.rect.x + dir[0] * step, m.rect.y + dir[1] * step);
          if (pos) patches.push([m.c, { pos }]);
        }
        this.setObjects(patches);
        for (const m of this.multiRects()) this.followConnectors(m.c);
        return true;
      }
    }
    if (plain && (e.key === 'u' || e.key === 'U') && this.groupState()?.canUngroup) {
      e.preventDefault();
      this.ungroupSelected();
      return true;
    }
    return base.call(this, e);
  });
  dialogHooks.push(shadowRows, arcRows, textArtRows, connectorRows, endRows);
}

const FONT_STYLES = [['REGULAR', '보통'], ['BOLD', '굵게'], ['ITALIC', '기울임'], ['BOLD_ITALIC', '굵은 기울임']];
const ALIGNS = [['LEFT', '왼쪽'], ['CENTER', '가운데'], ['RIGHT', '오른쪽']];
const before = (rows, extra) => {
  const at = rows.findIndex(r => r.querySelector?.('#od-line-on'));
  rows.splice(at < 0 ? rows.length : at, 0, ...extra);
};

// 호의 종류
function arcRows(editor, item, rows) {
  if (item.shape?.type !== 'arc') return null;
  const was = item.shape.arcType || 'NORMAL';
  before(rows, [row('호의 종류', select('od-arc', ARC_TYPES, was))]);
  return {
    read(q) {
      const arcType = q('od-arc').value;
      if (arcType === was) return {};
      // a slice or a chord is filled, like a new one (the fill rows of the dialog still apply)
      const fill = arcType !== 'NORMAL' && !item.shape.fill && !q('od-fill-on')?.checked ? { fill: { color: '#FFFFFF' } } : {};
      return { shapeSet: { arcType }, ...fill };
    },
  };
}

// 글맵시 설정
function textArtRows(editor, item, rows) {
  if (item.shape?.type !== 'textart' || !item.shape.textart) return null;
  const ta = item.shape.textart;
  const shapes = TEXTART_PRESETS.some(([v]) => v === ta.textShape) ? TEXTART_PRESETS : [...TEXTART_PRESETS, [ta.textShape, ta.textShape]];
  const align = ALIGNS.some(([v]) => v === ta.align) ? ALIGNS : [...ALIGNS, [ta.align, ta.align]];
  before(rows, [
    row('글', h('input', { id: 'od-ta-text', type: 'text', value: ta.text, maxlength: '200', class: 'wide' })),
    row('글꼴', h('input', { id: 'od-ta-font', type: 'text', value: ta.fontName, maxlength: '60', class: 'wide' })),
    row('글맵시 모양', select('od-ta-shape', shapes, ta.textShape)),
    row('글꼴 스타일', select('od-ta-style', FONT_STYLES, ta.fontStyle)),
    row('정렬', select('od-ta-align', align, ta.align)),
    row('줄 간격 (%)', num('od-ta-line', ta.lineSpacing, { min: 0, max: 1000, step: 1, class: 'num small' }),
      h('label', { class: 'inline' }, '글자 간격 (%)', num('od-ta-char', ta.charSpacing, { min: 0, max: 1000, step: 1, class: 'num small' }))),
  ]);
  return {
    read(q) {
      const whole = (id, was) => Math.max(0, Math.min(1000, Math.round(Number(q(id).value) || was)));
      const next = { ...ta, text: q('od-ta-text').value, fontName: q('od-ta-font').value.trim() || ta.fontName,
        textShape: q('od-ta-shape').value, fontStyle: q('od-ta-style').value, align: q('od-ta-align').value,
        lineSpacing: whole('od-ta-line', ta.lineSpacing), charSpacing: whole('od-ta-char', ta.charSpacing) };
      if (!next.text.trim()) {
        editor.toast?.('글맵시에 넣을 글을 입력하세요.', 'error');
        return {};
      }
      if (next.textShape !== ta.textShape) next.pts = textArtCorners(next.textShape, ...(item.shape.orig || [item.width, item.height]));
      return JSON.stringify(next) === JSON.stringify(ta) ? {} : { shapeSet: { textart: next } };
    },
  };
}

// 연결선: the kind, where each end is on the page and what it is attached to
function connectorRows(editor, item, rows) {
  if (item.shape?.type !== 'connectLine') return null;
  const sh = item.shape;
  const ends = !item.inline && editor.connectorEnds(item);
  const extra = [row('연결선 종류', select('od-conn', CONNECT_TYPES, sh.connType || 'STRAIGHT_NOARROW'))];
  const names = ['start', 'end'];
  if (ends) {
    [[ends.a, '시작점'], [ends.b, '끝점']].forEach(([p, label], k) => {
      extra.push(row(`${label} (쪽에서, mm)`, h('label', { class: 'inline' }, '가로', num(`od-end${k}-x`, mm(p[0]), { class: 'num small' })),
        h('label', { class: 'inline' }, '세로', num(`od-end${k}-y`, mm(p[1]), { class: 'num small' })),
        ...(sh[names[k]] ? [h('label', { class: 'inline' }, h('input', { id: `od-end${k}-free`, type: 'checkbox' }), ' 연결 끊기')] : [])));
    });
  }
  before(rows, extra);
  return {
    read(q) {
      const patch = {};
      const connType = q('od-conn').value;
      const set = connType !== sh.connType ? { connType } : {};
      if (ends) {
        const refs = { start: sh.start || null, end: sh.end || null };
        const pts = [ends.a, ends.b].map((p, k) => {
          const x = Number(q(`od-end${k}-x`).value);
          const y = Number(q(`od-end${k}-y`).value);
          const typed = x !== mm(p[0]) || y !== mm(p[1]);
          if (typed || q(`od-end${k}-free`)?.checked) refs[names[k]] = null; // an end placed by hand is attached to nothing
          return typed ? [x * MM, y * MM] : p;
        });
        Object.assign(patch, editor.connectorPatch(item.c, pts[0], pts[1], refs) || {});
      }
      if (Object.keys(set).length || patch.shapeSet) patch.shapeSet = { ...patch.shapeSet, ...set };
      return patch;
    },
  };
}

// 화살표: the two ends of an open line. A connector keeps its type in step with them.
function endRows(editor, item, rows) {
  const sh = item.shape;
  if (!['line', 'connectLine', 'arc', 'curve', 'polygon'].includes(sh?.type) || (sh.type === 'polygon' && sh.closed)) return null;
  const was = [sh.line?.head || null, sh.line?.tail || null];
  const extra = [['head', '화살표 시작'], ['tail', '화살표 끝']].map(([key, label], k) => row(label,
    select(`od-${key}`, END_OPTIONS, endValue(was[k])), select(`od-${key}-size`, END_SIZE_LABELS, was[k]?.size || 'MEDIUM_MEDIUM')));
  const at = rows.findIndex(r => r.querySelector?.('#od-line-width'));
  rows.splice(at < 0 ? rows.length : at + 1, 0, ...extra);
  return {
    read(q, patch) {
      if (patch.line === null) return {};
      const now = ['head', 'tail'].map((key, k) => {
        const value = q(`od-${key}`).value;
        const size = q(`od-${key}-size`).value;
        const same = value === endValue(was[k]) && size === (was[k]?.size || 'MEDIUM_MEDIUM');
        return same ? was[k] : endFrom(value, size);
      });
      const touched = now.some((end, k) => end !== was[k]);
      const base = patch.line || sh.line;
      if (!base) return {};
      let line = withEnds(base, ...now);
      if (sh.type === 'connectLine') {
        const connType = q('od-conn').value;
        if (touched) {
          const fit = typeForEnds(connType, line);
          if (fit !== (sh.connType || 'STRAIGHT_NOARROW')) patch.shapeSet = { ...patch.shapeSet, connType: fit };
        } else if (connType !== (sh.connType || 'STRAIGHT_NOARROW')) line = endsForType(line, connType);
        else if (!patch.line) return {};
      } else if (!touched && !patch.line) return {};
      return { line };
    },
  };
}

// The 그림자 row of the properties dialog.
function shadowRows(editor, item, rows) {
  const sh = item.shape?.shadow || null;
  const at = rows.findIndex(r => r.querySelector?.('#od-line-on'));
  const extra = [
    row('그림자', select('od-shadow', SHADOW_KINDS, sh?.type || 'NONE'), h('input', { id: 'od-shadow-color', type: 'color', value: (sh?.color || '#b2b2b2').toLowerCase() })),
    row('그림자 간격 (mm)', h('label', { class: 'inline' }, '가로', num('od-shadow-x', mm(Math.abs(sh?.offsetX ?? 283)), { class: 'num small' })),
      h('label', { class: 'inline' }, '세로', num('od-shadow-y', mm(Math.abs(sh?.offsetY ?? 283)), { class: 'num small' })),
      h('label', { class: 'inline' }, '투명도 (%)', num('od-shadow-a', sh?.alpha ?? 0, { min: 0, max: 100, step: 1, class: 'num small' }))),
  ];
  rows.splice(at < 0 ? rows.length : at, 0, ...extra);
  return {
    read(q) {
      const type = q('od-shadow').value;
      if (type === 'NONE') return sh ? { shadow: null } : {};
      const ox = units(q('od-shadow-x').value);
      const oy = units(q('od-shadow-y').value);
      const color = q('od-shadow-color').value.toUpperCase();
      const alpha = Math.max(0, Math.min(100, Math.round(Number(q('od-shadow-a').value) || 0)));
      if (sh && sh.type === type && sh.color.toUpperCase() === color && sh.alpha === alpha &&
          Math.abs(Math.abs(sh.offsetX) - ox) <= 1 && Math.abs(Math.abs(sh.offsetY) - oy) <= 1) return {};
      return { shadow: { type, color, offsetX: ox, offsetY: oy, alpha } };
    },
  };
}

// The toolbar buttons that are not shape tools: grouping and the connect line type.
export function setupDraw3Ui(editor, { toast }) {
  const bind = (id, run) => {
    const b = document.getElementById(id);
    if (!b) return;
    b.addEventListener('mousedown', e => e.preventDefault());
    b.addEventListener('click', () => {
      run();
      editor.focus();
    });
  };
  bind('sb-group', () => { if (!editor.groupSelected()) toast?.('묶을 개체를 Shift+클릭이나 개체 선택으로 두 개 이상 고르세요.', 'error'); });
  bind('sb-ungroup', () => editor.ungroupSelected());
  const typeSel = document.getElementById('sb-conn-type');
  if (typeSel && !typeSel.options.length) for (const [v, label] of CONNECT_TYPES) typeSel.append(h('option', { value: v, text: label }));
}

export { SIDES };
