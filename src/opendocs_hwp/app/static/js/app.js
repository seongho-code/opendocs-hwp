// Application shell: toolbar, file dialogs, status bar, talking to the local server.

import { Editor } from './editor.js';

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
}

function show(payload) {
  state.info = { id: payload.id, name: payload.name, path: payload.path, format: payload.format, saveFormat: payload.saveFormat };
  editor.docId = payload.id;
  editor.load(payload.model);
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
  if (!mod) return;
  if (e.key.toLowerCase() === 'o') { e.preventDefault(); openDialog('open'); }
  else if (e.key.toLowerCase() === 's' && document.activeElement !== editor.input) { e.preventDefault(); if (e.shiftKey) saveAs(); else save(); }
});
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
