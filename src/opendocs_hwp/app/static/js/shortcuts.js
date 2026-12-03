// 단축키 사용자 설정 (도구 > 단축키): the keys of the commands can be changed.
//
// Every command of the registry has a `shortcut` (js/commands.js, display text such as 'Mod+Shift+S'; the keys themselves
// are handled by the modules that existed before the registry). This module keeps the person's changes in
// `localStorage` (`opendocs-hwp.keys`: {version, bindings: {command id: key | ''}}; '' = no key) and does two things:
//   - it writes the effective key into `command.shortcut` (menus, tooltips, the context menu and the list read it there;
//     the original is kept in `command.defaultShortcut`), and
//   - one capturing `keydown` listener on the window runs the command of a changed key, and swallows the old key of a
//     command that was moved (so the old handler of the module does not fire any more).
// A key that was not changed is left to the old handlers, untouched. Chords ('Ctrl+N, D') keep working as they were:
// a command with a chord can get a new single key, and the chord then still works [제한].
//
// Safety: nothing fires while an IME composes (isComposing, keyCode 229, 'Process'), in dialogs, in text fields other
// than the editor, or in the full-screen reading mode; a letter, digit or punctuation key needs Ctrl/Alt/⌘ (Shift is
// not enough), keys that the browser keeps (⌘W, ⌘T ...) and Space are refused.

import { formatShortcut, isMac } from './commands.js';
import { h, retireWithClose } from './dlgkit.js';

export const STORE_KEY = 'opendocs-hwp.keys';
export const FORMAT = 'opendocs-hwp-keys';
export const VERSION = 1;

const MODS = ['Mod', 'Ctrl', 'Alt', 'Shift'];
const NAMED = new Set(['Space', 'Enter', 'Tab', 'Backspace', 'Delete', 'Escape', 'Insert', 'Home', 'End', 'PageUp', 'PageDown',
  'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown']);
const ALIAS = { Esc: 'Escape', Del: 'Delete', Return: 'Enter', Up: 'ArrowUp', Down: 'ArrowDown', Left: 'ArrowLeft', Right: 'ArrowRight',
  PgUp: 'PageUp', PgDn: 'PageDown', Ins: 'Insert' };
const PUNCT = { Minus: '-', Equal: '=', BracketLeft: '[', BracketRight: ']', Comma: ',', Period: '.', Slash: '/', Semicolon: ';',
  Quote: "'", Backslash: '\\', Backquote: '`' };
// keys the browser or the system keeps for itself (they cannot be caught reliably)
const RESERVED = new Set(['Mod+W', 'Mod+T', 'Mod+Q', 'Mod+N', 'Mod+Shift+N', 'Mod+Shift+T', 'Mod+Shift+W', 'Mod+Tab', 'Ctrl+Tab', 'Mod+L',
  'Mod+R', 'Mod+Shift+R', 'F5', 'F11', 'F12', 'Alt+F4', 'Mod+Alt+I', 'Mod+Shift+I', 'Mod+Shift+J', 'Mod+Shift+C', 'Mod+H', 'Mod+M']);

// ---------------------------------------------------------------- keys --

const upper = k => (k.length === 1 ? k.toUpperCase() : k);

// 'Ctrl+shift+s' -> 'Mod+Shift+S' (the form keys are compared and stored in), or null for text that is not a key.
// A chord ('Ctrl+N, D') keeps its parts separated by ', '.
export function normalize(spec) {
  if (typeof spec !== 'string' || !spec.trim()) return null;
  const out = [];
  for (const part of spec.split(/,\s*/)) {
    const toks = part.split('+').map(t => t.trim());
    let key = toks.pop();
    if (!key && part.endsWith('+')) key = '+';
    key = ALIAS[key] || key;
    const mods = new Set();
    for (const m of toks) {
      const name = { ctrl: 'Ctrl', control: 'Ctrl', alt: 'Alt', option: 'Alt', shift: 'Shift', mod: 'Mod', cmd: 'Mod', meta: 'Mod' }[m.toLowerCase()];
      if (!name) return null;
      mods.add(!isMac && name === 'Ctrl' ? 'Mod' : name);
    }
    if (!key || !(key.length === 1 || NAMED.has(key) || /^F([1-9]|1[0-9]|2[0-4])$/.test(key) || /^Num/.test(key))) return null;
    out.push([...MODS.filter(m => mods.has(m)), upper(key)].join('+'));
  }
  return out.join(', ');
}

