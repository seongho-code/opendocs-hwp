// Find and replace (the engine is findlib.js). Matches are searched in every paragraph list in document order
// (body, then the lists of its controls: table cells, text boxes, headers/footers, notes, memos, hidden comments, master pages),
// never across a paragraph boundary or a control. Offsets are the model's (UTF-16 units, a control counts as one).
//
// The bar: the text, options (대소문자, 온전한 낱말, 띄어쓰기 무시, 한글 초성, 여러 낱말, 와일드카드/정규식, 방향), a
// "서식·조판 부호" panel (find by character/paragraph format, replace with a new character shape, jump to a control kind) and
// 모두 찾기 (highlight every match on screen, a list to jump from). Highlights are an overlay only: never saved or printed.

import * as M from './model.js';
import { compileQuery, findInDoc, findControls, CONTROL_KINDS, hasCharCondition, shapeChanges, placeOf, flat } from './findlib.js';

const MAX_HIGHLIGHTS = 3000;
const MAX_LIST = 500;

// A new document with the matches replaced: `text` (a string, or null to keep the text), `expand(match)` the replacement text of
// one match, `conv(cs)` the shape the new text (or the kept text) gets. Grouped per paragraph, last first.
export function replaceMatches(doc, matches, { text = '', expand = () => text, conv = null } = {}) {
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
      if (text === null) {
        const items = [...M.sliceItems(p.items, 0, m.a),
          ...M.sliceItems(p.items, m.a, m.b).map(it => (M.zeroWidth(it) ? it : { ...it, cs: conv(it.cs) })),
          ...M.sliceItems(p.items, m.b, M.paraLen(p))];
        paras[m.para] = { ...p, items: M.mergeItems(items) };
        continue;
      }
      const t = expand(m).replaceAll('￼', '');
      const cs0 = M.shapeAt(p, m.a + 1);
      const ins = t ? [{ t, cs: conv ? conv(cs0) : cs0 }] : [];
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

const sel = (id, options, value = options[0][0]) => {
  const s = el('select', { id });
  for (const [v, label] of options) s.append(el('option', { value: v, text: label }));
  s.value = value;
  return s;
};
const TRI = [['', '상관없음'], ['1', '켬'], ['0', '끔']];
const tri = v => (v === '' ? null : v === '1');
const ALIGNS = [['', '상관없음'], ['JUSTIFY', '양쪽'], ['LEFT', '왼쪽'], ['CENTER', '가운데'], ['RIGHT', '오른쪽'], ['DISTRIBUTE', '배분'], ['DIVISION', '나눔']];

export class Finder {
  constructor(editor, { toast = () => {} } = {}) {
    this.editor = editor;
    this.toast = toast;
    this.cache = null; // {doc, key, matches, error}
    this.rects = null; // {layout, key, byPage}
    this.listOpen = false;
    this.build();
    this.initial = this.saveState(); // a document that was never searched starts from this
  }

  build() {
    const chk = (id, text, title) => el('label', { title }, el('input', { id, type: 'checkbox' }), ` ${text}`);
    this.q = el('input', { id: 'find-q', placeholder: '찾을 내용', spellcheck: false, autocomplete: 'off', 'aria-label': '찾을 내용' });
    this.r = el('input', { id: 'find-r', placeholder: '바꿀 내용', spellcheck: false, autocomplete: 'off', 'aria-label': '바꿀 내용' });
    this.count = el('span', { id: 'find-count', class: 'count' });
    this.error = el('div', { id: 'find-error', class: 'find-error', role: 'alert', hidden: true });
    const lab = (text, ...kids) => el('label', { class: 'f' }, el('span', { text }), ...kids);
    this.labels = {
      case: chk('find-case', '대소문자 구분'), word: chk('find-word', '온전한 낱말', '글자·숫자·밑줄에 붙어 있지 않은 낱말만 (조사가 붙은 낱말은 제외)'),
      nospace: chk('find-nospace', '띄어쓰기 무시', '찾는 말의 띄어쓰기와 글 속의 띄어쓰기를 무시합니다'),
      cho: chk('find-cho', '한글 초성', 'ㄱㄴ 으로 가나… 를 찾습니다'),
      multi: chk('find-multi', '여러 낱말', '쉼표로 나눈 낱말 중 하나'),
    };
    for (const [k, l] of Object.entries(this.labels)) this[k] = l.querySelector('input');
    this.mode = sel('find-mode', [['text', '일반'], ['wild', '와일드카드 (? *)'], ['regex', '정규식']]);
    this.dir = sel('find-dir', [['all', '문서 전체'], ['down', '아래로'], ['up', '위로']]);
    this.ctrl = sel('find-ctrl', [['', '(글자 찾기)'], ...CONTROL_KINDS.map(k => [k[0], k[1]])]);

    // format conditions
    this.fBold = sel('find-f-bold', TRI); this.fItalic = sel('find-f-italic', TRI); this.fUnder = sel('find-f-underline', TRI);
    this.fColorOn = el('input', { id: 'find-f-color-on', type: 'checkbox' }); this.fColor = el('input', { id: 'find-f-color', type: 'color', value: '#ff0000' });
    this.fFace = el('input', { id: 'find-f-face', placeholder: '글꼴', list: 'fmt-faces', autocomplete: 'off', spellcheck: false });
    this.fSize = el('input', { id: 'find-f-size', type: 'number', min: '1', max: '4096', step: '0.5', placeholder: 'pt' });
    this.fShade = sel('find-f-shade', [['', '상관없음'], ['any', '있음'], ['none', '없음'], ['color', '이 색']]);
    this.fShadeC = el('input', { id: 'find-f-shade-c', type: 'color', value: '#ffff00' });
    this.pAlign = sel('find-p-align', ALIGNS); this.pStyle = sel('find-p-style', [['', '상관없음']]);
    // the new character shape
    this.nBold = sel('find-n-bold', [['', '그대로'], ['1', '켬'], ['0', '끔']]); this.nItalic = sel('find-n-italic', [['', '그대로'], ['1', '켬'], ['0', '끔']]);
    this.nUnder = sel('find-n-underline', [['', '그대로'], ['1', '켬'], ['0', '끔']]);
    this.nColorOn = el('input', { id: 'find-n-color-on', type: 'checkbox' }); this.nColor = el('input', { id: 'find-n-color', type: 'color', value: '#ff0000' });
    this.nFace = el('input', { id: 'find-n-face', placeholder: '글꼴', list: 'fmt-faces', autocomplete: 'off', spellcheck: false });
    this.nSize = el('input', { id: 'find-n-size', type: 'number', min: '1', max: '4096', step: '0.5', placeholder: 'pt' });
    this.nShade = sel('find-n-shade', [['', '그대로'], ['none', '지우기'], ['color', '이 색']]);
    this.nShadeC = el('input', { id: 'find-n-shade-c', type: 'color', value: '#ffff00' });

    const btn = (id, text, title) => el('button', { id, type: 'button', text, title });
    this.btnPrev = btn('find-prev', '▲', '이전 (Shift+Enter, Shift+F3)');
    this.btnNext = btn('find-next', '▼', '다음 (Enter, F3)');
    this.btnClose = btn('find-close', '✕', '닫기 (Esc)');
    this.btnReplace = btn('find-replace', '바꾸기');
    this.btnAll = btn('find-all', '모두 바꾸기');
    this.btnList = btn('find-listbtn', '모두 찾기', '찾은 곳을 화면에 모두 표시하고 목록으로 봅니다');
    this.replaceRow = el('div', { class: 'row replace' }, this.r, this.btnReplace, this.btnAll);
    this.results = el('ol', { id: 'find-results', hidden: true });
    const colorRow = (on, c) => el('span', { class: 'colorpick' }, on, c);
    this.adv = el('details', { id: 'find-adv', class: 'adv' }, el('summary', { text: '서식·조판 부호' }),
      el('div', { class: 'grid2' },
        lab('조판 부호', this.ctrl),
        el('b', { text: '찾을 글자 모양' }), el('span'),
        lab('굵게', this.fBold), lab('기울임', this.fItalic), lab('밑줄', this.fUnder),
        lab('글자색', colorRow(this.fColorOn, this.fColor)), lab('글꼴', this.fFace), lab('크기', this.fSize),
        lab('형광펜', this.fShade, this.fShadeC),
        el('b', { text: '찾을 문단 모양' }), el('span'),
        lab('정렬', this.pAlign), lab('스타일', this.pStyle),
        el('b', { text: '바꿀 글자 모양' }), el('span'),
        lab('굵게', this.nBold), lab('기울임', this.nItalic), lab('밑줄', this.nUnder),
        lab('글자색', colorRow(this.nColorOn, this.nColor)), lab('글꼴', this.nFace), lab('크기', this.nSize),
        lab('형광펜', this.nShade, this.nShadeC)));
    this.bar = el('div', { id: 'findbar', hidden: true, role: 'search' },
      el('div', { class: 'row' }, this.q, this.count, this.btnPrev, this.btnNext, this.btnClose),
      this.replaceRow,
      this.error,
      el('div', { class: 'row opts' }, this.labels.case, this.labels.word, this.labels.nospace, this.labels.cho, this.labels.multi),
      el('div', { class: 'row opts' }, el('label', {}, '검색 ', this.mode), el('label', {}, '방향 ', this.dir), this.btnList),
      this.adv, this.results);
    document.body.append(this.bar);

    for (const b of this.bar.querySelectorAll('button')) b.addEventListener('mousedown', e => e.preventDefault());
    this.btnPrev.addEventListener('click', () => this.step(-1));
    this.btnNext.addEventListener('click', () => this.step(1));
    this.btnClose.addEventListener('click', () => this.close());
    this.btnReplace.addEventListener('click', () => this.replaceCurrent());
    this.btnAll.addEventListener('click', () => this.replaceAll());
    this.btnList.addEventListener('click', () => this.showList());
    this.q.addEventListener('input', e => { if (!e.isComposing) this.search(); });
    this.q.addEventListener('compositionend', () => this.search());
    // any option or condition changes the matches
    for (const c of this.bar.querySelectorAll('.opts input, .opts select, #find-adv input, #find-adv select')) {
      if (c.id.startsWith('find-n-')) continue; // the new shape does not change what is found
      c.addEventListener('change', () => this.search());
      c.addEventListener('input', () => { if (c.type === 'color' || c.type === 'number' || c.id === 'find-f-face') this.search(); });
    }
    this.bar.addEventListener('keydown', e => this.onKey(e));
  }

  // The state of the bar (what is typed and chosen, open or closed), kept per document tab (js/doctabs.js): `restoreState(undefined)`
  // is the state of a document that was never searched. The matches are not kept: they are found again for the document
  // that is shown (the cache is keyed by the document object).
  saveState() {
    const values = {};
    for (const c of this.bar.querySelectorAll('input[id], select[id]')) values[c.id] = c.type === 'checkbox' ? c.checked : c.value;
    return { open: this.isOpen, replace: !this.replaceRow.hidden, listOpen: this.listOpen, values };
  }

  restoreState(s) {
    const state = s || this.initial;
    if (this.editor.doc) this.fillStyles(); // (the 문단 스타일 choices of the document that is shown)
    for (const c of this.bar.querySelectorAll('input[id], select[id]')) {
      if (!(c.id in state.values)) continue;
      if (c.type === 'checkbox') c.checked = !!state.values[c.id];
      else c.value = state.values[c.id];
    }
    this.cache = null;
    this.rects = null;
    this.listOpen = !!state.listOpen;
    this.results.hidden = !this.listOpen;
    this.bar.hidden = !state.open;
    this.replaceRow.hidden = !state.replace;
    this.editor.overlayExtra = state.open ? i => this.overlay(i) : null;
  }

  onKey(e) {
    if (e.isComposing || e.keyCode === 229) return; // an IME is composing: Enter confirms the text
    if (e.key === 'Escape') { e.preventDefault(); this.close(); return; }
    if (e.key !== 'Enter' || e.target.tagName === 'SELECT' || e.target.tagName === 'SUMMARY') return;
    e.preventDefault();
    if (e.target === this.r) this.replaceCurrent();
    else this.step(e.shiftKey ? -this.defaultDir() : this.defaultDir());
  }

  defaultDir() { return this.dir.value === 'up' ? -1 : 1; }

  get isOpen() { return !this.bar.hidden; }

  open({ replace = false } = {}) {
    const ed = this.editor;
    const wasOpen = this.isOpen;
    this.bar.hidden = false;
    this.replaceRow.hidden = !replace;
    const top = ed.scroller.getBoundingClientRect().top;
    this.bar.style.top = `${Math.round(top + 8)}px`;
    this.fillStyles();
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

  fillStyles() {
    const keep = this.pStyle.value;
    this.pStyle.replaceChildren(el('option', { value: '', text: '상관없음' }));
    const seen = new Set();
    for (const s of this.editor.doc.styles || []) {
      if (s.deleted || s.type === 'CHAR' || !s.name || seen.has(s.name)) continue;
      seen.add(s.name);
      this.pStyle.append(el('option', { value: s.name, text: s.name }));
    }
    this.pStyle.value = seen.has(keep) ? keep : '';
  }

  // Everything that decides what is found.
  spec() {
    const shade = v => (v === 'color' ? this.fShadeC.value.toUpperCase() : v || null);
    const fmt = {
      bold: tri(this.fBold.value), italic: tri(this.fItalic.value), underline: tri(this.fUnder.value), strike: null,
      color: this.fColorOn.checked ? this.fColor.value.toUpperCase() : null,
      face: this.fFace.value.trim(), size: this.fSize.value === '' ? null : Number(this.fSize.value), shade: shade(this.fShade.value),
    };
    return {
      query: this.q.value, mode: this.mode.value, matchCase: this.case.checked, wholeWord: this.word.checked,
      ignoreSpace: this.nospace.checked, choseong: this.cho.checked, multi: this.multi.checked,
      fmt, para: { align: this.pAlign.value, style: this.pStyle.value }, ctrl: this.ctrl.value,
    };
  }

  // The character shape changes of the replacement ({} for none).
  newShape() {
    const shade = this.nShade.value;
    return shapeChanges({
      bold: tri(this.nBold.value), italic: tri(this.nItalic.value), underline: tri(this.nUnder.value),
      color: this.nColorOn.checked ? this.nColor.value : null, face: this.nFace.value.trim(),
      size: this.nSize.value === '' ? null : Number(this.nSize.value), shade: shade === 'color' ? this.nShadeC.value : shade || null,
    });
  }

  active() {
    const s = this.spec();
    return !!(s.query || s.ctrl || hasCharCondition(s.fmt) || s.para.align || s.para.style);
  }

  ctx() {
    const ed = this.editor;
    const styles = ed.doc.styles || [];
    return { cs: id => ed.env.cs(id), ps: id => ed.env.ps(id), styleName: id => styles.find(s => s.id === id)?.name || '' };
  }

  compute() {
    const ed = this.editor;
    const spec = this.spec();
    const key = JSON.stringify(spec);
    if (!this.cache || this.cache.doc !== ed.doc || this.cache.key !== key) {
      let r;
      if (!this.active()) r = { error: null, matches: [] };
      else if (spec.ctrl) r = { error: null, matches: findControls(ed.doc, spec.ctrl) };
      else r = findInDoc(ed.doc, spec, this.ctx());
      this.cache = { doc: ed.doc, key, matches: r.matches, error: r.error, spec };
    }
    return this.cache;
  }

  matches() { return this.compute().matches; }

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
  // (or at its start when `fromStart`), -1 = last ending at/before its start. Wraps ({wrapped} says so).
  pick(dir, fromStart = false) {
    const all = this.matches();
    if (!all.length) return null;
    const key = this.order();
    const [s, e] = M.orderedSel(this.editor.sel);
    const lo = key(s.list, s.para, s.off);
    const hi = key(e.list, e.para, e.off);
    if (dir > 0) {
      const from = fromStart ? lo : hi;
      const m = all.find(x => !Finder.before(key(x.list, x.para, x.a), from));
      return m ? { m, wrapped: false } : { m: all[0], wrapped: true };
    }
    for (let k = all.length - 1; k >= 0; k--) {
      if (!Finder.before(lo, key(all[k].list, all[k].para, all[k].b))) return { m: all[k], wrapped: false };
    }
    return { m: all[all.length - 1], wrapped: true };
  }

  select(m) {
    const ed = this.editor;
    if (m.c && this.cache?.spec.ctrl === 'bookmark' && ed.gotoBookmark?.(m.c)) return; // 찾아가기 (책갈피, 메모)
    if (m.c && this.cache?.spec.ctrl === 'memo' && ed.gotoMemo?.(m.c)) return;
    ed.setSel({ list: m.list, para: m.para, off: m.a }, { list: m.list, para: m.para, off: m.b });
  }

  // Typing in the box: matches update and the first one at/after the selection start is selected.
  search() {
    const r = this.active() ? this.pick(1, true) : null;
    if (r) this.select(r.m);
    this.refresh();
  }

  step(dir) {
    const r = this.pick(dir);
    if (r) {
      this.select(r.m);
      if (r.wrapped) this.toast(dir > 0 ? '문서의 끝까지 찾았습니다. 처음부터 다시 찾습니다.' : '문서의 처음까지 찾았습니다. 끝에서부터 다시 찾습니다.');
    } else if (!this.cache?.error) this.toast('찾는 내용이 없습니다.');
    this.refresh();
  }

  // F3 / Shift+F3 (also with the bar closed, when it has something to find).
  stepKey(dir) {
    if (!this.active()) { this.open(); return; }
    if (!this.isOpen) this.open();
    this.step(dir * this.defaultDir());
  }

  isCurrent(m) {
    const [s, e] = M.orderedSel(this.editor.sel);
    return m.list === s.list && m.list === e.list && m.para === s.para && m.para === e.para && m.a === s.off && m.b === e.off;
  }

  refresh() {
    const c = this.compute();
    const all = c.matches;
    const cur = all.findIndex(m => this.isCurrent(m));
    this.error.hidden = !c.error;
    this.error.textContent = c.error || '';
    this.count.textContent = c.error ? '오류' : !this.active() ? '' : all.length ? `${cur >= 0 ? `${cur + 1}/` : ''}${all.length}개` : '없음';
    this.q.classList.toggle('none', !!c.error || (this.active() && !all.length));
    const ctrlMode = !!this.ctrl.value;
    this.btnReplace.disabled = this.btnAll.disabled = ctrlMode;
    if (this.listOpen) this.renderList(cur);
    this.editor.paintSelection();
  }

  // -- replace --------------------------------------------------------------------------------------------------------

  // {text: string|null, expand, conv} for the replacement, or a message.
  plan() {
    const ed = this.editor;
    const c = this.compute();
    const changes = this.newShape();
    const newShape = Object.keys(changes).length > 0;
    const q = compileQuery(this.q.value, c.spec);
    const repl = this.r.value;
    const memo = new Map();
    const conv = newShape ? cs => {
      if (!memo.has(cs)) memo.set(cs, ed.derive(ed.doc.charShapes, cs, changes));
      return memo.get(cs);
    } : null;
    // an empty replacement with a new shape only changes the shape; without one it deletes the matches
    if (newShape && repl === '') return { text: null, conv };
    if (!newShape && !this.q.value && repl === '') return '바꿀 내용이나 바꿀 글자 모양을 지정하세요.';
    return { text: repl, expand: m => q.expand(repl, m), conv };
  }

  replaceCurrent() {
    const ed = this.editor;
    const all = this.matches();
    const m = all.find(x => this.isCurrent(x));
    if (!m) { this.step(this.defaultDir()); return; }
    const plan = this.plan();
    if (typeof plan === 'string') { this.toast(plan, 'error'); return; }
    const doc = replaceMatches(ed.doc, [m], plan);
    const len = plan.text === null ? m.b - m.a : plan.expand(m).length;
    const pos = { list: m.list, para: m.para, off: m.a + len };
    ed.commit(doc, { anchor: pos, focus: pos });
    this.step(this.defaultDir());
  }

  replaceAll() {
    const ed = this.editor;
    const all = this.matches();
    if (this.cache.error) { this.toast(this.cache.error, 'error'); return; }
    if (!all.length) { this.toast('찾는 내용이 없습니다.'); return; }
    const plan = this.plan();
    if (typeof plan === 'string') { this.toast(plan, 'error'); return; }
    const doc = replaceMatches(ed.doc, all, plan);
    const f = ed.sel.focus;
    const paras = M.paragraphsOf(doc, f.list);
    const para = Math.min(f.para, paras.length - 1);
    const pos = { list: f.list, para, off: Math.min(f.off, M.paraLen(paras[para])) };
    ed.commit(doc, { anchor: pos, focus: pos });
    this.toast(`${all.length}개를 바꿨습니다.`);
    this.refresh();
  }

  // -- 모두 찾기: the list ----------------------------------------------------------------------------------------------

  showList() {
    this.listOpen = true;
    if (!this.matches().length && !this.cache.error) this.toast('찾는 내용이 없습니다.');
    this.refresh();
  }

  snippet(m) {
    const text = flat(M.paragraphsOf(this.editor.doc, m.list)[m.para]).replaceAll('￼', ' ');
    const a = Math.max(0, m.a - 10);
    return `${a > 0 ? '…' : ''}${text.slice(a, m.a)}«${text.slice(m.a, Math.max(m.b, m.a + 1)) || ' '}»${text.slice(m.b, m.b + 16)}`;
  }

  renderList(cur) {
    const all = this.matches();
    const doc = this.editor.doc;
    this.results.hidden = false;
    this.results.replaceChildren();
    const head = el('li', { class: 'head', text: `${all.length}개를 찾았습니다.` });
    const close = el('button', { type: 'button', id: 'find-results-close', text: '목록 닫기' });
    close.addEventListener('mousedown', e => e.preventDefault());
    close.addEventListener('click', () => { this.listOpen = false; this.results.hidden = true; });
    head.append(' ', close);
    this.results.append(head);
    all.slice(0, MAX_LIST).forEach((m, i) => {
      const li = el('li', { class: i === cur ? 'cur' : '', 'data-i': String(i), tabindex: '-1' },
        el('span', { class: 'where', text: placeOf(doc, m.list) }), el('span', { class: 'ctx', text: this.snippet(m) }));
      li.addEventListener('mousedown', e => e.preventDefault());
      li.addEventListener('click', () => { this.select(m); this.refresh(); });
      this.results.append(li);
    });
    if (all.length > MAX_LIST) this.results.append(el('li', { class: 'more', text: `… 외 ${all.length - MAX_LIST}개` }));
    const curEl = this.results.querySelector('li.cur');
    if (curEl) curEl.scrollIntoView({ block: 'nearest' });
  }

  // Highlight rectangles of all matches on page `i` (svg markup for the overlay). Screen only.
  overlay(i) {
    if (!this.isOpen || !this.active()) return '';
    const ed = this.editor;
    const c = this.compute();
    if (!this.rects || this.rects.layout !== ed.layout || this.rects.cache !== c) {
      const byPage = new Map();
      for (const m of c.matches.slice(0, MAX_HIGHLIGHTS)) {
        if (m.b <= m.a) continue;
        const s = { anchor: { list: m.list, para: m.para, off: m.a }, focus: { list: m.list, para: m.para, off: m.b } };
        for (const r of ed.selectionRects(s)) {
          byPage.set(r.pageIndex, (byPage.get(r.pageIndex) || '') +
            `<rect class="find" x="${r.x}" y="${r.y}" width="${Math.max(r.w, 30)}" height="${r.h}"/>`);
        }
      }
      this.rects = { layout: ed.layout, cache: c, byPage };
    }
    return this.rects.byPage.get(i) || '';
  }
}
