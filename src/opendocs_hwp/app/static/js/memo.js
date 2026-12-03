// 메모 (memos): a note attached to a range of text, shown as a balloon in a pane on the right of the pages, with a
// highlight and a tab on the page that connect the balloon to the text it comments on.
//
// A memo is the field pair of app/memo.py: `fieldBegin {fieldType: 'MEMO', author, date, lists: [{paragraphs}]}` ... the
// commented text ... `fieldEnd {begin}`. Commands (cmd-memo.js): 메모 넣기 (Ctrl+N, D), 메모 지우기, 이전/다음 메모,
// 메모 보이기. The text of a balloon is edited in place (a change is committed when the text box loses focus or with
// Ctrl+Enter, one undo step); author and date through the "메모 속성" dialog (double click on the balloon head).

import * as M from './model.js';
import { caretRect } from './layout.js';
import { mapItem } from './marks.js';
import { h, row, open as openDialog } from './dlgkit.js';

const AUTHOR_KEY = 'opendocs-memo-author';
const HIDE_KEY = 'opendocs-memo-hidden';
const TEXT_MAX = 20000;
const AUTHOR_MAX = 64;
const DATE_RE = /^\d{4}-\d{2}-\d{2}( \d{2}:\d{2}(:\d{2})?)?$/;

const pad = n => String(n).padStart(2, '0');
export const nowStamp = (d = new Date()) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;

export function checkMemoMeta({ author = '', date = '' }) {
  if (author.length > AUTHOR_MAX) return `작성자는 ${AUTHOR_MAX}자까지입니다.`;
  if ([...author].some(c => c.charCodeAt(0) < 32) || author !== author.trim()) return '작성자에 제어 문자나 앞뒤 빈칸을 쓸 수 없습니다.';
  if (date && !DATE_RE.test(date)) return '날짜는 2026-12-03 14:05 꼴로 쓰세요.';
  return null;
}

export function checkMemoText(text) {
  if (text.length > TEXT_MAX) return '메모가 너무 깁니다.';
  return null;
}

const cleanText = text => text.replace(/\r\n?/g, '\n').replace(/[\u0000-\u0008\u000b-\u001f\u007f]/g, '').replace(/\t/g, ' ');

const textOfItems = items => items.map(it => ('t' in it ? it.t : '')).join('');

export const memoText = item => (item.lists?.[0]?.paragraphs || []).map(p => textOfItems(p.items)).join('\n');

function paragraphsFor(text, first) {
  return cleanText(text).split('\n').map(line => ({
    tmp: M.newTmp(), ps: first?.ps ?? 0, st: first?.st ?? 0, pageBreak: false, columnBreak: false, ecs: first?.ecs ?? 0,
    items: line ? [{ t: line, cs: first?.items?.find(x => 't' in x)?.cs ?? first?.ecs ?? 0 }] : [],
  }));
}

const memoCache = new WeakMap();

// Every memo of the document: {c, item, list, para, from (offset after the begin), to (offset of the end), anchor (text)}.
export function memosOf(doc) {
  let out = memoCache.get(doc);
  if (out) return out;
  out = [];
  for (const [list, info] of M.indexOf(doc).lists) {
    info.paragraphs.forEach((p, para) => {
      if (!p.items.some(it => !('t' in it) && it.kind === 'fieldBegin' && it.fieldType === 'MEMO')) return;
      for (const s of M.fieldSpans(p)) {
        if (s.begin.fieldType !== 'MEMO') continue;
        const inner = p.items.slice(s.bi + 1, s.ei);
        out.push({ c: s.begin.c, item: s.begin, list, para, from: s.from, to: s.to, anchor: textOfItems(inner) });
      }
    });
  }
  memoCache.set(doc, out);
  return out;
}