// The key combination of a keydown event in the stored form, or null (a modifier alone, a dead key, an IME key).
export function comboOf(e) {
  if (['Control', 'Shift', 'Alt', 'Meta', 'Process', 'Dead', 'Unidentified', 'CapsLock', 'NumLock'].includes(e.key)) return null;
  let key;
  if (/^Key[A-Z]$/.test(e.code)) key = e.code.slice(3);
  else if (/^Digit[0-9]$/.test(e.code)) key = e.code.slice(5);
  else if (/^Numpad/.test(e.code)) key = `Num${e.code.slice(6)}`;
  else if (PUNCT[e.code]) key = PUNCT[e.code];
  else if (e.key === ' ') key = 'Space';
  else key = upper(e.key);
  if (!isMac && e.metaKey) return null;
  const mods = new Set();
  if (isMac ? e.metaKey : e.ctrlKey) mods.add('Mod');
  if (isMac && e.ctrlKey) mods.add('Ctrl');
  if (e.altKey) mods.add('Alt');
  if (e.shiftKey) mods.add('Shift');
  return [...MODS.filter(m => mods.has(m)), key].join('+');
}

// An error text when `combo` (from comboOf) may not be a binding, else null.
export function problemWith(combo) {
  if (!combo || combo.includes(',')) return '하나의 키 조합만 지정할 수 있습니다.';
  const toks = combo.split('+');
  const key = toks.pop();
  const strong = toks.some(m => m === 'Mod' || m === 'Ctrl' || m === 'Alt');
  if (key === 'Space') return '빈칸 키는 한글 입력 전환에 쓰여 지정할 수 없습니다.';
  if (RESERVED.has(combo)) return '브라우저가 쓰는 키여서 지정할 수 없습니다.';
  const plain = key.length === 1 || /^Num/.test(key) || NAMED.has(key);
  if (plain && !strong) return /^[\p{L}\p{N}]$/u.test(key) || key.length === 1
    ? '글자·숫자·기호 키는 Ctrl, Alt, ⌘ 같은 조합 키와 함께 써야 합니다.' : '이 키는 Ctrl, Alt, ⌘ 같은 조합 키와 함께 써야 합니다.';
  return null;
}

// ---------------------------------------------------------------- store --

let overrides = {}; // command id -> normalized key, or '' for "no key"

function read() {
  let raw = null;
  try { raw = JSON.parse(localStorage.getItem(STORE_KEY) || 'null'); } catch (err) { raw = null; }
  return raw && raw.version === VERSION && raw.bindings && typeof raw.bindings === 'object' && !Array.isArray(raw.bindings) ? raw.bindings : {};
}

function write() {
  try {
    if (Object.keys(overrides).length) localStorage.setItem(STORE_KEY, JSON.stringify({ version: VERSION, bindings: overrides }));
    else localStorage.removeItem(STORE_KEY);
  } catch (err) { /* a private window: the bindings last until the page is closed */ }
}

export const bindings = () => ({ ...overrides });

// The Registry bits: `defaultShortcut` of a command is its original key (set once).
let registry = null;
const defaultOf = c => c.defaultShortcut;
const keyOf = c => (c.id in overrides ? overrides[c.id] : normalize(defaultOf(c)) || '');

function commands() {
  return registry.all().filter(c => !c.noMenu);
}

function applyAll() {
  for (const c of registry.all()) {
    c.shortcut = c.id in overrides ? overrides[c.id] || undefined : c.defaultShortcut;
    const el = registry.elOf(c);
    if (el && el.title) el.title = registry.tooltip(c);
  }
  rebuildTable();
}

let bound = new Map(); // combo -> command id, for the keys the person set
let freed = new Set(); // combos swallowed: the old key of a command that was moved

