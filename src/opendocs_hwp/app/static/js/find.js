// Find and replace. Matches are searched in every paragraph list in document
// order (body, then the lists of its controls: table cells, headers/footers,
// notes, text boxes), never across a paragraph boundary or a control.
// Offsets are the model's (UTF-16 units, a control counts as one).

import * as M from './model.js';

const CTRL = '￼';
const wordChar = ch => !!ch && /[\p{L}\p{N}_]/u.test(ch);
const MAX_HIGHLIGHTS = 3000;

const flatCache = new WeakMap();
function flat(p) {
  let s = flatCache.get(p);
  if (s === undefined) {
    s = '';
    for (const it of p.items) s += 't' in it ? it.t : CTRL;
    flatCache.set(p, s);
  }
  return s;
}

function fold(s) {
  // a whole-string toLowerCase is the same as folding every character unless a character grows (İ) or is
  // context dependent (a final Σ)
  if (!s.includes('Σ')) {
    const l = s.toLowerCase();
    if (l.length === s.length) return l;
  }
  let out = '';
  for (let i = 0; i < s.length; i++) {
    const l = s[i].toLowerCase();
    out += l.length === 1 ? l : s[i];
  }
  return out;
}

// Every match of `query`: [{list, para, a, b}] in document order.
export function findAll(doc, query, { matchCase = false, wholeWord = false } = {}) {
  const out = [];
  if (!query || query.includes(CTRL)) return out;
  const q = matchCase ? query : fold(query);
  const first = [...query][0];
  const last = [...query].pop();
  for (const { id, paragraphs } of M.indexOf(doc).lists.values()) {
    paragraphs.forEach((p, para) => {
      const text = flat(p);
      if (text.length < q.length) return;
      const hay = matchCase ? text : fold(text);
      for (let at = hay.indexOf(q); at >= 0; at = hay.indexOf(q, at + q.length)) {
        const end = at + q.length;
        if (wholeWord && ((wordChar(first) && wordChar(text[at - 1])) || (wordChar(last) && wordChar(text[end])))) continue;
        out.push({ list: id, para, a: at, b: end });
      }
    });
  }
  return out;
}

// Replace the matches (grouped per paragraph, last first) in one new document.
export function replaceMatches(doc, matches, text) {
  const byList = new Map();
  for (const m of matches) {
    if (!byList.has(m.list)) byList.set(m.list, []);
    byList.get(m.list).push(m);
  }
  let out = doc;
  for (const [list, ms] of byList) {
    const paras = M.paragraphsOf(out, list).slice();
    for (const m of ms.slice().sort((x, y) => y.para - x.para || y.a - x.a)) {
      const p = paras[m.para];
      const ins = text ? [{ t: text, cs: M.shapeAt(p, m.a + 1) }] : [];
      paras[m.para] = M.replaceInPara(p, m.a, m.b, ins);
    }
    out = M.withList(out, list, paras);
  }
  return out;
}

const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'text') e.textContent = v;
    else if (k === 'class') e.className = v;
    else if (v === true) e.setAttribute(k, '');
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  e.append(...kids);
  return e;
};

export class Finder {
  constructor(editor, { toast = () => {} } = {}) {
    this.editor = editor;
    this.toast = toast;
    this.cache = null; // {doc, key, matches}
    this.rects = null; // {layout, key, byPage}
    this.build();
  }

