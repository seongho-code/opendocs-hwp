// 한자로 바꾸기 (F9, 한자 key) and 한글로 바꾸기 in the editor. The data and the rules are in hanjalib.js; this module
// finds the words (selection, cell block or before the caret), shows the candidates and writes the replacements
// through the editor's ordinary edit path: each replacement is one undo step, the character shapes stay, and while
// changes are tracked it is recorded as a deletion and an insertion like typing over a selection.

import * as M from './model.js';
import * as L from './hanjalib.js';
import { itemStates } from './trackmodel.js';
import { h, retireWithClose } from './dlgkit.js';

export const STORE_KEY = 'opendocs-hwp.hanja';
export const FORMS = [
  ['hanja', '漢字'], ['hanja-hangul', '漢字(한자)'], ['hangul-hanja', '한자(漢字)'], ['ruby', '덧말 (漢字 위에 한자)'],
];
const PAGE = 9;
const RECENT_WORDS = 200;
const RECENT_PER_WORD = 6;
const GAP = '\u0001'; // a control or deleted text in the flat text of a paragraph

// -- what is remembered (in this browser): the form and the 한자 chosen lately for a word ------------

function stored() {
  let raw = null;
  try { raw = JSON.parse(localStorage.getItem(STORE_KEY) || 'null'); } catch (err) { raw = null; }
  const ok = raw && raw.version === 1 && raw.recent && typeof raw.recent === 'object' && !Array.isArray(raw.recent);
  return { version: 1, form: FORMS.some(f => f[0] === raw?.form) ? raw.form : 'hanja', recent: ok ? raw.recent : {} };
}

function remember(word, hanja, form) {
  const s = stored();
  const old = Array.isArray(s.recent[word]) ? s.recent[word] : [];
  delete s.recent[word];
  const entries = [[word, [hanja, ...old.filter(x => x !== hanja)].slice(0, RECENT_PER_WORD)], ...Object.entries(s.recent)];
  s.recent = Object.fromEntries(entries.slice(0, RECENT_WORDS));
  s.form = form;
  try { localStorage.setItem(STORE_KEY, JSON.stringify(s)); } catch (err) { /* a private window */ }
}

// The candidates for `word`, the ones chosen lately first.
export function ranked(data, word) {
  const all = L.candidates(data, word);
  const recent = stored().recent[word];
  const first = Array.isArray(recent) ? recent.filter(x => all.includes(x)) : [];
  return [...first, ...all.filter(x => !first.includes(x))];
}

// -- the text of a paragraph ---------------------------------------------------------------------

// One code unit per offset: the text, with GAP for controls and for text a tracked change deleted.
function flat(p) {
  const states = itemStates(p);
  return p.items.map((it, i) => ('t' in it ? (states[i].del.length ? GAP.repeat(it.t.length) : it.t) : GAP)).join('');
}

// The 한글 run of `text` around [from, to) that satisfies `is`.
function runAround(text, at, is) {
  let a = at;
  let b = at;
  while (a > 0 && is(text[a - 1])) a--;
  while (b < text.length && is(text[b])) b++;
  return [a, b];
}

// The character shape of each code unit of [a, b) (all text).
const shapesOf = (p, a, b) => M.sliceItems(p.items, a, b).flatMap(it => ('t' in it ? Array(it.t.length).fill(it.cs) : []));

const runsOf = (text, shapes) => {
  const out = [];
  for (let i = 0; i < text.length; i++) {
    const last = out[out.length - 1];
    if (last && last.cs === shapes[i]) last.t += text[i];
    else out.push({ t: text[i], cs: shapes[i] });
  }
  return out;
};

// The items that replace the 한글 word `word` (shapes per character) with `hanja` in the chosen form.
function replacement(word, hanja, shapes, form) {
  const chars = [...hanja];
  // (a rare 한자 takes two code units)
  const hanjaShapes = chars.flatMap((c, i) => Array(c.length).fill(shapes[Math.min(i, shapes.length - 1)]));
  const end = shapes[shapes.length - 1];
  if (form === 'ruby') {
    const tmp = M.newTmp();
    const dutmal = { main: hanja, sub: word, pos: 'TOP', align: 'CENTER', ratio: 50, option: 0, style: 0 };
    return [{ tmp, c: `~${tmp}`, cs: shapes[0], kind: 'dutmal', inline: true, dutmal }];
  }
  if (form === 'hanja-hangul') return runsOf(`${hanja}(${word})`, [...hanjaShapes, end, ...shapes, end]);
  if (form === 'hangul-hanja') return runsOf(`${word}(${hanja})`, [...shapes, end, ...hanjaShapes, end]);
  return runsOf(hanja, hanjaShapes);
}

// -- editor ----------------------------------------------------------------------------------------

