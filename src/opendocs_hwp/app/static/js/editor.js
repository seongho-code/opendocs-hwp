// The editing surface: pages, caret, selection, keyboard/IME input, undo,
// clipboard. The document is immutable; every edit makes a new one.

import * as M from './model.js';
import { isMark, finalItems, deletedBefore } from './trackmodel.js';
import { makeEnv, layoutDocument, flatten, pageKey, indexLines, caretRect, lineFor, xAt, offAt, chainFlow } from './layout.js';
import { installLinkBox, repairChains, unlinkedCopies } from './linkbox.js';
import { clipParagraphs, newClipName } from './clone.js';
import { alongOf, lineRect, localPoint, thickOf } from './vertical.js';
import { renderPage, renderGuides } from './render.js';
import { installTableEditing } from './table-editor.js';
import { installTables2 } from './table-ops.js';
import { installTableProps } from './tableprops.js';
import { installTextDir } from './textdir.js';
import { installTableStyle } from './table-style.js';
import { installPictures } from './pictures.js';
import { installObjects } from './objects.js';
import { installObjects2 } from './objects2.js';
import { installDraw3 } from './draw3.js';
import { installArrange } from './arrange.js';
import { installDrawlib } from './drawlib.js';
import { installPageOps } from './pageops.js';
import { installFurniture } from './furniture.js';
import { installMasterPages } from './masterpage.js';
import { installManuscript } from './manuscript.js';
import { installNoteShapes } from './noteshape.js';
import { installLineNumbers } from './linenumber.js';
import { installEquations } from './equation.js';
import { installForms } from './forms.js';
import { installCharts } from './chart.js';
import { syncCharts } from './chartlink.js';
import { installVideo } from './video.js';
import { installObjectFiles } from './oleobj.js';
import { installMarks } from './marks.js';
import { installDocFields } from './docfields.js';
import { installXref } from './xref.js';
import { installIndexing } from './indexing.js';
import { installMemo } from './memo.js';
import { installTextObj } from './textobj.js';
import { installBoilerplate } from './boilerplate.js';
import { installEditConv } from './editconv.js';
import { installDropCap } from './dropcap.js';
import { installAutoCorrect } from './autocorrect.js';
import { installTrack } from './track.js';
import { installMerge } from './merge.js';

const PX = 96 / 7200; // CSS px per HWPUNIT at 100%
const KEEP_DRAWN = 40; // drawn pages kept in the DOM; beyond this the ones farther than KEEP_NEAR pages from the window go
const KEEP_NEAR = 12;
const MIME = 'application/x-opendocs-hwp';
const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

// Everything that makes two shapes look the same (not their id).
function shapeKey(sh) {
  return JSON.stringify(Object.keys(sh).filter(k => k !== 'id' && k !== 'base' && k !== 'gap').sort().map(k => [k, sh[k]]));
}
const objIds = new WeakMap();
let objSerial = 0;
const oid = o => {
  if (!o || typeof o !== 'object') return 0;
  if (!objIds.has(o)) objIds.set(o, ++objSerial);
  return objIds.get(o);
};

function flatText(p) {
  let s = '';
  for (const it of p.items) s += 't' in it ? it.t : '￼';
  return s;
}
const wordChar = ch => /[\p{L}\p{N}_]/u.test(ch);

const VERTICAL_ARROWS = { ArrowDown: 'ArrowRight', ArrowUp: 'ArrowLeft', ArrowLeft: 'ArrowDown', ArrowRight: 'ArrowUp' };

// How far the page point (x, y) is from a line record: across the lines counts four times as much as along them.
function distance(e, x, y) {
  const [px, py, r] = localPoint(e, x, y);
  const across = py < r.y ? r.y - py : py > r.y + e.line.height ? py - r.y - e.line.height : 0;
  return across * 4 + (px < r.cx0 ? r.cx0 - px : px > r.cx1 ? px - r.cx1 : 0);
}

export class Editor {
  constructor(scroller, { binUrl, onChange, onSaveRequest, onDialog }) {
    this.scroller = scroller;
    this.binUrl = binUrl;
    this.onChange = onChange || (() => {});
    this.onSaveRequest = onSaveRequest || (() => {});
    this.onDialog = onDialog || (() => {});
    this.cellSel = null; // a block of table cells: {ctrl, a: {row, col}, f: {row, col}}
    this.zoom = 1;
    this.viewOpts = { paraMarks: false, transparent: true, grid: false, snap: true, gridSize: 1417 }; // 보기 options, drawn on screen only
    this.viewKey = 'v';
    this.pagesEl = document.createElement('div');
    this.pagesEl.className = 'pages';
    scroller.appendChild(this.pagesEl);
    this.caretEl = document.createElement('div');
    this.caretEl.className = 'caret';
    this.pagesEl.appendChild(this.caretEl);
    this.input = document.createElement('textarea');
    this.input.className = 'ime';
    this.input.setAttribute('autocapitalize', 'off');
    this.input.setAttribute('autocomplete', 'off');
    this.input.setAttribute('autocorrect', 'off');
    this.input.spellcheck = false;
    this.input.setAttribute('aria-label', '문서 편집');
    this.pagesEl.appendChild(this.input);
    this.pageEls = [];
    this.visible = new Set();
    this.drawn = new Set(); // pages whose drawing is in the DOM
    this.observer = new IntersectionObserver(entries => {
      for (const en of entries) {
        const i = Number(en.target.dataset.i);
        if (en.isIntersecting) this.visible.add(i);
        else this.visible.delete(i);
      }
      this.paintPages();
    }, { root: scroller, rootMargin: '1200px 0px' });
    this.bind();
  }

  // ------------------------------------------------------------ document --

  load(model) {
    this.endLink?.();
    this.endMergePreview?.({ restore: false });
    M.stampLines(model);
    this.doc = model;
    this.saved = model;
    this.keyOfTmp = new Map();
    this.dirtyFields = M.dirtyFieldKeys(model);
    this.trackKnown = new Set((model.track?.changes || []).map(ch => ch.id)); // the changes the file has (js/track.js)
    this.trackNoted = new Set(); // what the user was told is not recorded
    this.undoStack = [];
    this.redoStack = [];
    this.lastEdit = null;
    this.cellSel = null;
    const pos = this.firstPos('s0');
    const inField = this.untouchedSelection(pos, null);
    this.sel = inField ? { anchor: inField[0], focus: inField[1] } : { anchor: pos, focus: pos };
    this.goalX = null;
    this.layout = null; // a different document: lay it out from scratch
    this.update({ scroll: false });
    this.scroller.scrollTop = 0;
  }

  get dirty() { return this.previewing ? this.previewing.dirty : this.doc !== this.saved; } // 메일 머지 미리 보기 (js/merge.js)

  firstPos(list, doc = this.doc) {
    const p = M.paragraphsOf(doc, list)[0];
    return { list, para: 0, off: M.canonical(p, 0) };
  }

  lastPos(list, doc = this.doc) {
    const paras = M.paragraphsOf(doc, list);
    const p = paras[paras.length - 1];
    return { list, para: paras.length - 1, off: M.paraLen(p) };
  }

  para(pos, doc = this.doc) { return M.paraAt(doc, pos); }

  commit(doc, sel, { merge = null, noTrack = false } = {}) {
    if (this.previewing) return; // 메일 머지 미리 보기 is read-only
    if (this.recording && !noTrack) ({ doc, sel } = this.recordEdit(doc, sel)); // 변경 내용 기록 (js/track.js)
    this.endLink?.(); // 글상자 연결: an edit ends the picking of a box
    doc = repairChains(this.doc, doc); // boxes of a chain that were removed (js/linkbox.js)
    this.trackDir = null;
    const linked = syncCharts(this.doc, doc); // charts that follow a table (js/chartlink.js)
    doc = linked.doc;
    if (linked.broken) this.onNotice?.('표가 지워져 차트와의 연결이 끊겼습니다. 차트의 데이터는 그대로 둡니다.');
    const now = Date.now();
    const canMerge = merge && this.lastEdit && this.lastEdit.kind === merge && now - this.lastEdit.time < 1500 &&
      this.lastEdit.doc === this.doc;
    if (!canMerge) this.undoStack.push({ doc: this.doc, sel: this.sel });
    while (this.undoStack.length > this.undoLimit) this.undoStack.shift(); // (환경 설정 > 되돌리기 단계, js/prefs.js)
    this.redoStack = [];
    this.doc = doc;
    this.sel = sel;
    this.cellSel = null;
    this.lastEdit = merge ? { kind: merge, time: now, doc } : null;
    this.goalX = null;
    this.update();
  }

