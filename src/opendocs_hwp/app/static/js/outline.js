// 개요 보기 (outline pane), 쪽 thumbnails and 찾아가기 (Alt+G): the headings of the document, click to go there,
// the heading shown while scrolling, a list of pages, and a dialog to go to a page, a line or a bookmark.

import * as M from './model.js';
import { indexLines } from './layout.js';
import { renderPage } from './render.js';
import { bookmarksOf } from './marks.js';
import { h, row, open as openDialog } from './dlgkit.js';
import { buildChanges } from './compare.js';

const STYLE_LEVEL = /^(?:개요|Outline)\s*(\d+)$/i;

// Plain text of a paragraph: text runs, the labels of auto numbers; other controls are left out.
export function plainText(p, env = null) {
  let s = '';
  for (const it of p.items) {
    if ('t' in it) s += it.t;
    else if (it.kind === 'autoNum' && env) s += env.labels.get(it.c) || '';
  }
  return s.replace(/[\t\n]+/g, ' ').replace(/[\u0000-\u001f]/g, '').trim();
}

// The outline level (1..7) of a body paragraph: an 개요 numbering in its paragraph shape, or an 개요 N style.
export function levelOf(doc, p) {
  const ps = doc.paraShapes[p.ps];
  const heading = ps && ps.heading;
  if (heading && heading.type === 'OUTLINE') return Math.min((heading.level || 0) + 1, 7);
  const st = (doc.styles || []).find(x => x.id === p.st && !x.deleted);
  const m = st && (STYLE_LEVEL.exec(st.name || '') || STYLE_LEVEL.exec(st.engName || ''));
  return m ? Math.min(Math.max(Number(m[1]), 1), 7) : 0;
}

// Page record of the first line of a paragraph: {pageIndex, y} or null.
export function firstLine(editor, list, para) {
  const recs = indexLines(editor.layout).byPara.get(`${list}#${para}`);
  return recs && recs.length ? recs[0] : null;
}

export function pageNumberOf(editor, pageIndex) {
  return editor.layout.pages[pageIndex]?.number ?? pageIndex + 1;
}

// Headings of the body text of all sections: [{list, para, level, text, number, pageIndex, page, y, p}].
export function headingsOf(editor) {
  const doc = editor.doc;
  const out = [];
  doc.sections.forEach((sec, si) => {
    const list = `s${si}`;
    sec.paragraphs.forEach((p, para) => {
      const level = levelOf(doc, p);
      if (!level) return;
      const text = plainText(p, editor.env);
      if (!text) return;
      const rec = firstLine(editor, list, para);
      const prefix = editor.env.prefixes.get(p);
      out.push({ list, para, level, text, number: prefix ? prefix.text : '', p,
        pageIndex: rec ? rec.pageIndex : 0, page: rec ? pageNumberOf(editor, rec.pageIndex) : 1, y: rec ? rec.y : 0 });
    });
  });
  return out;
}

// -- go to -------------------------------------------------------------------------------------------------------

// Put the caret at the start of the first body line of page `index` (0-based). Returns false when there is none.
export function gotoPageIndex(editor, index) {
  const lines = indexLines(editor.layout).all;
  const rec = lines.find(r => r.pageIndex === index && (r.zone || 'body') === 'body');
  if (!rec) {
    const el = editor.pageEls[index];
    if (!el) return false;
    editor.scroller.scrollTop = el.offsetTop - 20;
    return true;
  }
  editor.setSel({ list: rec.list, para: rec.pi, off: M.canonical(M.paraAt(editor.doc, { list: rec.list, para: rec.pi }), rec.line.start) });
  return true;
}

// 쪽 번호 (as printed on the page) → page index, or -1.
export function pageIndexOfNumber(editor, number) {
  const pages = editor.layout.pages;
  const byNumber = pages.findIndex(pg => pg.number === number);
  if (byNumber >= 0) return byNumber;
  return number >= 1 && number <= pages.length ? number - 1 : -1;
}

// The `n`-th (1-based) body line of the document.
export function gotoLine(editor, n) {
  const lines = indexLines(editor.layout).all.filter(r => (r.zone || 'body') === 'body' && r.list.startsWith('s') && !r.list.includes(':'));
  if (n < 1 || n > lines.length) return false;
  const rec = lines[n - 1];
  editor.setSel({ list: rec.list, para: rec.pi, off: M.canonical(M.paraAt(editor.doc, { list: rec.list, para: rec.pi }), rec.line.start) });
  return true;
}

