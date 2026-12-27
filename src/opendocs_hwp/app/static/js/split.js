// 창 나누기: the same document in two panes, each with its own scroll position and zoom.
//
// The second pane is a second VIEW of the one editor, not a second editor:
//  - the layout is shared (`editor.layout` is laid out once, for every edit); the pane only makes its own page elements and
//    draws the pages that are near its window (an IntersectionObserver on its own scroller), from the same layout items;
//  - the model, undo stack, selection and find state are the editor's: typing in either pane edits the one document, and the
//    other pane follows at once (`paintSelection` is wrapped: every edit and every caret move ends there);
//  - the caret is in the focused pane: the IME textarea moves into the pane that was clicked last; that pane scrolls to
//    the caret, the other one stays where it is.
// What the second pane does not have (it is a view of the layout, the editor's DOM tools bind to the first pane's elements):
// picture/shape handles and dragging, table resize guides, the right-button menu and the memo pane. Moving the caret,
// selecting (mouse, keys), typing, IME input, undo/redo, find, formatting and the commands work in both panes.

import * as M from './model.js';
import { pageKey, caretRect } from './layout.js';
import { renderPage, renderGuides } from './render.js';
import { registerTabHook } from './doctabs.js';

const PX = 96 / 7200;
const KEEP_DRAWN = 40;
const KEEP_NEAR = 12;
const MIN_ZOOM = 0.25;
const MAX_ZOOM = 4;
const clamp = z => Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, z));

export const SPLIT_MODES = ['none', 'h', 'v']; // none, 가로 나누기 (one above the other), 세로 나누기 (side by side)

export function installSplit(Editor) {
  const base = Editor.prototype.paintSelection;
  Editor.prototype.paintSelection = function paintSelectionBothPanes() {
    base.call(this);
    this.split?.refresh();
  };
  Editor.prototype.activeZoom = function activeZoom() { return this.split?.view()?.zoom ?? this.zoom; };
}