  undo() {
    if (this.previewing) return;
    const step = this.undoStack.pop();
    if (!step) return;
    this.endLink?.();
    this.redoStack.push({ doc: this.doc, sel: this.sel });
    this.doc = step.doc;
    this.sel = step.sel;
    this.cellSel = null;
    this.lastEdit = null;
    this.update();
  }

  redo() {
    if (this.previewing) return;
    const step = this.redoStack.pop();
    if (!step) return;
    this.endLink?.();
    this.undoStack.push({ doc: this.doc, sel: this.sel });
    this.doc = step.doc;
    this.sel = step.sel;
    this.cellSel = null;
    this.lastEdit = null;
    this.update();
  }

  markSaved(doc, created) {
    for (const [tmp, key] of Object.entries(created || {})) this.keyOfTmp.set(tmp, key);
    this.saved = doc;
    for (const k of M.dirtyFieldKeys(doc)) this.dirtyFields.add(k);
    this.trackSaved(doc);
    this.onChange(this);
  }

  // `dirtyFields`: once the file holds a field as filled in, undoing back to the guide text must not
  // send it as untouched again (the file keeps the flag).
  serialize() { return this.withTrack(M.serialize(this.doc, this.keyOfTmp, this.dirtyFields)); } // js/track.js

  // -------------------------------------------------------------- layout --

  update({ scroll = true } = {}) {
    this.syncMasterEdit?.(); // 바탕쪽 편집 follows the caret (js/masterpage.js)
    this.env = makeEnv(this.doc, { binUrl: this.binUrl, trackView: this.trackView || 'all' });
    this.env.masterEdit = this.masterEdit || null; // 바탕쪽 편집 (js/masterpage.js)
    this.layout = layoutDocument(this.doc, this.env, this.layout);
    this.syncPages();
    this.paintPages();
    this.paintSelection();
    if (scroll) this.scrollToCaret();
    this.onChange(this);
  }

  scale() { return PX * this.zoom; }

  setZoom(z) {
    this.zoom = z;
    for (const el of this.pageEls) el.__drawn = null;
    this.syncPages();
    this.paintPages();
    this.paintSelection();
    this.scrollToCaret();
  }

  syncPages() {
    const pages = this.layout.pages;
    const s = this.scale();
    while (this.pageEls.length < pages.length) {
      const el = document.createElement('div');
      el.className = 'page';
      el.style.contain = 'layout style'; // a changed page does not make the browser look at the other 999
      el.dataset.i = String(this.pageEls.length);
      el.innerHTML = '<svg class="content" xmlns="http://www.w3.org/2000/svg"></svg><svg class="overlay" xmlns="http://www.w3.org/2000/svg"></svg>';
      this.pagesEl.insertBefore(el, this.caretEl);
      this.pageEls.push(el);
      this.observer.observe(el);
    }
    while (this.pageEls.length > pages.length) {
      const el = this.pageEls.pop();
      this.observer.unobserve(el);
      this.visible.delete(Number(el.dataset.i));
      this.drawn.delete(Number(el.dataset.i));
      el.remove();
    }
    pages.forEach((page, i) => {
      const el = this.pageEls[i];
      if (el.__sz && el.__sz.page === page && el.__sz.s === s) return; // the same page as before (a layout that kept it)
      el.__sz = { page, s };
      const w = `${(page.width * s).toFixed(2)}px`;
      const h = `${(page.height * s).toFixed(2)}px`;
      if (el.style.width !== w) el.style.width = w;
      if (el.style.height !== h) el.style.height = h;
      const vb = `0 0 ${page.width} ${page.height}`;
      if (el.__vb !== vb) {
        for (const svg of el.children) svg.setAttribute('viewBox', vb);
        el.__vb = vb;
      }
    });
  }

  signature(page) {
    const parts = [page.width, page.height, page.number, oid(page.header), oid(page.footer), oid(page.pageNum), oid(this.doc.sections[page.si]?.pageBorder), oid(this.doc.sections[page.si]?.noteShapes), page.hide ? JSON.stringify(page.hide) : '', this.env.labelsKey, this.viewKey];
    for (const e of page.items) parts.push(`${e.k}${oid(e.L || e.T || e.O || e.R)}:${e.li ?? ''}:${e.r0 ?? ''}-${e.r1 ?? ''}:${e.t0 ?? ''}-${e.t1 ?? ''}:${e.repeat ?? ''}@${Math.round(e.x)},${Math.round(e.y)}`);
    for (const n of page.notes) parts.push(`n${oid(n.R)}`);
    return parts.join('|');
  }

  paintPages() {
    if (!this.layout) return;
    const pages = this.layout.pages;
    const s = this.scale();
    const labels = this.env.labelsKey + this.viewKey;
    for (const i of this.visible) {
      const page = pages[i];
      const el = this.pageEls[i];
      if (!page || !el) continue;
      // a page that a layout kept as it was (same object, same numbering of the notes) is already drawn
      const d = el.__drawn;
      const pk = pageKey(page, this.env);
      if (d && d.page === page && d.labels === labels && d.scale === s && d.pk === pk) continue;
      const sig = this.signature(page) + pk;
      if (d && d.sig === sig) {
        el.__drawn = { page, labels, scale: s, sig, pk };
        continue;
      }
      el.__drawn = { page, labels, scale: s, sig, pk };
      el.firstElementChild.innerHTML = renderPage(page, this.env, { binUrl: this.binUrl, view: this.viewOpts }) + renderGuides(page);
      this.drawn.add(i);
    }
    this.evictPages();
  }

  // Pages far from the window give their drawing back (a document of hundreds of pages would keep all of it).
  evictPages() {
    if (this.drawn.size <= KEEP_DRAWN) return;
    let lo = Infinity;
    let hi = -Infinity;
    for (const i of this.visible) { lo = Math.min(lo, i); hi = Math.max(hi, i); }
    if (lo > hi) return;
    for (const i of [...this.drawn]) {
      if (i >= lo - KEEP_NEAR && i <= hi + KEEP_NEAR) continue;
      this.drawn.delete(i);
      const el = this.pageEls[i];
      if (!el) continue;
      el.__drawn = null;
      el.firstElementChild.textContent = '';
    }
  }

  // ----------------------------------------------------- caret & selection --

  pageOffset(i) {
    const el = this.pageEls[i];
    return { left: el.offsetLeft, top: el.offsetTop };
  }

  caretBox(pos = this.sel.focus) {
    const r = caretRect(this.layout, pos);
    if (!r) return null;
    const s = this.scale();
    const o = this.pageOffset(r.pageIndex);
    // vertical text: the caret is a flat bar across the column
    if (r.vert) return { left: o.left + r.x * s, top: o.top + r.y * s - 0.75, height: 1.5, width: Math.max(r.w * s, 8), r };
    return { left: o.left + r.x * s, top: o.top + r.y * s, height: Math.max(r.h * s, 8), r };
  }

  paintSelection() {
    const box = this.caretBox();
    const collapsed = M.collapsed(this.sel);
    if (box) {
      this.caretEl.style.left = `${box.left}px`;
      this.caretEl.style.top = `${box.top}px`;
      this.caretEl.style.height = `${box.height}px`;
      this.caretEl.style.width = box.width ? `${box.width}px` : '';
      const size = box.width || box.height; // (of the character at the caret, on the screen)
      this.input.style.left = `${box.left}px`;
      this.input.style.top = `${box.top}px`;
      this.input.style.height = `${size}px`;
      this.input.style.fontSize = `${Math.max(size * 0.8, 8)}px`;
    }
    this.caretEl.style.display = box && collapsed && !this.cellSel ? '' : 'none';
    this.caretEl.classList.remove('blink');
    void this.caretEl.offsetWidth;
    this.caretEl.classList.add('blink');
    const rects = this.cellSel ? this.cellSelRects() : collapsed ? [] : this.selectionRects();
    const byPage = new Map();
    for (const r of rects) {
      if (!byPage.has(r.pageIndex)) byPage.set(r.pageIndex, '');
      byPage.set(r.pageIndex, byPage.get(r.pageIndex) + `<rect${r.cell ? ' class="cell"' : ''} x="${r.x}" y="${r.y}" width="${Math.max(r.w, 30)}" height="${r.h}"/>`);
    }
    this.pageEls.forEach((el, i) => {
      const html = this.gridOverlay(i) + (this.overlayExtra ? this.overlayExtra(i) : '') + this.markOverlay(i) + (byPage.get(i) || '') + this.pictureHandles(i);
      const overlay = el.lastElementChild;
      if (overlay.dataset.html !== html) {
        overlay.innerHTML = html;
        overlay.dataset.html = html;
      }
    });
    if (this.comp) this.paintComposition();
  }

