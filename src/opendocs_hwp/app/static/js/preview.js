// 파일 > 미리 보기 (Ctrl+Alt+P, ⌘⌥P on a Mac): the document as it will print, full window and read-only.
//
// The pages are the editor's own layout drawn by the same renderer the printing uses (print.js `pageMarkup`), so there is
// no second layout. What changes the look is chosen here the way the 인쇄 dialog does: 워터마크 (the page background and
// the pictures of the 바탕쪽), 메모 (the memo sheets after the pages) and 머리말·꼬리말 숨기기. The document, the caret and the
// editor's scroll position are not touched: 닫기 / Esc gives the editor back where it was.
//
// View modes (`#pv-zoom`): page = 한 쪽 (whole page, one at a time), two = 두 쪽 (a pair), width = 쪽 너비 (all pages, one
// column), multi = 여러 쪽 (4 across), or a percentage (all pages, one column). Keys: PageDown / → next, PageUp / ← previous,
// Home / End first / last, Esc closes.

import { pageMarkup, memoSheets, planPrint, printFacts, storedOptions, currentPageIndex, openPrintDialog } from './print.js';
import { h } from './dlgkit.js';

const PX = 96 / 7200; // CSS pixels per HWPUNIT at 100 %
const PAD = 24;
export const ZOOMS = [['page', '한 쪽 (전체 쪽)'], ['two', '두 쪽'], ['width', '쪽 너비'], ['multi', '여러 쪽'], ['75', '75%'], ['100', '100%'], ['150', '150%']];

// The items to show: the pages, then the memo sheets (when the 메모 option is on and there are memos).
function collect(editor, o) {
  const pages = editor.layout.pages;
  const items = pages.map((p, i) => ({ kind: 'page', index: i, w: p.width, h: p.height }));
  if (o.memos && pages.length) {
    const plan = planPrint(editor, { range: 'all', memos: true });
    if (!plan.error && plan.memos.length) {
      const box = document.createElement('div');
      box.innerHTML = memoSheets(plan, { name: 'pg0', w: pages[0].width, h: pages[0].height });
      for (const el of box.children) items.push({ kind: 'memo', html: el.outerHTML, w: pages[0].width, h: pages[0].height });
    }
  }
  return items;
}

