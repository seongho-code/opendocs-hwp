// Application shell: toolbar, file dialogs, status bar, talking to the local server.

import { Editor } from './editor.js';
import * as Lists from './lists.js';
import { openCharDialog, openParaDialog } from './dialogs.js';
import { Finder } from './find.js';
import { setupFurnitureUi } from './furniture.js';
import { setupMasterUi } from './masterpage.js';
import { installPrefs, getPrefs, onPrefs, applyPrefs, pushToServer } from './prefs.js';
import { installShortcuts } from './shortcuts.js';
import { setupMacroUi } from './macro.js';
import { openPrintDialog, preparePrint, cleanupPrint, planPrint, printDocument, snapshotPrint } from './print.js';
import { setupPictureUi } from './pictures.js';
import { installPageSetup, setupPageUi } from './pagesetup.js';
import { installColumns, setupColumnsUi } from './columns.js';
import { setupContextMenu } from './contextmenu.js';
import { installStyles, setupStylesUi } from './styles.js';
import { installBorders, openPageBorderDialog } from './borders.js';
import { installFormat2 } from './format2.js';
import { setupRuler } from './ruler.js';
import { FileFormats } from './fileformats.js';
import { h as el } from './dlgkit.js';

import { registry } from './commands.js';
import { defineBuiltins } from './cmd-defs.js';
import { setupNumberingUi } from './numdlg.js';
import { buildRibbon } from './ribbon.js';
import { buildMenubar } from './menubar.js';
import { installView, setupViewUi } from './view.js';
import { installTabs, setupTabsUi, registerTabHook } from './doctabs.js';
import { setupPdf } from './pdf.js';
import { registerLocalFonts, loadLocalFaces, onLocalFontsLoaded } from './fonts.js';
import { hostState, hostRecent, hostPrinting } from './host.js';
import { installSplit, setupSplit } from './split.js';
import { installAutosave, setupAutosaveUi, showRecent } from './autosave.js';
import { setupOutlineUi, gotoPageIndex } from './outline.js';
import { setupTocUi } from './toc.js';
import { setupDocInfoUi } from './docinfo.js';
import { openDistributionDialog } from './distribution.js';
import { openInsertFileDialog } from './insertfile.js';

installView(Editor);
installTabs(Editor);
installSplit(Editor);
installPrefs(Editor);
installAutosave(Editor);
installPageSetup(Editor);
installColumns(Editor);
installStyles(Editor);
installBorders(Editor);
installFormat2(Editor);
import { setupObjectUi } from './objects.js';
import { setupDraw3Ui } from './draw3.js';
import { setupEquationUi } from './equation.js';
import { setupMemoUi } from './memo.js';
import { setupBoilerplateUi } from './boilerplate.js';
import { setupConvUi } from './editconv.js';
import { setupHanja } from './hanja.js';
import { setupSpell } from './spell.js';
import { setupChartUi } from './chart.js';
import { setupMarksUi } from './marks.js';
import { setupMergeUi } from './merge.js';
import { setupDrawlibUi } from './drawlib.js';
import { setupLabelsUi } from './labels.js';
import { setupCompareUi } from './compare.js';
import { setupPrivacyUi, privacyNotice } from './privacy.js';
import { setupHistoryUi } from './history.js';
import { setupScriptUi, securityNotice, securityTab, askRemoveSignature, SIGNATURE_CHOICE } from './security.js';
import { setupStyleIoUi } from './styleio.js';
import { setupDocFieldsUi } from './docfields.js';
import { setupXrefUi } from './xref.js';
import { setupIndexUi } from './indexing.js';
import { setupTableFormulaUi } from './tableformula.js';
import { setupTableResize } from './table-resize.js';
import { setupTrackUi } from './track.js';
import { baseName, dirName, joinPath } from './paths.js';
import { holdWindow } from './window.js';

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
  if (!res.ok) throw Object.assign(new Error(data?.error || `${res.status} ${res.statusText}`), { code: data?.code });
  return data;
}

const $ = sel => document.querySelector(sel);
const state = { info: null };
const formats = new FileFormats(call); // the formats of 열기 / 다른 이름으로 저장 (GET /api/formats)

const editor = new Editor($('#workspace'), {
  binUrl: src => `/api/doc/${state.info?.id}/bin/${encodeURIComponent(src)}?t=${encodeURIComponent(token || '')}`,
  onChange: () => refreshStatus(),
  onSaveRequest: as => (as ? saveAs() : save()),
  onDialog: name => tableDialog(name),
});
window.editor = editor; // for tests and debugging
const finder = new Finder(editor, { toast: m => toast(m) });
window.finder = finder;
window.printApi = { preparePrint: o => preparePrint(editor, o), cleanupPrint, planPrint: o => planPrint(editor, o),
  snapshotPrint: (o, title) => snapshotPrint(editor, o, title),
  printDocument: o => printDocument(editor, o) };

// The command registry, the ribbon, the format row and the menu bar are built before the feature modules look
// for their buttons by id (js/commands.js, cmd-defs.js, cmd-layout.js, ribbon.js, menubar.js).
registry.init({
  editor, finder, toast: m => toast(m),
  ruler: () => ruler, autosave: () => autosaveUi, numbering: () => numberingUi,
  ask: (...a) => ask(...a), saveFormat: () => state.info?.saveFormat,
  insertFile: () => openDialog('insert'),
  distribution: () => openDistributionDialog({ editor, call, toast: (m, k) => toast(m, k), info: () => state.info }),
  call, info: () => state.info, newFromTemplate: req => newFromTemplate(req),
  newDoc, openDialog: mode => openDialog(mode), save: () => save(), saveAs: () => saveAs(), savePdf: () => pdfUi.open(), tableDialog: name => tableDialog(name),
  tabs: () => tabsUi, split: () => splitUi,
});
registry.app.faces = () => [...new Set([...getPrefs().fonts.first, ...(editor.doc?.charShapes || []).flatMap(cs => cs.faces || []).filter(Boolean), ...COMMON_FACES])];
defineBuiltins(registry, registry.app);
installShortcuts(registry); // 사용자 단축키 (js/shortcuts.js)
const ribbonUi = buildRibbon({ registry, ribbon: $('#ribbon'), formatRow: $('#formatbar') });
const menubarUi = buildMenubar({ registry, bar: $('#menubar') });
setupMasterUi({ editor, registry });
window.registry = registry;
editor.onNotice = m => toast(m);
setupMacroUi({ editor, registry, toast: (m, k) => toast(m, k) }); // 매크로 (js/macro.js); toast is a function declaration
window.ribbonUi = ribbonUi;
window.menubarUi = menubarUi;