  paintComposition() {
    const { pos, len } = this.comp;
    const end = { ...pos, off: pos.off + len };
    const a = caretRect(this.layout, pos);
    const b = caretRect(this.layout, end);
    if (!a || !b || a.pageIndex !== b.pageIndex) return;
    const overlay = this.pageEls[a.pageIndex].lastElementChild;
    const y = a.y + a.h;
    // vertical text: the line runs down the left side of the column
    const at = a.vert ? `x1="${a.x}" y1="${a.y}" x2="${a.x}" y2="${b.x === a.x ? b.y : a.y}"` : `x1="${a.x}" y1="${y}" x2="${b.x}" y2="${y}"`;
    overlay.insertAdjacentHTML('beforeend', `<line class="composing" ${at}/>`);
    overlay.dataset.html = '';
  }

  selectionRects(sel = this.sel) {
    const [s, e] = M.orderedSel(sel);
    const { byPara, cells } = indexLines(this.layout);
    const out = [];
    const ctrls = new Set();
    const paras = M.paragraphsOf(this.doc, s.list);
    for (let pi = s.para; pi <= e.para; pi++) {
      const p = paras[pi];
      const a0 = pi === s.para ? s.off : 0;
      const b0 = pi === e.para ? e.off : M.paraLen(p);
      let pos = 0;
      for (const it of p.items) {
        if (!('t' in it) && pos >= a0 && pos < b0 && it.lists) ctrls.add(it.c);
        pos += M.itemLen(it);
      }
      for (const rec of byPara.get(`${s.list}#${pi}`) || []) {
        const line = rec.line;
        const a = pi === s.para ? Math.max(s.off, line.start) : line.start;
        const b = pi === e.para ? Math.min(e.off, line.end) : line.end;
        if (a > b || (a === b && !(line.last && pi < e.para))) continue;
        const x1 = xAt(line, a);
        let x2 = xAt(line, b);
        if (line.last && pi < e.para) x2 += this.env.cs(p.ecs).size * 0.5;
        out.push({ pageIndex: rec.pageIndex, ...lineRect(rec, x1, x2) });
      }
    }
    if (ctrls.size) {
      for (const list of cells.values()) {
        for (const c of list) if (ctrls.has(c.ctrl)) out.push({ pageIndex: c.pageIndex, x: c.x, y: c.y, w: c.w, h: c.h });
      }
    }
    return out;
  }

  scrollToCaret() {
    if (this.split?.scrollToCaret()) return; // the caret is in the second pane of 창 나누기: that pane scrolls
    const box = this.caretBox();
    if (!box) return;
    const sc = this.scroller;
    const margin = 40;
    if (box.top < sc.scrollTop + margin) sc.scrollTop = Math.max(box.top - margin, 0);
    else if (box.top + box.height > sc.scrollTop + sc.clientHeight - margin) sc.scrollTop = box.top + box.height - sc.clientHeight + margin;
    if (box.left < sc.scrollLeft + margin) sc.scrollLeft = Math.max(box.left - margin, 0);
    else if (box.left > sc.scrollLeft + sc.clientWidth - margin) sc.scrollLeft = box.left - sc.clientWidth + margin;
  }

  setSel(anchor, focus = anchor, { keepGoal = false } = {}) {
    const inField = M.collapsed({ anchor, focus }) ? this.untouchedSelection(anchor, this.sel) : null;
    if (inField) [anchor, focus] = inField;
    this.sel = { anchor, focus };
    this.cellSel = null;
    this.pending = null;
    if (!keepGoal) this.goalX = null;
    this.lastEdit = null;
    this.paintSelection();
    this.scrollToCaret();
    this.onChange(this);
  }

  // Focus clamped into the anchor's paragraph list (a selection never spans lists).
  clamp(pos) {
    const a = this.sel.anchor;
    if (pos.list === a.list) return pos;
    for (const l of M.ancestry(this.doc, pos.list)) {
      if (l.parent && l.parent.list === a.list) {
        const p = M.paragraphsOf(this.doc, a.list)[l.parent.para];
        const off = M.offsetOfItem(p, l.parent.item);
        const after = M.comparePos({ para: l.parent.para, off }, a) >= 0;
        return { list: a.list, para: l.parent.para, off: after ? off + 1 : off };
      }
    }
    const ra = caretRect(this.layout, a);
    const rp = caretRect(this.layout, pos);
    const ord = r => (r.rec.zone === 'body' ? r.rec.cser : r.pageIndex);
    const top = r => r.rec.vert?.y ?? r.y; // (across the lines of 세로쓰기)
    const below = rp && ra && (ord(rp) > ord(ra) || (ord(rp) === ord(ra) && top(rp) > top(ra)));
    return below ? this.lastPos(a.list) : this.firstPos(a.list);
  }

  // --------------------------------------------------------- hit testing --

  // The position under a point of the window. `els` and `s` are the page elements and the scale of the pane that was
  // clicked (the second pane of 창 나누기 passes its own, js/split.js).
  hit(clientX, clientY, els = this.pageEls, s = this.scale()) {
    let best = null;
    for (let i = 0; i < els.length; i++) {
      const r = els[i].getBoundingClientRect();
      const dy = clientY < r.top ? r.top - clientY : clientY > r.bottom ? clientY - r.bottom : 0;
      if (!best || dy < best.dy) best = { i, r, dy };
      if (dy === 0) break;
    }
    if (!best) return null;
    const x = (clientX - best.r.left) / s;
    const y = (Math.min(Math.max(clientY, best.r.top), best.r.bottom) - best.r.top) / s;
    return this.hitPage(best.i, x, y);
  }

  hitPage(pageIndex, x, y, zone = null) {
    const page = this.layout.pages[pageIndex];
    const flat = flatten(page, this.env);
    if (!zone && this.masterEdit) zone = 'master';
    const lines = flat.filter(e => e.k === 'line' && e.zone !== 'masterView' && (!zone || e.zone === zone));
    let pick = null;
    for (const e of lines) {
      const [px, py, r] = localPoint(e, x, y);
      if (px >= r.cx0 - 1 && px <= r.cx1 + 1 && py >= r.y && py < r.y + thickOf(e.line)) {
        if (!pick || e.depth > pick.depth) pick = e;
      }
    }
    if (pick) {
      // the empty part of a 세로쓰기 cell belongs to the cell, not to the line that holds its table
      let cell = null;
      for (const c of flat) if (c.k === 'cell' && c.depth > pick.depth && x >= c.x && x <= c.x + c.w && y >= c.y && y <= c.y + c.h && (!cell || c.depth > cell.depth)) cell = c;
      if (cell && lines.some(e => e.vert && e.list === cell.list)) pick = null;
    }
    if (!pick) {
      // inside a text box (a shape with text): its nearest line, not the text underneath
      let box = null;
      for (const e of flat) if (e.k === 'shape' && e.item?.lists?.length && x >= e.x && x <= e.x + e.w && y >= e.y && y <= e.y + e.h) box = e;
      if (box) {
        let bestD = Infinity;
        for (const e of lines) {
          if (box.flow ? e.chain !== box.item.c : !e.list.startsWith(`${box.item.c}:`)) continue;
          const d = distance(e, x, y);
          if (d < bestD) { bestD = d; pick = e; }
        }
        // a linked box the text does not reach yet: the caret goes to the end of the text
        if (!pick && box.flow) return this.lastPos(box.flow);
      }
    }
    if (!pick) {
      let cell = null;
      for (const c of flat) {
        if (c.k === 'cell' && x >= c.x && x <= c.x + c.w && y >= c.y && y <= c.y + c.h && (!cell || c.depth > cell.depth)) cell = c;
      }
      const g = page.g;
      // (세로쓰기 with header and footer turned: they are at the right and the left)
      const [at, body] = page.flow?.whole ? [page.width - x, page.flow.body] : [y, g.body];
      const region = zone || (at < body.y ? 'header' : at > body.y + body.h ? 'footer' : null);
      const pool = cell ? lines.filter(e => e.list === cell.list) : lines.filter(e => (region ? e.zone === region : e.zone !== 'header' && e.zone !== 'footer') && e.depth === 0);
      const cands = pool.length ? pool : lines.filter(e => e.depth === 0);
      let bestD = Infinity;
      for (const e of cands) {
        const d = distance(e, x, y);
        if (d < bestD) { bestD = d; pick = e; }
      }
    }
    if (!pick) return null;
    return this.posInLine(pick, x, y);
  }