const methods = {
  // [{list, para, a, b}] the parts of paragraphs that are selected (also a cell block), [] without a selection.
  hanjaRanges() {
    if (!this.cellSel && M.collapsed(this.sel)) return [];
    const out = [];
    for (const { s, e } of this.formatTargets()) {
      const paras = M.paragraphsOf(this.doc, s.list);
      for (let para = s.para; para <= e.para; para++) {
        out.push({ list: s.list, para, a: para === s.para ? s.off : 0, b: para === e.para ? e.off : M.paraLen(paras[para]) });
      }
    }
    return out;
  },

  // The words 한자로 바꾸기 goes through: [{list, para, word, tail}] (tail: the length of the paragraph after the
  // word, which stays when the words before it change).
  hangulWords(data) {
    const item = (list, para, text, from, length) =>
      ({ list, para, word: text.slice(from, from + length), tail: text.length - from - length });
    const ranges = this.hanjaRanges();
    if (ranges.length) {
      const runs = [];
      for (const r of ranges) {
        const text = flat(M.paragraphsOf(this.doc, r.list)[r.para]);
        for (const m of text.slice(r.a, r.b).matchAll(/[가-힣]+/g)) runs.push({ ...r, text, from: r.a + m.index, run: m[0] });
      }
      const take = find => runs.flatMap(r => find(data, r.run).map(w => item(r.list, r.para, r.text, r.from + w.from, w.length)));
      const words = take(L.wordsIn);
      return words.length ? words : take(L.syllablesIn);
    }
    const pos = this.sel.focus;
    const p = M.paragraphsOf(this.doc, pos.list)[pos.para];
    const text = flat(p);
    let at = pos.off;
    if (!L.isSyllable(text[at - 1] || '') && L.isSyllable(text[at] || '')) at = runAround(text, at, L.isSyllable)[1];
    const [a] = runAround(text, at, L.isSyllable);
    const w = L.wordBefore(data, text.slice(a, at));
    return w ? [item(pos.list, pos.para, text, a + w.from, w.length)] : [];
  },

  // Where the word of `item` is now: {list, para, off}, or null when the text there is no longer the word.
  hangulPlace(item) {
    const p = M.paragraphsOf(this.doc, item.list)?.[item.para];
    if (!p) return null;
    const text = flat(p);
    const off = text.length - item.tail - item.word.length;
    return off >= 0 && text.slice(off, off + item.word.length) === item.word ? { list: item.list, para: item.para, off } : null;
  },

  // `doc` with [off, off + length) of a paragraph replaced by `items`.
  replacedHanja(doc0, { list, para, off }, length, items) {
    const doc = M.touchFields(doc0, { list, para, off }, { list, para, off: off + length });
    return M.withPara(doc, list, para, M.replaceInPara(M.paragraphsOf(doc, list)[para], off, off + length, items));
  },

  hanjaReplaceWord(item, hanja, form) {
    const at = this.hangulPlace(item);
    if (this.readOnly || !at) return false;
    const p = M.paragraphsOf(this.doc, at.list)[at.para];
    const shapes = shapesOf(p, at.off, at.off + item.word.length);
    const items = replacement(item.word, hanja, shapes, form);
    const pos = { ...at, off: at.off + items.reduce((n, it) => n + M.itemLen(it), 0) };
    this.commit(this.replacedHanja(this.doc, at, item.word.length, items), { anchor: pos, focus: pos });
    return true;
  },

  // 한글로 바꾸기: the 한자 of the selection, or the run of 한자 before the caret. One undo step. Returns the number of
  // characters changed.
  hanjaToHangul(data) {
    if (this.readOnly) return 0;
    let ranges = this.hanjaRanges();
    const selected = ranges.length > 0;
    if (!selected) {
      const pos = this.sel.focus;
      const text = flat(M.paragraphsOf(this.doc, pos.list)[pos.para]);
      const is = c => !!c && c !== GAP && (L.isHanja(data, c) || /[\uD800-\uDFFF]/.test(c));
      let at = pos.off;
      if (!is(text[at - 1]) && is(text[at])) at += 1;
      const [a, b] = runAround(text, at, is);
      if (!is(text[at - 1])) return 0;
      ranges = [{ list: pos.list, para: pos.para, a, b }];
    }
    const edits = [];
    for (const r of ranges) {
      const text = flat(M.paragraphsOf(this.doc, r.list)[r.para]);
      for (const run of L.hanjaRuns(data, text.slice(r.a, r.b))) {
        edits.push({ ...r, from: r.a + run.from, to: r.a + run.to, out: run.out });
      }
    }
    if (!edits.length) return 0;
    // From the end of each paragraph, so that the offsets before stay. One undo step; a tracked document records
    // each run by itself (merged commits), else the document is committed once.
    const tails = ranges.map(r => M.paraLen(M.paragraphsOf(this.doc, r.list)[r.para]) - r.b);
    let doc = this.doc;
    let count = 0;
    let caret = null;
    this.lastEdit = null;
    for (const ed of edits.slice().reverse()) {
      const p = M.paragraphsOf(doc, ed.list)[ed.para];
      const old = shapesOf(p, ed.from, ed.to);
      const shapes = [];
      let at = 0;
      for (const c of M.textOf(p, ed.from, ed.to)) { shapes.push(old[at]); at += c.length; }
      doc = this.replacedHanja(doc, { list: ed.list, para: ed.para, off: ed.from }, ed.to - ed.from, runsOf(ed.out, shapes));
      caret = { list: ed.list, para: ed.para, off: ed.from + ed.out.length };
      count += shapes.length;
      if (this.recording) {
        this.commit(doc, { anchor: caret, focus: caret }, { merge: 'hanja' });
        doc = this.doc;
      }
    }
    if (!this.recording) {
      this.commit(doc, { anchor: caret, focus: caret });
    }
    this.lastEdit = null;
    if (selected) {
      const end = i => ({ list: ranges[i].list, para: ranges[i].para, off: M.paraLen(M.paragraphsOf(this.doc, ranges[i].list)[ranges[i].para]) - tails[i] });
      const last = ranges.length - 1;
      this.setSel({ list: ranges[0].list, para: ranges[0].para, off: ranges[0].a }, end(last));
    }
    return count;
  },
};

