// Application shell: toolbar, file dialogs, status bar, talking to the local server.

import { Editor } from './editor.js';
import * as Lists from './lists.js';
import { openCharDialog, openParaDialog } from './dialogs.js';
import { Finder } from './find.js';
import { printDocument, preparePrint, cleanupPrint } from './print.js';

const params = new URLSearchParams(location.search);
let token = params.get('t');
try {
  if (token) sessionStorage.setItem('opendocs-token', token);
  else token = sessionStorage.getItem('opendocs-token');
} catch (err) { /* storage may be unavailable */ }
if (params.has('t')) history.replaceState(null, '', location.pathname + location.hash);

async function call(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: { 'X-OpenDocs-Token': token || '', 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = null;
  try { data = await res.json(); } catch (err) { data = null; }
  if (!res.ok) throw new Error(data?.error || `${res.status} ${res.statusText}`);
  return data;
}

const $ = sel => document.querySelector(sel);
const state = { info: null };

const editor = new Editor($('#workspace'), {
  binUrl: src => `/api/doc/${state.info?.id}/bin/${encodeURIComponent(src)}?t=${encodeURIComponent(token || '')}`,
  onChange: () => refreshStatus(),
  onSaveRequest: as => (as ? saveAs() : save()),
});
window.editor = editor; // for tests and debugging
const finder = new Finder(editor, { toast: m => toast(m) });
window.finder = finder;
window.printApi = { preparePrint: () => preparePrint(editor), cleanupPrint };

function toast(message, kind = 'info') {
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = message;
  $('#toasts').appendChild(el);
  setTimeout(() => el.remove(), kind === 'error' ? 8000 : 3000);
}

function refreshStatus() {
  if (!state.info || !editor.layout) return;
  const st = editor.status();
  const zones = { header: '머리말', footer: '꼬리말', footnote: '각주', endnote: '미주', body: '' };
  $('#st-page').textContent = `${st.page}/${st.pages} 쪽`;
  $('#st-pos').textContent = `${st.section}구역 · ${st.para}문단 · ${st.line}줄 · ${st.col}칸${zones[st.zone] ? ` · ${zones[st.zone]}` : ''}`;
  $('#st-font').textContent = `${st.face} ${Number(st.size.toFixed(1))}pt`;
  $('#st-format').textContent = state.info.saveFormat === 'hwp' ? 'HWP 5.0' : 'HWPX';
  const dirty = editor.dirty;
  $('#doc-name').textContent = state.info.name;
  $('#doc-name').title = state.info.path || '저장하지 않은 새 문서';
  $('#doc-dirty').hidden = !dirty;
  guardUnload(dirty);
  document.title = `${dirty ? '* ' : ''}${state.info.name} - opendocs-hwp`;
  $('#btn-undo').disabled = !editor.undoStack.length;
  $('#btn-redo').disabled = !editor.redoStack.length;
  refreshFormat(st);
}

// ---------------------------------------------------------- format bar --

const COMMON_FACES = ['함초롬바탕', '함초롬돋움', '맑은 고딕', '바탕', '돋움', '굴림', '궁서', '나눔고딕', '나눔명조',
  '나눔바른고딕', 'Apple SD Gothic Neo', 'AppleMyungjo', 'Arial', 'Times New Roman'];

function setupFormatBar() {
  const doc = editor.doc;
  const sel = $('#fmt-style');
  sel.textContent = '';
  for (const [label, type] of [['문단 스타일', 'PARA'], ['글자 스타일', 'CHAR']]) {
    const styles = (doc.styles || []).filter(x => x.type === type);
    if (!styles.length) continue;
    const group = document.createElement('optgroup');
    group.label = label;
    for (const st of styles) {
      const o = document.createElement('option');
      o.value = st.id;
      o.textContent = st.name || st.engName || `스타일 ${st.id}`;
      group.appendChild(o);
    }
    sel.appendChild(group);
  }
  const faces = new Set();
  for (const cs of doc.charShapes) for (const f of cs.faces || []) if (f) faces.add(f);
  for (const f of COMMON_FACES) faces.add(f);
  const list = $('#fmt-faces');
  list.textContent = '';
  for (const f of faces) {
    const o = document.createElement('option');
    o.value = f;
    list.appendChild(o);
  }
}

function refreshFormat(st) {
  const cs = st.charShape;
  const ps = st.paraShape;
  if (!cs || !ps) return;
  const press = (id, on) => $(id).setAttribute('aria-pressed', on ? 'true' : 'false');
  press('#fmt-bold', cs.bold);
  press('#fmt-italic', cs.italic);
  press('#fmt-underline', cs.underline && cs.underline !== 'NONE');
  press('#fmt-strike', cs.strike);
  press('#fmt-sup', cs.sup);
  press('#fmt-sub', cs.sub);
  for (const b of document.querySelectorAll('[data-align]')) press(`#${b.id}`, b.dataset.align === ps.align);
  if (document.activeElement !== $('#fmt-face')) $('#fmt-face').value = cs.faces[0] || '';
  if (document.activeElement !== $('#fmt-size')) $('#fmt-size').value = Number((cs.size / 100).toFixed(1));
  $('#fmt-color-bar').style.background = cs.color || '#000000';
  $('#fmt-shade-bar').style.background = cs.shade || 'transparent';
  if (document.activeElement !== $('#fmt-style')) $('#fmt-style').value = String(st.style);
  const line = $('#fmt-line');
  const known = ps.lineType === 'PERCENT' && [...line.options].some(o => o.value === String(ps.lineValue));
  const other = line.querySelector('option[value="other"]');
  other.textContent = ps.lineType === 'PERCENT' ? `${ps.lineValue}%` : `${{ FIXED: '고정', AT_LEAST: '최소', BETWEEN_LINES: '여백' }[ps.lineType] || ''} ${Number((ps.lineValue / 100).toFixed(1))}pt`;
  if (document.activeElement !== line) line.value = known ? String(ps.lineValue) : 'other';
  const h = ps.heading || { type: 'NONE' };
  press('#fmt-bullet', h.type === 'BULLET');
  press('#fmt-number', h.type === 'NUMBER');
  $('#fmt-bullet').title = h.type === 'BULLET' ? `글머리표 (${h.level + 1}수준)` : '글머리표';
  $('#fmt-number').title = h.type === 'NUMBER' ? `문단 번호 (${h.level + 1}수준)` : h.type === 'OUTLINE' ? `개요 (${h.level + 1}수준)` : '문단 번호';
  $('#fmt-level-down').disabled = h.type === 'NONE' || h.level <= 0;
  $('#fmt-level-up').disabled = h.type === 'NONE' || h.level >= Lists.MAX_LEVEL;
}

// ------------------------------------------------- bullets & numbering --

let menu = null;
function closeMenu() { menu?.remove(); menu = null; }
function popup(anchor, build) {
  const was = menu && menu.dataset.for === anchor.id;
  closeMenu();
  if (was) return;
  menu = document.createElement('div');
  menu.className = 'menu';
  menu.dataset.for = anchor.id;
  build(menu);
  document.body.append(menu);
  const r = anchor.getBoundingClientRect();
  menu.style.left = `${Math.min(r.left, window.innerWidth - menu.offsetWidth - 8)}px`;
  menu.style.top = `${r.bottom + 4}px`;
}
document.addEventListener('mousedown', e => { if (menu && !menu.contains(e.target) && !e.target.closest('.narrow')) closeMenu(); });

$('#fmt-bullet').addEventListener('click', () => { Lists.toggleBullet(editor); editor.focus(); });
$('#fmt-number').addEventListener('click', () => { Lists.toggleNumber(editor); editor.focus(); });
$('#fmt-level-up').addEventListener('click', () => { Lists.shiftLevel(editor, 1); editor.focus(); });
$('#fmt-level-down').addEventListener('click', () => { Lists.shiftLevel(editor, -1); editor.focus(); });
$('#fmt-bullet-menu').addEventListener('click', e => popup(e.currentTarget, m => {
  const grid = document.createElement('div');
  grid.className = 'chars';
  const h = editor.status().paraShape.heading;
  const cur = h?.type === 'BULLET' ? editor.doc.bullets[h.id]?.char : null;
  for (const ch of Lists.BULLET_CHARS) {
    const b = document.createElement('button');
    b.textContent = ch;
    b.dataset.char = ch;
    b.title = `글머리표 ${ch}`;
    b.setAttribute('aria-pressed', ch === cur ? 'true' : 'false');
    b.addEventListener('click', () => { closeMenu(); Lists.toggleBullet(editor, ch); editor.focus(); });
    grid.append(b);
  }
  m.append(grid);
}));
$('#fmt-number-menu').addEventListener('click', e => popup(e.currentTarget, m => {
  const list = document.createElement('div');
  list.className = 'list';
  const h = editor.status().paraShape.heading;
  const cur = h?.type === 'NUMBER' ? Lists.presetOf(editor.doc, h.id) : null;
  Lists.NUMBER_PRESETS.forEach((p, k) => {
    const b = document.createElement('button');
    b.textContent = p.label;
    b.dataset.preset = String(k);
    b.setAttribute('aria-pressed', p === cur ? 'true' : 'false');
    b.addEventListener('click', () => { closeMenu(); Lists.toggleNumber(editor, p); editor.focus(); });
    list.append(b);
  });
  m.append(list);
}));
$('#fmt-chardlg').addEventListener('click', () => openCharDialog(editor));
$('#fmt-paradlg').addEventListener('click', () => openParaDialog(editor));
$('#btn-find').addEventListener('click', () => finder.open());
$('#btn-replace').addEventListener('click', () => finder.open({ replace: true }));
$('#btn-print').addEventListener('click', () => printDocument(editor));

const formatButtons = {
  '#fmt-bold': () => editor.toggleChar('bold'),
  '#fmt-italic': () => editor.toggleChar('italic'),
  '#fmt-underline': () => editor.toggleChar('underline'),
  '#fmt-strike': () => editor.toggleChar('strike'),
  '#fmt-sup': () => editor.toggleChar('sup'),
  '#fmt-sub': () => editor.toggleChar('sub'),
  '#fmt-bigger': () => editor.stepSize(1),
  '#fmt-smaller': () => editor.stepSize(-1),
  '#fmt-noshade': () => editor.setChar({ shade: null }),
};
for (const [id, run] of Object.entries(formatButtons)) {
  $(id).addEventListener('mousedown', e => e.preventDefault());
  $(id).addEventListener('click', () => { run(); editor.focus(); });
}
for (const b of document.querySelectorAll('[data-align]')) {
  b.addEventListener('mousedown', e => e.preventDefault());
  b.addEventListener('click', () => { editor.setPara({ align: b.dataset.align }); editor.focus(); });
}
$('#fmt-style').addEventListener('change', e => { editor.applyStyle(Number(e.target.value)); editor.focus(); });
$('#fmt-face').addEventListener('change', e => {
  const face = e.target.value.trim();
  if (face) editor.setChar({ faces: Array(7).fill(face) });
  editor.focus();
});
$('#fmt-face').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); e.target.blur(); } else if (e.key === 'Escape') editor.focus(); });
$('#fmt-size').addEventListener('change', e => {
  const pt = Number(e.target.value);
  if (pt >= 1 && pt <= 4096) editor.setChar({ size: Math.round(pt * 100) });
  editor.focus();
});
$('#fmt-size').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); e.target.blur(); } else if (e.key === 'Escape') editor.focus(); });
$('#fmt-color').addEventListener('change', e => { editor.setChar({ color: e.target.value.toUpperCase() }); editor.focus(); });
$('#fmt-shade').addEventListener('change', e => { editor.setChar({ shade: e.target.value.toUpperCase() }); editor.focus(); });
$('#fmt-line').addEventListener('change', e => {
  if (e.target.value !== 'other') editor.setPara({ lineType: 'PERCENT', lineValue: Number(e.target.value) });
  editor.focus();
});