  // The position of a line record nearest to the page point (x, y) (only the coordinate along the line counts).
  posInLine(rec, x, y = rec.y) {
    const p = M.paragraphsOf(this.doc, rec.list)[rec.pi];
    let off = offAt(rec.line, alongOf(rec, x, y));
    off = M.canonical(p, off);
    const pos = { list: rec.list, para: rec.pi, off };
    if (off === rec.line.end && !rec.line.last) pos.stick = 'end';
    return pos;
  }

  // ------------------------------------------------------------ movement --

  move(focus, extend) {
    if (extend) this.setSel(this.sel.anchor, this.clamp(focus), { keepGoal: true });
    else this.setSel(focus, focus, { keepGoal: true });
  }

  horizontal(dir, extend, word) {
    const [s, e] = M.orderedSel(this.sel);
    if (!extend && !M.collapsed(this.sel)) {
      this.goalX = null;
      this.move(dir < 0 ? s : e, false);
      return;
    }
    const f = this.sel.focus;
    const paras = M.paragraphsOf(this.doc, f.list);
    const p = paras[f.para];
    let pos = null;
    if (word) {
      const text = flatText(p);
      let o = f.off;
      if (dir > 0) {
        while (o < text.length && !wordChar(text[o])) o++;
        while (o < text.length && wordChar(text[o])) o++;
      } else {
        while (o > 0 && !wordChar(text[o - 1])) o--;
        while (o > 0 && wordChar(text[o - 1])) o--;
      }
      if (o !== f.off) pos = { ...f, off: M.canonical(p, o), stick: undefined };
    } else {
      const o = dir > 0 ? M.nextOffset(p, f.off) : M.prevOffset(p, f.off);
      if (o !== null) pos = { list: f.list, para: f.para, off: o };
    }
    if (!pos) {
      if (dir > 0 && f.para + 1 < paras.length) pos = { list: f.list, para: f.para + 1, off: M.canonical(paras[f.para + 1], 0) };
      else if (dir < 0 && f.para > 0) pos = { list: f.list, para: f.para - 1, off: M.paraLen(paras[f.para - 1]) };
    }
    this.goalX = null;
    if (pos) this.move(pos, extend);
  }

  vertical(dir, extend) {
    const f = this.sel.focus;
    const cur = lineFor(this.layout, f);
    if (!cur) return;
    // (how far along the line the caret wants to be; in vertical text, down the column)
    const along = r => r.vert || r; // a line's place measured along and across the lines
    if (this.goalX === null) this.goalX = along(cur).x + xAt(cur.line, f.off);
    let gx = this.goalX;
    const { byPara, all, cells } = indexLines(this.layout);
    const inBody = /^s\d+$/.test(f.list);
    let target = null;
    if (!inBody) {
      const recs = byPara.get(`${f.list}#${f.para}`) || [];
      const k = recs.indexOf(recs.find(r => r.line === cur.line && r.pageIndex === cur.pageIndex));
      if (dir > 0) target = recs[k + 1] || (byPara.get(`${f.list}#${f.para + 1}`) || [])[0] || null;
      else target = recs[k - 1] || (() => { const r = byPara.get(`${f.list}#${f.para - 1}`) || []; return r[r.length - 1]; })() || null;
    }
    if (cur.vert && !inBody) { // a cell or text box of 세로쓰기: past its last column comes what lies left (before: right) of the cell
      let pos = target && this.posInLine(target, 0, target.vert.Y + gx);
      const cell = !target && cells.get(f.list)?.find(c => c.pageIndex === cur.pageIndex);
      if (cell) { // the cell that lies there, if one does
        const x = dir > 0 ? cell.x - 150 : cell.x + cell.w + 150;
        const y = caretRect(this.layout, f).y;
        const next = flatten(this.layout.pages[cur.pageIndex], this.env).find(c => c.k === 'cell' && c.list !== f.list && x >= c.x && x <= c.x + c.w && y >= c.y && y <= c.y + c.h);
        const theirs = next ? (indexLines(this.layout).all.filter(r => r.list === next.list && r.pageIndex === cur.pageIndex)) : [];
        if (theirs.length) {
          pos = this.posInLine(theirs.reduce((m, r) => (distance(r, x, y) < distance(m, x, y) ? r : m)), x, y);
          this.goalX = null;
        }
      }
      this.move(pos || (dir > 0 ? this.lastPos(f.list) : this.firstPos(f.list)), extend);
      return;
    }
    if (!target) {
      const at = along(cur);
      let threshold = dir > 0 ? at.y + 1 : at.y - 1;
      const cell = cells.get(f.list)?.find(c => c.pageIndex === cur.pageIndex);
      if (cell) threshold = dir > 0 ? cell.y + cell.h - 1 : cell.y + 1;
      const ord = r => (r.zone === 'body' ? r.cser : r.pageIndex);
      const co = ord(cur);
      let bestKey = null;
      const cands = [];
      for (const r of all) {
        if (r.zone !== cur.zone || (cur.vert && !r.vert)) continue; // (세로쓰기: tables in the text are passed)
        const v = cur.vert ? r.vert : r;
        // reading order: columns follow each other, then the next page
        const ro = ord(r);
        const after = ro > co || (ro === co && v.y > threshold);
        const before = ro < co || (ro === co && v.y + (r.vert && !cur.vert ? r.bh : r.line.height) < threshold + (cell ? 0 : 1) && v.y < at.y);
        if (dir > 0 ? !after : !before) continue;
        const key = ro * 1e7 + v.y;
        if (bestKey === null || (dir > 0 ? key < bestKey - 1 : key > bestKey + 1)) {
          bestKey = key;
          cands.length = 0;
          cands.push(r);
        } else if (Math.abs(key - bestKey) <= 1) {
          cands.push(r);
        }
      }
      let bestD = Infinity;
      for (const r of cands) {
        const v = cur.vert ? r.vert : r;
        const d = gx < v.cx0 ? v.cx0 - gx : gx > v.cx1 ? gx - v.cx1 : 0;
        if (d < bestD) { bestD = d; target = r; }
      }
    }
    if (!target) {
      const edge = dir > 0 ? this.lastPos(f.list) : this.firstPos(f.list);
      this.move(edge, extend);
      return;
    }
    // from one linked box to the next the caret keeps its place within the box
    if (target.chain && cur.chain && target.chain !== cur.chain && !cur.vert) this.goalX = gx += target.cx0 - cur.cx0;
    // (a vertical column reached from horizontal text is entered at its top)
    this.move(target.vert ? this.posInLine(target, 0, target.vert.Y + (cur.vert ? gx : 0)) : this.posInLine(target, gx), extend);
  }

  lineEdge(dir, extend) {
    const f = this.sel.focus;
    const cur = lineFor(this.layout, f);
    if (!cur) return;
    const p = this.para(f);
    let pos;
    if (dir < 0) pos = { list: f.list, para: f.para, off: M.canonical(p, cur.line.start) };
    else {
      const last = cur.line.boxes[cur.line.boxes.length - 1];
      if (last && last.type === 'br') pos = { list: f.list, para: f.para, off: last.off };
      else pos = { list: f.list, para: f.para, off: cur.line.end, stick: cur.line.last ? undefined : 'end' };
    }
    this.goalX = null;
    this.move(pos, extend);
  }

  docEdge(dir, extend) {
    const f = this.sel.focus;
    this.goalX = null;
    this.move(dir < 0 ? this.firstPos(f.list) : this.lastPos(f.list), extend);
  }

  pageMove(dir, extend) {
    const box = caretRect(this.layout, this.sel.focus);
    if (!box) return;
    const view = this.split?.view() || { scroller: this.scroller, scale: this.scale() }; // (the focused pane of 창 나누기)
    const step = view.scroller.clientHeight / view.scale * 0.9;
    let pageIndex = box.pageIndex;
    let y = box.y + dir * step;
    const pages = this.layout.pages;
    while (y < 0 && pageIndex > 0) { pageIndex -= 1; y += pages[pageIndex].height; }
    while (y > pages[pageIndex].height && pageIndex < pages.length - 1) { y -= pages[pageIndex].height; pageIndex += 1; }
    const pos = this.hitPage(pageIndex, this.goalX ?? box.x, Math.max(Math.min(y, pages[pageIndex].height), 0), box.rec.zone);
    if (pos) {
      this.move(this.clampZone(pos), extend);
      view.scroller.scrollTop += dir * view.scroller.clientHeight * 0.9;
    }
  }