// The memos in reading order with the place of their anchor: [{...memo, no, pageIndex, x, y}].
export function orderedMemos(editor) {
  const layout = editor.layout;
  const list = memosOf(editor.doc).map(m => {
    const r = layout ? caretRect(layout, { list: m.list, para: m.para, off: m.from }) : null;
    return { ...m, pageIndex: r ? r.pageIndex : Infinity, x: r ? r.x : 0, y: r ? r.y : 0, h: r ? r.h : 0 };
  });
  list.sort((a, b) => a.pageIndex - b.pageIndex || a.y - b.y || a.x - b.x);
  list.forEach((m, i) => { m.no = i + 1; });
  return list;
}

const hue = name => {
  let n = 0;
  for (const ch of name || '') n = (n * 31 + ch.charCodeAt(0)) >>> 0;
  return n % 360;
};

const methods = {
  showMemos: true,

  memos() {
    return memosOf(this.doc);
  },

  // The memo whose text (or begin / end) the caret is in; the innermost.
  memoAround(pos = this.sel.focus) {
    let best = null;
    for (const m of memosOf(this.doc)) {
      if (m.list !== pos.list || m.para !== pos.para || pos.off < m.from - 1 || pos.off > m.to + 1) continue;
      if (!best || m.to - m.from < best.to - best.from) best = m;
    }
    return best;
  },

  memoAuthor() {
    let name = '';
    try { name = localStorage.getItem(AUTHOR_KEY) || ''; } catch (err) { name = ''; }
    return name || this.trackAuthor || this.doc.meta?.author || '사용자';
  },

  // 메모 넣기: a memo on the selected text (within one paragraph) or at the caret. The new balloon gets the focus.
  insertMemo({ text = '', author = this.memoAuthor(), date = nowStamp() } = {}) {
    const bad = checkMemoMeta({ author, date }) || checkMemoText(text);
    if (bad) return bad;
    const tb = M.newTmp();
    const te = M.newTmp();
    const lists = () => [{ tmp: M.newTmp(), vAlign: 'TOP', paragraphs: paragraphsFor(text, null) }];
    const begin = cs => ({ tmp: tb, c: `~${tb}`, cs, kind: 'fieldBegin', fieldType: 'MEMO', name: '', author, date, lists: lists() });
    const end = cs => ({ tmp: te, c: `~${te}`, cs, kind: 'fieldEnd', begin: tb });
    if (!M.collapsed(this.sel)) {
      const [s, e] = M.orderedSel(this.sel);
      if (s.list !== e.list || s.para !== e.para) return '메모는 한 문단 안의 글에 달 수 있습니다.';
      const p = M.paraAt(this.doc, s);
      const mid = M.sliceItems(p.items, s.off, e.off);
      const opens = mid.filter(it => !('t' in it) && it.kind === 'fieldBegin').length;
      const closes = mid.filter(it => !('t' in it) && it.kind === 'fieldEnd').length;
      if (opens !== closes) return '다른 필드의 시작이나 끝만 걸치도록 메모를 달 수 없습니다.';
      const shape = M.shapeAt(p, s.off);
      const np = M.replaceInPara(p, s.off, e.off, [begin(shape), ...mid, end(shape)]);
      const pos = { list: s.list, para: s.para, off: s.off + 1 };
      this.commit(M.withPara(this.doc, s.list, s.para, np), { anchor: pos, focus: pos });
    } else {
      const { doc, pos } = this.withoutSelection(false);
      const cs = this.typingShape(doc, pos);
      const r = M.insertChunks(doc, pos, [[begin(cs), end(cs)]]);
      const caret = { ...pos, off: pos.off + 1 };
      this.commit(r.doc, { anchor: caret, focus: caret });
    }
    this.memoFocus = `~${tb}`;
    this.showMemos = true;
    this.onChange(this);
    return null;
  },

  // Change the text, author and/or date of the memo `c`. The paragraphs of the text keep their keys as far as the
  // number of lines allows.
  setMemo(c, { text, author, date }) {
    const old = memosOf(this.doc).find(m => m.c === c);
    if (!old) return '메모를 찾을 수 없습니다.';
    const bad = checkMemoMeta({ author: author ?? old.item.author ?? '', date: date ?? old.item.date ?? '' })
      || (text !== undefined ? checkMemoText(text) : null);
    if (bad) return bad;
    const same = (author === undefined || author === (old.item.author || '')) && (date === undefined || date === (old.item.date || ''))
      && (text === undefined || cleanText(text) === memoText(old.item));
    if (same) return null;
    const r = mapItem(this.doc, c, it => {
      const next = { ...it };
      if (author !== undefined) next.author = author;
      if (date !== undefined) next.date = date;
      if (text !== undefined && cleanText(text) !== memoText(it)) {
        const lst = it.lists[0];
        const first = lst.paragraphs[0];
        const lines = cleanText(text).split('\n');
        const cs = first?.items?.find(x => 't' in x)?.cs ?? first?.ecs ?? 0;
        const paragraphs = lines.map((line, i) => {
          const items = line ? [{ t: line, cs }] : [];
          return i < lst.paragraphs.length ? { ...lst.paragraphs[i], items }
            : { tmp: M.newTmp(), ps: first?.ps ?? 0, st: first?.st ?? 0, pageBreak: false, columnBreak: false, ecs: first?.ecs ?? 0, items };
        });
        next.lists = [{ ...lst, paragraphs }];
      }
      return next;
    });
    if (!r) return null;
    this.commit(r.doc, this.sel);
    return null;
  },

  // 메모 지우기: the field begin and end go, the commented text stays.
  removeMemo(c) {
    const loc = M.indexOf(this.doc).ctrls.get(c);
    if (!loc) return false;
    const p = M.paragraphsOf(this.doc, loc.list)[loc.para];
    const span = M.fieldSpans(p).find(s => s.begin.c === c);
    if (!span) return false;
    const items = p.items.filter((it, i) => i !== span.bi && i !== span.ei);
    const fix = pos => (pos.list === loc.list && pos.para === loc.para
      ? { ...pos, off: pos.off - (pos.off > span.from - 1 ? 1 : 0) - (pos.off > span.to ? 1 : 0) } : pos);
    const sel = { anchor: fix(this.sel.anchor), focus: fix(this.sel.focus) };
    this.commit(M.withPara(this.doc, loc.list, loc.para, { ...p, items: M.mergeItems(items) }), sel);
    return true;
  },

  // Put the caret at the start of the commented text of memo `c` and scroll there.
  gotoMemo(c) {
    const m = memosOf(this.doc).find(x => x.c === c);
    if (!m) return false;
    this.activeMemo = c;
    this.setSel({ list: m.list, para: m.para, off: m.from });
    this.onChange(this);
    return true;
  },

  // 이전 / 다음 메모 (from the active memo or the caret, wrapping around).
  stepMemo(dir) {
    const list = orderedMemos(this);
    if (!list.length) return false;
    let k = list.findIndex(m => m.c === this.activeMemo);
    if (k < 0) {
      const here = this.memoAround(this.sel.focus);
      if (here) k = list.findIndex(m => m.c === here.c);
    }
    if (k < 0) {
      const rec = caretRect(this.layout, this.sel.focus);
      const before = rec ? list.filter(m => m.pageIndex < rec.pageIndex || (m.pageIndex === rec.pageIndex && m.y <= rec.y)).length : 0;
      k = dir > 0 ? before - 1 : before;
    }
    return this.gotoMemo(list[((k + dir) % list.length + list.length) % list.length].c);
  },

  toggleMemos(on = !this.showMemos) {
    this.showMemos = !!on;
    try { localStorage.setItem(HIDE_KEY, this.showMemos ? '' : '1'); } catch (err) { /* private mode */ }
    this.paintSelection();
    this.onChange(this);
    return this.showMemos;
  },

  // Highlight of the commented text and a tab at the right edge of the page joined to it by a dashed line, per page.
  memoOverlay(i) {
    if (!this.showMemos || !this.layout) return '';
    const list = memosOf(this.doc);
    if (!list.length) return '';
    let cache = this.__memoOverlay;
    if (!cache || cache.layout !== this.layout || cache.doc !== this.doc) {
      cache = this.__memoOverlay = { layout: this.layout, doc: this.doc, pages: new Map() };
      const ordered = orderedMemos(this);
      for (const m of ordered) {
        if (!Number.isFinite(m.pageIndex)) continue;
        const color = `hsl(${hue(m.item.author)} 70% 45%)`;
        let s = '';
        if (m.to > m.from) {
          try {
            for (const r of this.selectionRects({ anchor: { list: m.list, para: m.para, off: m.from }, focus: { list: m.list, para: m.para, off: m.to } })) {
              if (r.pageIndex === m.pageIndex) s += `<rect class="memo-hl" x="${r.x}" y="${r.y}" width="${Math.max(r.w, 30)}" height="${r.h}" style="fill:${color}"/>`;
            }
          } catch (err) { /* a range the layout cannot show */ }
        }
        const page = this.layout.pages[m.pageIndex];
        const yy = Math.round(m.y + m.h * 0.5);
        const x2 = page.width - 360;
        s += `<line class="memo-link" x1="${Math.round(m.x)}" y1="${yy}" x2="${x2}" y2="${yy}" style="stroke:${color}"/>` +
          `<g class="memo-tab${this.activeMemo === m.c ? ' on' : ''}" data-c="${m.c}"><rect x="${x2}" y="${yy - 260}" width="520" height="520" rx="90" style="fill:${color}"/>` +
          `<text x="${x2 + 260}" y="${yy + 170}" text-anchor="middle" font-size="420">${m.no}</text></g>`;
        cache.pages.set(m.pageIndex, (cache.pages.get(m.pageIndex) || '') + s);
      }
    }
    return cache.pages.get(i) || '';
  },

  memoContext() {
    const m = this.memoAround();
    const out = M.collapsed(this.sel) ? [] : [{ id: 'memo-new', label: '메모 넣기', run: () => this.insertMemo() }];
    if (m) {
      out.push({ id: 'memo-edit', label: '메모 고치기', run: () => this.focusMemo(m.c) });
      out.push({ id: 'memo-del', label: '메모 지우기', run: () => this.removeMemo(m.c) });
    }
    return out;
  },

  focusMemo(c) {
    this.memoFocus = c;
    this.activeMemo = c;
    this.onChange(this);
  },
};

