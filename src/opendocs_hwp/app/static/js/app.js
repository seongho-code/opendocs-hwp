// Application shell: toolbar, file dialogs, status bar, talking to the local server.

import { Editor } from './editor.js';
import * as Lists from './lists.js';
import { openCharDialog, openParaDialog } from './dialogs.js';
import { Finder } from './find.js';
import { setupFurnitureUi } from './furniture.js';
import { printDocument, preparePrint, cleanupPrint } from './print.js';
import { setupPictureUi } from './pictures.js';
import { installPageSetup, setupPageUi } from './pagesetup.js';
import { installColumns, setupColumnsUi } from './columns.js';
import { setupContextMenu } from './contextmenu.js';
import { installStyles, setupStylesUi } from './styles.js';
import { installBorders, openPageBorderDialog } from './borders.js';
import { installFormat2 } from './format2.js';
import { openTabDialog } from './tabdlg.js';
import { setupRuler } from './ruler.js';

import { installView, setupViewUi } from './view.js';
import { installAutosave, setupAutosaveUi, showRecent } from './autosave.js';
import { setupOutlineUi } from './outline.js';
import { setupTocUi } from './toc.js';
import { setupDocInfoUi } from './docinfo.js';

installView(Editor);
installAutosave(Editor);
installPageSetup(Editor);
installColumns(Editor);
installStyles(Editor);
installBorders(Editor);
installFormat2(Editor);
import { setupObjectUi } from './objects.js';
import { setupDraw3Ui } from './draw3.js';
import { setupEquationUi } from './equation.js';
import { setupChartUi } from './chart.js';
import { setupMarksUi } from './marks.js';
import { setupTableResize } from './table-resize.js';
import { setupTrackUi } from './track.js';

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
  onDialog: name => tableDialog(name),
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
  refreshTableBar();
  outlineUi.refresh();
  furnitureUi.refresh();
  pageUi.refresh();
  columnsUi.refresh();
  ruler?.refresh();
}

// ---------------------------------------------------------- format bar --

const COMMON_FACES = ['함초롬바탕', '함초롬돋움', '맑은 고딕', '바탕', '돋움', '굴림', '궁서', '나눔고딕', '나눔명조',
  '나눔바른고딕', 'Apple SD Gothic Neo', 'AppleMyungjo', 'Arial', 'Times New Roman'];