  clampZone(pos) {
    return pos;
  }

  selectAll() {
    const list = this.sel.focus.list;
    this.setSel(this.firstPos(list), this.lastPos(list));
  }

  selectWord(pos) {
    const p = this.para(pos);
    const text = flatText(p);
    let a = pos.off;
    let b = pos.off;
    const kind = ch => (wordChar(ch) ? 1 : ch === ' ' ? 2 : 3);
    const k = kind(text[pos.off] ?? text[pos.off - 1] ?? ' ');
    while (a > 0 && kind(text[a - 1]) === k) a--;
    while (b < text.length && kind(text[b]) === k) b++;
    this.setSel({ ...pos, off: M.canonical(p, a), stick: undefined }, { ...pos, off: b, stick: undefined });
  }

  selectParagraph(pos) {
    const p = this.para(pos);
    this.setSel({ list: pos.list, para: pos.para, off: M.canonical(p, 0) }, { list: pos.list, para: pos.para, off: M.paraLen(p) });
  }

  // --------------------------------------------------------------- edits --

  // The document with the selection removed, and the caret.
  withoutSelection(typing = true) {
    if (M.collapsed(this.sel)) {
      const f = this.strip(this.sel.focus);
      return { doc: typing ? M.touchFields(this.doc, f, f) : this.doc, pos: f };
    }
    const [s, e] = M.orderedSel(this.sel);
    const r = M.deleteRange(M.touchFields(this.doc, this.strip(s), this.strip(e)), this.strip(s), this.strip(e));
    const p = M.paraAt(r.doc, r.pos);
    return { doc: r.doc, pos: { ...r.pos, off: M.canonical(p, r.pos.off) } };
  }

  strip(pos) {
    return { list: pos.list, para: pos.para, off: pos.off };
  }

  caretAt(pos) {
    const p = M.paraAt(this.doc, pos);
    return { anchor: pos, focus: pos, p };
  }

  insertInline(text, { merge = 'type' } = {}) {
    if (!text) return;
    this.expandUntouched();
    const { doc, pos } = this.withoutSelection();
    const cs = this.typingShape(doc, pos);
    const r = M.insertChunks(doc, pos, [[{ t: text, cs }]]);
    this.commit(r.doc, { anchor: r.pos, focus: r.pos }, { merge: M.collapsed(this.sel) ? merge : null });
  }

  insertText(text) {
    this.expandUntouched();
    const lines = text.replace(/\r\n?/g, '\n').split('\n');
    if (lines.length === 1) {
      this.insertInline(lines[0], { merge: null });
      return;
    }
    const { doc, pos } = this.withoutSelection();
    const cs = this.typingShape(doc, pos);
    const r = M.insertChunks(doc, pos, lines.map(l => (l ? [{ t: l, cs }] : [])));
    this.commit(r.doc, { anchor: r.pos, focus: r.pos });
  }

  splitParagraph({ pageBreak = false } = {}) {
    const { doc, pos } = this.withoutSelection(false);
    const paras = M.paragraphsOf(doc, pos.list);
    const p = paras[pos.para];
    const first = M.canonical(p, 0);
    let next;
    let caret;
    const leading = M.sliceItems(p.items, 0, pos.off);
    if (pos.off <= first && !leading.length && !pageBreak) {
      // at the very start: a new empty paragraph before, the original stays as it is
      next = [...paras.slice(0, pos.para), M.blankPara(p), ...paras.slice(pos.para)];
      caret = { list: pos.list, para: pos.para + 1, off: pos.off };
    } else {
      const [a, b] = M.splitPara(p, pos.off);
      const second = pageBreak ? { ...b, pageBreak: true } : b;
      next = [...paras.slice(0, pos.para), a, second, ...paras.slice(pos.para + 1)];
      caret = { list: pos.list, para: pos.para + 1, off: M.canonical(second, 0) };
    }
    this.commit(M.withList(doc, pos.list, next), { anchor: caret, focus: caret });
  }

  backspace(word = false) {
    this.expandUntouched();
    if (!M.collapsed(this.sel)) {
      const r = this.withoutSelection();
      this.commit(r.doc, { anchor: r.pos, focus: r.pos });
      return;
    }
    const f = this.strip(this.sel.focus);
    const paras = M.paragraphsOf(this.doc, f.list);
    const p = paras[f.para];
    let prev = M.prevOffset(p, f.off);
    if (prev !== null && word) {
      const text = flatText(p);
      let o = f.off;
      while (o > 0 && !wordChar(text[o - 1])) o--;
      while (o > 0 && wordChar(text[o - 1])) o--;
      prev = M.canonical(p, o) < f.off ? M.canonical(p, o) : prev;
    }
    if (prev !== null) {
      prev = M.stopAtFields(p, prev, f.off, 'back');
      if (prev === null) return;
      const np = M.replaceInPara(p, prev, f.off);
      const pos = { ...f, off: M.canonical(np, prev) };
      this.commit(M.withPara(this.doc, f.list, f.para, np), { anchor: pos, focus: pos }, { merge: 'delete' });
      return;
    }
    if (f.para === 0) return;
    const before = paras[f.para - 1];
    const joined = M.joinParas(before, p);
    const next = [...paras.slice(0, f.para - 1), joined, ...paras.slice(f.para + 1)];
    const pos = { list: f.list, para: f.para - 1, off: M.paraLen(before) };
    const doc = M.withList(this.doc, f.list, next);
    pos.off = M.canonical(joined, pos.off);
    this.commit(doc, { anchor: pos, focus: pos });
  }

  deleteForward(word = false) {
    this.expandUntouched();
    if (!M.collapsed(this.sel)) {
      const r = this.withoutSelection();
      this.commit(r.doc, { anchor: r.pos, focus: r.pos });
      return;
    }
    const f = this.strip(this.sel.focus);
    const paras = M.paragraphsOf(this.doc, f.list);
    const p = paras[f.para];
    let next = M.nextOffset(p, f.off);
    // nothing but the marks of tracked changes after the caret: this is the end of the paragraph
    if (next !== null && M.sliceItems(p.items, f.off, next).every(isMark)) next = null;
    if (next !== null && word) {
      const text = flatText(p);
      let o = f.off;
      while (o < text.length && !wordChar(text[o])) o++;
      while (o < text.length && wordChar(text[o])) o++;
      next = Math.max(next, o);
    }
    if (next !== null) {
      next = M.stopAtFields(p, f.off, next, 'forward');
      if (next === null) return;
      const np = M.replaceInPara(p, f.off, next);
      const pos = { ...f, off: M.canonical(np, f.off) };
      this.commit(M.withPara(this.doc, f.list, f.para, np), { anchor: pos, focus: pos }, { merge: 'delete' });
      return;
    }
    if (f.para + 1 >= paras.length) return;
    const joined = M.joinParas(p, paras[f.para + 1]);
    const list = [...paras.slice(0, f.para), joined, ...paras.slice(f.para + 2)];
    this.commit(M.withList(this.doc, f.list, list), { anchor: f, focus: f });
  }

  nextCell(dir) {
    const f = this.sel.focus;
    const info = M.indexOf(this.doc).lists.get(f.list);
    const parent = info?.parent;
    if (!parent) return false;
    const owner = M.paragraphsOf(this.doc, parent.list)[parent.para].items[parent.item];
    if (owner.kind !== 'table') return false;
    if (owner.lists[parent.k]?.caption) return false;
    const order = owner.lists.map((c, k) => ({ c, k })).filter(o => !o.c.caption).sort((a, b) => a.c.row - b.c.row || a.c.col - b.c.col);
    const at = order.findIndex(o => o.k === parent.k);
    const to = order[at + dir];
    if (!to) return true;
    // the caret goes to the start of the cell; nothing is selected, so typing never replaces the cell
    const pos = this.firstPos(`${owner.c}:${to.k}`);
    this.setSel(pos, pos);
    return true;
  }

  // ---------------------------------------------------------- formatting --
  //
  // Shapes are never changed: formatting picks an equal existing shape or
  // appends a derived one ({...base, ...changes, base}). The tables only grow
  // and are shared by every version of the document, so undo keeps working
  // and ids keep their meaning; the server adds the new entries on saving.

  shapeIndex(table) {
    let idx = this.shapeIndexes?.get(table);
    if (!idx) {
      idx = { map: new Map(), n: 0 };
      (this.shapeIndexes ||= new WeakMap()).set(table, idx);
    }
    for (; idx.n < table.length; idx.n++) {
      const sh = table[idx.n];
      if (sh.gap) continue;
      const key = shapeKey(sh);
      if (!idx.map.has(key)) idx.map.set(key, idx.n);
    }
    return idx.map;
  }