export function installMemo(Editor) {
  const proto = Editor.prototype;
  Object.assign(proto, methods);
  try { proto.showMemos = !localStorage.getItem(HIDE_KEY); } catch (err) { proto.showMemos = true; }

  const overlay = proto.markOverlay;
  proto.markOverlay = function (i) {
    return overlay.call(this, i) + this.memoOverlay(i);
  };

  // Ctrl+N, D (메모 넣기)
  const marksKey = proto.marksKey;
  proto.marksKey = function (e) {
    const chord = this.markChord && Date.now() - this.markChord.time < 2000 ? this.markChord.key : null;
    if (chord === 'N' && e.code === 'KeyD' && !e.altKey && !e.metaKey && !e.shiftKey && !e.ctrlKey) {
      this.markChord = null;
      this.noteChord = 0; // the footnote chord (Ctrl+N, N) must not stay armed
      e.preventDefault();
      const bad = this.insertMemo();
      if (bad && this.onNotice) this.onNotice(bad);
      return true;
    }
    return marksKey.call(this, e);
  };

  const context = proto.marksContext;
  proto.marksContext = function () {
    return [...context.call(this), ...this.memoContext()];
  };
}

// ------------------------------------------------------------------- pane --

export function setupMemoUi({ editor, toast, $ }) {
  const row0 = $('#mainrow');
  const pane = h('aside', { id: 'memo-pane', hidden: true, 'aria-label': '메모' });
  const title = h('span', { id: 'memo-count', class: 'mp-title', text: '메모' });
  const prev = h('button', { type: 'button', id: 'memo-prev', title: '이전 메모', 'aria-label': '이전 메모', text: '▴' });
  const next = h('button', { type: 'button', id: 'memo-next', title: '다음 메모', 'aria-label': '다음 메모', text: '▾' });
  const close = h('button', { type: 'button', id: 'memo-close', title: '메모 숨기기', 'aria-label': '메모 숨기기', text: '×' });
  const body = h('div', { class: 'mp-body', id: 'memo-body' });
  const inner = h('div', { class: 'mp-inner', id: 'memo-inner' });
  const links = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  links.setAttribute('class', 'mp-links');
  body.append(inner);
  pane.append(h('div', { class: 'mp-head' }, title, prev, next, close), body);
  row0.append(pane);
  inner.append(links);

  let built = null; // {doc, layout, zoom, show} the cards were built for
  let cards = new Map(); // memo c -> card element

  const place = () => {
    const sc = editor.scroller;
    const sr = sc.getBoundingClientRect();
    const br = body.getBoundingClientRect();
    inner.style.top = `${sr.top - br.top}px`;
    inner.style.transform = `translateY(${-sc.scrollTop}px)`;
    const list = orderedMemos(editor);
    let bottom = 0;
    let paths = '';
    const s = editor.scale();
    // every measurement first, then every write: a read after a write makes the browser lay the page out again for
    // each memo (200 memos made a keystroke cost 60 ms)
    const rects = new Map();
    const heights = list.map(m => {
      const card = cards.get(m.c);
      const el = Number.isFinite(m.pageIndex) ? editor.pageEls[m.pageIndex] : null;
      if (el && !rects.has(m.pageIndex)) rects.set(m.pageIndex, el.getBoundingClientRect().top);
      return card ? card.offsetHeight : 0;
    });
    let at = -1;
    for (const m of list) {
      at += 1;
      const card = cards.get(m.c);
      if (!card) continue;
      let ay = 0;
      if (rects.has(m.pageIndex)) ay = rects.get(m.pageIndex) - sr.top + sc.scrollTop + (m.y + m.h * 0.5) * s;
      const top = Math.max(ay - 14, bottom);
      card.style.top = `${Math.round(top)}px`;
      bottom = top + heights[at] + 8;
      const color = `hsl(${hue(m.item.author)} 70% 45%)`;
      paths += `<path d="M0 ${Math.round(ay)} C 14 ${Math.round(ay)} 8 ${Math.round(top + 14)} 22 ${Math.round(top + 14)}" style="stroke:${color}"/>`;
    }
    inner.style.height = `${Math.max(sc.scrollHeight, bottom)}px`;
    links.innerHTML = paths;
    links.setAttribute('width', '24');
    links.style.height = inner.style.height;
  };

  const commitText = (c, ta) => {
    const bad = editor.setMemo(c, { text: ta.value });
    if (bad) toast(bad, 'error');
  };

  const editMeta = m => {
    const author = h('input', { id: 'memo-author', type: 'text', value: m.item.author || '', spellcheck: 'false', autocomplete: 'off', maxlength: String(AUTHOR_MAX) });
    const date = h('input', { id: 'memo-date', type: 'text', value: m.item.date || '', spellcheck: 'false', autocomplete: 'off', placeholder: '2026-12-03 14:05' });
    openDialog(editor, {
      id: 'memo-dialog', title: '메모 속성', okLabel: '고치기', rows: [row('작성자', author), row('날짜', date)],
      onApply: () => {
        const bad = editor.setMemo(m.c, { author: author.value, date: date.value });
        if (!bad) { try { localStorage.setItem(AUTHOR_KEY, author.value); } catch (err) { /* private mode */ } }
        return bad;
      },
    });
  };

  const build = () => {
    const list = orderedMemos(editor);
    const focused = document.activeElement?.closest?.('.memo-card');
    const keep = focused ? { c: focused.dataset.c, at: focused.querySelector('textarea').selectionStart } : null;
    // a card whose memo did not change stays as it is (every keystroke builds a new document: 200 cards with a
    // textarea each cost 60 ms to make again)
    const old = cards;
    cards = new Map();
    const kept = new Set();
    for (const m of list) {
      const sig = `${m.no}|${m.item.author}|${m.item.date}|${m.anchor}|${memoText(m.item)}`;
      const prev = old.get(m.c);
      if (prev && prev.__sig === sig) {
        prev.classList.toggle('on', editor.activeMemo === m.c);
        cards.set(m.c, prev);
        kept.add(prev);
        continue;
      }
      const color = `hsl(${hue(m.item.author)} 70% 45%)`;
      const ta = h('textarea', { class: 'mc-text', rows: '2', spellcheck: 'false', 'aria-label': `메모 ${m.no} 내용` });
      ta.value = memoText(m.item);
      const del = h('button', { type: 'button', class: 'mc-del', title: '메모 지우기', 'aria-label': '메모 지우기', text: '✕' });
      const head = h('div', { class: 'mc-head', title: '두 번 누르면 작성자와 날짜를 고칩니다' },
        h('span', { class: 'mc-no', text: String(m.no), style: `background:${color}` }),
        h('span', { class: 'mc-author', text: m.item.author || '(이름 없음)' }),
        h('span', { class: 'mc-date', text: m.item.date || '' }), del);
      const card = h('div', { class: `memo-card${editor.activeMemo === m.c ? ' on' : ''}`, 'data-c': m.c, style: `border-left-color:${color}` },
        head, h('div', { class: 'mc-anchor', text: m.anchor ? `“${[...m.anchor].slice(0, 40).join('')}”` : '(글자 없는 자리)' }), ta);
      card.addEventListener('mousedown', () => { editor.activeMemo = m.c; });
      head.addEventListener('dblclick', () => editMeta(m));
      head.addEventListener('click', e => { if (e.target === del) return; editor.activeMemo = m.c; });
      del.addEventListener('click', () => { editor.removeMemo(m.c); editor.focus(); });
      ta.addEventListener('focus', () => { editor.activeMemo = m.c; card.classList.add('on'); });
      ta.addEventListener('change', () => commitText(m.c, ta));
      ta.addEventListener('keydown', e => {
        e.stopPropagation();
        if (e.key === 'Escape') { e.preventDefault(); ta.blur(); editor.gotoMemo(m.c); editor.focus(); }
        else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); commitText(m.c, ta); editor.focus(); }
      });
      card.__sig = sig;
      cards.set(m.c, card);
      kept.add(card);
      inner.append(card);
    }
    inner.querySelectorAll('.memo-card').forEach(el => { if (!kept.has(el)) el.remove(); });
    const want = editor.memoFocus || keep?.c;
    return { list, want, caret: keep && keep.c === want ? keep.at : null };
  };

  const refresh = () => {
    const show = editor.showMemos && memosOf(editor.doc).length > 0;
    pane.hidden = !show;
    if (!show || !editor.layout) { built = null; return; }
    const key = { doc: editor.doc, layout: editor.layout, zoom: editor.zoom, show, active: editor.activeMemo };
    if (built && built.doc === key.doc && built.layout === key.layout && built.zoom === key.zoom && built.active === key.active && !editor.memoFocus) return;
    const same = built && built.doc === key.doc;
    built = key;
    let want = null;
    let caret = null;
    if (!same || editor.memoFocus) ({ want, caret } = build());
    else {
      for (const [c, card] of cards) card.classList.toggle('on', editor.activeMemo === c);
    }
    title.textContent = `메모 ${cards.size}개`;
    place();
    if (want && cards.get(want)) {
      const ta = cards.get(want).querySelector('textarea');
      ta.focus();
      if (caret != null) ta.setSelectionRange(caret, caret);
      if (editor.memoFocus) cards.get(want).scrollIntoView?.({ block: 'nearest' });
      editor.memoFocus = null;
    }
    const act = cards.get(editor.activeMemo);
    if (act && !same) act.classList.add('on');
  };

  editor.scroller.addEventListener('scroll', () => { if (!pane.hidden) inner.style.transform = `translateY(${-editor.scroller.scrollTop}px)`; }, { passive: true });
  window.addEventListener('resize', () => { if (!pane.hidden) place(); });
  prev.addEventListener('click', () => { editor.stepMemo(-1); });
  next.addEventListener('click', () => { editor.stepMemo(1); });
  close.addEventListener('click', () => editor.toggleMemos(false));
  return { refresh, place };
}
