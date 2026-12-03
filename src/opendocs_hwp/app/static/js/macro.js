// 매크로 (도구 > 매크로 정의 / 매크로 실행): a keyboard macro records what the person does and plays it back.
//
// Recording hooks the same code paths the person uses and nothing else: the editor's input methods (insertInline for typed
// text after an IME composition has committed, splitParagraph, backspace, deleteForward, the caret and selection moves,
// nextCell, the character/paragraph formatting methods) and `registry.run` (menus, ribbon, context menu, shortcuts). The hooks
// are put on the editor and the registry only while a recording runs and are removed after, so ordinary typing is not slowed
// (and not recorded) when nobody records. Mouse clicks in the document are not recorded (like 한글's keyboard macro).
//
// A macro is data only: a list of steps whose kind is checked against a whitelist (see `cleanStep`). Replay never evaluates
// anything; it calls the editor methods and `registry.run`, so undo, track changes and layout behave as for typing.
// The 10 slots live in localStorage under one versioned key and are validated on load.

import { comboOf, normalize } from './shortcuts.js';
import { formatShortcut } from './commands.js';
import { openCharDialog, openParaDialog } from './dialogs.js';
import { h, retireWithClose } from './dlgkit.js';

export const STORE_KEY = 'opendocs-hwp.macros';
export const FORMAT = 'opendocs-hwp-macros';
export const VERSION = 1;
export const SLOTS = 10;
const MAX_STEPS = 2000;
const MAX_TEXT = 2000;
const MAX_FILE = 1024 * 1024;

// Commands a macro may not record or play: files, security, the undo itself and the macro commands (no macro runs a macro).
const EXCLUDED = /^(macro\.|file\.|security\.|edit\.(undo|redo)$|insert\.file$)|\.(save|import|export)$/;
export const recordable = id => typeof id === 'string' && !EXCLUDED.test(id);

// ------------------------------------------------------------ the steps --