  derive(table, baseId, changes) {
    const base = table[baseId] && !table[baseId].gap ? table[baseId] : null;
    if (!base) return baseId;
    const want = { ...base, ...changes };
    delete want.base;
    const key = shapeKey(want);
    if (key === shapeKey(base)) return baseId;
    const found = this.shapeIndex(table).get(key);
    if (found !== undefined) return found;
    const id = table.length;
    table.push({ ...want, id, base: baseId });
    return id;
  }

  // Character shape for text typed at `pos` (a format chosen with nothing selected wins).
  typingShape(doc, pos) {
    const pd = this.pending;
    if (pd && pd.doc === doc && pd.pos.list === pos.list && pd.pos.para === pos.para && pd.pos.off === pos.off) return pd.cs;
    const inField = M.emptyFieldShape(M.paraAt(doc, pos), pos.off);
    if (inField !== null) return inField;
    const afterLink = this.linkOutsideShape(doc, pos); // text after a hyperlink is not a link
    if (afterLink !== null) return afterLink;
    return M.shapeAt(M.paraAt(doc, pos), pos.off);
  }

  // The character shape the toolbar shows: the pending one, or the first selected character's.
  currentCharShape() {
    if (M.collapsed(this.sel)) return this.typingShape(this.doc, this.strip(this.sel.focus));
    const [s, e] = M.orderedSel(this.sel);
    const paras = M.paragraphsOf(this.doc, s.list);
    for (let pi = s.para; pi <= e.para; pi++) {
      const p = paras[pi];
      let pos = 0;
      for (const it of p.items) {
        const n = M.itemLen(it);
        if ('t' in it && pos + n > (pi === s.para ? s.off : 0) && (pi < e.para || pos < e.off)) return it.cs;
        pos += n;
      }
    }
    return M.shapeAt(paras[s.para], s.off);
  }

  // Apply fn(shape) → changes (or null) to the selected characters, or to what
  // is typed next when nothing is selected.
  formatChars(fn) {
    const table = this.doc.charShapes;
    const memo = new Map();
    const conv = cs => {
      if (!memo.has(cs)) {
        const changes = fn(this.env.cs(cs));
        memo.set(cs, changes ? this.derive(table, cs, changes) : cs);
      }
      return memo.get(cs);
    };
    if (!this.cellSel && M.collapsed(this.sel)) {
      const pos = this.strip(this.sel.focus);
      this.pending = { doc: this.doc, pos, cs: conv(this.typingShape(this.doc, pos)) };
      this.onChange(this);
      return;
    }
    let doc = this.doc;
    for (const { s, e } of this.formatTargets()) doc = this.formatCharsIn(doc, s, e, conv);
    if (doc !== this.doc) this.commitKeepBlock(doc);
  }

  // `doc` with the characters from s to e (one list) converted by conv(shape id).
  formatCharsIn(doc, s, e, conv) {
    const paras = M.paragraphsOf(doc, s.list).slice();
    let changed = false;
    for (let pi = s.para; pi <= e.para; pi++) {
      const p = paras[pi];
      const len = M.paraLen(p);
      const a = pi === s.para ? s.off : 0;
      const b = pi === e.para ? e.off : len;
      const items = [];
      let pos = 0;
      for (const it of p.items) {
        const n = M.itemLen(it);
        const st = pos;
        pos += n;
        const lo = Math.max(a, st);
        const hi = Math.min(b, pos);
        if (hi <= lo) { items.push(it); continue; }
        if ('t' in it) {
          if (lo > st) items.push({ t: it.t.slice(0, lo - st), cs: it.cs });
          items.push({ t: it.t.slice(lo - st, hi - st), cs: conv(it.cs) });
          if (hi < pos) items.push({ t: it.t.slice(hi - st), cs: it.cs });
        } else if (!M.zeroWidth(it)) {
          items.push({ ...it, cs: conv(it.cs) });
        } else {
          items.push(it);
        }
      }
      // the paragraph mark takes the format when the selection runs past it
      const whole = pi < e.para || (a === 0 && b === len && len > 0);
      const np = { ...p, items: M.mergeItems(items), ecs: whole ? conv(p.ecs) : p.ecs };
      if (np.ecs !== p.ecs || np.items.length !== p.items.length || np.items.some((it, i) => it.cs !== p.items[i].cs)) {
        paras[pi] = np;
        changed = true;
      }
    }
    return changed ? M.withList(doc, s.list, paras) : doc;
  }

  toggleChar(field) {
    const cur = this.env.cs(this.currentCharShape());
    if (field === 'underline') {
      const on = cur.underline === 'NONE';
      this.formatChars(() => ({ underline: on ? 'BOTTOM' : 'NONE' }));
      return;
    }
    const on = !cur[field];
    const extra = field === 'sup' && on ? { sub: false } : field === 'sub' && on ? { sup: false } : {};
    this.formatChars(() => ({ [field]: on, ...extra }));
  }

  setChar(changes) {
    this.formatChars(() => changes);
  }

  // Font size up/down by `delta` points, each character from its own size.
  stepSize(delta) {
    this.formatChars(sh => ({ size: Math.min(409600, Math.max(100, Math.round(sh.size + delta * 100))) }));
  }

  selectedParas() {
    const [s, e] = M.orderedSel(this.sel);
    return { list: s.list, from: s.para, to: e.para };
  }

  formatParas(fn) {
    const table = this.doc.paraShapes;
    const memo = new Map();
    let doc = this.doc;
    for (const { s, e } of this.formatTargets()) doc = this.formatParasIn(doc, s.list, s.para, e.para, memo, fn, table);
    if (doc !== this.doc) this.commitKeepBlock(doc);
  }

  formatParasIn(doc, list, from, to, memo, fn, table) {
    const paras = M.paragraphsOf(doc, list).slice();
    let changed = false;
    for (let pi = from; pi <= to; pi++) {
      const p = paras[pi];
      if (!memo.has(p.ps)) {
        const changes = fn(this.env.ps(p.ps));
        memo.set(p.ps, changes ? this.derive(table, p.ps, changes) : p.ps);
      }
      const ps = memo.get(p.ps);
      if (ps !== p.ps) {
        paras[pi] = { ...p, ps };
        changed = true;
      }
    }
    return changed ? M.withList(doc, list, paras) : doc;
  }

  setPara(changes) {
    this.formatParas(() => changes);
  }

  // A paragraph style sets the paragraph shape and the shape of all its text;
  // a character style sets the shape of the selected text.
  applyStyle(id) {
    const st = (this.doc.styles || []).find(x => x.id === id);
    if (!st) return;
    const csOk = this.doc.charShapes[st.charShape] && !this.doc.charShapes[st.charShape].gap;
    if (st.type === 'CHAR') {
      if (csOk) this.formatCharsTo(st.charShape);
      return;
    }
    const { list, from, to } = this.selectedParas();
    const paras = M.paragraphsOf(this.doc, list).slice();
    for (let pi = from; pi <= to; pi++) {
      const p = paras[pi];
      const items = csOk ? p.items.map(it => (M.zeroWidth(it) ? it : { ...it, cs: st.charShape })) : p.items;
      paras[pi] = { ...p, st: st.id, ps: this.doc.paraShapes[st.paraShape] ? st.paraShape : p.ps,
        items: M.mergeItems(items), ecs: csOk ? st.charShape : p.ecs };
    }
    this.commit(M.withList(this.doc, list, paras), this.sel);
  }

  formatCharsTo(cs) {
    // a character style: every selected character takes the style's shape
    const [s, e] = M.orderedSel(this.sel);
    if (M.collapsed(this.sel)) {
      this.pending = { doc: this.doc, pos: this.strip(this.sel.focus), cs };
      this.onChange(this);
      return;
    }
    const paras = M.paragraphsOf(this.doc, s.list).slice();
    for (let pi = s.para; pi <= e.para; pi++) {
      const p = paras[pi];
      const a = pi === s.para ? s.off : 0;
      const b = pi === e.para ? e.off : M.paraLen(p);
      const mid = M.sliceItems(p.items, a, b).map(it => (M.zeroWidth(it) ? it : { ...it, cs }));
      paras[pi] = { ...p, items: M.mergeItems([...M.sliceItems(p.items, 0, a), ...mid, ...M.sliceItems(p.items, b, M.paraLen(p))]) };
    }
    this.commit(M.withList(this.doc, s.list, paras), this.sel);
  }