export function bodyLineCount(editor) {
  return indexLines(editor.layout).all.filter(r => (r.zone || 'body') === 'body' && r.list.startsWith('s') && !r.list.includes(':')).length;
}

export function openGoto(editor) {
  const pages = editor.layout.pages.length;
  const kind = h('select', { id: 'goto-kind' },
    h('option', { value: 'page', text: '쪽' }), h('option', { value: 'line', text: '줄' }), h('option', { value: 'bookmark', text: '책갈피' }));
  const here = editor.status();
  const page = h('input', { id: 'goto-page', type: 'number', min: '1', value: String(here.page), class: 'num' });
  const line = h('input', { id: 'goto-line', type: 'number', min: '1', value: '1', class: 'num' });
  const marks = bookmarksOf(editor.doc);
  const bm = h('select', { id: 'goto-bookmark' }, ...marks.map(b => h('option', { value: b.c, text: b.name })));
  if (!marks.length) bm.append(h('option', { value: '', text: '(책갈피 없음)' }));
  const hint = h('div', { class: 'info', id: 'goto-hint' });
  const rows = [row('이동할 곳', kind), row('쪽 번호', page), row('줄 번호', line), row('책갈피', bm), hint];
  const sync = () => {
    const k = kind.value;
    page.closest('label').hidden = k !== 'page';
    line.closest('label').hidden = k !== 'line';
    bm.closest('label').hidden = k !== 'bookmark';
    hint.textContent = k === 'page' ? `1 ~ ${pages}쪽` : k === 'line' ? `1 ~ ${bodyLineCount(editor)}줄 (본문 줄 번호)` : `${marks.length}개의 책갈피`;
    ({ page, line, bookmark: bm })[k].focus();
  };
  kind.addEventListener('change', sync);
  openDialog(editor, {
    id: 'goto-dialog', title: '찾아가기', rows, okLabel: '이동',
    onApply: () => {
      const k = kind.value;
      if (k === 'page') {
        const i = pageIndexOfNumber(editor, Number(page.value));
        return i < 0 || !gotoPageIndex(editor, i) ? `1 ~ ${pages}쪽 사이의 번호를 쓰세요.` : null;
      }
      if (k === 'line') return gotoLine(editor, Number(line.value)) ? null : `1 ~ ${bodyLineCount(editor)}줄 사이의 번호를 쓰세요.`;
      return bm.value && editor.gotoBookmark(bm.value) ? null : '책갈피를 고르세요.';
    },
  });
  sync();
}

// -- the pane ----------------------------------------------------------------------------------------------------