function toast(message, kind = 'info') {
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = message;
  $('#toasts').appendChild(el);
  if (kind === 'warn') el.onclick = () => el.remove();  // (a list to read: it stays longer, a click takes it away)
  setTimeout(() => el.remove(), kind === 'warn' ? 15000 : kind === 'error' ? 8000 : 3000);
}

// What a save or an export could not keep, one line each (the server sends at most 20 of them and their number).
function lossList(res) {
  const list = res.warnings || [];
  if (!list.length) return '';
  const more = res.count > list.length ? `\n· 외 ${res.count - list.length}건` : '';
  return `\n${list.map(w => `· ${w}`).join('\n')}${more}`;
}

function refreshStatus() {
  if (!state.info || !editor.layout) return;
  const st = editor.status();
  const zones = { header: '머리말', footer: '꼬리말', footnote: '각주', endnote: '미주', master: '바탕쪽', body: '' };
  $('#st-page').textContent = `${st.page}/${st.pages} 쪽`;
  $('#st-prev').disabled = st.page <= 1;
  $('#st-next').disabled = st.page >= st.pages;
  const slider = $('#st-zoomslider');
  if (document.activeElement !== slider) slider.value = String(Math.round(editor.activeZoom() * 100));
  const linked = st.link ? ` · 글상자 연결 ${st.link.k}/${st.link.n}${st.link.over ? ' (마지막 상자 넘침)' : ''}` : '';
  $('#st-pos').textContent = `${st.section}구역 · ${st.para}문단 · ${st.line}줄 · ${st.col}칸${zones[st.zone] ? ` · ${zones[st.zone]}` : ''}${linked}`;
  $('#st-font').textContent = `${st.face} ${Number(st.size.toFixed(1))}pt`;
  $('#st-format').textContent = state.info.saveFormat === 'hwp' ? 'HWP 5.0' : 'HWPX';
  const dirty = editor.dirty;
  $('#doc-name').textContent = state.info.name;
  $('#doc-name').title = state.info.path || '저장하지 않은 새 문서';
  $('#doc-dirty').hidden = !dirty;
  tabsUi.refreshActive();
  guardUnload(tabsUi.anyDirty()); // (a document in any tab with changes)
  document.title = `${dirty ? '* ' : ''}${state.info.name} - opendocs-hwp`;
  hostState({ name: state.info.name, path: state.info.path, dirty: tabsUi.anyDirty() }); // the Mac app's title bar (js/host.js)
  refreshFormat(st);
  const ts = editor.tableState();
  $('#tb-fill').disabled = !ts.inTable;
  registry.refresh({ st, ts }); // enabled / pressed state of every command, the contextual ribbon tabs
  outlineUi.refresh();
  memoUi.refresh();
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
  const faces = new Set(getPrefs().fonts.first); // 환경 설정 > 글꼴: the faces listed first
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
  $('#fmt-bullet').title = h.type === 'BULLET' ? `글머리표 (${h.level + 1}수준)` : '글머리표';
  $('#fmt-number').title = h.type === 'NUMBER' ? `문단 번호 (${h.level + 1}수준)` : h.type === 'OUTLINE' ? `개요 (${h.level + 1}수준)` : '문단 번호';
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

// the last entries of the bullet/number menus: the dialogs (js/numdlg.js)
function customEntry(label, act, run) {
  const b = document.createElement('button');
  b.textContent = label;
  b.dataset.act = act;
  b.className = 'menu-custom';
  b.addEventListener('click', () => { closeMenu(); run(); });
  return b;
}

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
  m.append(customEntry('글머리표 모양…', 'bulletdlg', () => numberingUi.openBullet()));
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
  m.append(customEntry('문단 번호 모양…', 'numdlg', () => numberingUi.openNumbering({ outline: false })));
  m.append(customEntry('개요 번호 모양…', 'outlinedlg', () => numberingUi.openNumbering({ outline: true })));
}));
const ruler = setupRuler(editor, $('#ruler'));
window.ruler = ruler;
// the zoom box, Ctrl+wheel and the view modes (js/view.js) all go through editor.setZoom: the ruler follows
const setZoomPlain = editor.setZoom.bind(editor);
editor.setZoom = z => {
  if (editor.split?.view()) { editor.split.setZoomMode(String(Math.round(z * 100))); return; } // the focused pane is the second one of 창 나누기
  return editor.setPrimaryZoom(z);
};
editor.setPrimaryZoom = z => {
  const r = setZoomPlain(z);
  ruler.refresh();
  const slider = $('#st-zoomslider');
  if (document.activeElement !== slider) slider.value = String(Math.round(editor.activeZoom() * 100));
  return r;
};

// status bar: page buttons and the zoom slider (the zoom box itself is set up in js/view.js)
$('#st-prev').addEventListener('click', () => { gotoPageIndex(editor, editor.status().page - 2); editor.focus(); });
$('#st-next').addEventListener('click', () => { gotoPageIndex(editor, editor.status().page); editor.focus(); });
$('#st-page').addEventListener('click', () => registry.run('edit.goto'));
$('#st-zoomslider').addEventListener('input', e => viewUi.setMode(e.target.value));
$('#st-zoomslider').addEventListener('change', () => editor.focus());
const stepZoom = dir => viewUi.setMode(String(Math.max(25, Math.min(400, Math.round(editor.activeZoom() * 100 / 5) * 5 + dir * 10))));
$('#st-zoom-out').addEventListener('click', () => { stepZoom(-1); editor.focus(); });
$('#st-zoom-in').addEventListener('click', () => { stepZoom(1); editor.focus(); });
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