  // ----------------------------------------------------------- clipboard --

  selectedFragment() {
    const [s, e] = M.orderedSel(this.sel);
    const paras = M.paragraphsOf(this.doc, s.list);
    const chunks = [];
    const shapes = [];
    let text = '';
    for (let pi = s.para; pi <= e.para; pi++) {
      const p = paras[pi];
      const a = pi === s.para ? s.off : 0;
      const b = pi === e.para ? e.off : M.paraLen(p);
      // (text a tracked change has deleted is not part of what is copied)
      const items = M.sliceItems(finalItems(p), a - deletedBefore(p, a), b - deletedBefore(p, b))
        .filter(it => 't' in it || (!M.STICKY.has(it.kind) && !isMark(it)));
      chunks.push(items);
      shapes.push({ ps: p.ps, st: p.st });
      text += items.map(it => ('t' in it ? it.t : '')).join('').replace(/\n/g, '\n');
      if (pi < e.para) text += '\n';
    }
    return { chunks, shapes, text };
  }

  onCopy(e, cut = false) {
    if (this.readOnly && (cut || this.noCopy)) { e.preventDefault(); return; }
    if (M.collapsed(this.sel)) return;
    e.preventDefault();
    const frag = this.selectedFragment();
    frag.chunks = unlinkedCopies(this.doc, frag.chunks, cut);
    e.clipboardData.setData('text/plain', frag.text);
    const clip = this.storeClip ? newClipName() : null;
    const raw = JSON.stringify({ doc: this.docId, origin: this.origin ?? null, cut, clip, shapes: this.doc.charShapes.length,
      chunks: frag.chunks, paraShapes: frag.shapes });
    // kept by the server too, for a paste into another document (app/clip.py)
    if (clip) this.storeClip(clip, clipParagraphs(frag.chunks, frag.shapes));
    e.clipboardData.setData(MIME, raw);
    this.lastCopy = { text: frag.text, raw }; // 골라 붙이기 (js/editconv.js) when the system clipboard cannot be read
    if (cut) {
      const r = this.withoutSelection();
      this.commit(r.doc, { anchor: r.pos, focus: r.pos });
    }
  }

  onPaste(e) {
    e.preventDefault();
    if (this.readOnly) return;
    this.expandUntouched();
    const image = [...(e.clipboardData.files || [])].find(f => f.type.startsWith('image/'));
    if (image && !e.clipboardData.getData(MIME) && !e.clipboardData.getData('text/plain') && this.onPasteImage) {
      this.onPasteImage(image);
      return;
    }
    this.pasteSource({ html: e.clipboardData.getData('text/html'), text: e.clipboardData.getData('text/plain'),
      raw: e.clipboardData.getData(MIME) }, 'keep'); // js/editconv.js
  }

  // -------------------------------------------------------------- events --

  bind() {
    const inp = this.input;
    inp.addEventListener('keydown', e => this.onKeyDown(e));
    inp.addEventListener('beforeinput', e => this.onBeforeInput(e));
    inp.addEventListener('input', () => {
      if (!this.comp && !this.composing) inp.value = '';
    });
    inp.addEventListener('compositionstart', () => this.compositionStart());
    inp.addEventListener('compositionupdate', e => this.compositionUpdate(e.data || ''));
    inp.addEventListener('compositionend', e => this.compositionEnd(e.data || ''));
    // WebKit (Safari, WKWebView) enables the Copy / Cut menu items and Cmd+C / Cmd+X only when the focused text field has
    // a selection of its own; ours is an empty hidden field, the document selection is drawn by the editor. Cancelling
    // `beforecopy` / `beforecut` is WebKit's way to say "the page handles copy itself" (Editor::canDHTMLCopy), so the
    // commands stay enabled while the document has a range selected. Chrome ignores it.
    inp.addEventListener('beforecopy', e => { if (!M.collapsed(this.sel)) e.preventDefault(); });
    inp.addEventListener('beforecut', e => { if (!M.collapsed(this.sel) && !this.readOnly) e.preventDefault(); });
    inp.addEventListener('copy', e => this.onCopy(e));
    inp.addEventListener('cut', e => this.onCopy(e, true));
    inp.addEventListener('paste', e => this.onPaste(e));
    inp.addEventListener('focus', () => this.pagesEl.classList.add('focused'));
    inp.addEventListener('blur', () => this.pagesEl.classList.remove('focused'));
    this.pagesEl.addEventListener('mousedown', e => this.onMouseDown(e));
    this.onMove = e => this.onMouseMove(e);
    this.onUp = () => {
      this.dragging = false;
      window.removeEventListener('mousemove', this.onMove);
      window.removeEventListener('mouseup', this.onUp);
    };
  }

  focus() {
    this.input.focus({ preventScroll: true });
  }

  onMouseDown(e) {
    if (this.linkPick) { this.focus(); this.linkClick(e); return; }
    if (e.button !== 0) return;
    const pos = this.hit(e.clientX, e.clientY);
    e.preventDefault();
    this.focus();
    if (this.pictureMouseDown(e)) return;
    if (!pos) return;
    if (e.detail === 2) {
      this.selectWord(pos);
      return;
    }
    if (e.detail >= 3) {
      this.selectParagraph(pos);
      return;
    }
    if (e.shiftKey) this.extendTo(pos);
    else this.setSel(pos, pos);
    this.dragging = true;
    window.addEventListener('mousemove', this.onMove);
    window.addEventListener('mouseup', this.onUp);
  }

  onMouseMove(e) {
    if (!this.dragging) return;
    const pos = this.hit(e.clientX, e.clientY);
    if (pos) this.extendTo(pos);
  }

  // Read-only documents (배포용 문서): navigation, selection, find and save requests pass; everything else is blocked.
  readOnlyKey(e) {
    const k = e.key;
    const mod = isMac ? e.metaKey : e.ctrlKey;
    if (/^(Arrow|Page|Home$|End$|Shift$|Control$|Meta$|Alt$|Escape$|F\d)/.test(k)) return false;
    if (mod && ['a', 'c', 'f', 's', 'p', 'g', 'h'].includes(k.toLowerCase())) {
      if (k.toLowerCase() === 'c' && this.noCopy) e.preventDefault();
      return false;
    }
    e.preventDefault();
    return true;
  }

  onKeyDown(e) {
    if (this.readOnly && this.readOnlyKey(e)) return;
    if (this.trackKey?.(e)) return;
    if (this.marksKey(e)) return;
    if (this.furnitureKey(e)) return;
    if (this.linkKey?.(e)) return;
    if (this.objectKey(e)) return;
    if (e.isComposing || e.keyCode === 229) return;
    const mod = isMac ? e.metaKey : e.ctrlKey;
    const wordMod = isMac ? e.altKey : e.ctrlKey;
    const k = e.key;
    if (this.tableKey(e)) return;
    if (mod && e.shiftKey && !e.altKey) {
      const align = { l: 'LEFT', c: 'CENTER', r: 'RIGHT', m: 'JUSTIFY', j: 'JUSTIFY', t: 'DISTRIBUTE' }[k.toLowerCase()];
      if (align) { e.preventDefault(); this.setPara({ align }); return; }
    }
    if (mod && !e.shiftKey && !e.altKey) {
      const toggle = { b: 'bold', i: 'italic', u: 'underline' }[k.toLowerCase()];
      if (toggle) { e.preventDefault(); this.toggleChar(toggle); return; }
      if (k === ']' || k === '[') { e.preventDefault(); this.stepSize(k === ']' ? 1 : -1); return; }
    }
    if (e.altKey && e.shiftKey && !mod && (e.code === 'KeyE' || e.code === 'KeyR')) {
      // 한글: Alt+Shift+E / R make the text bigger / smaller
      e.preventDefault();
      this.stepSize(e.code === 'KeyE' ? 1 : -1);
      return;
    }
    if (mod && !e.altKey) {
      switch (k.toLowerCase()) {
        case 'z': e.preventDefault(); if (e.shiftKey) this.redo(); else this.undo(); return;
        case 'y': e.preventDefault(); this.redo(); return;
        case 'a': e.preventDefault(); this.selectAll(); return;
        case 's': e.preventDefault(); this.onSaveRequest(e.shiftKey); return;
        case 'enter': e.preventDefault(); this.splitParagraph({ pageBreak: true }); return;
        default: break;
      }
    }
    const ext = e.shiftKey;
    // 세로쓰기: the arrows follow what is seen (down: the next character, left: the next line)
    const turned = k.startsWith('Arrow') && lineFor(this.layout, this.sel.focus)?.vert;
    switch (turned ? VERTICAL_ARROWS[k] : k) {
      case 'ArrowLeft':
        e.preventDefault();
        if (isMac && e.metaKey) this.lineEdge(-1, ext);
        else this.horizontal(-1, ext, wordMod);
        return;
      case 'ArrowRight':
        e.preventDefault();
        if (isMac && e.metaKey) this.lineEdge(1, ext);
        else this.horizontal(1, ext, wordMod);
        return;
      case 'ArrowUp':
        e.preventDefault();
        if (isMac && e.metaKey) this.docEdge(-1, ext);
        else this.vertical(-1, ext);
        return;
      case 'ArrowDown':
        e.preventDefault();
        if (isMac && e.metaKey) this.docEdge(1, ext);
        else this.vertical(1, ext);
        return;
      case 'Home': e.preventDefault(); if (e.ctrlKey || e.metaKey) this.docEdge(-1, ext); else this.lineEdge(-1, ext); return;
      case 'End': e.preventDefault(); if (e.ctrlKey || e.metaKey) this.docEdge(1, ext); else this.lineEdge(1, ext); return;
      case 'PageUp': e.preventDefault(); this.pageMove(-1, ext); return;
      case 'PageDown': e.preventDefault(); this.pageMove(1, ext); return;
      case 'Backspace': e.preventDefault(); this.backspace(wordMod); return;
      case 'Delete': e.preventDefault(); this.trackDir = 'fwd'; this.deleteForward(wordMod); this.trackDir = null; return;
      case 'Enter':
        e.preventDefault();
        if (e.shiftKey) this.insertInline('\n', { merge: null });
        else this.splitParagraph();
        return;
      case 'Tab':
        e.preventDefault();
        if (!this.nextCell(e.shiftKey ? -1 : 1)) this.insertInline('\t', { merge: null });
        return;
      case 'Escape':
        if (!M.collapsed(this.sel)) { e.preventDefault(); this.setSel(this.sel.focus); }
        return;
      default:
        break;
    }
  }

