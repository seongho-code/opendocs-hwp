// Autosave and recovery, and the recent-files list of the open dialog.
//
// Every INTERVAL the unsaved state of the open document (the editor's model plus the bookkeeping that names new
// objects) is sent to the server, which keeps it in a private folder of the user's cache directory (app/autosave.py).
// The real file is never written by this. When a document is loaded and such a copy exists, the person is asked
// whether to recover it.

import * as M from './model.js';
import { h } from './dlgkit.js';
import { dirName } from './paths.js';

export const INTERVAL = 20000;

export function installAutosave(Editor) {
  Object.assign(Editor.prototype, {
    // What an autosave copy holds.
    snapshotState() {
      return { doc: this.doc, keyOfTmp: [...this.keyOfTmp], dirtyFields: [...this.dirtyFields], docId: this.docId };
    },

    // Put a stored state back as the (unsaved) current document; the loaded file stays the saved baseline.
    restoreState(state) {
      this.doc = M.stampLines(state.doc);
      this.keyOfTmp = new Map(state.keyOfTmp || []);
      for (const k of state.dirtyFields || []) this.dirtyFields.add(k);
      this.undoStack = [];
      this.redoStack = [];
      this.lastEdit = null;
      this.cellSel = null;
      const pos = this.firstPos('s0');
      this.sel = { anchor: pos, focus: pos };
      this.update({ scroll: false });
    },
  });
}

const clock = t => new Date(t * 1000).toLocaleString('ko-KR', { dateStyle: 'medium', timeStyle: 'short' });

export function setupAutosaveUi({ editor, call, getInfo, toast, $, interval = INTERVAL }) {
  let enabled = true; // 환경 설정 > 파일 > 자동 저장
  let busy = false;
  let timer = 0;
  // Every document tab has its own copy on the server (keyed by its file, or by the session and id of a new document), and
  // `tab.last` is the editor document the server holds a copy of: a tab is sent again only when it changed since.
  const tabs = () => editor.tabsUi?.tabs || [];
  const current = () => editor.tabsUi?.active || null;

  async function flush() {
    if (!enabled || busy) return false;
    const ui = editor.tabsUi;
    if (!ui) return false;
    busy = true;
    let any = false;
    try {
      for (const tab of [...tabs()]) {
        if (tab === ui.active && editor.previewing) continue; // (the merge preview shows a different document)
        const s = ui.stateOf(tab);
        if (!s || s.doc === tab.last) continue;
        try {
          await call('POST', `/api/doc/${tab.id}/autosave`, { payload: s.state });
          tab.last = s.doc;
          any = true;
        } catch (err) { /* best effort: the next round tries again */ }
      }
      if (any) {
        const el = $('#st-autosave');
        if (el) el.textContent = `자동 저장 ${new Date().toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' })}`;
      }
    } finally {
      busy = false;
    }
    return any;
  }

  // The copy of a tab (the shown one by default) is dropped: the person threw its changes away, or saved them.
  async function clear(tab = current()) {
    if (tab) tab.last = null;
    const el = $('#st-autosave');
    if (el && tab === current()) el.textContent = '';
    const id = tab ? tab.id : getInfo()?.id;
    if (!id) return;
    try { await call('POST', `/api/doc/${id}/autosave/clear`, {}); } catch (err) { /* nothing stored */ }
  }

  // Ask about a stored copy of the document that was just loaded. Resolves to true when it was recovered.
  async function check() {
    const info = getInfo();
    if (!info) return false;
    let found;
    try { found = await call('GET', `/api/doc/${info.id}/autosave`); } catch (err) { return false; }
    if (!found.exists) return false;
    if (!found.usable) {
      toast(`자동 저장된 복구본을 쓸 수 없습니다. ${found.reason || ''}`, 'error');
      return false;
    }
    return new Promise(resolve => {
      document.getElementById('recover-dialog')?.remove();
      const dlg = h('dialog', { id: 'recover-dialog', class: 'fmt-dialog' });
      const form = h('form', { method: 'dialog' },
        h('h2', { text: '저장하지 않은 내용 복구' }),
        h('p', { class: 'info', text: `${found.name || info.name}의 저장하지 않은 변경이 ${clock(found.savedAt)}에 자동 저장되어 있습니다. 복구할까요? 복구해도 파일은 저장 전까지 바뀌지 않습니다.` }),
        h('div', { class: 'buttons' },
          h('button', { type: 'button', id: 'recover-discard', text: '버리기' }),
          h('button', { type: 'button', id: 'recover-later', text: '나중에' }),
          h('button', { type: 'submit', id: 'recover-ok', class: 'primary', text: '복구' })));
      dlg.append(form);
      document.body.append(dlg);
      let result = false;
      form.addEventListener('submit', async e => {
        e.preventDefault();
        try {
          const { payload } = await call('GET', `/api/doc/${info.id}/autosave/payload`);
          editor.restoreState(payload);
          if (current()) current().last = editor.doc;
          toast('저장하지 않은 내용을 복구했습니다. 확인한 뒤 저장하세요.');
          result = true;
        } catch (err) {
          toast(`복구하지 못했습니다: ${err.message}`, 'error');
        }
        dlg.close();
      });
      dlg.querySelector('#recover-discard').addEventListener('click', async () => { await clear(); dlg.close(); });
      dlg.querySelector('#recover-later').addEventListener('click', () => dlg.close());
      dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); resolve(result); });
      dlg.showModal();
    });
  }

  function start() {
    clearInterval(timer);
    timer = enabled ? setInterval(flush, interval) : 0;
  }

  // 환경 설정 (js/prefs.js): on/off and the interval in milliseconds.
  function configure(opts) {
    if (typeof opts.enabled === 'boolean') enabled = opts.enabled;
    if (opts.interval > 0) interval = opts.interval;
    start();
  }
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') flush(); });
  window.addEventListener('pagehide', () => { flush(); });
  start();

  const api = { flush, clear, check, start, configure, reset: () => { if (current()) current().last = null; }, get interval() { return interval; }, get enabled() { return enabled; } };
  editor.autosaveUi = api;
  return api;
}

// ------------------------------------------------------------------ recent files --

// Fill `container` (a <ul>) with the recently used files; `open(path)` is called for a chosen one.
export async function showRecent({ call, container, open }) {
  container.textContent = '';
  let items = [];
  try { items = await call('GET', '/api/recent'); } catch (err) { items = []; }
  container.hidden = !items.length;
  if (!items.length) return;
  container.append(h('li', { class: 'recent-title', text: '최근 문서' }));
  for (const it of items.slice(0, 20)) {
    const li = h('li', { class: 'recent', tabindex: '0', title: it.path });
    li.append(h('span', { class: 'rn', text: it.name }), h('span', { class: 'rp', text: dirName(it.path) }));
    li.addEventListener('click', () => open(it.path));
    li.addEventListener('keydown', e => { if (e.key === 'Enter') open(it.path); });
    container.append(li);
  }
}