$('#tb-fill').addEventListener('input', e => { $('#tb-fill-bar').style.background = e.target.value; });
$('#tb-fill').addEventListener('change', e => { editor.setCellFill(e.target.value.toUpperCase()); editor.focus(); });

const furnitureUi = setupFurnitureUi({ editor, ask, toast, $ });
const pageUi = setupPageUi({ editor, toast, $ });
const columnsUi = setupColumnsUi({ editor, toast, $ });
setupStylesUi({ editor, $ });
$('#pg-border').addEventListener('mousedown', e => e.preventDefault());
$('#pg-border').addEventListener('click', () => openPageBorderDialog(editor));
window.contextMenu = setupContextMenu({ editor, toast });

function showBanner(text) {
  const el = $('#doc-banner');
  el.hidden = !text;
  el.textContent = text || '';
}

// A document from the server is put in the editor: `tab` is its entry in the tab bar (js/doctabs.js, which has already made it the
// shown one and set `state.info`). Everything of the document that was shown before is left behind in its own tab.
function applyPayload(payload, tab) {
  Object.assign(state.info, { id: payload.id, name: payload.name, path: payload.path, format: payload.format, saveFormat: payload.saveFormat, privacy: payload.privacy || null, signature: !!payload.signature });
  const lock = payload.distribution || null;  // 배포용 문서: read-only, with the restrictions the file declares
  editor.resetForNewTab();
  editor.readOnly = !!lock;
  editor.noCopy = !!lock && !lock.copyAllowed;
  editor.noPrint = !!lock && !lock.printAllowed;
  showBanner([payload.notice || (lock && lock.notice) || privacyNotice(payload.privacy), securityNotice(payload)].filter(Boolean).join(' '));
  editor.docId = payload.id;
  editor.origin = payload.origin ?? null;
  editor.fileFormat = payload.saveFormat;
  editor.filePath = payload.path || '';  // for 파일 경로 fields (js/docfields.js)
  editor.fileName = payload.name || '';
  editor.compareInfo = payload.compare || null;  // a 문서 비교 result: its formatting changes (js/compare.js)
  editor.load(payload.model);
  setupFormatBar();
  refreshStatus();
  const zoom = getPrefs().view.zoom; // a document starts at the default zoom of 환경 설정, whatever the last one used
  viewUi.setMode(zoom);
  viewUi.refit();
  autosaveUi.reset();
  editor.focus();
  return autosaveUi.check();
}

// A tab of the bar is put back (its model, history, caret and scroll are in the editor again).
function afterRestore() {
  setupFormatBar();
  finder.isOpen && finder.refresh();
  refreshStatus();
  viewUi.refit();
  editor.focus();
}

// The 환경 설정 choice 새 문서·열기: a new tab (the default) or the shown tab is replaced.
const replaceMode = () => !getPrefs().file.newTab;
const replaceNote = '저장하지 않은 내용이 있습니다. 버릴까요?';

// A document the server made (opened, new, the result of 비교 / 메일 머지 / 이력 ...): in a tab of its own, or in place of
// the shown one (환경 설정). Resolves to the autosave question of the new document.
function show(payload, opts = {}) {
  return tabsUi.open(payload, { replace: opts.replace ?? replaceMode() });
}

// Asked before a document replaces the shown one. With tabs (the default) the shown document stays in its tab: nothing is lost.
function confirmDiscard() {
  if (!replaceMode() || !editor.dirty) return true;
  if (!confirm(replaceNote)) return false;
  autosaveUi.clear(); // the person chose to throw the changes away: no recovery copy of them either
  return true;
}
const confirmOpenWith = message => () => tabsUi.confirmReplace(message, replaceMode());

// The default font of a new document (환경 설정 > 편집); only what differs from the template is sent.
function newBody() {
  const { face, size } = getPrefs().edit;
  return { ...(face ? { face } : {}), ...(size !== 10 ? { size } : {}) };
}

async function newDoc() {
  if (!confirmDiscard()) return;
  try { await show(await call('POST', '/api/new', newBody())); } catch (err) { toast(err.message, 'error'); }
}

// 파일 > 새 문서 > 문서마당…: a new unsaved document made by the server from a template (js/templates.js)
async function newFromTemplate(request) {
  if (!confirmDiscard()) return;
  try { await show(await call('POST', '/api/new', request)); } catch (err) { toast(err.message, 'error'); }
}

async function openPath(path) {
  try {
    const payload = await call('POST', '/api/open', { path });
    const known = tabsUi.find(payload.id);
    if (known) { // the file is open already: its tab is shown, with the changes made in it
      if (known !== tabsUi.active) await tabsUi.switchTo(known.id);
      if (payload.changedOutside) toast(`${known.info.name}은(는) 이미 열려 있습니다. 그 뒤에 다른 프로그램이 파일을 바꾸었습니다. 바뀐 내용을 보려면 이 탭을 닫고 다시 여세요.`, 'warn');
      else toast(`${known.info.name}은(는) 이미 열려 있습니다.`);
      return;
    }
    if (!confirmDiscard()) { call('POST', `/api/doc/${payload.id}/close`, {}).catch(() => {}); return; }
    await show(payload);
    hostRecent(payload.path);
    toast(payload.path ? `${state.info.name}을(를) 열었습니다.` : `${baseName(path)}을(를) 새 문서(${state.info.name})로 열었습니다. 아직 저장하지 않았습니다.`);
  } catch (err) {
    toast(err.message, 'error');
  }
}