  build() {
    this.q = el('input', { id: 'find-q', placeholder: '찾을 내용', spellcheck: false, autocomplete: 'off', 'aria-label': '찾을 내용' });
    this.r = el('input', { id: 'find-r', placeholder: '바꿀 내용', spellcheck: false, autocomplete: 'off', 'aria-label': '바꿀 내용' });
    this.count = el('span', { id: 'find-count', class: 'count' });
    this.case = el('input', { id: 'find-case', type: 'checkbox' });
    this.word = el('input', { id: 'find-word', type: 'checkbox' });
    const btn = (id, text, title) => el('button', { id, type: 'button', text, title });
    this.btnPrev = btn('find-prev', '▲', '이전 (Shift+Enter)');
    this.btnNext = btn('find-next', '▼', '다음 (Enter)');
    this.btnClose = btn('find-close', '✕', '닫기 (Esc)');
    this.btnReplace = btn('find-replace', '바꾸기');
    this.btnAll = btn('find-all', '모두 바꾸기');
    this.replaceRow = el('div', { class: 'row replace' }, this.r, this.btnReplace, this.btnAll);
    this.bar = el('div', { id: 'findbar', hidden: true, role: 'search' },
      el('div', { class: 'row' }, this.q, this.count, this.btnPrev, this.btnNext, this.btnClose),
      this.replaceRow,
      el('div', { class: 'row opts' }, el('label', {}, this.case, ' 대소문자 구분'), el('label', {}, this.word, ' 온전한 낱말')));
    document.body.append(this.bar);

    for (const b of this.bar.querySelectorAll('button')) b.addEventListener('mousedown', e => e.preventDefault());
    this.btnPrev.addEventListener('click', () => this.step(-1));
    this.btnNext.addEventListener('click', () => this.step(1));
    this.btnClose.addEventListener('click', () => this.close());
    this.btnReplace.addEventListener('click', () => this.replaceCurrent());
    this.btnAll.addEventListener('click', () => this.replaceAll());
    this.q.addEventListener('input', e => { if (!e.isComposing) this.search(); });
    this.q.addEventListener('compositionend', () => this.search());
    this.case.addEventListener('change', () => this.search());
    this.word.addEventListener('change', () => this.search());
    this.bar.addEventListener('keydown', e => this.onKey(e));
  }

  onKey(e) {
    if (e.isComposing || e.keyCode === 229) return; // an IME is composing: Enter confirms the text
    if (e.key === 'Escape') { e.preventDefault(); this.close(); return; }
    if (e.key !== 'Enter') return;
    e.preventDefault();
    if (e.target === this.r) this.replaceCurrent();
    else this.step(e.shiftKey ? -1 : 1);
  }

  get isOpen() { return !this.bar.hidden; }

  open({ replace = false } = {}) {
    const ed = this.editor;
    const wasOpen = this.isOpen;
    this.bar.hidden = false;
    this.replaceRow.hidden = !replace;
    const top = ed.scroller.getBoundingClientRect().top;
    this.bar.style.top = `${Math.round(top + 8)}px`;
    // a one-line selection becomes the search text
    const [s, e] = M.orderedSel(ed.sel);
    if (!M.collapsed(ed.sel) && s.list === e.list && s.para === e.para) {
      const text = M.textOf(M.paraAt(ed.doc, s), s.off, e.off, true);
      if (text && !text.includes('\n')) this.q.value = text;
    }
    ed.overlayExtra = i => this.overlay(i);
    if (replace && this.q.value && wasOpen) this.r.focus();
    else { this.q.focus(); this.q.select(); }
    this.refresh();
  }

  close() {
    if (!this.isOpen) return;
    this.bar.hidden = true;
    this.editor.overlayExtra = null;
    this.editor.paintSelection();
    this.editor.focus();
  }

  options() { return { matchCase: this.case.checked, wholeWord: this.word.checked }; }

  matches() {
    const ed = this.editor;
    const query = this.q.value;
    const o = this.options();
    const key = `${query}|${o.matchCase}|${o.wholeWord}`;
    if (!this.cache || this.cache.doc !== ed.doc || this.cache.key !== key) {
      this.cache = { doc: ed.doc, key, matches: findAll(ed.doc, query, o) };
    }
    return this.cache.matches;
  }

  // Document order of a position: list index, paragraph, offset.
  order() {
    const ids = [...M.indexOf(this.editor.doc).lists.keys()];
    const rank = new Map(ids.map((id, k) => [id, k]));
    return (list, para, off) => [rank.get(list) ?? 0, para, off];
  }

  static before(x, y) {
    for (let k = 0; k < 3; k++) if (x[k] !== y[k]) return x[k] < y[k];
    return false;
  }

