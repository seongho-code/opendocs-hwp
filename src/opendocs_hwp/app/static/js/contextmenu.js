// The right-click menu of the page: 잘라내기/복사하기/붙이기, 글자 모양, 문단 모양, table operations when the
// caret is in a table, 개체 속성 (the `editor.onObjectProperties()` hook, when something provides it),
// 머리말/꼬리말 지우기 when the caret is in one, 편집 용지 and 구역 나누기. Also opens with the context-menu key
// and Shift+F10; arrow keys move, Enter runs, Esc / a click elsewhere closes.

import { ARRANGE } from './arrange.js';
import * as M from './model.js';
import { openPageSetupDialog } from './pagesetup.js';
import { openColumnsDialog } from './columns.js';
import { registry, formatShortcut } from './commands.js';

const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const MOD = isMac ? '⌘' : 'Ctrl+';

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

// Copy/cut the selection through the editor's own clipboard code. The system clipboard gets the plain text; the
// editor keeps the rich fragment (`editor.localClip`) so pasting inside the document keeps controls and shapes.
export async function copySelection(editor, cut = false) {
  if (M.collapsed(editor.sel)) return false;
  const data = {};
  const event = { clipboardData: { setData: (type, value) => { data[type] = value; }, getData: () => '', files: [] }, preventDefault() {} };
  editor.onCopy(event, cut);
  editor.localClip = data;
  try { await navigator.clipboard.writeText(data['text/plain'] || ''); } catch (err) { /* not allowed: the local copy still works */ }
  return true;
}

export async function pasteClipboard(editor) {
  let text = null;
  const clip = editor.localClip;
  try {
    // the permission prompt may take a while; with a local copy do not wait long for it
    text = await Promise.race([navigator.clipboard.readText(), sleep(clip ? 300 : 10000).then(() => null)]);
  } catch (err) { text = null; }
  const local = clip && (text === null || text === clip['text/plain']);
  const source = local ? clip : { 'text/plain': text || '' };
  if (!local && !text) return false;
  editor.onPaste({ clipboardData: { files: [], getData: type => source[type] || '' }, preventDefault() {} });
  return true;
}