const MOVES = { h: 'horizontal', v: 'vertical', line: 'lineEdge', doc: 'docEdge', page: 'pageMove' };
const FIELDS = ['bold', 'italic', 'underline', 'strike', 'sup', 'sub'];
const HEX = /^#[0-9A-Fa-f]{6}$/;
const int = (v, lo, hi) => Number.isInteger(v) && v >= lo && v <= hi;
const sevenInts = (v, lo, hi) => Array.isArray(v) && v.length === 7 && v.every(x => int(x, lo, hi));
const FACE = /^[^\u0000-\u001f<>&"']{1,80}$/;

// The values of the 글자 모양 / 문단 모양 dialogs that can be replayed without the dialog (anything else is not replayed as values).
const CHAR_KEYS = {
  faces: v => Array.isArray(v) && v.length === 7 && v.every(x => typeof x === 'string' && FACE.test(x)),
  size: v => int(v, 100, 409600), ratio: v => sevenInts(v, 50, 200), spacing: v => sevenInts(v, -50, 50),
  color: v => typeof v === 'string' && HEX.test(v), shade: v => v === null || (typeof v === 'string' && HEX.test(v)),
  underline: v => ['NONE', 'BOTTOM', 'CENTER', 'TOP'].includes(v),
  bold: v => typeof v === 'boolean', italic: v => typeof v === 'boolean', strike: v => typeof v === 'boolean',
  sup: v => typeof v === 'boolean', sub: v => typeof v === 'boolean',
};
const PARA_KEYS = {
  align: v => ['JUSTIFY', 'LEFT', 'CENTER', 'RIGHT', 'DISTRIBUTE', 'DISTRIBUTE_SPACE'].includes(v),
  left: v => int(v, -2000000, 2000000), right: v => int(v, -2000000, 2000000), before: v => int(v, 0, 2000000), after: v => int(v, 0, 2000000),
  indent: v => int(v, -2000000, 2000000), lineType: v => ['PERCENT', 'FIXED', 'BETWEEN_LINES', 'AT_LEAST'].includes(v),
  lineValue: v => int(v, 0, 2000000),
};
const VALUED = { 'format.char': { keys: CHAR_KEYS, open: openCharDialog, apply: (ed, c) => ed.setChar(c) },
  'format.para': { keys: PARA_KEYS, open: openParaDialog, apply: (ed, c) => ed.setPara(c) } };

// `changes` checked against `keys` ({name: predicate}); the cleaned copy, or null.
function cleanChanges(changes, keys) {
  if (!changes || typeof changes !== 'object' || Array.isArray(changes)) return null;
  const out = {};
  for (const [k, v] of Object.entries(changes)) {
    if (!Object.hasOwn(keys, k) || !keys[k](v)) return null;
    out[k] = v;
  }
  return Object.keys(out).length ? out : null;
}

const bool = v => v === true;
const sgn = v => v === 1 || v === -1;

// One step from untrusted data (a store, an imported file): the cleaned step, or {error}. Unknown kinds and fields are refused.
export function cleanStep(s, commandKnown = () => true) {
  const bad = why => ({ error: why });
  if (!s || typeof s !== 'object' || Array.isArray(s)) return bad('단계가 객체가 아닙니다');
  const only = (...names) => Object.keys(s).every(k => k === 'k' || names.includes(k));
  switch (s.k) {
    case 'text':
      if (!only('text') || typeof s.text !== 'string' || !s.text || s.text.length > MAX_TEXT) return bad('글 입력 단계의 글이 올바르지 않습니다');
      if (/[\u0000-\u0008\u000b-\u001f\u007f]/.test(s.text)) return bad('글 입력 단계에 제어 문자가 있습니다');
      return { k: 'text', text: s.text };
    case 'char':
      if (!only('c') || (s.c !== '\t' && s.c !== '\n')) return bad('글자 단계는 탭이나 줄 바꿈만 쓸 수 있습니다');
      return { k: 'char', c: s.c };
    case 'enter': return only('pageBreak') ? (s.pageBreak ? { k: 'enter', pageBreak: true } : { k: 'enter' }) : bad('Enter 단계에 모르는 값이 있습니다');
    case 'back': case 'del':
      return only('word') ? (s.word ? { k: s.k, word: true } : { k: s.k }) : bad('지우기 단계에 모르는 값이 있습니다');
    case 'cell': return only('dir') && sgn(s.dir) ? { k: 'cell', dir: s.dir } : bad('칸 이동 단계가 올바르지 않습니다');
    case 'move':
      if (!only('m', 'dir', 'ext', 'word') || !Object.hasOwn(MOVES, s.m) || !sgn(s.dir)) return bad('이동 단계가 올바르지 않습니다');
      return { k: 'move', m: s.m, dir: s.dir, ext: bool(s.ext), word: bool(s.word) };
    case 'selectAll': return only() ? { k: 'selectAll' } : bad('모두 선택 단계에 모르는 값이 있습니다');
    case 'fmt':
      if (s.op === 'toggle') return only('op', 'field') && FIELDS.includes(s.field) ? { k: 'fmt', op: 'toggle', field: s.field } : bad('서식 단계가 올바르지 않습니다');
      if (s.op === 'size') return only('op', 'delta') && sgn(s.delta) ? { k: 'fmt', op: 'size', delta: s.delta } : bad('글자 크기 단계가 올바르지 않습니다');
      if (s.op === 'char' || s.op === 'para') {
        const c = only('op', 'changes') && cleanChanges(s.changes, s.op === 'char' ? CHAR_KEYS : PARA_KEYS);
        return c ? { k: 'fmt', op: s.op, changes: c } : bad('서식 단계의 값이 올바르지 않습니다');
      }
      return bad('모르는 서식 단계입니다');
    case 'cmd': {
      if (!only('id', 'ui', 'changes') || typeof s.id !== 'string') return bad('명령 단계가 올바르지 않습니다');
      if (!recordable(s.id)) return bad(`매크로에 쓸 수 없는 명령입니다: ${s.id.slice(0, 60)}`);
      if (!commandKnown(s.id)) return bad(`알 수 없는 명령입니다: ${s.id.slice(0, 60)}`);
      if (s.changes !== undefined) {
        const v = VALUED[s.id];
        const c = v && cleanChanges(s.changes, v.keys);
        return c ? { k: 'cmd', id: s.id, changes: c } : bad(`${s.id}: 대화상자 값이 올바르지 않습니다`);
      }
      return s.ui ? { k: 'cmd', id: s.id, ui: true } : { k: 'cmd', id: s.id };
    }
    default: return bad(`알 수 없는 단계 종류입니다: ${String(s.k).slice(0, 40)}`);
  }
}

const cleanName = n => (typeof n === 'string' ? n.replace(/[\u0000-\u001f\u007f]/g, ' ').trim().slice(0, 40) : '');

// {name, steps} from untrusted data: the cleaned macro or {error}.
export function cleanMacro(m, commandKnown) {
  if (!m || typeof m !== 'object' || Array.isArray(m)) return { error: '매크로가 객체가 아닙니다' };
  const name = cleanName(m.name);
  if (!name) return { error: '이름이 없습니다' };
  if (!Array.isArray(m.steps) || !m.steps.length) return { error: '단계가 없습니다' };
  if (m.steps.length > MAX_STEPS) return { error: `단계가 ${MAX_STEPS}개를 넘습니다` };
  const steps = [];
  for (const [i, s] of m.steps.entries()) {
    const c = cleanStep(s, commandKnown);
    if (c.error) return { error: `${i + 1}번째 단계: ${c.error}` };
    steps.push(c);
  }
  return { name, steps };
}

// ----------------------------------------------------------------- store --

let known = () => true;
let slots = Array(SLOTS).fill(null); // [{name, steps}] or null, index = slot - 1
const listeners = [];

export function loadStore() {
  slots = Array(SLOTS).fill(null);
  let raw = null;
  try { raw = JSON.parse(localStorage.getItem(STORE_KEY) || 'null'); } catch (err) { raw = null; }
  if (!raw || raw.version !== VERSION || !raw.slots || typeof raw.slots !== 'object' || Array.isArray(raw.slots)) return;
  for (const [key, m] of Object.entries(raw.slots)) {
    const n = Number(key);
    if (!Number.isInteger(n) || n < 1 || n > SLOTS) continue;
    const c = cleanMacro(m, known);
    if (!c.error) slots[n - 1] = c; // a corrupt entry is dropped, the others stay
  }
}

function saveStore() {
  const out = {};
  slots.forEach((m, i) => { if (m) out[i + 1] = m; });
  try { localStorage.setItem(STORE_KEY, JSON.stringify({ version: VERSION, slots: out })); } catch (err) { /* the macros last until the page closes */ }
  for (const fn of listeners) fn();
}

export const getMacro = n => slots[n - 1] || null;
export const allMacros = () => slots.map(m => (m ? { name: m.name, steps: m.steps.map(s => ({ ...s })) } : null));
export const onMacros = fn => listeners.push(fn);

export function setMacro(n, m) {
  const c = cleanMacro(m, known);
  if (c.error) return c.error;
  if (!Number.isInteger(n) || n < 1 || n > SLOTS) return '칸 번호가 올바르지 않습니다.';
  slots[n - 1] = c;
  saveStore();
  return null;
}

export function deleteMacro(n) {
  slots[n - 1] = null;
  saveStore();
}

export function exportJson() {
  const macros = [];
  slots.forEach((m, i) => { if (m) macros.push({ slot: i + 1, name: m.name, steps: m.steps }); });
  return JSON.stringify({ format: FORMAT, version: VERSION, macros }, null, 2);
}

// Check an exported text: {macros: [{slot, name, steps}]} or {error}. Nothing is changed.
export function parseImport(text) {
  if (typeof text !== 'string' || text.length > MAX_FILE) return { error: '파일이 너무 큽니다.' };
  let data;
  try { data = JSON.parse(text); } catch (err) { return { error: 'JSON 파일이 아닙니다.' }; }
  if (!data || typeof data !== 'object' || data.format !== FORMAT) return { error: '매크로 내보내기 파일이 아닙니다.' };
  if (data.version !== VERSION) return { error: `지원하지 않는 버전입니다 (${data.version}).` };
  if (!Array.isArray(data.macros) || data.macros.length > SLOTS) return { error: '매크로 목록이 올바르지 않습니다.' };
  const seen = new Set();
  const out = [];
  for (const m of data.macros) {
    const n = m?.slot;
    if (!Number.isInteger(n) || n < 1 || n > SLOTS) return { error: `칸 번호가 올바르지 않습니다 (${String(n).slice(0, 10)}).` };
    if (seen.has(n)) return { error: `칸 ${n}이(가) 두 번 나옵니다.` };
    seen.add(n);
    const c = cleanMacro(m, known);
    if (c.error) return { error: `칸 ${n}, ${c.error}` };
    out.push({ slot: n, ...c });
  }
  return { macros: out };
}

// Replace the slots named in the file. All or nothing. Returns an error text or null.
export function importJson(text) {
  const r = parseImport(text);
  if (r.error) return r.error;
  for (const m of r.macros) slots[m.slot - 1] = { name: m.name, steps: m.steps };
  saveStore();
  return null;
}

// ----------------------------------------------------------- the engine --

const state = { recording: null, running: null, depth: 0, abort: false };
const dialogOpen = () => !!document.querySelector('dialog[open]');
let ctx = { editor: null, registry: null, toast: () => {}, status: () => {} };

export const isRecording = () => !!state.recording;
export const isRunning = () => !!state.running;

function push(step) {
  const rec = state.recording;
  if (!rec || rec.steps.length >= MAX_STEPS) return;
  const last = rec.steps[rec.steps.length - 1];
  if (step.k === 'text' && last?.k === 'text' && last.text.length + step.text.length <= MAX_TEXT && !/\n/.test(last.text + step.text)) last.text += step.text;
  else rec.steps.push(step);
  ctx.status();
}

const installed = [];
function hook(obj, name, fn) {
  const own = Object.hasOwn(obj, name);
  const orig = obj[name];
  installed.push({ obj, name, own, orig });
  obj[name] = fn(orig);
}

// An editor method recorded when it is the outermost call (the person's key press), not when a command calls it
// and not while a dialog is open.
function editorHook(editor, name, make) {
  hook(editor, name, orig => function (...args) {
    if (state.depth > 0 || !state.recording || dialogOpen()) return orig.apply(this, args);
    state.depth++;
    let r;
    try { r = orig.apply(this, args); } finally { state.depth--; }
    const step = make(args, r);
    if (step) push(step);
    return r;
  });
}

function unhook() {
  while (installed.length) {
    const { obj, name, own, orig } = installed.pop();
    if (own) obj[name] = orig; else delete obj[name];
  }
  document.removeEventListener('click', onLegacyClick, true);
}

// A button of a command that has no `run` (a legacy module owns its handler): the click is the only place to see it.
function onLegacyClick(e) {
  if (state.depth > 0 || !state.recording || dialogOpen()) return;
  const b = e.target instanceof Element ? e.target.closest('button[id]') : null;
  const c = b && ctx.registry.byEl.get(b.id);
  if (!c || c.run || !recordable(c.id) || b.disabled) return;
  const step = { k: 'cmd', id: c.id };
  push(step);
  watchDialog(step);
}

function watchDialog(step) {
  setTimeout(() => { if (dialogOpen()) step.ui = true; }, 80);
}

function hookCommands(registry, editor) {
  hook(registry, 'run', orig => function (id) {
    const c = typeof id === 'string' ? registry.get(id) : id;
    if (state.depth > 0 || !state.recording || dialogOpen() || !c || !recordable(c.id)) return orig.call(this, id);
    const valued = VALUED[c.id];
    state.depth++;
    let ok;
    const saved = c.run;
    try {
      if (valued) {
        // the dialog reports its values: recorded when it is applied (a cancelled dialog leaves nothing)
        c.run = () => valued.open(editor, { onChanges: changes => {
          const clean = cleanChanges(changes, valued.keys);
          state.depth++;
          try { valued.apply(editor, changes); } finally { state.depth--; }
          if (state.recording) push(clean ? { k: 'cmd', id: c.id, changes: clean } : { k: 'cmd', id: c.id, ui: true });
        } });
      }
      ok = orig.call(this, id);
    } finally {
      state.depth--;
      if (valued) c.run = saved;
    }
    if (ok && !valued) {
      const step = { k: 'cmd', id: c.id };
      push(step);
      watchDialog(step);
    }
    return ok;
  });
}

const typed = a => (typeof a[0] === 'string' ? a[0] : '');

export function startRecording(slot, name) {
  if (state.recording || state.running) return '이미 기록하거나 실행하는 중입니다.';
  const editor = ctx.editor;
  state.recording = { slot, name, steps: [] };
  editorHook(editor, 'insertInline', a => {
    const t = typed(a).replace(/\r\n?/g, '\n');
    if (!t) return null;
    return t === '\t' || t === '\n' ? { k: 'char', c: t } : { k: 'text', text: t };
  });
  editorHook(editor, 'insertText', a => {
    const t = typed(a).replace(/\r\n?/g, '\n');
    return t && !/[\u0000-\u0008\u000b-\u001f\u007f]/.test(t) ? { k: 'text', text: t.slice(0, MAX_TEXT) } : null;
  });
  editorHook(editor, 'splitParagraph', a => (a[0]?.pageBreak ? { k: 'enter', pageBreak: true } : { k: 'enter' }));
  editorHook(editor, 'backspace', a => (a[0] ? { k: 'back', word: true } : { k: 'back' }));
  editorHook(editor, 'deleteForward', a => (a[0] ? { k: 'del', word: true } : { k: 'del' }));
  editorHook(editor, 'nextCell', (a, r) => (r ? { k: 'cell', dir: a[0] === -1 ? -1 : 1 } : null));
  editorHook(editor, 'horizontal', a => ({ k: 'move', m: 'h', dir: a[0] < 0 ? -1 : 1, ext: !!a[1], word: !!a[2] }));
  editorHook(editor, 'vertical', a => ({ k: 'move', m: 'v', dir: a[0] < 0 ? -1 : 1, ext: !!a[1], word: false }));
  editorHook(editor, 'lineEdge', a => ({ k: 'move', m: 'line', dir: a[0] < 0 ? -1 : 1, ext: !!a[1], word: false }));
  editorHook(editor, 'docEdge', a => ({ k: 'move', m: 'doc', dir: a[0] < 0 ? -1 : 1, ext: !!a[1], word: false }));
  editorHook(editor, 'pageMove', a => ({ k: 'move', m: 'page', dir: a[0] < 0 ? -1 : 1, ext: !!a[1], word: false }));
  editorHook(editor, 'selectAll', () => ({ k: 'selectAll' }));
  editorHook(editor, 'toggleChar', a => (FIELDS.includes(a[0]) ? { k: 'fmt', op: 'toggle', field: a[0] } : null));
  editorHook(editor, 'stepSize', a => (sgn(a[0]) ? { k: 'fmt', op: 'size', delta: a[0] } : null));
  editorHook(editor, 'setChar', a => { const c = cleanChanges(a[0], CHAR_KEYS); return c ? { k: 'fmt', op: 'char', changes: c } : null; });
  editorHook(editor, 'setPara', a => { const c = cleanChanges(a[0], PARA_KEYS); return c ? { k: 'fmt', op: 'para', changes: c } : null; });
  hookCommands(ctx.registry, editor);
  document.addEventListener('click', onLegacyClick, true);
  ctx.status();
  ctx.registry.refresh();
  return null;
}

// Stop and keep the steps in the slot. Returns {steps, error?}.
export function stopRecording({ save = true } = {}) {
  const rec = state.recording;
  if (!rec) return { steps: [] };
  state.recording = null;
  unhook();
  ctx.status();
  const out = { steps: rec.steps, slot: rec.slot, name: rec.name };
  if (save && rec.steps.length) out.error = setMacro(rec.slot, { name: rec.name, steps: rec.steps });
  ctx.registry.refresh();
  return out;
}

const samePos = (a, b) => a.list === b.list && a.para === b.para && a.off === b.off;
const sameSel = (a, b) => samePos(a.anchor, b.anchor) && samePos(a.focus, b.focus);
const wait = ms => new Promise(r => setTimeout(r, ms));

// One step, through the same methods a key press uses. Returns null, or a text saying why it stopped.
async function execStep(step, ed, reg) {
  const before = ed.doc;
  const sel = ed.sel;
  switch (step.k) {
    case 'text': if (step.text.includes('\n')) ed.insertText(step.text); else ed.insertInline(step.text); return null;
    case 'char': ed.insertInline(step.c, { merge: null }); return null;
    case 'enter': ed.splitParagraph(step.pageBreak ? { pageBreak: true } : undefined); return null;
    case 'back': ed.backspace(!!step.word); return ed.doc === before ? '문서의 처음이라 지울 글이 없습니다' : null;
    case 'del': ed.trackDir = 'fwd'; try { ed.deleteForward(!!step.word); } finally { ed.trackDir = null; } return ed.doc === before ? '문서의 끝이라 지울 글이 없습니다' : null;
    case 'cell': return ed.nextCell(step.dir) ? null : '표 칸으로 옮길 수 없습니다';
    case 'move': {
      ed[MOVES[step.m]](step.dir, step.ext, step.word);
      // Home/End at the edge of a line are no failure; an arrow, page or document move that cannot move means the end of the document
      return step.m !== 'line' && sameSel(ed.sel, sel) ? '더 이상 움직일 수 없습니다 (문서의 처음이나 끝)' : null;
    }
    case 'selectAll': ed.selectAll(); return null;
    case 'fmt':
      if (step.op === 'toggle') ed.toggleChar(step.field);
      else if (step.op === 'size') ed.stepSize(step.delta);
      else if (step.op === 'char') ed.setChar(step.changes);
      else ed.setPara(step.changes);
      return null;
    case 'cmd': {
      const c = reg.get(step.id);
      if (!c || !recordable(c.id)) return `쓸 수 없는 명령입니다 (${step.id})`;
      const label = c.menuLabel.replace(/…$/, '');
      if (!reg.isEnabled(c)) return `'${label}'을(를) 지금은 쓸 수 없습니다 (사용할 수 없는 명령)`;
      if (step.changes) {
        const v = VALUED[step.id];
        if (!v) return `값을 줄 수 없는 명령입니다 (${step.id})`;
        v.apply(ed, step.changes);
        return null;
      }
      reg.pending = null;
      if (!reg.run(c)) return `'${label}'을(를) 실행하지 못했습니다`;
      if (reg.pending) { try { await reg.pending; } catch (err) { return `'${label}': ${err?.message || err}`; } }
      await wait(0);
      if (dialogOpen()) {
        // a dialog step: the person chooses the values, the macro goes on when the dialog closes
        ctx.toast(`'${label}' 대화상자에서 값을 정하세요. 닫으면 매크로가 계속됩니다.`);
        while (dialogOpen() && !state.abort) await wait(60);
      }
      return null;
    }
    default: return `알 수 없는 단계입니다 (${step.k})`;
  }
}

export const describe = s => {
  switch (s.k) {
    case 'text': return `글 입력: ${s.text}`;
    case 'char': return s.c === '\t' ? '탭 입력' : '줄 바꿈(Shift+Enter) 입력';
    case 'enter': return s.pageBreak ? '쪽 나누기 (Ctrl+Enter)' : 'Enter (문단 나누기)';
    case 'back': return s.word ? '낱말 지우기 (Ctrl+Backspace)' : 'Backspace';
    case 'del': return s.word ? '다음 낱말 지우기 (Ctrl+Delete)' : 'Delete';
    case 'cell': return s.dir > 0 ? '다음 표 칸 (Tab)' : '이전 표 칸 (Shift+Tab)';
    case 'move': {
      const phrase = { h: s.dir < 0 ? '왼쪽 이동' : '오른쪽 이동', v: s.dir < 0 ? '위로 이동' : '아래로 이동', line: s.dir < 0 ? '줄 처음으로' : '줄 끝으로',
        doc: s.dir < 0 ? '문서 처음으로' : '문서 끝으로', page: s.dir < 0 ? '앞 쪽으로 이동' : '뒤 쪽으로 이동' }[s.m];
      return `${s.ext ? '선택하며 ' : ''}${phrase}${s.word ? ' (낱말 단위)' : ''}`;
    }
    case 'selectAll': return '모두 선택';
    case 'fmt':
      if (s.op === 'toggle') return `글자 서식 바꿈: ${{ bold: '진하게', italic: '기울임', underline: '밑줄', strike: '취소선', sup: '위 첨자', sub: '아래 첨자' }[s.field]}`;
      if (s.op === 'size') return s.delta > 0 ? '글자 크게' : '글자 작게';
      return `${s.op === 'char' ? '글자' : '문단'} 서식 값: ${JSON.stringify(s.changes)}`;
    case 'cmd': {
      const c = ctx.registry?.get(s.id);
      const label = c ? c.menuLabel.replace(/…$/, '') : s.id;
      if (s.changes) return `${label} (값: ${JSON.stringify(s.changes)})`;
      return s.ui ? `${label} (실행할 때 대화상자가 열려 값을 직접 정합니다)` : `명령: ${label}`;
    }
    default: return String(s.k);
  }
};

// Play `macro` `repeat` times. One undo step for the whole run. Returns {ok, done, message}.
export async function playMacro(macro, repeat = 1) {
  const { editor: ed, registry: reg } = ctx;
  if (state.running || state.recording) return { ok: false, done: 0, message: '기록하거나 실행하는 중에는 다른 매크로를 실행할 수 없습니다.' };
  if (ed.readOnly || ed.previewing) return { ok: false, done: 0, message: '이 문서는 고칠 수 없어 매크로를 실행하지 않습니다.' };
  if (ed.composing) return { ok: false, done: 0, message: '한글 입력 중에는 매크로를 실행하지 않습니다.' };
  const clean = cleanMacro(macro, known);
  if (clean.error) return { ok: false, done: 0, message: `매크로를 실행하지 않았습니다: ${clean.error}` };
  repeat = Math.max(1, Math.min(10000, Math.floor(repeat) || 1));
  state.running = { name: clean.name };
  state.abort = false;
  const onKey = e => { if (e.key === 'Escape') { state.abort = true; if (!dialogOpen()) { e.preventDefault(); e.stopPropagation(); } } };
  window.addEventListener('keydown', onKey, true);
  ctx.status();
  reg.refresh();
  const base = new Set(ed.undoStack);
  ed.lastEdit = null;
  let expect = ed.doc;
  let done = 0;
  let message = '';
  let slice = performance.now();
  try {
    outer: for (let r = 0; r < repeat; r++) {
      for (const [i, step] of clean.steps.entries()) {
        if (state.abort) { message = 'Esc를 눌러 멈췄습니다.'; break outer; }
        if (ed.doc !== expect) { message = '문서가 바뀌어 멈췄습니다.'; break outer; }
        if (ed.composing) { message = '한글 입력이 시작되어 멈췄습니다.'; break outer; }
        let why;
        try { why = await execStep(step, ed, reg); } catch (err) { why = `오류: ${err?.message || err}`; }
        if (why) { message = `${r + 1}번째 실행의 ${i + 1}번째 단계(${describe(step)})에서 멈췄습니다: ${why}.`; break outer; }
        expect = ed.doc;
        if (performance.now() - slice > 20) { await wait(0); slice = performance.now(); }
      }
      done++;
    }
  } finally {
    window.removeEventListener('keydown', onKey, true);
    // the whole run is one undo step: the first state before the run stays, the ones in between are dropped
    const fresh = ed.undoStack.filter(x => !base.has(x));
    if (fresh.length > 1) ed.undoStack = ed.undoStack.filter(x => base.has(x) || x === fresh[0]);
    ed.lastEdit = null;
    state.running = null;
    ctx.status();
    reg.refresh();
    ed.focus();
  }
  const ok = !message;
  const text = ok ? `매크로 '${clean.name}'을(를) ${done}번 실행했습니다.` : `매크로 '${clean.name}': ${message} (${done}번 끝까지 실행)`;
  ctx.toast(text, ok ? 'info' : 'error');
  return { ok, done, message: text };
}

export async function runSlot(n, repeat = 1) {
  const m = getMacro(n);
  if (!m) { ctx.toast(`매크로 ${n}은(는) 비어 있습니다.`, 'error'); return { ok: false, done: 0, message: '비어 있음' }; }
  return playMacro(m, repeat);
}

// -------------------------------------------------------------- commands --

export const slotKey = n => `Mod+Alt+${n === 10 ? 0 : n}`; // [추정] 한글's own keys for macros were not checked

export function defineMacroCommands(registry, app) {
  known = id => !!registry.get(id);
  loadStore();
  const idle = () => !state.recording && !state.running;
  const list = [
    { id: 'macro.record', label: '매크로 정의', menuLabel: '매크로 정의…', noRibbon: true, keepFocus: true,
      tip: '매크로 정의: 입력과 명령을 기록합니다 (마우스 클릭은 기록하지 않음)',
      icon: '<circle cx="10" cy="10" r="5" fill="currentColor"/>', run: () => openRecordDialog(), enabled: idle },
    { id: 'macro.stop', label: '기록 중지', menuLabel: '기록 중지', noRibbon: true, keepFocus: true,
      icon: '<rect x="5" y="5" width="10" height="10" fill="currentColor"/>', run: () => finishRecording(), enabled: () => !!state.recording },
    { id: 'macro.run', label: '매크로 실행', menuLabel: '매크로 실행…', noRibbon: true, keepFocus: true,
      tip: '매크로 실행: 목록에서 골라 몇 번 되풀이할지 정해 실행하고, 고치거나 내보냅니다',
      icon: '<path d="M6 4l10 6-10 6z" fill="currentColor"/>', run: () => openManager(), enabled: idle },
  ];
  for (let n = 1; n <= SLOTS; n++) {
    list.push({ id: `macro.slot${n}`, label: `매크로 ${n}`, menuLabel: `매크로 ${n}`, noRibbon: true, keepFocus: true, shortcut: slotKey(n),
      tip: `매크로 ${n} 실행`, icon: '<path d="M6 4l10 6-10 6z"/>',
      run: () => { runSlot(n); }, enabled: () => idle() && !!getMacro(n) && !ctx.editor.readOnly });
  }
  registry.define(list);
  const names = () => {
    for (let n = 1; n <= SLOTS; n++) {
      const c = registry.get(`macro.slot${n}`);
      const m = getMacro(n);
      c.menuLabel = m ? `${n}. ${m.name}` : `${n}. (비어 있음)`;
      c.tip = m ? `매크로 ${n} 실행: ${m.name}` : `매크로 ${n} (비어 있음)`;
    }
  };
  names();
  onMacros(names);
  void app;
}

function finishRecording() {
  const r = stopRecording();
  if (!r.steps.length) ctx.toast('기록된 동작이 없어 저장하지 않았습니다.', 'error');
  else if (r.error) ctx.toast(`매크로를 저장하지 못했습니다: ${r.error}`, 'error');
  else ctx.toast(`매크로 ${r.slot} '${r.name}'을(를) 저장했습니다 (${r.steps.length}단계).`);
  ctx.editor.focus();
}

// ---------------------------------------------------------------- the UI --

function shell(id, title, ...kids) {
  document.getElementById(id)?.remove();
  const dlg = h('dialog', { id, class: 'fmt-dialog macro-dialog' });
  dlg.append(h('form', { method: 'dialog' }, h('h2', { text: title }), ...kids));
  document.body.append(dlg);
  retireWithClose(dlg, ctx.editor);
  return dlg;
}

const NOTE = '기록하는 것: 입력한 글(한글 조합이 끝난 글), Enter·Backspace·Delete·Tab, 방향키·Home/End·PageUp/PageDown(Shift·Ctrl 포함), 메뉴·리본·단축키로 실행한 명령. 마우스로 문서를 누르는 것은 기록되지 않습니다.';

function openRecordDialog() {
  const slot = h('select', { id: 'mc-slot' });
  for (let n = 1; n <= SLOTS; n++) slot.append(h('option', { value: String(n), text: `${n}번${getMacro(n) ? ` (${getMacro(n).name}: 덮어씀)` : ''}` }));
  slot.value = String(Math.max(1, slots.findIndex(m => !m) + 1) || 1);
  const name = h('input', { id: 'mc-name', type: 'text', maxlength: '40', autocomplete: 'off', value: `매크로 ${slot.value}` });
  slot.addEventListener('change', () => { if (/^매크로 \d+$/.test(name.value)) name.value = `매크로 ${slot.value}`; });
  const err = h('div', { class: 'dlg-error', id: 'mc-error', role: 'alert' });
  const ok = h('button', { type: 'submit', id: 'mc-start', class: 'primary', text: '기록 시작' });
  const cancel = h('button', { type: 'submit', id: 'mc-cancel', value: 'cancel', text: '취소' });
  const dlg = shell('macro-record-dialog', '매크로 정의',
    h('p', { class: 'macro-note', text: NOTE }),
    h('label', { class: 'row' }, h('span', { class: 'lbl', text: '저장할 칸' }), slot),
    h('label', { class: 'row' }, h('span', { class: 'lbl', text: '이름' }), name), err,
    h('div', { class: 'buttons' }, cancel, ok));
  dlg.querySelector('form').addEventListener('submit', e => {
    if (e.submitter !== ok) return;
    const nm = cleanName(name.value);
    if (!nm) { e.preventDefault(); err.textContent = '이름을 적어 주세요.'; return; }
    const msg = startRecording(Number(slot.value), nm);
    if (msg) { e.preventDefault(); err.textContent = msg; return; }
    ctx.toast('기록을 시작했습니다. 상태 막대의 "기록 중지"를 누르면 끝납니다.');
  });
  dlg.showModal();
  name.focus();
}

function openManager() {
  const repeat = h('input', { id: 'mc-repeat', type: 'number', min: '1', max: '10000', value: '1', class: 'num' });
  const rows = h('div', { class: 'macro-list', id: 'mc-list' });
  const msg = h('div', { class: 'dlg-error', id: 'mc-msg', role: 'alert' });
  const file = h('input', { type: 'file', id: 'mc-file', accept: 'application/json,.json', hidden: true });
  const btn = (id, text, extra = {}) => h('button', { type: 'button', id, text, ...extra });
  const say = (t, kind = 'error') => { msg.textContent = t || ''; msg.dataset.kind = kind; };
  const close = h('button', { type: 'submit', id: 'mc-close', class: 'primary', text: '닫기' });
  const dlg = shell('macro-dialog', '매크로 실행',
    h('p', { class: 'macro-note', text: NOTE }),
    h('label', { class: 'row' }, h('span', { class: 'lbl', text: '되풀이 횟수' }), repeat), rows, msg, file,
    h('div', { class: 'buttons' }, btn('mc-export', '내보내기'), btn('mc-import', '가져오기'), close));
  function draw() {
    rows.textContent = '';
    for (let n = 1; n <= SLOTS; n++) {
      const m = getMacro(n);
      const key = formatShortcut(registry().get(`macro.slot${n}`).shortcut);
      const row = h('div', { class: 'macro-row', 'data-slot': String(n) });
      row.append(h('span', { class: 'mc-no', text: `${n}` }), h('span', { class: 'mc-name', text: m ? m.name : '(비어 있음)' }),
        h('span', { class: 'mc-steps', text: m ? `${m.steps.length}단계` : '' }), h('kbd', { text: key }));
      if (m) {
        const run = btn(`mc-run-${n}`, '실행', { class: 'primary' });
        const edit = btn(`mc-edit-${n}`, '편집');
        const del = btn(`mc-del-${n}`, '지우기');
        run.addEventListener('click', () => {
          const times = Math.max(1, Math.floor(Number(repeat.value)) || 1);
          dlg.close();
          playMacro(getMacro(n), times);
        });
        edit.addEventListener('click', () => { dlg.close(); openEditor(n); });
        del.addEventListener('click', () => { deleteMacro(n); say(`매크로 ${n}을(를) 지웠습니다.`, 'info'); draw(); });
        row.append(run, edit, del);
      }
      rows.append(row);
    }
  }
  dlg.querySelector('#mc-export').addEventListener('click', () => {
    const blob = new Blob([exportJson()], { type: 'application/json' });
    const a = h('a', { href: URL.createObjectURL(blob), download: 'opendocs-hwp-macros.json' });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    say('매크로를 파일로 내보냈습니다.', 'info');
  });
  dlg.querySelector('#mc-import').addEventListener('click', () => file.click());
  file.addEventListener('change', async () => {
    const f = file.files?.[0];
    file.value = '';
    if (!f) return;
    if (f.size > MAX_FILE) { say('파일이 너무 큽니다.'); return; }
    const e = importJson(await f.text());
    if (e) say(`가져오지 않았습니다. ${e}`);
    else { say('매크로를 가져왔습니다.', 'info'); draw(); }
  });
  draw();
  dlg.showModal();
}

const registry = () => ctx.registry;

function openEditor(n) {
  const src = getMacro(n);
  if (!src) return;
  const steps = src.steps.map(s => ({ ...s }));
  const name = h('input', { id: 'me-name', type: 'text', maxlength: '40', value: src.name, autocomplete: 'off' });
  const list = h('div', { class: 'macro-steps', id: 'me-steps' });
  const err = h('div', { class: 'dlg-error', id: 'me-error', role: 'alert' });
  const save = h('button', { type: 'submit', id: 'me-save', class: 'primary', text: '저장' });
  const cancel = h('button', { type: 'submit', id: 'me-cancel', value: 'cancel', text: '취소' });
  const dlg = shell('macro-edit-dialog', `매크로 ${n} 편집`, h('label', { class: 'row' }, h('span', { class: 'lbl', text: '이름' }), name), list, err,
    h('div', { class: 'buttons' }, cancel, save));
  const draw = () => {
    list.textContent = '';
    steps.forEach((s, i) => {
      const row = h('div', { class: 'macro-step', 'data-i': String(i) });
      const b = (cls, text, title, fn, disabled = false) => {
        const el = h('button', { type: 'button', class: cls, text, title, 'aria-label': title, disabled });
        el.addEventListener('click', fn);
        return el;
      };
      row.append(h('span', { class: 'ms-no', text: String(i + 1) }));
      if (s.k === 'text') {
        const t = h('input', { type: 'text', class: 'ms-text', value: s.text, maxlength: String(MAX_TEXT), 'aria-label': '입력할 글' });
        t.addEventListener('input', () => { s.text = t.value; });
        row.append(t);
      } else row.append(h('span', { class: 'ms-desc', text: describe(s) }));
      row.append(b('ms-up', '↑', '위로', () => { [steps[i - 1], steps[i]] = [steps[i], steps[i - 1]]; draw(); }, i === 0),
        b('ms-down', '↓', '아래로', () => { [steps[i + 1], steps[i]] = [steps[i], steps[i + 1]]; draw(); }, i === steps.length - 1),
        b('ms-del', '✕', '지우기', () => { steps.splice(i, 1); draw(); }));
      list.append(row);
    });
    if (!steps.length) list.append(h('p', { text: '단계가 없습니다. 저장하면 이 칸이 비워지지 않고 거절됩니다.' }));
  };
  dlg.querySelector('form').addEventListener('submit', e => {
    if (e.submitter !== save) return;
    const msg = setMacro(n, { name: name.value, steps });
    if (msg) { e.preventDefault(); err.textContent = msg; }
  });
  draw();
  dlg.showModal();
}

// -------------------------------------------------------- slot shortcuts --

// The default slot keys are not handled by shortcuts.js (it only handles keys the person changed), so this listener does:
// a slot's key fires only while the slot still has its default key (a changed key is taken by shortcuts.js).
function onKeyDown(e) {
  if (e.isComposing || e.keyCode === 229 || e.key === 'Process' || e.key === 'Dead' || ctx.editor?.composing) return;
  if (dialogOpen() || document.body.classList.contains('reading')) return;
  const t = e.target;
  if (t instanceof HTMLElement && t !== ctx.editor?.input && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable)) return;
  if (!e.altKey) return;
  const combo = comboOf(e);
  if (!combo) return;
  for (let n = 1; n <= SLOTS; n++) {
    const c = ctx.registry.get(`macro.slot${n}`);
    if (c.shortcut === c.defaultShortcut && normalize(c.shortcut) === combo) {
      e.preventDefault();
      e.stopImmediatePropagation();
      ctx.registry.run(c.id);
      return;
    }
  }
}

