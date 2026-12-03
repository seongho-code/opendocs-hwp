// 환경 설정 (도구 > 환경 설정): the settings of this browser, not of a document.
//
// They live in `localStorage` under one key with a version number (`opendocs-hwp.prefs`), are read when the page starts
// and applied at once when they change. Nothing here is ever written into a document. Two of them the server must
// know (the backup copy and how many recent files to list); they are sent to `/api/prefs` (app/server.py), which
// refuses a bad value with a 400, and kept on the client when the server cannot be reached.
//
//   edit   기본 글꼴·크기 of new documents, 커서 이동 (글자/줄), 빈 글머리표에서 Enter, 삽입/수정, 되돌리기 단계
//   file   자동 저장 (켜기, 간격), 백업 복사본, 최근 문서 수, 기본 저장 형식, 새 문서·열기를 새 탭으로 (newTab, js/doctabs.js)
//   view   기본 확대 배율, 눈금자, 단위, 선택 색 and the 보기 toggles (문단 부호, 투명 선, 격자, 격자 맞춤, 격자 간격)
//   fonts  the faces listed first and the substitutes for faces that are not installed

import * as M from './model.js';
import * as Lists from './lists.js';
import * as U from './units.js';
import { setSubstitutions, isInstalled } from './fonts.js';
import { h, row, select, number, open } from './dlgkit.js';
import { loadConfig, saveConfig } from './autocorrect.js';

export const STORE_KEY = 'opendocs-hwp.prefs';
export const VERSION = 1;

export const ZOOMS = ['50', '75', '100', '125', '150', '200', 'fit', 'page'];
export const MOVES = ['char', 'line'];
export const FORMATS = ['hwpx', 'hwp'];
export const GRID_MM = [1, 2, 2.5, 5, 10];
const FACE_MAX = 80;
const MAX_FIRST = 30;
const MAX_SUBST = 50;

export function defaults() {
  return {
    version: VERSION,
    edit: { face: '', size: 10, move: 'char', endList: true, overwrite: false, undoSteps: 500 },
    file: { autosave: true, interval: 20, backup: false, recent: 8, format: 'hwpx', newTab: true },
    view: { zoom: '100', ruler: false, unit: 'mm', selColor: '#2463eb', paraMarks: false, transparent: true, grid: false, snap: true,
      gridSize: 1417 },
    fonts: { first: [], subst: {} },
  };
}