let saving = false;
let afterSave = null; // resolves when the save that closing a tab asked for is over: (saved: boolean) => void
// `opts`: {version: {description, author}} also keeps this state as a version of the 문서 이력, {privacy: true|false} writes or clears
// the 개인 정보 보안 문서 bit of an .hwp file. Resolves to the server's answer (null when nothing was saved).
// Tracked changes cannot be saved in an .hwp file (the server answers with TRACK_CHOICE): the user picks the final text (every change
// accepted), the original text (every change rejected) or cancels. Resolves to 'final', 'original' or null.
const TRACK_CHOICE = '[track-changes-choice]';
function askTrackChoice() {
  return new Promise(resolve => {
    document.getElementById('track-choice-dialog')?.remove();
    const dlg = el('dialog', { id: 'track-choice-dialog', class: 'fmt-dialog' });
    let answer = null;
    const pick = value => () => { answer = value; dlg.close(); };
    dlg.append(el('form', { method: 'dialog' }, el('h2', { text: '변경 내용이 있는 문서' }),
      el('p', { text: 'HWP 5.0(.hwp) 파일에는 변경 내용 기록을 저장할 수 없습니다. 어느 쪽으로 저장할까요? (HWPX로 저장하면 변경 내용이 그대로 남습니다.)' }),
      el('div', { class: 'buttons' },
        el('button', { type: 'button', id: 'track-choice-cancel', text: '취소' }),
        el('button', { type: 'button', id: 'track-choice-original', text: '원본 저장(모두 취소)' }),
        el('button', { type: 'button', id: 'track-choice-final', class: 'primary', text: '최종본 저장(모두 적용)' }))));
    document.body.append(dlg);
    dlg.querySelector('#track-choice-final').addEventListener('click', pick('final'));
    dlg.querySelector('#track-choice-original').addEventListener('click', pick('original'));
    dlg.querySelector('#track-choice-cancel').addEventListener('click', pick(null));
    dlg.addEventListener('close', () => { dlg.remove(); resolve(answer); });
    dlg.showModal();
  });
}

// Another program wrote the file after it was opened here (the server's 'file-changed'): resolves to 'overwrite', 'copy'
// (save under another name) or null.
function askFileChanged(name) {
  return new Promise(resolve => {
    document.getElementById('file-changed-dialog')?.remove();
    const dlg = el('dialog', { id: 'file-changed-dialog', class: 'fmt-dialog' });
    let answer = null;
    const button = (id, text, value) => {
      const b = el('button', { type: 'button', id: `file-changed-${id}`, text });
      b.addEventListener('click', () => { answer = value; dlg.close(); });
      return b;
    };
    const copy = button('copy', '다른 이름으로 저장', 'copy');
    copy.classList.add('primary');
    dlg.append(el('form', { method: 'dialog' }, el('h2', { text: '바깥에서 바뀐 파일' }),
      el('p', { text: `이 문서를 연 뒤에 다른 프로그램이 ${name} 파일을 바꾸었습니다. 덮어쓰면 그 프로그램이 저장한 내용이 없어집니다.` }),
      el('div', { class: 'buttons' }, button('cancel', '취소', null), button('overwrite', '덮어쓰기', 'overwrite'), copy)));
    document.body.append(dlg);
    dlg.addEventListener('close', () => { dlg.remove(); resolve(answer); });
    dlg.showModal();
    copy.focus();
  });
}

async function save(path = null, opts = {}) {
  if (!state.info) return;
  if (editor.previewing) { toast('메일 머지 미리 보기를 끝낸 뒤에 저장하세요.', 'error'); return; }
  if (!path && (!state.info.path || editor.readOnly)) return saveAs();  // a 배포용 문서 is never saved over
  if (saving) return null;
  saving = true;
  let doc = editor.doc;
  let saved = false;
  try {
    const body = { model: editor.serialize(), path };
    if (opts.privacy !== undefined) body.privacy = opts.privacy;
    const send = () => (opts.version
      ? call('POST', `/api/doc/${state.info.id}/history/save`, { ...body, description: opts.version.description, author: opts.version.author })
      : call('POST', `/api/doc/${state.info.id}/save`, body));
    let res;
    for (;;) { // the server may ask first: what to do with a file changed outside, with tracked changes, and with a signature
      try {
        res = await send();
        break;
      } catch (err) {
        const message = String(err.message);
        if (err.code === 'file-changed' && !body.overwrite) {
          const choice = await askFileChanged(state.info.name);
          if (choice === 'copy') setTimeout(saveAs); // (when this save is over)
          if (choice !== 'overwrite') return null;
          body.overwrite = true;
        } else if (message.includes(SIGNATURE_CHOICE) && !body.signature) {
          if (!await askRemoveSignature()) return null;
          body.signature = 'remove';
        } else if (message.includes(TRACK_CHOICE) && !body.trackChanges) {
          const choice = await askTrackChoice();
          if (!choice) return null;
          // the editor takes the choice too, so the file and the screen agree (one undo step)
          if (choice === 'final') editor.acceptChanges('all'); else editor.rejectChanges('all');
          doc = editor.doc;
          body.model = editor.serialize();
          body.trackChanges = choice;
        } else throw err;
      }
    }
    Object.assign(state.info, { name: res.name, path: res.path, saveFormat: res.saveFormat });
    editor.fileFormat = res.saveFormat;
    hostRecent(res.path);
    editor.filePath = res.path || '';
    editor.fileName = res.name || '';
    if (editor.readOnly && !res.distribution) {  // the copy is an ordinary document
      editor.readOnly = editor.noCopy = editor.noPrint = false;
      showBanner('');
    }
    editor.markSaved(doc, res.created);
    // styles were deleted: the ids above them moved, so the document is read again
    if (res.styleMap) show(await call('GET', `/api/doc/${state.info.id}`));
    state.info.privacy = res.privacy || null;
    if (state.info.signature && !res.signature) showBanner(privacyNotice(res.privacy));
    state.info.signature = !!res.signature;
    if (!editor.readOnly && (res.privacy || document.getElementById('doc-banner').textContent.startsWith('개인 정보 보안'))) showBanner(privacyNotice(res.privacy));
    if (res.warnings?.length) toast(`${res.name}에 저장했습니다. 옮기지 못했거나 근사한 내용 ${res.count}건:${lossList(res)}`, 'warn');
    else toast(`${res.name}에 저장했습니다.`);
    saved = true;
    return res;
  } catch (err) {
    toast(err.message, 'error');
    return null;
  } finally {
    saving = false;
    refreshStatus();
    if (afterSave) { const done = afterSave; afterSave = null; done(saved); }
  }
}