function show(payload) {
  state.info = { id: payload.id, name: payload.name, path: payload.path, format: payload.format, saveFormat: payload.saveFormat };
  editor.docId = payload.id;
  editor.load(payload.model);
  setupFormatBar();
  history.replaceState(null, '', `${location.pathname}#doc=${payload.id}`);
  refreshStatus();
  editor.focus();
}

function confirmDiscard() {
  return !editor.dirty || confirm('저장하지 않은 내용이 있습니다. 버릴까요?');
}

async function newDoc() {
  if (!confirmDiscard()) return;
  try { show(await call('POST', '/api/new', {})); } catch (err) { toast(err.message, 'error'); }
}

async function openPath(path) {
  try {
    show(await call('POST', '/api/open', { path }));
    toast(`${state.info.name}을(를) 열었습니다.`);
  } catch (err) {
    toast(err.message, 'error');
  }
}

let saving = false;
async function save(path = null) {
  if (!state.info) return;
  if (!path && !state.info.path) return saveAs();
  if (saving) return;
  saving = true;
  const doc = editor.doc;
  try {
    const res = await call('POST', `/api/doc/${state.info.id}/save`, { model: editor.serialize(), path });
    Object.assign(state.info, { name: res.name, path: res.path, saveFormat: res.saveFormat });
    editor.markSaved(doc, res.created);
    toast(`${res.name}에 저장했습니다.`);
  } catch (err) {
    toast(err.message, 'error');
  } finally {
    saving = false;
    refreshStatus();
  }
}