export function openPreview(editor, { toast = () => {} } = {}) {
  if (!editor.layout || !editor.layout.pages.length) { toast('미리 볼 쪽이 없습니다.', 'error'); return null; }
  document.getElementById('preview')?.remove();
  const facts = printFacts(editor);
  const stored = storedOptions();
  const opts = { watermark: !facts.background || stored.watermark, memos: stored.memos && facts.memos > 0, hideFurniture: false };
  const ret = { top: editor.scroller?.scrollTop ?? 0 };
  const state = { mode: 'page', index: Math.min(currentPageIndex(editor), editor.layout.pages.length - 1), items: [], els: [], k: PX, observer: null };

  const btn = (id, text, title) => h('button', { type: 'button', id, text, title, class: 'pv-btn' });
  const check = (id, label, on, disabled) => h('label', { class: 'pv-check' }, h('input', { type: 'checkbox', id, checked: on, disabled }), h('span', { text: label }));
  const zoom = h('select', { id: 'pv-zoom', title: '보기 방식' });
  for (const [v, label] of ZOOMS) zoom.append(h('option', { value: v, text: label }));
  const goto = h('input', { id: 'pv-goto', type: 'number', min: '1', value: '1', class: 'pv-num', title: '이동할 쪽 (Enter)' });
  const count = h('span', { id: 'pv-count', class: 'pv-count' });
  const bar = h('div', { class: 'pv-bar' },
    h('div', { class: 'pv-group' }, btn('pv-first', '⏮', '첫 쪽'), btn('pv-prev', '◀', '이전 쪽'), goto, count, btn('pv-next', '▶', '다음 쪽'),
      btn('pv-last', '⏭', '마지막 쪽')),
    h('div', { class: 'pv-group' }, h('label', { class: 'pv-check' }, h('span', { text: '보기' }), zoom), h('span', { id: 'pv-zoomlabel', class: 'pv-count' })),
    h('div', { class: 'pv-group' }, check('pv-watermark', '워터마크', opts.watermark, !facts.background), check('pv-memos', '메모', opts.memos, !facts.memos),
      check('pv-hide', '머리말·꼬리말 숨기기', opts.hideFurniture, false)),
    h('div', { class: 'pv-group pv-end' }, btn('pv-print', '인쇄…', '인쇄 대화상자'), btn('pv-close', '닫기', '미리 보기를 닫고 편집으로 돌아가기 (Esc)')));
  const pagesEl = h('div', { id: 'pv-pages', class: 'pv-pages' });
  const stage = h('div', { id: 'pv-stage', class: 'pv-stage' }, pagesEl);
  const root = h('div', { id: 'preview', role: 'dialog', 'aria-label': '미리 보기', tabindex: '-1' }, bar, stage);
  document.body.append(root);

  const $ = id => root.querySelector(`#${id}`);
  const scrolling = () => !['page', 'two'].includes(state.mode);

  // px per HWPUNIT for the mode
  function factor() {
    const W = Math.max(200, stage.clientWidth);
    const H = Math.max(200, stage.clientHeight);
    const maxW = Math.max(...state.items.map(i => i.w));
    const maxH = Math.max(...state.items.map(i => i.h));
    switch (state.mode) {
      case 'page': return Math.min((W - 2 * PAD) / maxW, (H - 2 * PAD) / maxH);
      case 'two': return Math.min((W - 3 * PAD) / (2 * maxW), (H - 2 * PAD) / maxH);
      case 'width': return (W - 2 * PAD - 12) / maxW;
      case 'multi': return (W - 5 * PAD - 12) / (4 * maxW);
      default: return PX * Number(state.mode) / 100;
    }
  }

  function fill(el, item) {
    if (el.dataset.drawn) return;
    el.dataset.drawn = '1';
    if (item.kind === 'memo') {
      el.innerHTML = item.html;
      const sheet = el.firstElementChild;
      if (sheet) { sheet.style.transform = `scale(${state.k * 75})`; sheet.style.transformOrigin = '0 0'; }
      return;
    }
    const p = editor.layout.pages[item.index];
    el.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${p.width} ${p.height}" width="${p.width * state.k}" height="${p.height * state.k}">${pageMarkup(editor, item.index, opts, 'pv')}</svg>`;
  }

  // the indexes shown in a paged mode: one page, or the pair that holds it
  function visibleSet() {
    if (state.mode === 'page') return [state.index];
    const first = state.index - (state.index % 2);
    return [first, first + 1].filter(i => i < state.items.length);
  }

  function build() {
    state.observer?.disconnect();
    state.items = collect(editor, opts);
    state.index = Math.max(0, Math.min(state.index, state.items.length - 1));
    state.k = factor();
    pagesEl.textContent = '';
    pagesEl.className = `pv-pages pvm-${state.mode}`;
    pagesEl.style.setProperty('--pv-gap', `${PAD}px`);
    state.els = state.items.map((item, i) => {
      const el = h('div', { class: `pv-page${item.kind === 'memo' ? ' pv-memo' : ''}`, 'data-page': String(i + 1), 'data-kind': item.kind });
      el.style.width = `${item.w * state.k}px`;
      el.style.height = `${item.h * state.k}px`;
      return el;
    });
    const shown = scrolling() ? state.els.map((_, i) => i) : visibleSet();
    for (const i of shown) pagesEl.append(state.els[i]);
    if (scrolling()) {
      state.observer = new IntersectionObserver(entries => {
        for (const e of entries) if (e.isIntersecting) fill(e.target, state.items[Number(e.target.dataset.page) - 1]);
      }, { root: stage, rootMargin: '600px 0px' });
      for (const el of state.els) state.observer.observe(el);
    } else {
      for (const i of shown) fill(state.els[i], state.items[i]);
    }
    $('pv-zoomlabel').textContent = `${Math.round(state.k / PX)}%`;
    goto.max = String(state.items.length);
    sync();
    if (scrolling()) reveal(state.index, false);
    else stage.scrollTop = 0;
  }

  function sync() {
    const n = state.items.length;
    goto.value = String(state.index + 1);
    count.textContent = `/ ${n}${state.items.some(i => i.kind === 'memo') ? ' (메모 포함)' : ''}`;
    const last = n - 1;
    const at = state.mode === 'two' ? state.index - (state.index % 2) : state.index;
    $('pv-first').disabled = $('pv-prev').disabled = at <= 0;
    $('pv-next').disabled = $('pv-last').disabled = (state.mode === 'two' ? at + 1 : at) >= last;
  }

  function reveal(i, smooth = true) {
    const el = state.els[i];
    if (el) el.scrollIntoView({ block: 'start', behavior: smooth ? 'smooth' : 'auto' });
  }

  function go(i) {
    const n = state.items.length;
    i = Math.max(0, Math.min(n - 1, Math.round(i)));
    if (scrolling()) {
      state.index = i;
      reveal(i, false);
      sync();
      return;
    }
    const before = visibleSet().join();
    state.index = i;
    if (visibleSet().join() !== before) build();
    else sync();
  }

  const step = d => go(state.mode === 'two' ? state.index - (state.index % 2) + 2 * d : state.index + d);

  stage.addEventListener('scroll', () => {
    if (!scrolling()) return;
    const top = stage.getBoundingClientRect().top + 80;
    let cur = 0;
    for (let i = 0; i < state.els.length; i++) {
      if (state.els[i].getBoundingClientRect().bottom > top) { cur = i; break; }
    }
    if (cur !== state.index) { state.index = cur; sync(); }
  });

  function close() {
    window.removeEventListener('resize', onResize);
    state.observer?.disconnect();
    root.remove();
    editor.previewOpen = null;
    if (editor.scroller) editor.scroller.scrollTop = ret.top;
    editor.focus();
  }
  let resizeTimer = null;
  const onResize = () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(build, 120); };
  window.addEventListener('resize', onResize);

  $('pv-first').addEventListener('click', () => go(0));
  $('pv-prev').addEventListener('click', () => step(-1));
  $('pv-next').addEventListener('click', () => step(1));
  $('pv-last').addEventListener('click', () => go(state.items.length - 1));
  goto.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); const v = Number(goto.value); if (Number.isFinite(v)) go(v - 1); goto.blur(); root.focus(); }
  });
  goto.addEventListener('change', () => { const v = Number(goto.value); if (Number.isFinite(v)) go(v - 1); });
  zoom.addEventListener('change', () => { state.mode = zoom.value; build(); root.focus(); });
  for (const [id, key] of [['pv-watermark', 'watermark'], ['pv-memos', 'memos'], ['pv-hide', 'hideFurniture']]) {
    $(id).addEventListener('change', e => { opts[key] = e.target.checked; build(); });
  }
  $('pv-print').addEventListener('click', () => openPrintDialog(editor, { initial: { ...opts } }));
  $('pv-close').addEventListener('click', close);
  root.addEventListener('keydown', e => {
    if (document.querySelector('dialog[open]')) return;
    const typing = e.target instanceof HTMLInputElement && e.target.type === 'number';
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); return; }
    if (typing || e.target instanceof HTMLSelectElement) return;
    const map = { PageDown: () => step(1), ArrowRight: () => step(1), PageUp: () => step(-1), ArrowLeft: () => step(-1), Home: () => go(0), End: () => go(state.items.length - 1) };
    if (map[e.key] && !(scrolling() && ['ArrowRight', 'ArrowLeft'].includes(e.key))) {
      if (scrolling() && ['PageDown', 'PageUp'].includes(e.key)) { e.preventDefault(); stage.scrollBy({ top: (e.key === 'PageDown' ? 1 : -1) * stage.clientHeight * 0.9 }); return; }
      e.preventDefault();
      map[e.key]();
    }
  });
  build();
  root.focus();
  editor.previewOpen = { close, go, state, root };
  return { close, go, root, state };
}

export function closePreview(editor) {
  const el = document.getElementById('preview');
  if (!el) return false;
  el.querySelector('#pv-close')?.click();
  return true;
}