function rebuildTable() {
  bound = new Map();
  freed = new Set();
  for (const [id, key] of Object.entries(overrides)) if (key) bound.set(key, id);
  const effective = new Set();
  for (const c of registry.all()) {
    const k = keyOf(c);
    if (k) effective.add(k);
  }
  for (const id of Object.keys(overrides)) {
    const c = registry.get(id);
    const old = c && normalize(defaultOf(c));
    if (old && !old.includes(',') && !effective.has(old)) freed.add(old);
  }
}

// The commands that already use `combo` (other than `id`): [{id, label, chord}]. A chord whose first key is `combo` counts.
export function conflictsOf(id, combo) {
  const out = [];
  for (const c of registry.all()) {
    if (c.id === id) continue;
    const k = keyOf(c);
    if (!k) continue;
    if (k === combo || k.split(', ')[0] === combo) out.push({ id: c.id, label: c.menuLabel.replace(/…$/, ''), chord: k.includes(',') });
  }
  return out;
}

// Give `id` the key `combo` ('' = no key). `replace`: the other commands that use the key lose it. Returns an error text or null.
export function setBinding(id, combo, { replace = false } = {}) {
  const c = registry.get(id);
  if (!c) return '알 수 없는 명령입니다.';
  if (combo) {
    const bad = problemWith(combo);
    if (bad) return bad;
    const others = conflictsOf(id, combo);
    if (others.length && !replace) return `이미 '${others[0].label}'에 지정되어 있습니다.`;
    for (const o of others) overrides[o.id] = '';
  }
  const original = normalize(defaultOf(c)) || '';
  if (combo === original) delete overrides[id];
  else overrides[id] = combo;
  // a command whose cleared default equals its default again needs no entry
  for (const [k, v] of Object.entries(overrides)) if (!registry.get(k) || v === (normalize(defaultOf(registry.get(k))) || '')) delete overrides[k];
  write();
  applyAll();
  return null;
}

export function restoreDefault(id) {
  delete overrides[id];
  write();
  applyAll();
}

export function restoreAll() {
  overrides = {};
  write();
  applyAll();
}

// ------------------------------------------------------- export / import --

export function exportJson() {
  return JSON.stringify({ format: FORMAT, version: VERSION, bindings: overrides }, null, 2);
}

// Check an exported text; the bindings it holds ({id: key}) or {error}.
export function parseImport(text) {
  let data;
  try { data = JSON.parse(text); } catch (err) { return { error: 'JSON 파일이 아닙니다.' }; }
  if (!data || typeof data !== 'object' || data.format !== FORMAT) return { error: '단축키 내보내기 파일이 아닙니다.' };
  if (data.version !== VERSION) return { error: `지원하지 않는 버전입니다 (${data.version}).` };
  const b = data.bindings;
  if (!b || typeof b !== 'object' || Array.isArray(b)) return { error: '단축키 목록이 없습니다.' };
  const out = {};
  const next = { ...Object.fromEntries(registry.all().map(c => [c.id, normalize(defaultOf(c)) || ''])) };
  for (const [id, key] of Object.entries(b)) {
    const c = registry.get(id);
    if (!c) return { error: `알 수 없는 명령입니다: ${String(id).slice(0, 60)}` };
    if (typeof key !== 'string') return { error: `${id}: 키가 글자가 아닙니다.` };
    if (key) {
      const norm = normalize(key);
      if (!norm || norm.includes(',')) return { error: `${id}: 올바른 키가 아닙니다 (${key.slice(0, 40)}).` };
      const bad = problemWith(norm);
      if (bad) return { error: `${id}: ${bad}` };
      out[id] = norm;
      next[id] = norm;
    } else {
      out[id] = '';
      next[id] = '';
    }
  }
  // a key that the file sets may not be used by another command afterwards (duplicates among the defaults are not its doing)
  for (const [id, key] of Object.entries(out)) {
    if (!key) continue;
    const other = Object.entries(next).find(([o, k]) => o !== id && (k === key || k.split(', ')[0] === key));
    if (other) return { error: `같은 키(${formatShortcut(key)})가 '${other[0]}'와 '${id}'에 모두 지정되어 있습니다.` };
  }
  return { bindings: out };
}