// Saving the shown document before its tab closes: resolves to whether it was saved. A document without a file goes through
// the 다른 이름으로 저장 dialog (and resolves false when that is cancelled).
function saveForClose() {
  if (state.info.path && !editor.readOnly) return save().then(res => !!res);
  return new Promise(resolve => {
    afterSave = resolve;
    saveAs();
  });
}

// Resolves when no save or export is running (switching tabs would otherwise write one document's answer into another).
async function idle() {
  while (saving || exporting) await new Promise(r => setTimeout(r, 15));
}

// 다른 이름으로 저장 in a format that is not HWPX/HWP (TXT, HTML, Markdown ...): an export. The open document keeps its file, name
// and format, and stays as changed as it was (nothing is "saved").
let exporting = false;
async function exportAs(path, format, options) {
  if (!state.info || exporting) return null;
  if (editor.previewing) { toast('메일 머지 미리 보기를 끝낸 뒤에 저장하세요.', 'error'); return null; }
  exporting = true;
  try {
    const res = await call('POST', `/api/doc/${state.info.id}/export`, { model: editor.serialize(), path, format, options });
    const pics = res.files && res.files.length ? ` 그림 ${res.files.length}개는 '${res.files[0].split('/')[0]}' 폴더에 있습니다.` : '';
    const approx = res.count ? ` 근사하거나 생략한 내용 ${res.count}건.${lossList(res)}` : '';
    toast(`${res.name}(으)로 내보냈습니다. 지금 문서(${state.info.name})의 파일과 형식은 바뀌지 않았습니다.${pics}${approx}`, res.count ? 'warn' : 'info');
    return res;
  } catch (err) {
    toast(err.message, 'error');
    return null;
  } finally {
    exporting = false;
    if (afterSave) { const done = afterSave; afterSave = null; done(false); } // (an export is not a save: the tab stays)
  }
}

// ------------------------------------------------------------ file dialog --

const dialog = $('#file-dialog');
let dialogMode = 'open';
let dialogPath = null;
let dialogOpts = { exts: null, dirsOnly: false }; // 'pick' and 'folder' modes (a data file, a folder to write to)
let pickResolve = null;

// Listings can be asked for faster than the server answers (the dialog opens with one, a typed folder asks for another):
// only the newest request is shown, however the answers are ordered (an old answer used to replace the new list and the
// typed path). `data-busy` is on the dialog while the newest request is out.
let browseSeq = 0;

async function browse(path) {
  const mine = ++browseSeq;
  dialog.dataset.busy = '1';
  try {
    const res = await call('POST', '/api/fs', { path, exts: dialogOpts.exts || undefined, dirsOnly: dialogOpts.dirsOnly || undefined });
    if (mine !== browseSeq) return;
    dialogPath = res.path;
    $('#fd-path').value = res.path || '내 PC';
    const list = $('#fd-list');
    list.textContent = '';
    if (res.parent !== null) list.appendChild(entry({ name: '..', dir: true }, res.parent)); // ('': the drives of Windows)
    for (const e of res.entries) list.appendChild(entry(e, joinPath(res.path, e.name)));
    if (!res.entries.length) {
      const li = document.createElement('li');
      li.className = 'empty';
      li.textContent = dialogOpts.dirsOnly ? '하위 폴더가 없습니다.' : dialogOpts.exts ? '고를 수 있는 파일이 없습니다.' : '한글 문서가 없습니다.';
      list.appendChild(li);
    }
  } catch (err) {
    if (mine === browseSeq) toast(err.message, 'error');
  } finally {
    if (mine === browseSeq) delete dialog.dataset.busy;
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
    else if (dialogMode === 'insert') { dialog.close(); insertPath(full); }
    else if (dialogMode === 'pick') finishPick(full);
    else $('#fd-name').value = dialogMode === 'savefile' ? e.name.replace(/\.pdf$/i, '') : formats.stripExt(e.name);
  };
  li.addEventListener('click', () => {
    if (e.dir) browse(full);
    else if (dialogMode === 'save' || dialogMode === 'savefile') activate();
    else { for (const x of li.parentElement.children) x.classList.remove('selected'); li.classList.add('selected'); li.dataset.full = full; }
  });
  li.addEventListener('dblclick', activate);
  li.addEventListener('keydown', ev => { if (ev.key === 'Enter') activate(); });
  return li;
}

function openDialog(mode) {
  dialogOpts = { exts: null, dirsOnly: false };
  dialogMode = mode;
  dialog.dataset.mode = mode;
  $('#fd-title').textContent = mode === 'open' ? '문서 열기' : mode === 'insert' ? '끼워 넣을 문서' : '다른 이름으로 저장';
  $('#fd-ok').textContent = mode === 'open' ? '열기' : mode === 'insert' ? '다음' : '저장';
  const fmt = $('#fd-format');
  if (mode === 'open') dialogOpts.exts = formats.openExts(); // HWPX, HWP and what the importers read (TXT, HTML, Markdown ...)
  if (mode === 'save') {
    const base = formats.stripExt(state.info?.name || '새 문서');
    $('#fd-name').value = base;
    // a new document: 환경 설정's format
    formats.fillChooser(fmt, state.info?.path ? state.info.saveFormat || 'hwpx' : getPrefs().file.format);
    formats.showOptions($('#fd-options'), $('#fd-note'), fmt.value, state.info?.name);
  }
  const start = state.info?.path ? dirName(state.info.path) : dialogPath;
  browse(start);
  if (mode === 'open') showRecent({ call, container: $('#fd-recent'), open: path => { dialog.close(); openPath(path); } });
  else $('#fd-recent').hidden = true;
  dialog.showModal();
}

function saveAs() {
  openDialog('save');
}