// -- the dialog ----------------------------------------------------------------------------------

// Goes through `items` (hangulWords): the candidates of each, 바꾸기 or 건너뛰기.
function openCandidates(editor, data, items, toast) {
  document.getElementById('hanja-dialog')?.remove();
  const queue = items.slice();
  const many = items.length > 1;
  let item = null;
  let list = [];
  let at = 0;
  let changed = 0;

  const word = h('b', { id: 'hj-word' });
  const count = h('span', { class: 'hj-count', id: 'hj-count' });
  const box = h('div', { class: 'hj-list', id: 'hj-list', role: 'listbox', tabindex: '0', 'aria-label': '한자 후보' });
  const pages = h('div', { class: 'info', id: 'hj-page' });
  const forms = h('div', { class: 'hj-forms', role: 'radiogroup', 'aria-label': '바꿀 모양' });
  const chosen = stored().form;
  for (const [v, label] of FORMS) {
    forms.append(h('label', { class: 'inline' }, h('input', { type: 'radio', name: 'hj-form', value: v, id: `hj-form-${v}`, checked: v === chosen }), ` ${label}`));
  }
  const button = (id, text, attrs = {}) => h('button', { type: 'button', id, text, ...attrs });
  const each = button('hj-each', '한 글자씩');
  const skip = button('hj-skip', '건너뛰기');
  const close = button('hj-close', '닫기');
  const ok = button('hj-ok', '바꾸기', { class: 'primary' });
  const dlg = h('dialog', { id: 'hanja-dialog', class: 'fmt-dialog hj' },
    h('h2', { text: '한자로 바꾸기' }), h('div', { class: 'hj-head' }, word, count), box, pages, forms,
    h('div', { class: 'buttons' }, each, skip, close, ok));

  const finish = () => dlg.close();

  const paint = () => {
    const first = at - (at % PAGE);
    box.replaceChildren(...list.slice(first, first + PAGE).map((hanja, k) => {
      const notes = [...hanja].map((c, i) => {
        const m = L.meaning(data, c, item.word[i]);
        return hanja.length > 1 && m ? `${c} ${m}` : m;
      }).filter(Boolean).join(' · ');
      const row = h('div', { class: 'hj-item', role: 'option', id: `hj-item-${k}`, 'data-hanja': hanja, 'aria-selected': first + k === at ? 'true' : 'false' },
        h('span', { class: 'hj-num', text: String(k + 1) }), h('span', { class: 'hj-hanja', text: hanja }), h('span', { class: 'hj-mean', text: notes }));
      row.addEventListener('click', () => { at = first + k; paint(); box.focus(); });
      row.addEventListener('dblclick', () => { at = first + k; accept(); });
      return row;
    }));
    box.setAttribute('aria-activedescendant', `hj-item-${at - first}`);
    pages.textContent = list.length > PAGE ? `${Math.floor(at / PAGE) + 1} / ${Math.ceil(list.length / PAGE)}쪽 (후보 ${list.length}개, PageUp·PageDown)`
      : list.length ? '숫자 키나 ↑↓ 뒤 Enter로 고릅니다.' : '이 낱말의 한자가 없습니다.';
    ok.disabled = !list.length;
  };

  // Show the next word that has candidates and is still where it was; close after the last.
  const next = () => {
    for (;;) {
      item = queue.shift();
      if (!item) { finish(); return; }
      const place = editor.hangulPlace(item);
      list = ranked(data, item.word);
      if (place && list.length) {
        editor.setSel(place, { ...place, off: place.off + item.word.length });
        break;
      }
    }
    at = 0;
    word.textContent = item.word;
    count.textContent = queue.length ? ` (남은 낱말 ${queue.length}개)` : '';
    each.disabled = item.word.length < 2;
    paint();
    box.focus();
  };

  const accept = () => {
    if (!list.length) return;
    const form = dlg.querySelector('input[name="hj-form"]:checked')?.value || 'hanja';
    if (!editor.hanjaReplaceWord(item, list[at], form)) { toast('바꿀 수 없습니다.', 'error'); finish(); return; }
    remember(item.word, list[at], form);
    changed++;
    next();
  };

  ok.addEventListener('click', accept);
  close.addEventListener('click', finish);
  skip.addEventListener('click', () => {
    const place = editor.hangulPlace(item);
    if (place) editor.setSel({ ...place, off: place.off + item.word.length });
    next();
  });
  each.addEventListener('click', () => {
    const { word: w, tail } = item;
    queue.unshift(...[...w].map((c, i) => ({ ...item, word: c, tail: tail + w.length - 1 - i })));
    next();
  });
  dlg.addEventListener('keydown', e => {
    if (e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
    const move = { ArrowUp: -1, ArrowDown: 1, PageUp: -PAGE, PageDown: PAGE }[e.key];
    if (move) {
      e.preventDefault();
      at = Math.min(Math.max(at + move, 0), Math.max(list.length - 1, 0));
      paint();
    } else if (/^[1-9]$/.test(e.key)) {
      e.preventDefault();
      const n = at - (at % PAGE) + Number(e.key) - 1;
      if (n < list.length) { at = n; accept(); }
    } else if (e.key === 'Enter' && e.target.tagName !== 'BUTTON') {
      e.preventDefault();
      accept();
    }
  });
  document.body.append(dlg);
  retireWithClose(dlg, editor);
  dlg.showModal();
  next();
  return { dlg, changed: () => changed };
}

// -- setup -----------------------------------------------------------------------------------------

export function setupHanja({ editor, toast, fetchText }) {
  Object.assign(Object.getPrototypeOf(editor), methods);
  let data = null;
  let loading = null;
  const load = () => {
    loading = loading || fetchText('/api/hanja').then(t => (data = L.parseData(t)), err => { loading = null; throw err; });
    return loading;
  };
  const ready = async () => {
    try { return data || await load(); } catch (err) { toast(`한자 자료를 읽지 못했습니다: ${err.message}`, 'error'); return null; }
  };
  const blocked = () => {
    if (!editor.readOnly && !editor.previewing) return false;
    toast('읽기 전용 문서는 고칠 수 없습니다.', 'error');
    return true;
  };
  const toHangul = d => {
    if (!editor.hanjaToHangul(d)) toast('한글로 바꿀 한자가 없습니다. 한자를 블록으로 잡거나 한자 뒤에 캐럿을 두세요.', 'error');
  };

  // F9 and 편집 > 한자로 바꾸기: with only 한자 there it goes the other way, as in 한글.
  async function toHanja() {
    if (blocked()) return;
    const d = await ready();
    if (!d || document.querySelector('dialog[open]')) return;
    const items = editor.hangulWords(d);
    const near = () => {
      const ranges = editor.hanjaRanges();
      if (ranges.length) return ranges.some(r => [...flat(M.paragraphsOf(editor.doc, r.list)[r.para]).slice(r.a, r.b)].some(c => L.isHanja(d, c)));
      const pos = editor.sel.focus;
      const c = flat(M.paragraphsOf(editor.doc, pos.list)[pos.para])[pos.off - 1];
      return !!c && L.isHanja(d, c);
    };
    if (near() && (!items.length || !editor.hanjaRanges().length)) { toHangul(d); return; }
    if (!items.length) { toast('한자로 바꿀 낱말이 없습니다.', 'error'); return; }
    openCandidates(editor, d, items, toast);
  }

  editor.hanjaUi = {
    load: ready,
    toHanja,
    toHangul: async () => {
      if (blocked()) return;
      const d = await ready();
      if (d) toHangul(d);
    },
    // for the 문자표: '漢 한수 한' of a 한자, '' for other characters or before the data is read
    describe: c => {
      if (!data || !L.isHanja(data, c)) return '';
      const readings = data.readingsOf.get(L.normalize(c));
      return readings.map(r => L.meaning(data, c, r) || r).join(', ');
    },
  };
  return editor.hanjaUi;
}