  onBeforeInput(e) {
    if (this.readOnly) { e.preventDefault(); return; }
    if (this.composing || e.isComposing) return;
    switch (e.inputType) {
      case 'insertText':
      case 'insertReplacementText': {
        e.preventDefault();
        const text = e.data ?? e.dataTransfer?.getData('text/plain') ?? '';
        if (text) this.insertInline(text);
        break;
      }
      case 'insertLineBreak': e.preventDefault(); this.insertInline('\n', { merge: null }); break;
      case 'insertParagraph': e.preventDefault(); this.splitParagraph(); break;
      case 'deleteContentBackward': e.preventDefault(); this.backspace(); break;
      case 'deleteContentForward': e.preventDefault(); this.trackDir = 'fwd'; this.deleteForward(); this.trackDir = null; break;
      case 'insertFromPaste': case 'insertFromDrop': case 'deleteByCut': break;
      default: e.preventDefault(); break;
    }
  }

  compositionStart() {
    this.composing = true;
    this.expandUntouched();
    this.compBase = { doc: this.doc, sel: this.sel };
    if (!M.collapsed(this.sel)) {
      // the selection is replaced for display only; compositionEnd puts the original back and
      // inserts the text, so replacing a selection (or an untouched field) is one undo step
      const r = this.withoutSelection();
      this.compBase = { doc: r.doc, sel: { anchor: r.pos, focus: r.pos }, orig: { doc: this.doc, sel: this.sel } };
    }
    this.comp = null;
  }

  compositionUpdate(text) {
    if (!this.compBase) this.compositionStart();
    const base = this.compBase;
    const pos = this.strip(base.sel.focus);
    if (text) {
      const cs = this.typingShape(base.doc, pos);
      const r = M.insertChunks(base.doc, pos, [[{ t: text, cs }]]);
      this.doc = r.doc;
      this.sel = { anchor: r.pos, focus: r.pos };
      this.comp = { pos, len: text.length };
    } else {
      this.doc = base.doc;
      this.sel = base.sel;
      this.comp = null;
    }
    this.update();
  }

  compositionEnd(text) {
    this.composing = false;
    const base = this.compBase;
    this.compBase = null;
    this.comp = null;
    if (base) {
      this.doc = base.orig ? base.orig.doc : base.doc;
      this.sel = base.orig ? base.orig.sel : base.sel;
    }
    if (text) this.insertInline(text);
    else this.update();
    setTimeout(() => { if (!this.composing) this.input.value = ''; }, 0);
  }

  // ------------------------------------------------- click-here fields --

  // A caret that moves into an untouched click-here field (from outside it) selects the whole
  // guide text, so typing replaces it. Returns [anchor, focus] or null.
  untouchedSelection(pos, prev) {
    const info = M.indexOf(this.doc).lists.get(pos.list);
    const p = info && info.paragraphs[pos.para];
    if (!p) return null;
    const span = M.untouchedFieldAt(p, pos.off);
    if (!span || span.from === span.to) return null;
    if (prev && prev.anchor.list === pos.list && prev.focus.list === pos.list &&
        prev.anchor.para === pos.para && prev.focus.para === pos.para) {
      const lo = Math.min(prev.anchor.off, prev.focus.off);
      const hi = Math.max(prev.anchor.off, prev.focus.off);
      if (lo >= span.from && hi <= span.to) return null; // already inside this field
    }
    return [{ list: pos.list, para: pos.para, off: span.from }, { list: pos.list, para: pos.para, off: span.to }];
  }

  // Before an edit: a caret inside an untouched field selects its guide text first.
  expandUntouched() {
    if (!M.collapsed(this.sel)) return;
    const r = this.untouchedSelection(this.strip(this.sel.focus), null);
    if (r) this.sel = { anchor: r[0], focus: r[1] };
  }

  // --------------------------------------------------------------- status --

  // The line record the caret is in (js/linkbox.js asks which linked box shows it).
  caretBoxRecord() {
    return lineFor(this.layout, this.sel.focus);
  }

  // {k, n, over} when the caret is in a chain of linked text boxes: the box that shows it, how many there are, and
  // whether the last one holds more than fits.
  linkStatus(rec = this.caretBoxRecord()) {
    const c = rec?.chain && this.env.chains.byCtrl.get(rec.chain);
    return c ? { k: c.k + 1, n: c.chain.length, over: chainFlow(this.env, c.chain).over } : null;
  }

  status() {
    const f = this.sel.focus;
    const box = caretRect(this.layout, f);
    const p = this.para(f);
    const cs = this.env.cs(M.shapeAt(p, f.off));
    const lineNo = box ? (indexLines(this.layout).byPara.get(`${f.list}#${f.para}`) || []).indexOf(box.rec) + 1 : 0;
    return {
      page: box ? box.pageIndex + 1 : 1,
      pages: this.layout.pages.length,
      section: (M.indexOf(this.doc).lists.get(f.list)?.sec ?? 0) + 1,
      para: f.para + 1,
      line: lineNo,
      col: f.off + 1,
      face: cs.faces[0],
      size: cs.size / 100,
      zone: box?.rec.zone || 'body',
      charShape: this.env.cs(this.currentCharShape()),
      paraShape: this.env.ps(p.ps),
      style: p.st,
      link: this.linkStatus(box?.rec),
    };
  }
}

installTableEditing(Editor);
installPictures(Editor);
installObjects(Editor);
installObjects2(Editor);
installDraw3(Editor);
installArrange(Editor);
installDrawlib(Editor);
installPageOps(Editor);
installFurniture(Editor);
installEquations(Editor);
installForms(Editor);
installCharts(Editor);
installVideo(Editor);
installObjectFiles(Editor);
installMarks(Editor);
installMemo(Editor);
installTextObj(Editor);
installBoilerplate(Editor);
installEditConv(Editor);
installDropCap(Editor);
installLinkBox(Editor);
installAutoCorrect(Editor);
installTableProps(Editor);
installTextDir(Editor);
installTableStyle(Editor); // uses charts (installCharts) and the table methods
installTables2(Editor); // after the others: it wraps tableKey and furnitureKey
installTrack(Editor);
installMerge(Editor);
installDocFields(Editor); // computed fields (js/docfields.js): wraps update() and load(), so after the others
installXref(Editor);
installIndexing(Editor);
installNoteShapes(Editor);
installLineNumbers(Editor);
installManuscript(Editor);
installMasterPages(Editor); // after furniture and pagesetup: it guards some of their methods