// 입력 > 문서 끼워 넣기: after the file is chosen, the options dialog (js/insertfile.js).
function insertPath(path) {
  openInsertFileDialog({ editor, call, toast: (m, k) => toast(m, k), info: () => state.info }, path);
}

// The file dialog as a chooser: a file with one of `exts` ('pick') or a folder ('folder'). Resolves to the path or null.
function finishPick(value) {
  const resolve = pickResolve;
  pickResolve = null;
  dialog.close();
  resolve?.(value);
}

function pickPath(mode, { title, exts = null }) {
  pickResolve?.(null);
  return new Promise(resolve => {
    pickResolve = resolve;
    dialogMode = mode;
    dialog.dataset.mode = mode;
    dialogOpts = mode === 'folder' ? { exts: null, dirsOnly: true } : { exts, dirsOnly: false };
    $('#fd-title').textContent = title;
    $('#fd-ok').textContent = mode === 'folder' ? '이 폴더 고르기' : '고르기';
    $('#fd-recent').hidden = true;
    browse(dialogPath || (state.info?.path ? dirName(state.info.path) : null));
    dialog.showModal();
  });
}

// The file dialog for a new file that is not a document (PDF로 저장): a folder and a name. Resolves to the path or null.
function pickSave({ title, name, ext }) {
  pickResolve?.(null);
  return new Promise(resolve => {
    pickResolve = resolve;
    dialogMode = 'savefile';
    dialog.dataset.mode = 'savefile';
    dialog.dataset.ext = ext;
    dialogOpts = { exts: [ext], dirsOnly: false };
    $('#fd-title').textContent = title;
    $('#fd-ok').textContent = '저장';
    $('#fd-name').value = name;
    $('#fd-recent').hidden = true;
    browse(state.info?.path ? dirName(state.info.path) : dialogPath); // (next to the document, as 다른 이름으로 저장)
    dialog.showModal();
  });
}
const pdfUi = setupPdf({ editor, call, toast, pickSave, getInfo: () => state.info });

$('#fd-path').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); const typed = $('#fd-path').value.trim(); browse(typed === '내 PC' ? '' : typed); } });
$('#fd-cancel').addEventListener('click', () => dialog.close());
$('#fd-ok').addEventListener('click', e => {
  e.preventDefault();
  if (dialogMode === 'open' || dialogMode === 'insert') {
    const sel = $('#fd-list .selected');
    if (sel) { dialog.close(); if (dialogMode === 'open') openPath(sel.dataset.full); else insertPath(sel.dataset.full); }
    return;
  }
  if (dialogMode === 'pick') {
    const sel = $('#fd-list .selected');
    if (sel) finishPick(sel.dataset.full);
    return;
  }
  if (dialogMode === 'folder') { if (dialogPath) finishPick(dialogPath); return; }
  const name = $('#fd-name').value.trim();
  if (!name) return;
  if (!dialogPath) { toast('저장할 드라이브나 폴더를 먼저 고르세요.', 'error'); return; }
  if (dialogMode === 'savefile') {
    const ext = dialog.dataset.ext;
    finishPick(joinPath(dialogPath, name.toLowerCase().endsWith(ext) ? name : name + ext));
    return;
  }
  const { format, file } = formats.resolve(name, $('#fd-format').value);
  if (format.options) formats.showOptions($('#fd-options'), $('#fd-note'), format.id, state.info?.name); // (when the typed name chose the format)
  const options = formats.optionValues();
  dialog.close();
  if (format.native) save(joinPath(dialogPath, file));
  else exportAs(joinPath(dialogPath, file), format.id, options);
});
$('#fd-format').addEventListener('change', () => formats.showOptions($('#fd-options'), $('#fd-note'), $('#fd-format').value, state.info?.name));
dialog.addEventListener('close', () => {
  if (pickResolve) { const resolve = pickResolve; pickResolve = null; resolve(null); }
  // the dialog was cancelled while a tab waits for its save before closing
  setTimeout(() => { if (afterSave && !saving && !exporting) { const done = afterSave; afterSave = null; done(false); } }, 0);
  editor.focus();
});

// ---------------------------------------------------------------- toolbar --

// (the zoom box and the view modes are set up in js/view.js)