export function setupMacroUi({ editor, registry: reg, toast }) {
  const bar = document.getElementById('st-macro');
  const text = h('span', { id: 'st-macro-text' });
  const stop = h('button', { type: 'button', id: 'st-macro-stop', class: 'st-btn', text: '기록 중지', title: '기록을 끝내고 매크로를 저장합니다' });
  bar?.append(text, ' ', stop);
  stop.addEventListener('click', () => reg.run('macro.stop'));
  ctx = {
    editor, registry: reg, toast,
    status() {
      if (!bar) return;
      bar.hidden = !state.recording && !state.running;
      bar.dataset.mode = state.recording ? 'record' : state.running ? 'run' : '';
      stop.hidden = !state.recording;
      if (state.recording) text.textContent = `● 매크로 기록 중 (${state.recording.steps.length}단계, 마우스 클릭은 기록 안 됨)`;
      else if (state.running) text.textContent = `▶ 매크로 실행 중: ${state.running.name} (Esc로 멈춤)`;
      else text.textContent = '';
    },
  };
  window.addEventListener('keydown', onKeyDown, true);
  ctx.status();
  window.macros = { state, startRecording, stopRecording, playMacro, runSlot, getMacro, setMacro, deleteMacro, allMacros, exportJson, importJson, parseImport,
    cleanMacro, cleanStep, slotKey, loadStore };
}