const isObj = v => v && typeof v === 'object' && !Array.isArray(v);
const num = (v, lo, hi, d, int = false) => {
  const n = typeof v === 'number' ? v : Number.NaN;
  if (!Number.isFinite(n) || n < lo || n > hi) return d;
  return int ? Math.round(n) : n;
};
const bool = (v, d) => (typeof v === 'boolean' ? v : d);
const face = v => (typeof v === 'string' && v.length <= FACE_MAX && v === v.trim() && !/[\u0000-\u001f<>&"']/.test(v) ? v : '');

// A settings object read from storage or an import: every field checked, anything unknown or bad replaced by its default.
export function sanitize(raw) {
  const d = defaults();
  if (!isObj(raw) || raw.version !== VERSION) return d;
  const e = isObj(raw.edit) ? raw.edit : {};
  const f = isObj(raw.file) ? raw.file : {};
  const v = isObj(raw.view) ? raw.view : {};
  const n = isObj(raw.fonts) ? raw.fonts : {};
  const subst = {};
  if (isObj(n.subst)) {
    for (const [k, val] of Object.entries(n.subst)) {
      if (Object.keys(subst).length >= MAX_SUBST) break;
      if (face(k) && face(val) && k !== val) subst[k] = val;
    }
  }
  return {
    version: VERSION,
    edit: {
      face: face(e.face), size: num(e.size, 1, 200, d.edit.size), move: MOVES.includes(e.move) ? e.move : d.edit.move,
      endList: bool(e.endList, d.edit.endList), overwrite: bool(e.overwrite, d.edit.overwrite),
      undoSteps: num(e.undoSteps, 1, 5000, d.edit.undoSteps, true),
    },
    file: {
      autosave: bool(f.autosave, d.file.autosave), interval: num(f.interval, 5, 3600, d.file.interval, true),
      backup: bool(f.backup, d.file.backup), recent: num(f.recent, 1, 20, d.file.recent, true),
      format: FORMATS.includes(f.format) ? f.format : d.file.format, newTab: bool(f.newTab, d.file.newTab),
    },
    view: {
      zoom: ZOOMS.includes(v.zoom) ? v.zoom : d.view.zoom, ruler: bool(v.ruler, d.view.ruler),
      unit: U.UNITS[v.unit] ? v.unit : d.view.unit,
      selColor: typeof v.selColor === 'string' && /^#[0-9a-fA-F]{6}$/.test(v.selColor) ? v.selColor.toLowerCase() : d.view.selColor,
      paraMarks: bool(v.paraMarks, d.view.paraMarks), transparent: bool(v.transparent, d.view.transparent),
      grid: bool(v.grid, d.view.grid), snap: bool(v.snap, d.view.snap), gridSize: num(v.gridSize, 100, 28350, d.view.gridSize, true),
    },
    fonts: { first: Array.isArray(n.first) ? [...new Set(n.first.map(face).filter(Boolean))].slice(0, MAX_FIRST) : [], subst },
  };
}

let cfg = null;
const listeners = [];

export function getPrefs() {
  if (!cfg) cfg = load();
  return cfg;
}

function load() {
  let raw = null;
  try { raw = JSON.parse(localStorage.getItem(STORE_KEY) || 'null'); } catch (err) { raw = null; }
  return sanitize(raw);
}

function store(next) {
  try { localStorage.setItem(STORE_KEY, JSON.stringify(next)); return true; } catch (err) { return false; }
}

// Change settings: `patch` is {section: {key: value}} (merged), checked, stored, and handed to the listeners with the
// previous settings.
export function setPrefs(patch) {
  const prev = getPrefs();
  const merged = { ...prev, version: VERSION };
  for (const [sec, vals] of Object.entries(patch)) merged[sec] = { ...prev[sec], ...vals };
  cfg = sanitize(merged);
  store(cfg);
  for (const fn of listeners) fn(cfg, prev);
  return cfg;
}

export function resetPrefs() {
  const prev = getPrefs();
  cfg = defaults();
  store(cfg);
  for (const fn of listeners) fn(cfg, prev);
  return cfg;
}

export function onPrefs(fn) { listeners.push(fn); }

// Settings are read again from storage (a change made in another tab or by a test).
export function reloadPrefs() {
  const prev = cfg;
  cfg = load();
  if (prev) for (const fn of listeners) fn(cfg, prev);
  return cfg;
}

// ------------------------------------------------------------- the editor --

// The options of typing that the editor reads (js/editor.js keeps `undoLimit`; the rest is wrapped here).
export function installPrefs(Editor) {
  const proto = Editor.prototype;
  proto.undoLimit = 500;
  proto.overwrite = false;
  proto.moveUnit = 'char';
  proto.endListOnEnter = true;

  const insertInline = proto.insertInline;
  proto.insertInline = function insertWithMode(text, opts = {}) {
    if (this.overwrite && text && !this.comp && !this.composing && M.collapsed(this.sel) && !this.previewing) {
      const f = this.strip(this.sel.focus);
      const p = M.paraAt(this.doc, f);
      // as many characters as are typed (a pasted run too) are typed over
      let next = f.off;
      for (let k = [...text].length; p && k > 0; k--) {
        const n = M.nextOffset(p, next);
        if (n === null) break;
        const gone = M.sliceItems(p.items, next, n);
        // only a plain character is typed over (not a line end, a tab, a field or an object)
        if (!gone.length || !gone.every(it => 't' in it && !/[\n\t]/.test(it.t))) break;
        next = n;
      }
      if (next > f.off) {
        const np = M.replaceInPara(p, f.off, next);
        const pos = { ...f, off: M.canonical(np, f.off) };
        this.commit(M.withPara(this.doc, f.list, f.para, np), { anchor: pos, focus: pos }, { merge: 'type' });
      }
    }
    return insertInline.call(this, text, opts);
  };

  const horizontal = proto.horizontal;
  proto.horizontal = function horizontalByUnit(dir, ext, word) {
    if (this.moveUnit === 'line' && !word) return this.lineEdge(dir, ext);
    return horizontal.call(this, dir, ext, word);
  };

  const splitParagraph = proto.splitParagraph;
  proto.splitParagraph = function splitEndingList(opts = {}) {
    if (this.endListOnEnter && !opts.pageBreak && !this.previewing && M.collapsed(this.sel)) {
      const f = this.strip(this.sel.focus);
      const p = M.paraAt(this.doc, f);
      if (p && !M.paraLen(p)) {
        const st = Lists.stateOf(this);
        // Enter on an empty bullet or numbered paragraph ends the list (the paragraph becomes an ordinary one)
        if (st.type === 'BULLET') { Lists.toggleBullet(this); return undefined; }
        if (st.type === 'NUMBER') { Lists.toggleNumber(this); return undefined; }
      }
    }
    return splitParagraph.call(this, opts);
  };

  const onKeyDown = proto.onKeyDown;
  proto.onKeyDown = function keyWithInsert(e) {
    if (e.key === 'Insert' && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey && !e.isComposing && e.keyCode !== 229 && !this.readOnly) {
      e.preventDefault();
      this.setOverwrite(!this.overwrite);
      return undefined;
    }
    return onKeyDown.call(this, e);
  };

  proto.setOverwrite = function setOverwrite(on) {
    this.overwrite = !!on;
    const el = document.getElementById('st-ins');
    if (el) el.textContent = this.overwrite ? '수정' : '삽입';
  };
}

// ------------------------------------------------------------ applying it --

// Apply what differs between `next` and `prev` (everything when `prev` is null). `hooks` are the application's parts:
// {editor, registry, viewUi, autosaveUi, pushServer, relayout}.
export function applyPrefs(next, prev, hooks) {
  const { editor, registry, viewUi, autosaveUi } = hooks;
  const changed = (sec, key) => !prev || prev[sec]?.[key] !== next[sec][key];
  const changedAny = sec => !prev || JSON.stringify(prev[sec]) !== JSON.stringify(next[sec]);
  U.setUnit(next.view.unit);
  if (changed('view', 'unit')) hooks.units?.();
  document.documentElement.style.setProperty('--sel-color', next.view.selColor);
  document.documentElement.style.setProperty('--sel-fill', hexAlpha(next.view.selColor, 0.22));
  document.documentElement.style.setProperty('--sel-cell', hexAlpha(next.view.selColor, 0.3));
  editor.undoLimit = next.edit.undoSteps;
  while (editor.undoStack && editor.undoStack.length > editor.undoLimit) editor.undoStack.shift();
  editor.moveUnit = next.edit.move;
  editor.endListOnEnter = next.edit.endList;
  if (changed('edit', 'overwrite')) editor.setOverwrite(next.edit.overwrite);
  if (changedAny('fonts')) {
    setSubstitutions(next.fonts.subst);
    hooks.fonts?.();
  }
  const view = next.view;
  if (changedAny('view') || changed('view', 'selColor')) {
    const same = !prev || ['paraMarks', 'transparent', 'grid', 'gridSize'].every(k => prev.view[k] === view[k]);
    editor.setViewOptions({ paraMarks: view.paraMarks, transparent: view.transparent, grid: view.grid, snap: view.snap, gridSize: view.gridSize },
      { redraw: !same });
    if (prev && editor.layout && changed('view', 'selColor')) editor.paintSelection();
  }
  if (autosaveUi) autosaveUi.configure({ enabled: next.file.autosave, interval: next.file.interval * 1000 });
  if (changedAny('file') && hooks.pushServer) hooks.pushServer(next);
  if (prev && changed('view', 'zoom')) viewUi?.setMode(view.zoom);
  if (prev && changed('view', 'ruler') && !!registry.app.rulerOn !== view.ruler) registry.run('view.ruler');
}

const hexAlpha = (hex, a) => {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${n >> 16}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
};

// Settings the server must know. A failed push is not an error of the dialog: the server keeps its last values.
export async function pushToServer(call, next) {
  try { await call('POST', '/api/prefs', { backup: next.file.backup, recent: next.file.recent }); return null; } catch (err) { return err.message; }
}

// ------------------------------------------------------------ the dialog --

const check = (id, on) => h('input', { id, type: 'checkbox', checked: !!on });
const UNIT_NAMES = [['mm', '밀리미터 (mm)'], ['cm', '센티미터 (cm)'], ['inch', '인치 (inch)'], ['pt', '포인트 (pt)'], ['hwpunit', 'HWPUNIT (1/7200 인치)']];
const ZOOM_NAMES = [['50', '50%'], ['75', '75%'], ['100', '100%'], ['125', '125%'], ['150', '150%'], ['200', '200%'], ['fit', '폭 맞춤'], ['page', '쪽 맞춤']];

export function openPrefsDialog({ editor, toast, faces = () => [] }) {
  const c = getPrefs();
  const ac = loadConfig();
  const subst = { ...c.fonts.subst };
  const list = faces();
  const q = (dlg, id) => dlg.querySelector(`#${id}`);

  const editRows = [
    row('새 문서 기본 글꼴', h('input', { id: 'pf-face', value: c.edit.face, list: 'fmt-faces', spellcheck: false, autocomplete: 'off', placeholder: '(함초롬바탕)' })),
    row('새 문서 기본 크기 (pt)', number('pf-size', c.edit.size, { min: 1, max: 200, step: 0.5 })),
    row('방향키 이동', select('pf-move', [['char', '글자 단위'], ['line', '줄 단위']], c.edit.move)),
    row('빈 글머리표에서 Enter', h('label', { class: 'inline' }, check('pf-endlist', c.edit.endList), ' 목록을 끝낸다')),
    row('입력 방식 기본값', select('pf-overwrite', [['false', '삽입'], ['true', '수정(덮어쓰기)']], String(c.edit.overwrite))),
    row('되돌리기 단계', number('pf-undo', c.edit.undoSteps, { min: 1, max: 5000, step: 1 })),
    row('자동 고침', h('label', { class: 'inline' }, check('pf-autocorrect', ac.on), ' 입력할 때 자동 고침')),
  ];
  const fileRows = [
    row('자동 저장', h('label', { class: 'inline' }, check('pf-autosave', c.file.autosave), ' 사용')),
    row('자동 저장 간격 (초)', number('pf-interval', c.file.interval, { min: 5, max: 3600, step: 1 })),
    row('백업 복사본', h('label', { class: 'inline' }, check('pf-backup', c.file.backup), ' 저장할 때 이전 파일을 .bak으로 보관')),
    row('최근 문서 수', number('pf-recent', c.file.recent, { min: 1, max: 20, step: 1 })),
    row('기본 저장 형식', select('pf-format', [['hwpx', 'HWPX'], ['hwp', 'HWP 5.0']], c.file.format)),
    row('새 문서·열기', h('label', { class: 'inline' }, check('pf-newtab', c.file.newTab), ' 새 탭으로 열기 (끄면 지금 문서를 바꿉니다)')),
  ];
  const viewRows = [
    row('기본 확대 배율', select('pf-zoom', ZOOM_NAMES, c.view.zoom)),
    row('눈금자', h('label', { class: 'inline' }, check('pf-ruler', c.view.ruler), ' 보이기')),
    row('단위', select('pf-unit', UNIT_NAMES, c.view.unit)),
    row('선택 색', h('input', { id: 'pf-sel', type: 'color', value: c.view.selColor })),
  ];
  const first = h('textarea', { id: 'pf-first', rows: '3', spellcheck: 'false', placeholder: '한 줄에 글꼴 하나' });
  first.value = c.fonts.first.join('\n');
  const substBox = h('div', { id: 'pf-subst', class: 'subst-list' });
  const draw = dlg => {
    substBox.textContent = '';
    for (const [from, to] of Object.entries(subst)) {
      const del = h('button', { type: 'button', class: 'subst-del', title: '삭제', text: '×' });
      del.addEventListener('click', () => { delete subst[from]; draw(dlg); });
      substBox.append(h('div', { class: 'subst-row' }, h('span', { text: `${from} → ${to}${isInstalled(to) ? '' : ' (이 컴퓨터에 없음)'}` }), del));
    }
  };
  const addFrom = h('input', { id: 'pf-sub-from', list: 'fmt-faces', placeholder: '없는 글꼴', spellcheck: false, autocomplete: 'off' });
  const addTo = h('input', { id: 'pf-sub-to', list: 'pf-installed', placeholder: '대신 쓸 글꼴', spellcheck: false, autocomplete: 'off' });
  const installed = h('datalist', { id: 'pf-installed' });
  for (const f of list) if (isInstalled(f)) installed.append(h('option', { value: f }));
  const addBtn = h('button', { type: 'button', id: 'pf-sub-add', text: '추가' });
  const fontRows = [
    row('먼저 보일 글꼴', first),
    row('대체 글꼴', h('span', { class: 'checks' }, addFrom, addTo, addBtn, installed)),
    h('div', { class: 'row' }, h('span', { class: 'lbl', text: '' }), substBox),
  ];
  const reset = h('button', { type: 'button', id: 'pf-reset', text: '기본값으로' });
  const dlg = open(editor, {
    id: 'prefs-dialog', title: '환경 설정', okLabel: '설정',
    tabs: [['편집', editRows], ['파일', fileRows], ['보기', viewRows], ['글꼴', fontRows]],
    extra: h('div', { class: 'pf-foot' }, reset),
    onApply: d => {
      const value = id => q(d, id).value;
      const size = Number(value('pf-size'));
      const undo = Number(value('pf-undo'));
      const interval = Number(value('pf-interval'));
      const recent = Number(value('pf-recent'));
      if (!(size >= 1 && size <= 200)) return '기본 글자 크기는 1에서 200 pt 사이여야 합니다.';
      if (!Number.isInteger(undo) || undo < 1 || undo > 5000) return '되돌리기 단계는 1에서 5000 사이의 정수여야 합니다.';
      if (!Number.isInteger(interval) || interval < 5 || interval > 3600) return '자동 저장 간격은 5초에서 3600초 사이의 정수여야 합니다.';
      if (!Number.isInteger(recent) || recent < 1 || recent > 20) return '최근 문서 수는 1에서 20 사이의 정수여야 합니다.';
      const faceName = value('pf-face').trim();
      if (faceName && face(faceName) !== faceName) return '글꼴 이름이 올바르지 않습니다.';
      const firsts = value('pf-first').split('\n').map(s => s.trim()).filter(Boolean);
      if (firsts.some(f => face(f) !== f)) return '먼저 보일 글꼴 이름이 올바르지 않습니다.';
      saveConfig({ ...loadConfig(), on: q(d, 'pf-autocorrect').checked });
      setPrefs({
        edit: { face: faceName, size, move: value('pf-move'), endList: q(d, 'pf-endlist').checked, overwrite: value('pf-overwrite') === 'true', undoSteps: undo },
        file: { autosave: q(d, 'pf-autosave').checked, interval, backup: q(d, 'pf-backup').checked, recent, format: value('pf-format'), newTab: q(d, 'pf-newtab').checked },
        view: { zoom: value('pf-zoom'), ruler: q(d, 'pf-ruler').checked, unit: value('pf-unit'), selColor: value('pf-sel') },
        fonts: { first: firsts, subst },
      });
      toast?.('환경 설정을 적용했습니다.');
      return null;
    },
  });
  draw(dlg);
  addBtn.addEventListener('click', () => {
    const from = addFrom.value.trim();
    const to = addTo.value.trim();
    if (!from || !to || from === to || face(from) !== from || face(to) !== to) { toast?.('바꿀 글꼴과 대신 쓸 글꼴을 서로 다르게 쓰세요.', 'error'); return; }
    if (!isInstalled(to)) { toast?.(`${to} 글꼴이 이 컴퓨터에 없습니다.`, 'error'); return; }
    if (Object.keys(subst).length >= MAX_SUBST && !(from in subst)) { toast?.(`대체 글꼴은 ${MAX_SUBST}개까지입니다.`, 'error'); return; }
    subst[from] = to;
    addFrom.value = '';
    addTo.value = '';
    draw(dlg);
  });
  reset.addEventListener('click', () => {
    resetPrefs();
    saveConfig({ ...loadConfig(), on: true });
    toast?.('환경 설정을 기본값으로 되돌렸습니다.');
    dlg.close();
  });
  return dlg;
}