export function setupSplit({ editor, $, toast }) {
  const panes = $('#panes');
  const pane = $('#pane2');
  const scroller = $('#workspace2');
  const select = $('#p2-zoom');
  const pagesEl = document.createElement('div');
  pagesEl.className = 'pages';
  const caretEl = document.createElement('div');
  caretEl.className = 'caret';
  pagesEl.appendChild(caretEl);
  scroller.appendChild(pagesEl);

  let mode = 'none';
  let active = 1; // the focused pane
  let zoom = 1;
  let zoomMode = '100';
  let pageEls = [];
  let synced = null; // the layout the page elements were made for
  const visible = new Set();
  const drawn = new Set();

  const observer = new IntersectionObserver(entries => {
    for (const en of entries) {
      const i = Number(en.target.dataset.i);
      if (en.isIntersecting) visible.add(i);
      else visible.delete(i);
    }
    paintPages();
  }, { root: scroller, rootMargin: '1200px 0px' });

  const scale = () => PX * zoom;

  function resetPages() {
    for (const el of pageEls) { observer.unobserve(el); el.remove(); }
    pageEls = [];
    visible.clear();
    drawn.clear();
    synced = null;
  }

  function syncPages() {
    const pages = editor.layout.pages;
    const s = scale();
    while (pageEls.length < pages.length) {
      const el = document.createElement('div');
      el.className = 'page';
      el.style.contain = 'layout style';
      el.dataset.i = String(pageEls.length);
      el.innerHTML = '<svg class="content" xmlns="http://www.w3.org/2000/svg"></svg><svg class="overlay" xmlns="http://www.w3.org/2000/svg"></svg>';
      pagesEl.insertBefore(el, caretEl);
      pageEls.push(el);
      observer.observe(el);
    }
    while (pageEls.length > pages.length) {
      const el = pageEls.pop();
      observer.unobserve(el);
      visible.delete(Number(el.dataset.i));
      drawn.delete(Number(el.dataset.i));
      el.remove();
    }
    pages.forEach((page, i) => {
      const el = pageEls[i];
      if (el.__sz && el.__sz.page === page && el.__sz.s === s) return;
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
    synced = editor.layout;
  }

  // The same drawing and the same skipping of unchanged pages as Editor.paintPages, for this pane's visible pages.
  function paintPages() {
    if (mode === 'none' || !editor.layout || synced !== editor.layout) return;
    const pages = editor.layout.pages;
    const s = scale();
    const labels = editor.env.labelsKey + editor.viewKey;
    for (const i of visible) {
      const page = pages[i];
      const el = pageEls[i];
      if (!page || !el) continue;
      const d = el.__drawn;
      const pk = pageKey(page, editor.env);
      if (d && d.page === page && d.labels === labels && d.scale === s && d.pk === pk) continue;
      const sig = editor.signature(page) + pk;
      if (d && d.sig === sig) { el.__drawn = { page, labels, scale: s, sig, pk }; continue; }
      el.__drawn = { page, labels, scale: s, sig, pk };
      el.firstElementChild.innerHTML = renderPage(page, editor.env, { binUrl: editor.binUrl, view: editor.viewOpts }) + renderGuides(page);
      drawn.add(i);
    }
    evict();
  }

  function evict() {
    if (drawn.size <= KEEP_DRAWN) return;
    let lo = Infinity;
    let hi = -Infinity;
    for (const i of visible) { lo = Math.min(lo, i); hi = Math.max(hi, i); }
    if (lo > hi) return;
    for (const i of [...drawn]) {
      if (i >= lo - KEEP_NEAR && i <= hi + KEEP_NEAR) continue;
      drawn.delete(i);
      const el = pageEls[i];
      if (!el) continue;
      el.__drawn = null;
      el.firstElementChild.textContent = '';
    }
  }

  function caretBox(pos = editor.sel.focus) {
    const r = caretRect(editor.layout, pos);
    const el = r && pageEls[r.pageIndex];
    if (!el) return null;
    const s = scale();
    if (r.vert) return { left: el.offsetLeft + r.x * s, top: el.offsetTop + r.y * s - 0.75, height: 1.5, width: Math.max(r.w * s, 8) };
    return { left: el.offsetLeft + r.x * s, top: el.offsetTop + r.y * s, height: Math.max(r.h * s, 8) };
  }

  function paintSelection() {
    const box = caretBox();
    const collapsed = M.collapsed(editor.sel);
    if (box) {
      caretEl.style.left = `${box.left}px`;
      caretEl.style.top = `${box.top}px`;
      caretEl.style.height = `${box.height}px`;
      caretEl.style.width = box.width ? `${box.width}px` : '';
      if (active === 2) { // the IME textarea sits at the caret of the focused pane
        const inp = editor.input;
        inp.style.left = `${box.left}px`;
        inp.style.top = `${box.top}px`;
        const size = box.width || box.height;
        inp.style.height = `${size}px`;
        inp.style.fontSize = `${Math.max(size * 0.8, 8)}px`;
      }
    }
    caretEl.style.display = box && collapsed && !editor.cellSel ? '' : 'none';
    caretEl.classList.remove('blink');
    void caretEl.offsetWidth;
    caretEl.classList.add('blink');
    const rects = editor.cellSel ? editor.cellSelRects() : collapsed ? [] : editor.selectionRects();
    const byPage = new Map();
    for (const r of rects) {
      byPage.set(r.pageIndex, (byPage.get(r.pageIndex) || '') +
        `<rect${r.cell ? ' class="cell"' : ''} x="${r.x}" y="${r.y}" width="${Math.max(r.w, 30)}" height="${r.h}"/>`);
    }
    pageEls.forEach((el, i) => {
      const html = (editor.overlayExtra ? editor.overlayExtra(i) : '') + (byPage.get(i) || '');
      const overlay = el.lastElementChild;
      if (overlay.dataset.html !== html) {
        overlay.innerHTML = html;
        overlay.dataset.html = html;
      }
    });
  }

  // Called at the end of every Editor.paintSelection: pages (after a new layout), what is drawn, the selection.
  function refresh() {
    if (mode === 'none' || !editor.layout) return;
    if (synced !== editor.layout) syncPages();
    paintPages();
    paintSelection();
  }

  // ------------------------------------------------------------------- focus --

  function markFocus() {
    const has = document.activeElement === editor.input;
    editor.pagesEl.classList.toggle('focused', has && active === 1);
    pagesEl.classList.toggle('focused', has && active === 2);
    pane.classList.toggle('on', active === 2);
  }

  function setActive(n) {
    if (mode === 'none') n = 1;
    if (n === active) return;
    active = n;
    (n === 2 ? pagesEl : editor.pagesEl).appendChild(editor.input); // (appending a focused element blurs it)
    editor.input.focus({ preventScroll: true });
    markFocus();
    editor.paintSelection(); // puts the textarea at the caret of the pane
    editor.onChange(editor);
  }

  editor.input.addEventListener('focus', markFocus);
  editor.input.addEventListener('blur', markFocus);
  editor.pagesEl.addEventListener('mousedown', () => { if (mode !== 'none') setActive(1); }, true);

  // The second pane's mouse: the same moves as the editor's own (click, double and triple click, shift, drag), without the
  // object tools.
  let dragging = false;
  const hit = e => editor.hit(e.clientX, e.clientY, pageEls, scale());
  const onMove = e => { if (dragging) { const pos = hit(e); if (pos) editor.extendTo(pos); } };
  const onUp = () => { dragging = false; window.removeEventListener('mousemove', onMove); window.removeEventListener('mouseup', onUp); };
  pagesEl.addEventListener('mousedown', e => {
    if (e.button !== 0 || !editor.layout) return;
    setActive(2);
    const pos = hit(e);
    e.preventDefault();
    editor.focus();
    if (!pos) return;
    if (e.detail === 2) { editor.selectWord(pos); return; }
    if (e.detail >= 3) { editor.selectParagraph(pos); return; }
    if (e.shiftKey) editor.extendTo(pos);
    else editor.setSel(pos, pos);
    dragging = true;
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  });

  // The pane that has the caret scrolls to it; the other does not move.
  function scrollToCaret() {
    if (mode === 'none' || active !== 2) return false;
    const box = caretBox();
    if (!box) return true;
    const sc = scroller;
    const margin = 40;
    if (box.top < sc.scrollTop + margin) sc.scrollTop = Math.max(box.top - margin, 0);
    else if (box.top + box.height > sc.scrollTop + sc.clientHeight - margin) sc.scrollTop = box.top + box.height - sc.clientHeight + margin;
    if (box.left < sc.scrollLeft + margin) sc.scrollLeft = Math.max(box.left - margin, 0);
    else if (box.left > sc.scrollLeft + sc.clientWidth - margin) sc.scrollLeft = box.left - sc.clientWidth + margin;
    return true;
  }

  // ------------------------------------------------------------------- zoom --

  function pageSize() {
    const pages = editor.layout?.pages || [];
    return { w: Math.max(...pages.map(p => p.width), 1) * PX, h: Math.max(...pages.map(p => p.height), 1) * PX };
  }

  function showZoom() {
    const known = ['50', '75', '100', '125', '150', '200'];
    const pct = Math.round(zoom * 100);
    const custom = select.querySelector('option[value="custom"]');
    if (['fit', 'page'].includes(zoomMode)) select.value = zoomMode;
    else if (known.includes(String(pct))) { select.value = String(pct); custom.hidden = true; }
    else { custom.textContent = `${pct}%`; custom.hidden = false; select.value = 'custom'; }
  }

  function setZoom(z) {
    const before = scale();
    zoom = clamp(z);
    const ratio = scale() / before;
    const top = scroller.scrollTop;
    const left = scroller.scrollLeft;
    for (const el of pageEls) el.__drawn = null;
    if (editor.layout && mode !== 'none') { syncPages(); paintPages(); paintSelection(); }
    scroller.scrollTop = top * ratio;
    scroller.scrollLeft = left * ratio;
    showZoom();
  }

  // '125', 'fit' (폭 맞춤) or 'page' (쪽 맞춤)
  function setZoomMode(m) {
    zoomMode = m;
    if (m === 'fit' || m === 'page') {
      const size = pageSize();
      const w = Math.max(scroller.clientWidth - 48, 100);
      const h = Math.max(scroller.clientHeight - 48, 100);
      setZoom(m === 'fit' ? w / size.w : Math.min(w / size.w, h / size.h));
    } else setZoom(Number(m) / 100);
    zoomMode = m;
    showZoom();
  }

  select.addEventListener('change', e => { if (e.target.value !== 'custom') setZoomMode(e.target.value); editor.focus(); });
  $('#p2-close').addEventListener('click', () => { setMode('none'); editor.focus(); });
  scroller.addEventListener('wheel', e => {
    if (!(e.ctrlKey || e.metaKey)) return;
    e.preventDefault();
    zoomMode = 'custom';
    setZoom(zoom * Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0025)));
  }, { passive: false });
  window.addEventListener('resize', () => { if (mode !== 'none' && (zoomMode === 'fit' || zoomMode === 'page')) setZoomMode(zoomMode); });

  // ------------------------------------------------------------------- mode --

  // The pane shown or hidden (no drawing: the callers do that).
  function applyMode(next) {
    mode = next;
    panes.classList.toggle('split-h', mode === 'h');
    panes.classList.toggle('split-v', mode === 'v');
    pane.hidden = mode === 'none';
    if (mode === 'none') {
      if (active === 2) { active = 1; editor.pagesEl.appendChild(editor.input); }
      resetPages();
    }
  }

  function setMode(next) {
    if (!SPLIT_MODES.includes(next) || next === mode) return;
    const was = mode;
    const hadFocus = document.activeElement === editor.input;
    applyMode(next);
    if (mode === 'none') {
      markFocus();
      editor.paintSelection();
      if (hadFocus) editor.focus();
    } else {
      if (was === 'none') {
        // the second pane starts where the first one is, at the same zoom
        zoom = editor.zoom;
        zoomMode = String(Math.round(zoom * 100));
        scroller.scrollTop = editor.scroller.scrollTop;
        scroller.scrollLeft = editor.scroller.scrollLeft;
        showZoom();
      }
      if (editor.layout) { syncPages(); paintPages(); paintSelection(); }
      markFocus();
    }
    editor.onViewport?.(); // the first pane got smaller or larger: a 폭 맞춤 zoom follows
    editor.onChange(editor);
  }

  // ----------------------------------------------------------------- the tab --

  let pendingScroll = null;
  // Split view is a property of the document tab: its mode, zoom, scroll position and the focused pane. The hook runs while the
  // editor is between two documents (no layout yet), so it only sets things up; the editor's update draws.
  registerTabHook({
    name: 'split',
    save: () => ({ mode, zoom, zoomMode, top: scroller.scrollTop, left: scroller.scrollLeft, active }),
    restore: saved => {
      resetPages();
      if (active === 2) { active = 1; editor.pagesEl.appendChild(editor.input); }
      const want = saved?.mode || 'none';
      applyMode(want);
      pendingScroll = null;
      if (saved && want !== 'none') {
        zoom = saved.zoom;
        zoomMode = saved.zoomMode;
        showZoom();
        if (saved.active === 2) { active = 2; pagesEl.appendChild(editor.input); }
        pendingScroll = { top: saved.top, left: saved.left };
      }
      markFocus();
    },
  });

  // after the editor's update the pane's pages exist: its scroll position goes back
  const refreshWithScroll = () => {
    refresh();
    if (pendingScroll && mode !== 'none' && synced === editor.layout) {
      scroller.scrollTop = pendingScroll.top;
      scroller.scrollLeft = pendingScroll.left;
      pendingScroll = null;
    }
  };

  const api = {
    get mode() { return mode; }, get active() { return active; }, get zoom() { return zoom; }, get zoomMode() { return zoomMode; }, get pageEls() { return pageEls; },
    get scroller() { return scroller; }, get pagesEl() { return pagesEl; },
    refresh: refreshWithScroll, setMode, setActive, setZoom, setZoomMode, scrollToCaret,
    // {scroller, scale, zoom} of the focused pane when it is the second one; null when the first has the focus
    view: () => (mode !== 'none' && active === 2 ? { scroller, scale: scale(), zoom } : null),
    toast,
  };
  editor.split = api;
  return api;
}