// ------------------------------------------------------------ file dialog --

const dialog = $('#file-dialog');
let dialogMode = 'open';
let dialogPath = null;

async function browse(path) {
  try {
    const res = await call('POST', '/api/fs', { path });
    dialogPath = res.path;
    $('#fd-path').value = res.path;
    const list = $('#fd-list');
    list.textContent = '';
    if (res.parent) list.appendChild(entry({ name: '..', dir: true }, res.parent));
    for (const e of res.entries) list.appendChild(entry(e, `${res.path}/${e.name}`));
    if (!res.entries.length) {
      const li = document.createElement('li');
      li.className = 'empty';
      li.textContent = '한글 문서가 없습니다.';
      list.appendChild(li);
    }
  } catch (err) {
    toast(err.message, 'error');
  }
}

function entry(e, full) {
  const li = document.createElement('li');
  li.className = e.dir ? 'dir' : 'file';
  li.tabIndex = 0;
  li.textContent = e.name === '..' ? '⬑ 상위 폴더' : e.name;
  if (e.size !== undefined) {
    const small = document.createElement('span');
    small.className = 'size';
    small.textContent = e.size > 1048576 ? `${(e.size / 1048576).toFixed(1)}MB` : `${Math.max(1, Math.round(e.size / 1024))}KB`;
    li.appendChild(small);
  }
  const activate = () => {
    if (e.dir) browse(full);
    else if (dialogMode === 'open') { dialog.close(); openPath(full); }
    else $('#fd-name').value = e.name.replace(/\.(hwpx?|HWPX?)$/, '');
  };
  li.addEventListener('click', () => {
    if (e.dir) browse(full);
    else if (dialogMode === 'save') activate();
    else { for (const x of li.parentElement.children) x.classList.remove('selected'); li.classList.add('selected'); li.dataset.full = full; }
  });
  li.addEventListener('dblclick', activate);
  li.addEventListener('keydown', ev => { if (ev.key === 'Enter') activate(); });
  return li;
}