export function setupOutlineUi({ editor, $ }) {
  const pane = $('#sidepane');
  const list = $('#outline-list');
  const pageList = $('#page-list');
  const changeList = $('#changes-list');
  const toggle = $('#vw-pane');
  const tabs = [...pane.querySelectorAll('[data-tab]')];
  let tab = 'outline';
  let shown = null; // editor.doc / layout the lists were built for
  let timer = 0;
  let heads = [];
  let current = -1;
  let thumbObserver = null;

  const setTab = name => {
    tab = name;
    for (const t of tabs) t.setAttribute('aria-selected', t.dataset.tab === name ? 'true' : 'false');
    list.hidden = name !== 'outline';
    pageList.hidden = name !== 'pages';
    changeList.hidden = name !== 'changes';
    build();
  };
  for (const t of tabs) t.addEventListener('click', () => setTab(t.dataset.tab));

  const visible = () => !pane.hidden;

  function setHighlight() {
    if (!visible() || tab !== 'outline' || !heads.length) return;
    const sc = editor.scroller;
    const s = editor.scale();
    const top = sc.scrollTop + 8;
    let best = -1;
    heads.forEach((hd, k) => {
      const el = editor.pageEls[hd.pageIndex];
      if (!el) return;
      if (el.offsetTop + hd.y * s <= top + 1) best = k;
    });
    if (best < 0) best = 0;
    if (best === current) return;
    current = best;
    [...list.children].forEach((li, k) => li.classList.toggle('current', k === best));
    list.children[best]?.scrollIntoView?.({ block: 'nearest' });
  }

  function buildOutline() {
    heads = headingsOf(editor);
    list.textContent = '';
    current = -1;
    if (!heads.length) {
      list.append(h('li', { class: 'empty', text: '개요 수준이나 개요 스타일을 쓴 제목이 없습니다.' }));
      return;
    }
    heads.forEach(hd => {
      const li = h('li', { class: `lv${hd.level}`, tabindex: '0', title: `${hd.page}쪽` });
      li.style.paddingLeft = `${8 + (hd.level - 1) * 14}px`;
      li.append(h('span', { class: 'ot', text: `${hd.number ? `${hd.number} ` : ''}${hd.text}` }), h('span', { class: 'op', text: String(hd.page) }));
      const go = () => {
        editor.setSel({ list: hd.list, para: hd.para, off: M.canonical(hd.p, 0) });
        editor.focus();
      };
      li.addEventListener('click', go);
      li.addEventListener('keydown', e => { if (e.key === 'Enter') go(); });
      list.append(li);
    });
    setHighlight();
  }

  function buildPages() {
    thumbObserver?.disconnect();
    pageList.textContent = '';
    thumbObserver = new IntersectionObserver(entries => {
      for (const en of entries) {
        if (!en.isIntersecting || en.target.dataset.done) continue;
        en.target.dataset.done = '1';
        const i = Number(en.target.dataset.i);
        const page = editor.layout.pages[i];
        if (!page) continue;
        const svg = en.target.querySelector('svg');
        svg.innerHTML = renderPage(page, editor.env, { binUrl: editor.binUrl });
      }
    }, { root: pageList, rootMargin: '300px' });
    editor.layout.pages.forEach((page, i) => {
      const w = 120;
      const hh = Math.round(w * page.height / page.width);
      const li = h('li', { class: 'thumb', tabindex: '0', 'data-i': String(i), title: `${page.number}쪽` });
      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.setAttribute('viewBox', `0 0 ${page.width} ${page.height}`);
      svg.setAttribute('width', String(w));
      svg.setAttribute('height', String(hh));
      li.append(svg, h('span', { class: 'tn', text: `${page.number}쪽` }));
      const go = () => { gotoPageIndex(editor, i); editor.focus(); };
      li.addEventListener('click', go);
      li.addEventListener('keydown', e => { if (e.key === 'Enter') go(); });
      pageList.append(li);
      thumbObserver.observe(li);
    });
  }

  function build() {
    if (!visible() || !editor.layout) return;
    shown = { doc: editor.doc, layout: editor.layout };
    if (tab === 'outline') buildOutline();
    else if (tab === 'changes') buildChanges(editor, changeList);
    else buildPages();
  }

  function refresh() {
    if (!visible() || !editor.layout) return;
    if (shown && shown.doc === editor.doc && shown.layout === editor.layout) { setHighlight(); return; }
    clearTimeout(timer);
    timer = setTimeout(build, tab === 'pages' ? 400 : 120);
  }

  function setVisible(on) {
    pane.hidden = !on;
    toggle?.setAttribute('aria-pressed', on ? 'true' : 'false');
    if (on) { shown = null; build(); }
    editor.onViewport?.();
  }

  editor.scroller.addEventListener('scroll', () => { if (visible() && tab === 'outline') setHighlight(); });
  toggle?.addEventListener('mousedown', e => e.preventDefault());
  toggle?.addEventListener('click', () => { setVisible(pane.hidden); editor.focus(); });
  $('#sidepane-close')?.addEventListener('click', () => { setVisible(false); editor.focus(); });
  $('#vw-goto')?.addEventListener('mousedown', e => e.preventDefault());
  $('#vw-goto')?.addEventListener('click', () => openGoto(editor));

  window.addEventListener('keydown', e => {
    if (e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey && e.code === 'KeyG' && !document.querySelector('dialog[open]')) {
      e.preventDefault();
      openGoto(editor);
    }
  });

  // the pane open on one of its tabs (outline, pages, changes)
  const showTab = name => { setVisible(true); setTab(name); };
  const api = { refresh, setVisible, setTab, showTab, headings: () => headingsOf(editor), goto: () => openGoto(editor) };
  editor.outlineUi = api;
  return api;
}