  // The match to go to from the selection: dir 1 = first starting at/after its end
  // (or at its start when `fromStart`), -1 = last ending at/before its start. Wraps.
  pick(dir, fromStart = false) {
    const all = this.matches();
    if (!all.length) return null;
    const key = this.order();
    const [s, e] = M.orderedSel(this.editor.sel);
    const lo = key(s.list, s.para, s.off);
    const hi = key(e.list, e.para, e.off);
    if (dir > 0) {
      const from = fromStart ? lo : hi;
      return all.find(m => !Finder.before(key(m.list, m.para, m.a), from)) || all[0];
    }
    for (let k = all.length - 1; k >= 0; k--) {
      if (!Finder.before(lo, key(all[k].list, all[k].para, all[k].b))) return all[k];
    }
    return all[all.length - 1];
  }

  select(m) {
    const ed = this.editor;
    ed.setSel({ list: m.list, para: m.para, off: m.a }, { list: m.list, para: m.para, off: m.b });
  }

  // Typing in the box: matches update and the first one at/after the selection start is selected.
  search() {
    const m = this.q.value ? this.pick(1, true) : null;
    if (m) this.select(m);
    this.refresh();
  }

  step(dir) {
    const m = this.pick(dir);
    if (m) this.select(m);
    else this.toast('찾는 내용이 없습니다.');
    this.refresh();
  }

  isCurrent(m) {
    const [s, e] = M.orderedSel(this.editor.sel);
    return m.list === s.list && m.list === e.list && m.para === s.para && m.para === e.para && m.a === s.off && m.b === e.off;
  }

  refresh() {
    const all = this.q.value ? this.matches() : [];
    const cur = all.findIndex(m => this.isCurrent(m));
    this.count.textContent = !this.q.value ? '' : all.length ? `${cur >= 0 ? `${cur + 1}/` : ''}${all.length}개` : '없음';
    this.q.classList.toggle('none', !!this.q.value && !all.length);
    this.editor.paintSelection();
  }

  replaceCurrent() {
    const ed = this.editor;
    const all = this.matches();
    const m = all.find(x => this.isCurrent(x));
    if (!m) { this.step(1); return; }
    const doc = replaceMatches(ed.doc, [m], this.r.value);
    const pos = { list: m.list, para: m.para, off: m.a + this.r.value.length };
    ed.commit(doc, { anchor: pos, focus: pos });
    this.step(1);
  }

  replaceAll() {
    const ed = this.editor;
    const all = this.matches();
    if (!all.length) { this.toast('찾는 내용이 없습니다.'); return; }
    const doc = replaceMatches(ed.doc, all, this.r.value);
    const f = ed.sel.focus;
    const paras = M.paragraphsOf(doc, f.list);
    const para = Math.min(f.para, paras.length - 1);
    const pos = { list: f.list, para, off: Math.min(f.off, M.paraLen(paras[para])) };
    ed.commit(doc, { anchor: pos, focus: pos });
    this.toast(`${all.length}개를 바꿨습니다.`);
    this.refresh();
  }

  // Highlight rectangles of all matches on page `i` (svg markup for the overlay).
  overlay(i) {
    if (!this.isOpen || !this.q.value) return '';
    const ed = this.editor;
    const all = this.matches();
    const key = `${this.cache.key}`;
    if (!this.rects || this.rects.layout !== ed.layout || this.rects.cache !== this.cache || this.rects.key !== key) {
      const byPage = new Map();
      for (const m of all.slice(0, MAX_HIGHLIGHTS)) {
        const sel = { anchor: { list: m.list, para: m.para, off: m.a }, focus: { list: m.list, para: m.para, off: m.b } };
        for (const r of ed.selectionRects(sel)) {
          byPage.set(r.pageIndex, (byPage.get(r.pageIndex) || '') +
            `<rect class="find" x="${r.x}" y="${r.y}" width="${Math.max(r.w, 30)}" height="${r.h}"/>`);
        }
      }
      this.rects = { layout: ed.layout, cache: this.cache, key, byPage };
    }
    return this.rects.byPage.get(i) || '';
  }
}
