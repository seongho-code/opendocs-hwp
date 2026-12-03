// 자동 고침 (도구 > 빠른 교정): while typing, a table of common slips is replaced: (c) -> ©, --> -> →, 1/2 -> ½ ...
// It never touches words and is not a spell checker. The table, the on/off switch and the "double space" option are
// kept in this browser's `localStorage` (key `opendocs-hwp.autocorrect`), like the 상용구 list, never in a document.
//
// A rule whose `from` ends in a letter or digit (1/2) is applied when the next character typed ends the word (a space or
// punctuation), and only when it starts a word; a rule that ends in a symbol ((c), -->) is applied as soon as it is typed.
// The longest rule wins. Only characters typed one at a time are corrected (not pasted text, not a selection).

import * as M from './model.js';
import { h, row, open as openDialog } from './dlgkit.js';

export const STORE_KEY = 'opendocs-hwp.autocorrect';
export const MAX_RULES = 200;
export const FROM_MAX = 20;
export const TO_MAX = 40;

export const DEFAULT_RULES = [
  { from: '(c)', to: '©' }, { from: '(r)', to: '®' }, { from: '(tm)', to: '™' },
  { from: '-->', to: '→' }, { from: '<--', to: '←' }, { from: '<->', to: '↔' }, { from: '==>', to: '⇒' }, { from: '<==', to: '⇐' },
  { from: '...', to: '…' },
  { from: '1/2', to: '½' }, { from: '1/3', to: '⅓' }, { from: '2/3', to: '⅔' }, { from: '1/4', to: '¼' }, { from: '3/4', to: '¾' },
];
const defaults = () => ({ on: true, doubleSpace: false, rules: DEFAULT_RULES.map(r => ({ ...r })) });

let cache = { raw: null, cfg: null };

export function loadConfig() {
  let raw = null;
  try { raw = localStorage.getItem(STORE_KEY); } catch (err) { raw = null; }
  if (cache.cfg && cache.raw === raw) return cache.cfg;
  let cfg = defaults();
  if (raw) {
    try {
      const v = JSON.parse(raw);
      if (v && typeof v === 'object') {
        const rules = Array.isArray(v.rules) ? v.rules.filter(r => r && typeof r.from === 'string' && typeof r.to === 'string' && r.from) : cfg.rules;
        cfg = { on: v.on !== false, doubleSpace: v.doubleSpace === true, rules };
      }
    } catch (err) { cfg = defaults(); }
  }
  cache = { raw, cfg };
  return cfg;
}

export function saveConfig(cfg) {
  try {
    const raw = JSON.stringify(cfg);
    localStorage.setItem(STORE_KEY, raw);
    cache = { raw, cfg };
    return true;
  } catch (err) {
    return false;
  }
}

// An error message for a list of rules, or null.
export function checkRules(rules) {
  if (rules.length > MAX_RULES) return `고침 항목은 ${MAX_RULES}개까지입니다.`;
  const seen = new Set();
  for (const r of rules) {
    if (!r.from) return '바꿀 글(왼쪽)이 빈 항목이 있습니다.';
    if ([...r.from].length > FROM_MAX) return `바꿀 글은 ${FROM_MAX}자까지입니다: ${r.from}`;
    if ([...r.to].length > TO_MAX) return `고친 글은 ${TO_MAX}자까지입니다: ${r.to}`;
    if ([...r.from, ...r.to].some(c => c.charCodeAt(0) < 32)) return '제어 문자를 쓸 수 없습니다.';
    if (/^\s|\s$/.test(r.from)) return `바꿀 글의 앞뒤에 빈칸을 쓸 수 없습니다: "${r.from}"`;
    if (seen.has(r.from)) return `같은 항목이 두 번 있습니다: ${r.from}`;
    seen.add(r.from);
  }
  return null;
}

const wordy = ch => /[\p{L}\p{N}]/u.test(ch);

// The correction for typing `ch` after `before` (the text right before the caret): {remove, insert} or null.
export function correction(before, ch, cfg = loadConfig()) {
  if (!cfg.on) return null;
  if (cfg.doubleSpace && ch === ' ' && before.endsWith(' ')) return { remove: 0, insert: '' };
  const typed = before + ch;
  const rules = cfg.rules.slice().sort((a, b) => b.from.length - a.from.length);
  const ends = /[\s.,;:!?)\]}"'”’]/.test(ch);
  for (const r of rules) {
    if (!wordy(r.from[r.from.length - 1])) {
      if (typed.endsWith(r.from)) return { remove: r.from.length - 1, insert: r.to };
    } else if (ends && before.endsWith(r.from)) {
      const prev = before[before.length - r.from.length - 1];
      if (!prev || !wordy(prev)) return { remove: r.from.length, insert: r.to + ch };
    }
  }
  return null;
}