export function importJson(text) {
  const r = parseImport(text);
  if (r.error) return r.error;
  overrides = {};
  for (const [id, key] of Object.entries(r.bindings)) if (key !== (normalize(defaultOf(registry.get(id))) || '')) overrides[id] = key;
  write();
  applyAll();
  return null;
}

// ---------------------------------------------------------- the listener --

function onKeyDown(e) {
  if (e.isComposing || e.keyCode === 229 || e.key === 'Process' || e.key === 'Dead' || registry.editor?.composing) return;
  if (document.querySelector('dialog[open]') || document.body.classList.contains('reading')) return;
  const t = e.target;
  if (t instanceof HTMLElement && t !== registry.editor?.input && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable)) return;
  if (!bound.size && !freed.size) return;
  const combo = comboOf(e);
  if (!combo) return;
  const id = bound.get(combo);
  if (id) {
    e.preventDefault();
    e.stopImmediatePropagation();
    registry.run(id);
  } else if (freed.has(combo)) {
    e.preventDefault();
    e.stopImmediatePropagation();
  }
}

export function installShortcuts(reg) {
  registry = reg;
  for (const c of registry.all()) c.defaultShortcut = c.shortcut;
  const stored = read();
  overrides = {};
  for (const [id, key] of Object.entries(stored)) {
    const c = registry.get(id);
    if (!c || typeof key !== 'string') continue;
    const norm = key ? normalize(key) : '';
    if (norm === null || (norm && (norm.includes(',') || problemWith(norm)))) continue;
    if (norm !== (normalize(defaultOf(c)) || '')) overrides[id] = norm;
  }
  // two commands with the same stored key (a hand-edited store): the first keeps it
  const seen = new Set();
  for (const [id, key] of Object.entries(overrides)) {
    if (!key) continue;
    if (seen.has(key)) delete overrides[id]; else seen.add(key);
  }
  window.addEventListener('keydown', onKeyDown, true);
  applyAll();
}

// ------------------------------------------------------------ the dialog --