window.addEventListener('keydown', e => {
  const mod = /Mac/.test(navigator.platform) ? e.metaKey : e.ctrlKey;
  if ((e.code === 'F9' || e.key === 'F9') && !mod && !e.altKey && !e.shiftKey && (e.isComposing || e.keyCode === 229) && !document.querySelector('dialog[open]')) {
    // F9 while the last syllable is still composing: end the composition first, then 한자로 바꾸기
    e.preventDefault();
    editor.input.blur();
    editor.focus();
    setTimeout(() => registry.run('edit.hanja'));
    return;
  }
  if (e.isComposing || e.keyCode === 229) return; // (the 한자 key is the input method's while it composes)
  if (document.querySelector('dialog[open]')) {
    // a dialog is modal: nothing is saved behind it, but the browser's own "save page" must not open either
    if (mod && !e.altKey && e.key.toLowerCase() === 's') { e.preventDefault(); toast('열려 있는 대화상자를 닫은 뒤 저장하세요.', 'error'); }
    return;
  }
  if (e.key === 'F3' && !mod && !e.altKey) { e.preventDefault(); finder.stepKey(e.shiftKey ? -1 : 1); return; } // 다음/이전 찾기
  // F9 and the 한자 key: 한자로 바꾸기 (as in 한글); Ctrl+F9 (⌘F9): 필드 새로 고침
  if (e.key === 'F8' && !mod && !e.altKey && !e.shiftKey) { e.preventDefault(); registry.run('tools.spell'); return; }
  const hanjaKey = e.key === 'HanjaMode' || (e.code === 'Lang2' && /Win/.test(navigator.platform));
  if ((e.key === 'F9' || hanjaKey) && !mod && !e.altKey && !e.shiftKey) { e.preventDefault(); registry.run('edit.hanja'); return; }
  if (e.key === 'F9' && mod && !e.altKey && !e.shiftKey) { e.preventDefault(); registry.run('field.refresh'); return; }
  // 한글 shortcuts: Alt+L 글자 모양, Alt+T 문단 모양, Ctrl+NumPad+/− 수준 증가/감소
  if (e.altKey && !mod && !e.shiftKey && (e.code === 'KeyL' || e.code === 'KeyT')) {
    e.preventDefault();
    registry.run(e.code === 'KeyL' ? 'format.char' : 'format.para'); // through the registry: a recording macro sees it
    return;
  }
  if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.code === 'NumpadAdd' || e.code === 'NumpadSubtract')) {
    e.preventDefault();
    Lists.shiftLevel(editor, e.code === 'NumpadAdd' ? 1 : -1);
    return;
  }
  if (!mod) return;
  if (e.altKey && !e.shiftKey && e.code === 'KeyP') { e.preventDefault(); registry.run('file.preview'); return; } // 미리 보기
  if (!e.shiftKey && !e.altKey && ['KeyF', 'KeyH', 'KeyP'].includes(e.code)) {
    e.preventDefault();
    if (e.code === 'KeyP') { if (editor.noPrint) { toast('이 배포용 문서는 인쇄할 수 없습니다.', 'error'); return; } openPrintDialog(editor); }
    else finder.open({ replace: e.code === 'KeyH' });
    return;
  }
  if (e.key.toLowerCase() === 'o') { e.preventDefault(); openDialog('open'); }
  else if (e.key.toLowerCase() === 's' && document.activeElement !== editor.input) { e.preventDefault(); if (e.shiftKey) saveAs(); else save(); }
});
// Printing from the browser's own menu: draw the pages first.
window.addEventListener('beforeprint', () => { if (editor.layout && !document.getElementById('print-root')) preparePrint(editor); });
window.addEventListener('afterprint', () => { if (!hostPrinting()) cleanupPrint(); });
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
window.addEventListener('pageshow', () => guardUnload(tabsUi.anyDirty()));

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
editor.uploadImage = uploadImage; // (쪽 테두리/배경의 배경 그림, 워터마크)
editor.uploadVideo = async blob => { // 동영상 넣기: POST /api/doc/<id>/video (mp4, webm, mov, avi, wmv; the limit of pictures)
  if (!state.info) throw new Error('문서가 열려 있지 않습니다.');
  const res = await fetch(`/api/doc/${state.info.id}/video`, {
    method: 'POST', headers: { 'X-OpenDocs-Token': token || '', 'Content-Type': blob.type || 'application/octet-stream' }, body: blob,
  });
  let data = null;
  try { data = await res.json(); } catch (err) { data = null; }
  if (!res.ok) throw new Error(data?.error || `${res.status} ${res.statusText}`);
  return data;
};
editor.uploadObject = async file => { // OLE 개체 (js/oleobj.js): POST /api/doc/<id>/object?name=<file name>
  if (!state.info) throw new Error('문서가 열려 있지 않습니다.');
  const res = await fetch(`/api/doc/${state.info.id}/object?name=${encodeURIComponent(file.name)}`, {
    method: 'POST', headers: { 'X-OpenDocs-Token': token || '', 'Content-Type': 'application/octet-stream' }, body: file,
  });
  let data = null;
  try { data = await res.json(); } catch (err) { data = null; }
  if (!res.ok) throw new Error(data?.error || `${res.status} ${res.statusText}`);
  return data;
};
editor.fetchObjectFile = async src => {
  const res = await fetch(`/api/doc/${state.info.id}/olefile/${encodeURIComponent(src)}`, { headers: { 'X-OpenDocs-Token': token || '' } });
  if (!res.ok) throw new Error(res.status === 404 ? '이 개체에는 꺼낼 파일이 없습니다.' : `${res.status} ${res.statusText}`);
  return res.blob();
};
// 붙여넣기 in another document (app/clip.py): a copy is kept by the server, and given back in that document's terms
let storing = Promise.resolve();
editor.storeClip = (clip, paragraphs) => {
  const d = editor.doc;
  const defs = Object.fromEntries(['charShapes', 'paraShapes', 'tabDefs', 'borderFills', 'numberings', 'bullets', 'styles'].map(k => [k, d[k]]));
  const request = call('POST', `/api/doc/${state.info.id}/clip`, { clip, paragraphs, defs });
  storing = request.catch(err => console.warn('clip', err)); // (a paste then says it is gone)
};
editor.fetchClip = async (clip, at, bookmarks) => {
  await storing;
  const defs = Object.fromEntries(['charShapes', 'paraShapes', 'tabDefs', 'borderFills', 'numberings', 'bullets', 'styles'].map(k => [k, editor.doc[k]]));
  return call('POST', `/api/doc/${state.info.id}/paste`, { clip, at, defs, bookmarks });
};
editor.checkModel = model => call('POST', `/api/doc/${state.info.id}/check`, { model }); // (쪽 복제: 새 컨트롤을 저장할 수 있는지 미리 본다)
$('#tb-picture').addEventListener('mousedown', e => e.preventDefault());
setupPictureUi(editor, { upload: uploadImage, toast, button: $('#tb-picture'), input: $('#pic-file') });
const numberingUi = setupNumberingUi({ editor, upload: uploadImage, toast });
setupObjectUi(editor, { toast });
setupDraw3Ui(editor, { toast });
setupDrawlibUi({ editor, toast });
setupEquationUi(editor);
setupChartUi(editor);
setupMarksUi({ editor, toast, $ });
setupHanja({ editor, toast, // 한자 바꾸기 (js/hanja.js); its data is read when first used
  fetchText: async path => {
    const res = await fetch(path, { headers: { 'X-OpenDocs-Token': token || '' } });
    if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
    return res.text();
  } });