export function menuItems(editor, { toast = () => {} } = {}) {
  const sel = !M.collapsed(editor.sel);
  const out = [];
  const add = (id, label, run, { enabled = true, key = '' } = {}) => out.push({ id, label, run, enabled, key });
  const sep = () => { if (out.length && !out[out.length - 1].sep) out.push({ sep: true }); };
  for (const m of editor.spell?.menuItems() || []) out.push({ key: '', ...m }); // the marked word (js/spell.js)
  sep();
  // an item that is a registry command: label, shortcut, enabled state and action come from commands.js
  const addCmd = (id, cmdId, { label, key } = {}) => {
    const c = registry.get(cmdId);
    out.push({ id, label: label ?? c.menuLabel, run: () => registry.run(c), enabled: registry.isEnabled(c), key: key ?? formatShortcut(c.shortcut) });
  };

  addCmd('cut', 'edit.cut');
  addCmd('copy', 'edit.copy');
  addCmd('paste', 'edit.paste');
  sep();
  addCmd('char', 'format.char');
  addCmd('para', 'format.para');

  const ts = editor.tableState();
  if (ts.inTable) {
    sep();
    addCmd('row-above', 'table.rowAbove');
    addCmd('row-below', 'table.rowBelow', { key: '' });
    addCmd('col-left', 'table.colLeft');
    addCmd('col-right', 'table.colRight');
    addCmd('row-del', 'table.delRow');
    addCmd('col-del', 'table.delCol');
    addCmd('merge', 'table.merge');
    addCmd('split', 'table.split');
    addCmd('table-del', 'table.delTable');
    sep();
    addCmd('table-props', 'table.props', { key: 'P' });
    addCmd('equal-w', 'table.equalW', { key: 'W' });
    addCmd('equal-h', 'table.equalH', { key: 'H' });
    addCmd('table-grid', 'table.grid');
    addCmd('table-split', 'table.splitTable', { key: 'Ctrl+N, A' });
    addCmd('table-join', 'table.joinTable', { key: 'Ctrl+N, Z' });
    addCmd('calc-sum', 'table.sum', { key: `${MOD}Shift+S` });
    addCmd('calc-avg', 'table.avg', { key: `${MOD}Shift+A` });
    addCmd('calc-prod', 'table.prod', { key: `${MOD}Shift+P` });
    addCmd('table-sort', 'table.sort', { label: '정렬…' });
    addCmd('table-style', 'table.style');
    addCmd('table-fill', 'table.fill');
    addCmd('table-flip-h', 'table.flipH');
    addCmd('table-flip-v', 'table.flipV');
    addCmd('table-transpose', 'table.transpose');
    addCmd('table-numfmt', 'table.numfmt');
    addCmd('table-chart', 'table.chart');
    addCmd('table-to-text', 'table.toText');
  }
  if (!ts.inTable && sel) {
    sep();
    addCmd('text-to-table', 'table.toTable');
  }

  const object = editor.selectedPicture?.() || editor.selectedObject?.();
  if (object && typeof editor.onObjectProperties === 'function') {
    sep();
    add('object', '개체 속성…', () => editor.onObjectProperties());
    const c = object.item.c;
    if (editor.moveZ) {
      add('z-front', '맨 앞으로', () => editor.moveZ(c, 'front'));
      add('z-forward', '앞으로', () => editor.moveZ(c, 'forward'));
      add('z-backward', '뒤로', () => editor.moveZ(c, 'backward'));
      add('z-back', '맨 뒤로', () => editor.moveZ(c, 'back'));
      add('rot90', '오른쪽으로 90도 돌리기', () => editor.rotateObject(c, { angle: ((object.item.angle || 0) + 90) % 360 }));
      add('flip-h', '좌우 대칭', () => editor.flipObject(c, 'h'));
      add('flip-v', '상하 대칭', () => editor.flipObject(c, 'v'));
      if (editor.canCrop(object.item)) add('crop', editor.cropMode ? '그림 자르기 끝내기' : '그림 자르기', () => editor.setCropMode());
    }
  }
  const link = editor.linkState?.(); // 글상자 연결 (js/linkbox.js)
  if (link && (link.canLink || link.canUnlink)) {
    sep();
    if (link.canLink) addCmd('textbox-link', 'format.textbox.link');
    if (link.canUnlink) addCmd('textbox-unlink', 'format.textbox.unlink');
  }
  const group = editor.groupState?.(); // 개체 묶기 / 풀기 (js/draw3.js)
  if (group) {
    sep();
    add('group', '개체 묶기', () => editor.groupSelected(), { enabled: group.canGroup, key: 'G' });
    add('ungroup', '개체 풀기', () => editor.ungroupSelected(), { enabled: group.canUngroup, key: 'U' });
  }
  if (editor.arrangeState?.()) {
    for (const [how, label] of ARRANGE) add(`arrange-${how}`, label, () => editor.arrangeObjects(how));
  }
  if (editor.addCaption) {
    const target = editor.captionTarget();
    if (target) {
      sep();
      add('caption-add', target.caption ? '캡션 위치 바꾸기 (아래)' : '캡션 넣기', () => editor.addCaption('BOTTOM'));
      if (target.caption) add('caption-del', '캡션 지우기', () => editor.removeCaption());
    }
  }

  if (typeof editor.openEquationDialog === 'function') {
    sep();
    add('equation', editor.selectedEquation?.() ? '수식 편집…' : '수식 넣기…', () => editor.openEquationDialog(), { key: 'Ctrl+N, M' });
  }

  if (typeof editor.openChartDialog === 'function') {
    sep();
    add('chart', editor.selectedChart?.() ? '차트 데이터 편집…' : '차트 넣기…', () => editor.openChartDialog());
    if (editor.selectedChart?.()) add('chart-format', '차트 모양…', () => editor.openChartFormat());
    if (editor.selectedChart?.()?.item.chart.link) {
      add('chart-refresh', '표에서 새로 고침', () => editor.refreshChart());
      add('chart-unlink', '표와 연결 끊기', () => editor.unlinkChart());
    }
  }

  if (typeof editor.playVideo === 'function') {
    sep();
    if (editor.selectedVideo?.()) add('video-play', '동영상 재생', () => editor.playVideo());
    add('video-insert', '동영상 넣기…', () => editor.openVideoDialog());
  }

  if (typeof editor.openObjectFileDialog === 'function') {
    sep();
    if (editor.selectedEmbedded?.()) {
      add('ole-save', '포함된 파일 저장', () => editor.saveEmbeddedFile());
      if (!editor.readOnly) add('ole-replace', '개체 파일 바꾸기…', () => editor.openReplaceObjectDialog());
    }
    if (!editor.readOnly) add('ole-insert', 'OLE 개체 넣기…', () => editor.openObjectFileDialog());
  }

  const around = editor.furnitureAround?.();
  if (around) {
    sep();
    add('furniture-del', around.item.kind === 'header' ? '머리말 지우기' : '꼬리말 지우기', () => editor.removeHeaderFooter());
  }

  const track = editor.trackContext?.() || []; // 변경 내용 적용/취소 (js/track.js)
  if (track.length) {
    sep();
    for (const m of track) add(m.id, m.label, m.run);
  }

  const mark = editor.marksContext?.() || []; // 하이퍼링크 / 누름틀 / 숨은 설명 (js/marks.js)
  if (mark.length) {
    sep();
    for (const m of mark) add(m.id, m.label, m.run);
  }

  sep();
  add('page', '편집 용지…', () => openPageSetupDialog(editor), { key: formatShortcut('F7') });
  add('columns', '다단 설정…', () => openColumnsDialog(editor));
  add('colbreak', '단 나누기', () => {
    if (!editor.breakColumn()) toast('단 나누기는 본문에서만 할 수 있습니다.', 'error');
  }, { enabled: editor.canPlacePageControl(), key: `${MOD}Shift+Enter` });
  add('section', '구역 나누기', () => {
    if (!editor.breakSection()) toast('구역 나누기는 본문에서만 할 수 있습니다.', 'error');
  }, { enabled: editor.canPlacePageControl(), key: 'Alt+Shift+Enter' });
  return out;
}