export function openShortcutsDialog({ toast = () => {} } = {}) {
  document.getElementById('shortcuts-dialog')?.remove();
  const dlg = h('dialog', { id: 'shortcuts-dialog', class: 'fmt-dialog' });
  const filter = h('input', { id: 'sc-filter', type: 'search', placeholder: '명령 찾기', 'aria-label': '명령 찾기', autocomplete: 'off' });
  const list = h('div', { class: 'shortcut-list', id: 'sc-list' });
  const msg = h('div', { id: 'sc-msg', class: 'dlg-error', role: 'alert' });
  const file = h('input', { type: 'file', id: 'sc-file', accept: 'application/json,.json', hidden: true });
  const btn = (id, text, extra = {}) => h('button', { type: 'button', id, text, ...extra });
  let capturing = null; // {id, row}

  const say = (text, kind = 'error') => { msg.textContent = text || ''; msg.dataset.kind = kind; };

  function draw() {
    list.textContent = '';
    const q = filter.value.trim().toLowerCase();
    for (const c of commands()) {
      const key = keyOf(c);
      const name = c.menuLabel.replace(/…$/, '');
      if (q && !name.toLowerCase().includes(q) && !c.id.toLowerCase().includes(q) && !formatShortcut(key).toLowerCase().includes(q)) continue;
      if (!key && !c.run && !c.el) continue;
      const row = h('div', { class: 'sc-row', 'data-cmd': c.id });
      const changed = c.id in overrides;
      const kbd = h('kbd', { class: changed ? 'custom' : '', text: key ? formatShortcut(key) : '(없음)' });
      const set = btn(`sc-set-${c.id}`, '변경', { class: 'sc-set' });
      const reset = btn(`sc-reset-${c.id}`, '기본값', { class: 'sc-reset' });
      if (!changed) reset.hidden = true;
      set.addEventListener('click', () => capture(c, row, kbd));
      reset.addEventListener('click', () => { restoreDefault(c.id); say(''); draw(); });
      row.append(h('span', { class: 'sc-name', text: name }), kbd, set, reset);
      list.append(row);
    }
  }

  function stopCapture() {
    if (capturing) capturing.off();
    capturing = null;
  }

  function capture(c, row, kbd) {
    stopCapture();
    say('');
    kbd.textContent = '새 키를 누르세요…';
    kbd.classList.add('waiting');
    const done = () => { stopCapture(); draw(); };
    const onKey = e => {
      if (e.key === 'Tab' && !e.ctrlKey && !e.altKey && !e.metaKey) return; // let the focus leave the dialog
      if (e.isComposing || e.keyCode === 229 || e.key === 'Process') {
        e.preventDefault();
        say('한글 입력 중에는 키를 지정할 수 없습니다. 영문 입력으로 바꾼 뒤 다시 누르세요.');
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      if (e.key === 'Escape' && !e.ctrlKey && !e.altKey && !e.shiftKey && !e.metaKey) { say(''); done(); return; }
      if ((e.key === 'Backspace' || e.key === 'Delete') && !e.ctrlKey && !e.altKey && !e.shiftKey && !e.metaKey) {
        setBinding(c.id, '');
        say(`'${c.menuLabel.replace(/…$/, '')}'의 키를 없앴습니다.`, 'info');
        done();
        return;
      }
      const combo = comboOf(e);
      if (!combo) return; // a modifier alone: wait for the key
      const bad = problemWith(combo);
      if (bad) { say(bad); return; }
      const others = conflictsOf(c.id, combo);
      if (others.length) {
        stopCapture();
        kbd.textContent = formatShortcut(combo);
        const names = others.map(o => `'${o.label}'`).join(', ');
        say('', 'error');
        const yes = btn('sc-replace', '바꾸기');
        const no = btn('sc-keep', '그대로 두기');
        msg.append(`${formatShortcut(combo)}은(는) 이미 ${names}에 지정되어 있습니다. 이 키를 '${c.menuLabel.replace(/…$/, '')}'에 지정하면 ${names}의 키는 없어집니다. `, yes, ' ', no);
        yes.addEventListener('click', () => { setBinding(c.id, combo, { replace: true }); say(`${formatShortcut(combo)}을(를) 지정했습니다.`, 'info'); draw(); });
        no.addEventListener('click', () => { say(''); draw(); });
        return;
      }
      setBinding(c.id, combo);
      say(`${formatShortcut(combo)}을(를) 지정했습니다.`, 'info');
      done();
    };
    window.addEventListener('keydown', onKey, true);
    capturing = { off: () => window.removeEventListener('keydown', onKey, true) };
    row.scrollIntoView?.({ block: 'nearest' });
  }

  filter.addEventListener('input', () => { stopCapture(); draw(); });
  const exportBtn = btn('sc-export', '내보내기');
  const importBtn = btn('sc-import', '가져오기');
  const allBtn = btn('sc-reset-all', '모두 기본값');
  const close = h('button', { type: 'submit', id: 'sc-close', class: 'primary', text: '닫기' });
  exportBtn.addEventListener('click', () => {
    const blob = new Blob([exportJson()], { type: 'application/json' });
    const a = h('a', { href: URL.createObjectURL(blob), download: 'opendocs-hwp-keys.json' });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    say('단축키를 파일로 내보냈습니다.', 'info');
  });
  importBtn.addEventListener('click', () => file.click());
  file.addEventListener('change', async () => {
    const f = file.files?.[0];
    file.value = '';
    if (!f) return;
    if (f.size > 1024 * 1024) { say('파일이 너무 큽니다.'); return; }
    const err = importJson(await f.text());
    if (err) say(err);
    else { say('단축키를 가져왔습니다.', 'info'); draw(); }
  });
  allBtn.addEventListener('click', () => { restoreAll(); say('모든 단축키를 기본값으로 되돌렸습니다.', 'info'); draw(); });
  const form = h('form', { method: 'dialog' }, h('h2', { text: '단축키' }), filter, list, msg, file,
    h('div', { class: 'buttons' }, exportBtn, importBtn, allBtn, close));
  dlg.append(form);
  document.body.append(dlg);
  dlg.addEventListener('close', stopCapture);
  retireWithClose(dlg, registry.editor);
  draw();
  dlg.showModal();
  filter.focus();
  void toast;
  return dlg;
}