function openDialog(mode) {
  dialogMode = mode;
  dialog.dataset.mode = mode;
  $('#fd-title').textContent = mode === 'open' ? '문서 열기' : '다른 이름으로 저장';
  $('#fd-ok').textContent = mode === 'open' ? '열기' : '저장';
  const fmt = $('#fd-format');
  if (mode === 'save') {
    const base = (state.info?.name || '새 문서').replace(/\.(hwpx?|HWPX?)$/, '');
    $('#fd-name').value = base;
    fmt.value = state.info?.saveFormat || 'hwpx';
    fmt.querySelector('option[value="hwpx"]').disabled = state.info?.format === 'hwp';
  }
  const start = state.info?.path ? state.info.path.replace(/\/[^/]*$/, '') : dialogPath;
  browse(start);
  dialog.showModal();
}

function saveAs() {
  openDialog('save');
}

$('#fd-path').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); browse($('#fd-path').value); } });
$('#fd-cancel').addEventListener('click', () => dialog.close());
$('#fd-ok').addEventListener('click', e => {
  e.preventDefault();
  if (dialogMode === 'open') {
    const sel = $('#fd-list .selected');
    if (sel) { dialog.close(); openPath(sel.dataset.full); }
    return;
  }
  const name = $('#fd-name').value.trim();
  if (!name) return;
  const ext = $('#fd-format').value;
  const file = /\.(hwpx?)$/i.test(name) ? name : `${name}.${ext}`;
  dialog.close();
  save(`${dialogPath}/${file}`);
});
dialog.addEventListener('close', () => editor.focus());