export function setupContextMenu({ editor, toast }) {
  let menu = null;

  const close = ({ refocus = true } = {}) => {
    if (!menu) return;
    menu.remove();
    menu = null;
    document.removeEventListener('mousedown', onOutside, true);
    window.removeEventListener('blur', onBlur);
    editor.scroller.removeEventListener('scroll', onScroll);
    if (refocus && !document.querySelector('dialog[open]')) editor.focus();
  };
  const onOutside = e => { if (menu && !menu.contains(e.target)) close({ refocus: false }); };
  const onBlur = () => close({ refocus: false });
  // the right click itself may scroll the caret into view a little: close only on a real scroll
  let scrollAt = null;
  const onScroll = () => {
    const sc = editor.scroller;
    if (scrollAt && Math.abs(sc.scrollTop - scrollAt[0]) < 24 && Math.abs(sc.scrollLeft - scrollAt[1]) < 24) return;
    close({ refocus: false });
  };

  const focusItem = (dir, from = null) => {
    const items = [...menu.querySelectorAll('[role="menuitem"]:not([disabled])')];
    if (!items.length) return;
    const at = from === null ? items.indexOf(document.activeElement) : from;
    const next = at < 0 ? (dir > 0 ? 0 : items.length - 1) : (at + dir + items.length) % items.length;
    items[next].focus();
  };

  const open = (x, y) => {
    close({ refocus: false });
    const el = document.createElement('div');
    el.className = 'ctxmenu';
    el.id = 'ctxmenu';
    el.setAttribute('role', 'menu');
    el.setAttribute('aria-label', '문서 메뉴');
    for (const it of menuItems(editor, { toast })) {
      if (it.sep) {
        const hr = document.createElement('div');
        hr.className = 'sep';
        hr.setAttribute('role', 'separator');
        el.append(hr);
        continue;
      }
      const b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('role', 'menuitem');
      b.dataset.id = it.id;
      b.disabled = !it.enabled;
      const label = document.createElement('span');
      label.textContent = it.label;
      b.append(label);
      if (it.key) {
        const k = document.createElement('kbd');
        k.textContent = it.key;
        b.append(k);
      }
      b.addEventListener('click', () => {
        close({ refocus: false });
        editor.focus();
        Promise.resolve(it.run()).catch(err => toast(String(err.message || err), 'error')).finally(() => {
          if (!document.querySelector('dialog[open]')) editor.focus();
        });
      });
      el.append(b);
    }
    el.addEventListener('keydown', e => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
      else if (e.key === 'ArrowDown') { e.preventDefault(); focusItem(1); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); focusItem(-1); }
      else if (e.key === 'Home') { e.preventDefault(); focusItem(1, -1); }
      else if (e.key === 'End') { e.preventDefault(); focusItem(-1, 0); }
      else if (e.key === 'Tab') { e.preventDefault(); close(); }
      else if (e.key === 'ContextMenu' || (e.key === 'F10' && e.shiftKey)) { e.preventDefault(); close(); }
    });
    document.body.append(el);
    menu = el;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    el.style.left = `${Math.max(4, Math.min(x, window.innerWidth - w - 4))}px`;
    el.style.top = `${Math.max(4, Math.min(y, window.innerHeight - h - 4))}px`;
    document.addEventListener('mousedown', onOutside, true);
    window.addEventListener('blur', onBlur);
    scrollAt = [editor.scroller.scrollTop, editor.scroller.scrollLeft];
    editor.scroller.addEventListener('scroll', onScroll);
    focusItem(1, -1);
  };

  const insideSelection = pos => {
    if (M.collapsed(editor.sel)) return false;
    const [s, e] = M.orderedSel(editor.sel);
    return pos.list === s.list && M.comparePos(pos, s) >= 0 && M.comparePos(pos, e) <= 0;
  };

  // right click: the caret goes where the click was unless it is inside the selection (or the cell block)
  editor.scroller.addEventListener('contextmenu', e => {
    e.preventDefault();
    const pos = editor.hit(e.clientX, e.clientY);
    if (pos && !insideSelection(pos) && !editor.cellSel) editor.setSel(pos, pos);
    editor.focus();
    openAt(e.clientX, e.clientY);
  });

  // (the suggestions for a marked word are fetched first)
  const openAt = (x, y) => {
    const wait = editor.spell?.prepare();
    if (wait) wait.then(() => open(x, y));
    else open(x, y);
  };

  // keyboard: the context-menu key and Shift+F10 open it at the caret
  editor.input.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'ContextMenu' || (e.key === 'F10' && e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      const r = editor.caretEl.getBoundingClientRect();
      openAt(r.left, r.bottom + 2);
    }
  }, true);

  return { open, close, get element() { return menu; } };
}