setupSpell({ editor, call, toast }); // 맞춤법 (js/spell.js); the word data is read by the server when first used
setupMergeUi({
  editor, registry, toast, $, call, getInfo: () => state.info, show: payload => show(payload),
  pickFile: o => pickPath('pick', o), pickFolder: o => pickPath('folder', o),
  confirmOpen: confirmOpenWith('메일 머지 결과를 새 문서로 열면 지금 문서의 저장하지 않은 변경은 사라집니다. 계속할까요?'),
});
setupLabelsUi({
  editor, registry, toast, call, getInfo: () => state.info, show: payload => show(payload), pickFile: o => pickPath('pick', o),
  confirmOpen: confirmOpenWith('라벨 문서를 새 문서로 열면 지금 문서의 저장하지 않은 변경은 사라집니다. 계속할까요?'),
});
const memoUi = setupMemoUi({ editor, toast, $ });
setupBoilerplateUi({ editor, toast });
setupConvUi({ editor, toast });
setupTableResize(editor);
editor.onNotice = message => toast(message, 'error');

setupTrackUi({ editor, toast, $ });
const outlineUi = setupOutlineUi({ editor, $ });
setupCompareUi({
  editor, toast, call, getInfo: () => state.info, show: payload => show(payload), pickFile: o => pickPath('pick', o), outline: outlineUi,
  confirmOpen: confirmOpenWith('비교 결과를 새 문서로 열면 지금 문서의 저장하지 않은 변경은 사라집니다. 계속할까요?'),
});
setupPrivacyUi({ editor, toast, call, getInfo: () => state.info, save: (path, opts) => save(path, opts) });
setupHistoryUi({
  editor, toast, call, getInfo: () => state.info, show: payload => show(payload), save: (path, opts) => save(path, opts), outline: outlineUi,
  confirmOpen: confirmOpenWith('새 문서로 열면 지금 문서의 저장하지 않은 변경은 사라집니다. 계속할까요?'),
});
setupStyleIoUi({ editor, toast, call, getInfo: () => state.info, show: payload => show(payload), pickFile: o => pickPath('pick', o) });
setupTocUi({ editor, toast, $ });
setupDocFieldsUi({ editor, toast });
setupXrefUi({ editor, toast });
setupIndexUi({ editor, toast });
setupTableFormulaUi({ editor, toast });
setupDocInfoUi({ editor, $, name: () => state.info?.name || '', security: () => securityTab(() => call('POST', `/api/doc/${state.info.id}/security`, {})) });
editor.notify = toast;
setupScriptUi({ editor, toast, call, getInfo: () => state.info });
const viewUi = setupViewUi({ editor, $, toast });
const autosaveUi = setupAutosaveUi({ editor, call, getInfo: () => state.info, toast, $ });
window.autosaveUi = autosaveUi;

// 문서 탭 (js/doctabs.js) and 창 나누기 (js/split.js)
const splitUi = setupSplit({ editor, $, toast });
window.splitUi = splitUi;
registerTabHook({ name: 'find', save: () => finder.saveState(), restore: saved => finder.restoreState(saved) });
registerTabHook({ name: 'view', save: () => viewUi.save(), restore: saved => viewUi.restore(saved) });
const tabsUi = setupTabsUi({
  editor, $, token,
  host: {
    state, call, toast: (m, k) => toast(m, k),
    apply: (payload, tab) => applyPayload(payload, tab),
    // Hancom's fonts on this computer that the document names, before its first layout (js/fonts.js loadLocalFaces)
    loadFonts: model => loadLocalFaces(new Set((model?.charShapes || []).flatMap(cs => cs.faces || []))).catch(() => false),
    afterRestore: () => afterRestore(),
    getBanner: () => (document.getElementById('doc-banner').hidden ? '' : document.getElementById('doc-banner').textContent),
    setBanner: text => showBanner(text),
    idle, saveForClose,
    discardAutosave: tab => autosaveUi.clear(tab),
    newBlank: async openNow => { await openNow(await call('POST', '/api/new', newBody()), { replace: false }); },
  },
});
window.tabsUi = tabsUi;
window.appApi = { openPath, newDoc, save, saveAs, show, guarding: () => guarding }; // (tests and debugging)

// 환경 설정 (js/prefs.js): applied now and again whenever a setting changes
const prefsHooks = {
  editor, registry, viewUi, autosaveUi,
  pushServer: next => pushToServer(call, next),
  fonts: () => {
    if (!state.info || !editor.layout) return;
    setupFormatBar();
    editor.layout = null; // the glyph widths may differ: lay out from scratch
    editor.update({ scroll: false });
  },
};
applyPrefs(getPrefs(), null, prefsHooks);
onPrefs((next, prev) => applyPrefs(next, prev, prefsHooks));

// ------------------------------------------------------------------ start --

async function start() {
  if (!token) {
    toast('주소에 접근 토큰이 없습니다. 터미널에 나온 주소로 여세요.', 'error');
    return;
  }
  holdWindow(params, token);
  await document.fonts?.ready;
  // Hancom's fonts the server found on this computer (app/localfonts.py): registered here, loaded per document
  try {
    const { fonts } = await call('GET', '/api/localfonts');
    registerLocalFonts(fonts, id => `/api/localfonts/${id}?t=${encodeURIComponent(token)}`);
  } catch (err) { /* none: the look-alikes draw those faces */ }
  onLocalFontsLoaded(() => { // a face the document took up later (a font chosen while editing)
    editor.layout = null;
    editor.update({ scroll: false });
  });
  const m = /doc=([\w-]+)/.exec(location.hash);
  try {
    // the tabs of this window come back from the server's session (GET /api/docs); the one in the address is shown
    const first = await tabsUi.restore(m ? m[1] : null);
    if (m && first !== m[1] && first) toast(`${m[1]}: 열려 있지 않은 문서입니다.`, 'error');
    if (first) await tabsUi.show(tabsUi.find(first));
    else if (m) throw new Error('no such document');
    else await show(await call('POST', '/api/new', newBody()));
  } catch (err) {
    if (m) toast(`${m[1]}: ${err.message}`, 'error');
    else toast(err.message, 'error');
    try { await show(await call('POST', '/api/new', newBody())); } catch (e2) { /* nothing more to do */ }
  }
  const view = getPrefs().view;
  if (view.ruler && !registry.app.rulerOn) registry.run('view.ruler');
  document.body.classList.add('ready');
}

start();