// The text right before offset `off`: the plain text run(s) just before it, up to the nearest control.
function textBefore(p, off) {
  let pos = 0;
  let acc = '';
  for (const it of p.items) {
    const n = M.itemLen(it);
    if (pos >= off) break;
    if ('t' in it) acc += it.t.slice(0, off - pos);
    else acc = ''; // a control ends the run of plain text
    pos += n;
  }
  return acc;
}

const methods = {
  // Called for one typed character before it is inserted. True when it handled the typing.
  tryAutoCorrect(ch) {
    if (this.cellSel || !M.collapsed(this.sel) || this.readOnly) return false;
    const cfg = loadConfig();
    if (!cfg.on) return false;
    const pos = this.strip(this.sel.focus);
    const p = M.paraAt(this.doc, pos);
    if (!p) return false;
    const before = textBefore(p, pos.off).slice(-(FROM_MAX + 2));
    const fix = correction(before, ch, cfg);
    if (!fix) return false;
    if (!fix.remove && !fix.insert) return true; // a second space that is swallowed: nothing to change
    this.expandUntouched();
    const { doc, pos: at } = this.withoutSelection();
    const q = M.paraAt(doc, at);
    const cs = this.typingShape(doc, at);
    const start = at.off - fix.remove;
    const items = fix.insert ? [{ t: fix.insert, cs }] : [];
    const next = M.replaceInPara(q, start, at.off, items);
    const caret = { ...at, off: start + fix.insert.length };
    this.commit(M.withPara(doc, at.list, at.para, next), { anchor: caret, focus: caret }, { merge: 'type' });
    return true;
  },
};

export function installAutoCorrect(Editor) {
  const proto = Editor.prototype;
  Object.assign(proto, methods);
  const insertInline = proto.insertInline;
  proto.insertInline = function (text, opts = {}) {
    if (text && text.length === 1 && (opts.merge ?? 'type') === 'type' && !this.composing && this.tryAutoCorrect(text)) return undefined;
    return insertInline.call(this, text, opts);
  };
}

export function openAutoCorrectDialog(editor, toast) {
  const cfg = loadConfig();
  const on = h('input', { id: 'ac-on', type: 'checkbox', checked: cfg.on });
  const dbl = h('input', { id: 'ac-double', type: 'checkbox', checked: cfg.doubleSpace });
  const body = h('tbody', { id: 'ac-rows' });
  const addRow = (from = '', to = '') => {
    const f = h('input', { type: 'text', class: 'ac-from', value: from, maxlength: String(FROM_MAX), spellcheck: 'false', autocomplete: 'off', 'aria-label': '바꿀 글' });
    const t = h('input', { type: 'text', class: 'ac-to', value: to, maxlength: String(TO_MAX), spellcheck: 'false', autocomplete: 'off', 'aria-label': '고칠 글' });
    const del = h('button', { type: 'button', class: 'ac-del', text: '지우기' });
    const tr = h('tr', {}, h('td', {}, f), h('td', { text: '→' }), h('td', {}, t), h('td', {}, del));
    del.addEventListener('click', () => tr.remove());
    body.append(tr);
    return f;
  };
  const fill = rules => { body.replaceChildren(); for (const r of rules) addRow(r.from, r.to); };
  fill(cfg.rules);
  const add = h('button', { type: 'button', id: 'ac-add', text: '항목 추가' });
  const reset = h('button', { type: 'button', id: 'ac-reset', text: '기본값으로' });
  add.addEventListener('click', () => addRow().focus());
  reset.addEventListener('click', () => fill(DEFAULT_RULES));
  const table = h('div', { class: 'ac-table' }, h('table', {}, h('thead', {}, h('tr', {}, h('th', { text: '입력' }), h('th'), h('th', { text: '고침' }), h('th'))), body),
    h('div', { class: 'ac-tools' }, add, reset));
  return openDialog(editor, {
    id: 'autocorrect-dialog', title: '빠른 교정', okLabel: '설정',
    rows: [row('자동 고침', h('label', { class: 'inline' }, on, ' 입력할 때 고침')),
      row('공백', h('label', { class: 'inline' }, dbl, ' 공백 두 칸을 한 칸으로'))],
    extra: h('div', {}, table, h('div', { class: 'info', text: '낱말을 고치지 않고 정해 둔 기호·분수만 바꿉니다(맞춤법 검사가 아닙니다). 이 브라우저에만 저장됩니다.' })),
    onApply: () => {
      const rules = [...body.querySelectorAll('tr')].map(tr => ({ from: tr.querySelector('.ac-from').value, to: tr.querySelector('.ac-to').value }))
        .filter(r => r.from || r.to);
      const bad = checkRules(rules);
      if (bad) return bad;
      if (!saveConfig({ on: on.checked, doubleSpace: dbl.checked, rules })) return '이 브라우저에 저장할 수 없습니다.';
      toast(on.checked ? '빠른 교정을 저장했습니다.' : '빠른 교정을 껐습니다.');
      return null;
    },
  });
}

export function toggleAutoCorrect() {
  const cfg = loadConfig();
  saveConfig({ ...cfg, on: !cfg.on });
  return !cfg.on;
}