// ---------------------------------------------------------------- toolbar --

$('#btn-new').addEventListener('click', newDoc);
$('#btn-open').addEventListener('click', () => openDialog('open'));
$('#btn-save').addEventListener('click', () => save());
$('#btn-saveas').addEventListener('click', saveAs);
$('#btn-undo').addEventListener('click', () => { editor.undo(); editor.focus(); });
$('#btn-redo').addEventListener('click', () => { editor.redo(); editor.focus(); });
$('#btn-pagebreak').addEventListener('click', () => { editor.splitParagraph({ pageBreak: true }); editor.focus(); });
$('#zoom').addEventListener('change', e => {
  const v = e.target.value;
  if (v === 'fit') {
    const page = editor.layout.pages[0];
    const avail = $('#workspace').clientWidth - 48;
    editor.setZoom(Math.max(0.25, Math.min(4, avail / (page.width * 96 / 7200))));
  } else {
    editor.setZoom(Number(v) / 100);
  }
  editor.focus();
});
for (const b of document.querySelectorAll('.toolbar button')) b.addEventListener('mousedown', e => e.preventDefault());

window.addEventListener('keydown', e => {
  const mod = /Mac/.test(navigator.platform) ? e.metaKey : e.ctrlKey;
  if (e.isComposing || e.keyCode === 229 || document.querySelector('dialog[open]')) return;
  // 한글 shortcuts: Alt+L 글자 모양, Alt+T 문단 모양, Ctrl+NumPad+/− 수준 증가/감소
  if (e.altKey && !mod && !e.shiftKey && (e.code === 'KeyL' || e.code === 'KeyT')) {
    e.preventDefault();
    if (e.code === 'KeyL') openCharDialog(editor); else openParaDialog(editor);
    return;
  }
  if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.code === 'NumpadAdd' || e.code === 'NumpadSubtract')) {
    e.preventDefault();
    Lists.shiftLevel(editor, e.code === 'NumpadAdd' ? 1 : -1);
    return;
  }
  if (!mod) return;
  if (!e.shiftKey && !e.altKey && ['KeyF', 'KeyH', 'KeyP'].includes(e.code)) {
    e.preventDefault();
    if (e.code === 'KeyP') printDocument(editor);
    else finder.open({ replace: e.code === 'KeyH' });
    return;
  }
  if (e.key.toLowerCase() === 'o') { e.preventDefault(); openDialog('open'); }
  else if (e.key.toLowerCase() === 's' && document.activeElement !== editor.input) { e.preventDefault(); if (e.shiftKey) saveAs(); else save(); }
});
// Printing from the browser's own menu: draw the pages first.
window.addEventListener('beforeprint', () => { if (editor.layout && !document.getElementById('print-root')) preparePrint(editor); });
window.addEventListener('afterprint', cleanupPrint);
// Warn before leaving with unsaved changes. The listener is present only while
// there are changes: a permanent one keeps the page out of the back/forward
// cache, and Chrome can stall a later navigation back to this site.
function onBeforeUnload(e) {
  e.preventDefault();
  e.returnValue = '';
}
let guarding = false;
function guardUnload(on) {
  if (on === guarding) return;
  guarding = on;
  if (on) window.addEventListener('beforeunload', onBeforeUnload);
  else window.removeEventListener('beforeunload', onBeforeUnload);
}
window.addEventListener('pagehide', () => guardUnload(false));
window.addEventListener('pageshow', () => guardUnload(editor.dirty));

// ------------------------------------------------------------------ start --

async function start() {
  if (!token) {
    toast('주소에 접근 토큰이 없습니다. 터미널에 나온 주소로 여세요.', 'error');
    return;
  }
  await document.fonts?.ready;
  const m = /doc=([\w-]+)/.exec(location.hash);
  try {
    show(m ? await call('GET', `/api/doc/${m[1]}`) : await call('POST', '/api/new', {}));
  } catch (err) {
    toast(err.message, 'error');
    try { show(await call('POST', '/api/new', {})); } catch (e2) { /* nothing more to do */ }
  }
  document.body.classList.add('ready');
}

start();