let styleOptionsFor = null;
function fillStyleOptions() {
  const doc = editor.doc;
  styleOptionsFor = doc.styles;
  const sel = $('#fmt-style');
  sel.textContent = '';
  for (const [label, type] of [['문단 스타일', 'PARA'], ['글자 스타일', 'CHAR']]) {
    const styles = (doc.styles || []).filter(x => x.type === type && !x.deleted);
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
}

function setupFormatBar() {
  const doc = editor.doc;
  fillStyleOptions();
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
  if (editor.doc.styles !== styleOptionsFor) fillStyleOptions();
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
$('#fmt-tabdlg').addEventListener('click', () => openTabDialog(editor, { def: editor.currentTabs() }));
const ruler = setupRuler(editor, $('#ruler'));
window.ruler = ruler;
// the zoom box, Ctrl+wheel and the view modes (js/view.js) all go through editor.setZoom: the ruler follows
const setZoomPlain = editor.setZoom.bind(editor);
editor.setZoom = z => { const r = setZoomPlain(z); ruler.refresh(); return r; };
$('#fmt-ruler').addEventListener('click', e => {
  const on = e.currentTarget.getAttribute('aria-pressed') !== 'true';
  e.currentTarget.setAttribute('aria-pressed', String(on));
  ruler.show(on);
  editor.focus();
});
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

// ------------------------------------------------------------ table bar --

// A small modal form: fields are {name, label, type: 'number' | 'choice', value, min, max, options: [[value, label]]}.
// Resolves to {name: value} or null when cancelled.
function ask(title, fields, okLabel = '확인') {
  return new Promise(resolve => {
    const dlg = document.createElement('dialog');
    dlg.className = 'form';
    const form = document.createElement('form');
    form.method = 'dialog';
    const h = document.createElement('h2');
    h.textContent = title;
    form.appendChild(h);
    const rows = document.createElement('div');
    rows.className = 'rows';
    const inputs = {};
    for (const f of fields) {
      const label = document.createElement('label');
      label.className = 'field';
      label.append(f.label);
      let input;
      if (f.type === 'choice') {
        input = document.createElement('select');
        for (const [value, text] of f.options) {
          const o = document.createElement('option');
          o.value = value;
          o.textContent = text;
          input.appendChild(o);
        }
        input.value = f.value;
      } else {
        input = document.createElement('input');
        input.type = 'number';
        input.min = f.min ?? 1;
        input.max = f.max ?? 100;
        input.value = f.value;
      }
      input.name = f.name;
      inputs[f.name] = input;
      label.appendChild(input);
      rows.appendChild(label);
    }
    form.appendChild(rows);
    const buttons = document.createElement('div');
    buttons.className = 'buttons';
    const cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.textContent = '취소';
    const ok = document.createElement('button');
    ok.type = 'submit';
    ok.className = 'primary';
    ok.textContent = okLabel;
    buttons.append(cancel, ok);
    form.appendChild(buttons);
    dlg.appendChild(form);
    document.body.appendChild(dlg);
    let result = null;
    cancel.addEventListener('click', () => dlg.close());
    form.addEventListener('submit', () => {
      result = {};
      for (const f of fields) result[f.name] = f.type === 'choice' ? inputs[f.name].value : Number(inputs[f.name].value);
    });
    dlg.addEventListener('close', () => {
      dlg.remove();
      editor.focus();
      resolve(result);
    });
    dlg.showModal();
    const first = Object.values(inputs)[0];
    first.focus();
    if (first.select) first.select();
  });
}

async function tableDialog(name) {
  if (name === 'insert') {
    const r = await ask('표 만들기', [
      { name: 'rows', label: '줄 개수', type: 'number', value: 2, min: 1, max: 100 },
      { name: 'cols', label: '칸 개수', type: 'number', value: 2, min: 1, max: 40 },
    ], '만들기');
    if (r) editor.insertTable(r.rows, r.cols);
  } else if (name === 'split') {
    const r = await ask('셀 나누기', [
      { name: 'rows', label: '줄 개수', type: 'number', value: 2, min: 1, max: 50 },
      { name: 'cols', label: '칸 개수', type: 'number', value: 1, min: 1, max: 30 },
    ], '나누기');
    if (r && !editor.splitCell(r.rows, r.cols)) toast('나눌 수 없습니다. 셀 하나를 고르고 2 이상으로 나누세요.', 'error');
  } else if (name === 'addrowcol') {
    const r = await ask('줄/칸 추가', [
      { name: 'where', label: '추가할 곳', type: 'choice', value: 'row-below',
        options: [['row-below', '아래쪽에 줄'], ['row-above', '위쪽에 줄'], ['col-right', '오른쪽에 칸'], ['col-left', '왼쪽에 칸']] },
      { name: 'count', label: '개수', type: 'number', value: 1, min: 1, max: 50 },
    ], '추가');
    if (!r) return;
    if (r.where === 'row-below') editor.addRows(r.count, true);
    else if (r.where === 'row-above') editor.addRows(r.count, false);
    else if (r.where === 'col-right') editor.addColumns(r.count, true);
    else editor.addColumns(r.count, false);
  } else if (name === 'delrowcol') {
    const r = await ask('줄/칸 지우기', [
      { name: 'what', label: '지울 것', type: 'choice', value: 'row', options: [['row', '줄'], ['col', '칸']] },
    ], '지우기');
    if (!r) return;
    if (r.what === 'row') editor.removeRows();
    else editor.removeColumns();
  }
}

const tableButtons = {
  '#tb-insert': () => tableDialog('insert'),
  '#tb-row-above': () => editor.addRow(false),
  '#tb-row-below': () => editor.addRow(true),
  '#tb-col-left': () => editor.addColumn(false),
  '#tb-col-right': () => editor.addColumn(true),
  '#tb-del-row': () => editor.removeRows(),
  '#tb-del-col': () => editor.removeColumns(),
  '#tb-del-table': () => editor.removeTable(),
  '#tb-cellblock': () => editor.cycleCellSel(),
  '#tb-merge': () => editor.mergeCells(),
  '#tb-split': () => tableDialog('split'),
  '#tb-nofill': () => editor.setCellFill(null),
  '#tb-border-on': () => editor.setCellBorders(true),
  '#tb-border-off': () => editor.setCellBorders(false),
};
for (const [id, run] of Object.entries(tableButtons)) {
  $(id).addEventListener('mousedown', e => e.preventDefault());
  $(id).addEventListener('click', () => { run(); if (!$('dialog.form')) editor.focus(); });
}
$('#tb-fill').addEventListener('input', e => { $('#tb-fill-bar').style.background = e.target.value; });
$('#tb-fill').addEventListener('change', e => { editor.setCellFill(e.target.value.toUpperCase()); editor.focus(); });

function refreshTableBar() {
  const ts = editor.tableState();
  for (const id of Object.keys(tableButtons)) if (id !== '#tb-insert') $(id).disabled = !ts.inTable;
  $('#tb-fill').disabled = !ts.inTable;
  $('#tb-merge').disabled = !ts.canMerge;
  $('#tb-split').disabled = !ts.canSplit;
  $('#tb-cellblock').setAttribute('aria-pressed', ts.block ? 'true' : 'false');
  refreshTable2Bar();
}

const furnitureUi = setupFurnitureUi({ editor, ask, toast, $ });
const pageUi = setupPageUi({ editor, toast, $ });
const columnsUi = setupColumnsUi({ editor, toast, $ });
setupStylesUi({ editor, $ });
$('#pg-border').addEventListener('mousedown', e => e.preventDefault());
$('#pg-border').addEventListener('click', () => openPageBorderDialog(editor));
window.contextMenu = setupContextMenu({ editor, toast });

function show(payload) {
  state.info = { id: payload.id, name: payload.name, path: payload.path, format: payload.format, saveFormat: payload.saveFormat };
  editor.docId = payload.id;
  editor.fileFormat = payload.saveFormat;
  editor.load(payload.model);
  setupFormatBar();
  history.replaceState(null, '', `${location.pathname}#doc=${payload.id}`);
  refreshStatus();
  viewUi.refit();
  autosaveUi.reset();
  editor.focus();
  return autosaveUi.check();
}

function confirmDiscard() {
  if (!editor.dirty) return true;
  if (!confirm('저장하지 않은 내용이 있습니다. 버릴까요?')) return false;
  autosaveUi.clear(); // the person chose to throw the changes away: no recovery copy of them either
  return true;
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
    // styles were deleted: the ids above them moved, so the document is read again
    if (res.styleMap) show(await call('GET', `/api/doc/${state.info.id}`));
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
  }
  const start = state.info?.path ? state.info.path.replace(/\/[^/]*$/, '') : dialogPath;
  browse(start);
  if (mode === 'open') showRecent({ call, container: $('#fd-recent'), open: path => { dialog.close(); openPath(path); } });
  else $('#fd-recent').hidden = true;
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
// (the zoom box and the view modes are set up in js/view.js)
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

// --------------------------------------------------------------- pictures --

async function uploadImage(blob) {
  if (!state.info) throw new Error('문서가 열려 있지 않습니다.');
  const res = await fetch(`/api/doc/${state.info.id}/bin`, {
    method: 'POST',
    headers: { 'X-OpenDocs-Token': token || '', 'Content-Type': blob.type || 'application/octet-stream' },
    body: blob,
  });
  let data = null;
  try { data = await res.json(); } catch (err) { data = null; }
  if (!res.ok) throw new Error(data?.error || `${res.status} ${res.statusText}`);
  return data;
}
$('#tb-picture').addEventListener('mousedown', e => e.preventDefault());
setupPictureUi(editor, { upload: uploadImage, toast, button: $('#tb-picture'), input: $('#pic-file') });
setupObjectUi(editor, { toast });
setupDraw3Ui(editor, { toast });
setupEquationUi(editor);
setupChartUi(editor);
setupMarksUi({ editor, toast, $ });
setupTableResize(editor);
editor.onNotice = message => toast(message, 'error');

// 표 2: properties, equal sizes, split/join, formulas, sort, conversions
const table2Buttons = {
  '#tb-props': () => editor.openTableProps(),
  '#tb-equal-w': () => editor.equalizeWidths(),
  '#tb-equal-h': () => editor.equalizeHeights(),
  '#tb-grid': () => editor.openGridDialog(),
  '#tb-split-table': () => notice(editor.splitTable()),
  '#tb-join-table': () => notice(editor.joinTable()),
  '#tb-sum': () => notice(editor.calcBlock('sum')),
  '#tb-avg': () => notice(editor.calcBlock('avg')),
  '#tb-prod': () => notice(editor.calcBlock('prod')),
  '#tb-sort': () => editor.openSortDialog(),
  '#tb-to-text': () => editor.openConvertDialog(false),
  '#tb-to-table': () => editor.openConvertDialog(true),
};
function notice(result) { if (result !== true && result) toast(result, 'error'); }
for (const [id, run] of Object.entries(table2Buttons)) {
  $(id).addEventListener('mousedown', e => e.preventDefault());
  $(id).addEventListener('click', () => { run(); if (!$('dialog')) editor.focus(); });
}
function refreshTable2Bar() {
  const ts = editor.tableState();
  for (const id of Object.keys(table2Buttons)) if (id !== '#tb-to-table') $(id).disabled = !ts.inTable;
  for (const id of ['#tb-sum', '#tb-avg', '#tb-prod', '#tb-sort', '#tb-equal-w', '#tb-equal-h']) $(id).disabled = !ts.block;
}
setupTrackUi({ editor, toast, $ });
const outlineUi = setupOutlineUi({ editor, $ });
setupTocUi({ editor, toast, $ });
setupDocInfoUi({ editor, $, name: () => state.info?.name || '' });
const viewUi = setupViewUi({ editor, $, toast });
const autosaveUi = setupAutosaveUi({ editor, call, getInfo: () => state.info, toast, $ });
window.autosaveUi = autosaveUi;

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
