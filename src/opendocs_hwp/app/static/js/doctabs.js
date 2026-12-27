// 문서 탭: several documents in one editor window.
//
// Architecture (docs/editor-notes.md, "문서 탭과 창 나누기"): ONE Editor instance swaps documents. Every module of the
// editor is set up once against `editor` and the page's element ids, so a second Editor with hidden DOM would have to
// duplicate all of that; instead each tab keeps a snapshot of the editor's per-document fields (TAB_FIELDS: the model, the
// saved baseline, the undo/redo stacks, selection, zoom, 변경 추적, 바탕쪽 편집 ...) plus whatever the modules register with
// `registerTabHook` (find bar, view mode, split view). Switching stores the snapshot of the tab that is left and puts the
// other one back; the page elements and the layout are thrown away on every switch (`resetPages`, `layout = null`), so
// nothing of one document is drawn or laid out for another. The caches of the layout and of the modules are WeakMaps
// keyed by the paragraph / list objects of one document (layout.js `paraCache`, `tableCache`, `listCache`, model.js
// `lenCache`, `indexCache`, docfields.js, findlib.js, memo.js, marks.js, trackmodel.js, eqlayout.js); the font caches
// (fonts.js) are keyed by face and size only. So no cache can answer for another document.

import { h } from './dlgkit.js';
import { dirName } from './paths.js';

// What belongs to one document and is swapped with the tab.
export const TAB_FIELDS = [
  'doc', 'saved', 'keyOfTmp', 'dirtyFields', 'trackKnown', 'trackNoted', 'undoStack', 'redoStack', 'lastEdit', 'cellSel', 'sel', 'goalX',
  'zoom', 'readOnly', 'noCopy', 'noPrint', 'docId', 'origin', 'fileFormat', 'filePath', 'fileName', 'compareInfo',
  'masterEdit', 'masterReturn', 'mergeSource', 'recording', 'trackView', 'activeMemo', 'multi',
];

// A document that is opened starts from these (what `load` does not reset itself).
const FRESH = {
  readOnly: false, noCopy: false, noPrint: false, compareInfo: null, masterEdit: null, masterReturn: null, mergeSource: null,
  recording: false, trackView: undefined, activeMemo: null, multi: [], zoom: 1,
};

const hooks = [];
// A module with its own per-document state: save() returns it, restore(saved) puts it back (saved is undefined for a
// document that was never shown: reset to the start state).
export function registerTabHook(hook) { hooks.push(hook); }

export function installTabs(Editor) {
  Object.assign(Editor.prototype, {
    // The page elements of the old document go (a new set is made by syncPages), together with the observer's records.
    resetPages() {
      for (const el of this.pageEls) {
        this.observer.unobserve(el);
        el.remove();
      }
      this.pageEls = [];
      this.visible.clear();
      this.drawn.clear();
    },

    // Everything of the document that is shown, to be put back later by restoreTab.
    captureTab() {
      this.endMergePreview?.({ restore: true }); // a 메일 머지 미리 보기 ends when its tab is left
      const fields = {};
      for (const k of TAB_FIELDS) fields[k] = this[k];
      const saved = {};
      for (const hk of hooks) saved[hk.name] = hk.save();
      return { fields, hooks: saved, scrollTop: this.scroller.scrollTop, scrollLeft: this.scroller.scrollLeft };
    },

    // A document that is about to be loaded: the state of the last one must not carry over.
    resetForNewTab() {
      Object.assign(this, FRESH, { multi: [] });
      this.comp = null;
      this.composing = false;
      this.pending = null;
      this.formPopupKey = null;
      this.dragging = false;
      this.resetPages();
      this.layout = null;
      for (const hk of hooks) hk.restore(undefined);
    },

    restoreTab(snap) {
      Object.assign(this, snap.fields);
      this.comp = null;
      this.composing = false;
      this.pending = null;
      this.formPopupKey = null;
      this.dragging = false;
      this.resetPages();
      this.layout = null; // laid out again: the old layout belongs to the time before the switch (fonts and settings may differ)
      for (const hk of hooks) hk.restore(snap.hooks?.[hk.name]);
      this.update({ scroll: false });
      this.scroller.scrollTop = snap.scrollTop;
      this.scroller.scrollLeft = snap.scrollLeft;
    },
  });
}

const STORE = 'opendocs-tabs';

// `host`: {call, toast, state ({info}), apply(payload, tab) (loads a payload into the editor: app.js), restoreTab(tab),
//          idle() (resolves when a save is not running), saveForClose(), newBlank(), isDirty? ...}
export function setupTabsUi({ editor, host, $, token }) {
  const bar = $('#doctabs');
  const tabs = []; // {id, info, snap, banner, last}
  let active = null;
  // The changes of the shown document (switch, open, close) run one after the other: a click that comes while a tab is still
  // being loaded waits for it.
  let chain = Promise.resolve();
  const queue = fn => {
    const run = chain.then(fn);
    chain = run.catch(() => {});
    return run;
  };

  const byId = id => tabs.find(t => t.id === id) || null;
  const dirtyOf = t => (t === active ? editor.dirty : !!t.snap && t.snap.fields.doc !== t.snap.fields.saved);
  const anyDirty = () => tabs.some(dirtyOf);

  function persist() {
    try { sessionStorage.setItem(STORE, JSON.stringify({ t: token, ids: tabs.map(t => t.id), active: active?.id || null })); } catch (err) { /* storage may be unavailable */ }
  }
  function stored() {
    try {
      const v = JSON.parse(sessionStorage.getItem(STORE) || 'null');
      if (v && v.t === token && Array.isArray(v.ids)) return v;
    } catch (err) { /* nothing stored */ }
    return { ids: [], active: null };
  }

  // ------------------------------------------------------------------ the bar --

  function tabEl(t) {
    const el = h('div', { class: 'dtab', role: 'tab', 'data-id': t.id, tabindex: '-1' });
    el.append(h('span', { class: 'dt-name' }), h('span', { class: 'dt-dot', title: '저장하지 않은 변경', text: '●' }),
      h('button', { type: 'button', class: 'dt-close', title: '문서 닫기', 'aria-label': '문서 닫기', text: '×' }));
    el.addEventListener('mousedown', e => { if (e.button === 1) e.preventDefault(); });
    el.addEventListener('auxclick', e => { if (e.button === 1) { e.preventDefault(); close(t.id); } });
    el.addEventListener('click', e => {
      if (e.target.closest('.dt-close')) { close(t.id); return; }
      switchTo(t.id).then(() => editor.focus());
    });
    return el;
  }

  function paintTab(el, t) {
    const dirty = dirtyOf(t);
    const on = t === active;
    const name = t.info.name || '문서';
    if (el.querySelector('.dt-name').textContent !== name) el.querySelector('.dt-name').textContent = name;
    const title = t.info.path || '저장하지 않은 새 문서';
    if (el.title !== title) el.title = title;
    el.classList.toggle('on', on);
    el.classList.toggle('dirty', dirty);
    el.setAttribute('aria-selected', on ? 'true' : 'false');
    el.querySelector('.dt-dot').hidden = !dirty;
  }

  // The whole bar again (a tab was added, closed or renamed).
  function render() {
    const have = new Map([...bar.querySelectorAll('.dtab')].map(el => [el.dataset.id, el]));
    for (const el of have.values()) if (!byId(el.dataset.id)) el.remove();
    let prev = null;
    for (const t of tabs) {
      let el = have.get(t.id);
      if (!el) { el = tabEl(t); }
      paintTab(el, t);
      if (prev ? prev.nextElementSibling !== el : bar.firstElementChild !== el) bar.insertBefore(el, prev ? prev.nextElementSibling : bar.firstElementChild);
      prev = el;
    }
    bar.hidden = false;
    active && bar.querySelector('.dtab.on')?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
    persist();
  }

  // The active tab's name and dot (called on every status refresh: cheap).
  function refreshActive() {
    if (!active) return;
    const el = bar.querySelector(`.dtab[data-id="${active.id}"]`);
    if (el) paintTab(el, active);
  }

  // --------------------------------------------------------------- switching --

  function stash() {
    if (!active) return;
    active.snap = editor.captureTab();
    active.banner = host.getBanner();
  }

  // Make `tab` the shown one. `payload` is given when the document has just been fetched (a new or restored tab).
  // The recovery question of the autosave (if the document has a copy) is `tab.recovery`; the caller need not wait for it.
  async function show(tab, payload = null) {
    active = tab;
    host.state.info = tab.info;
    let pending = null;
    if (!payload && !tab.snap) payload = await host.call('GET', `/api/doc/${tab.id}`); // restored after a reload: only its name is known
    if (payload) {
      tab.snap = null;
      await host.loadFonts?.(payload.model);
      pending = host.apply(payload, tab);
    } else {
      const snap = tab.snap;
      tab.snap = null;
      host.setBanner(tab.banner || '');
      editor.restoreTab(snap);
      host.afterRestore(tab);
    }
    try { history.replaceState(null, '', `${location.pathname}#doc=${tab.id}`); } catch (err) { /* sandboxed */ }
    render();
    tab.recovery = pending; // the question about a stored copy may stay open: nothing waits for the answer
  }

  const switchTo = id => queue(async () => {
    const tab = byId(id);
    if (!tab || tab === active) return false;
    await host.idle();
    const was = active;
    stash();
    try {
      await show(tab);
    } catch (err) {
      // the server does not know the document any more: drop the tab and go back
      host.toast(`${tab.info.name} 문서를 열 수 없습니다: ${err.message}`, 'error');
      const k = tabs.indexOf(tab);
      if (k >= 0) tabs.splice(k, 1);
      active = null;
      if (was && tabs.includes(was)) await show(was);
      else if (tabs.length) await show(tabs[Math.min(k, tabs.length - 1)]);
      else await openNow(await host.call('POST', '/api/new', {}), {});
    }
    return true;
  });

  const step = dir => {
    if (tabs.length < 2) return false;
    const k = tabs.indexOf(active);
    return switchTo(tabs[(k + dir + tabs.length) % tabs.length].id).then(() => editor.focus());
  };

  // ------------------------------------------------------------------ opening --

  // A document came from the server (new, opened, a result of 비교 / 메일 머지 / 이력 ...).
  // `replace`: it takes the place of the shown tab (환경 설정: 새 문서는 새 탭으로 열기 off).
  const open = (payload, opts) => queue(() => openNow(payload, opts));
  async function openNow(payload, { replace = false } = {}) {
    const info = infoOf(payload);
    let tab = byId(payload.id);
    if (tab && tab === active) { // the same document again (e.g. the styles of a saved file changed): in place
      Object.assign(tab.info, info);
      await host.loadFonts?.(payload.model);
      await host.apply(payload, tab);
      render();
      return tab;
    }
    await host.idle();
    const old = active;
    stash();
    if (tab) Object.assign(tab.info, info);
    else {
      tab = { id: payload.id, info, snap: null, banner: '', last: null };
      if (replace && old) { // the new document takes the old one's place; the server forgets the old one
        tabs.splice(tabs.indexOf(old), 1, tab);
        host.call('POST', `/api/doc/${old.id}/close`, {}).catch(() => {});
      } else tabs.push(tab);
    }
    await show(tab, payload);
    return tab;
  }

  const infoOf = p => ({ id: p.id, name: p.name, path: p.path, format: p.format, saveFormat: p.saveFormat, privacy: p.privacy || null });

  // ------------------------------------------------------------------ closing --

  function ask(tab) {
    return new Promise(resolve => {
      document.getElementById('tabclose-dialog')?.remove();
      const dlg = h('dialog', { id: 'tabclose-dialog', class: 'fmt-dialog' });
      const done = value => { dlg.remove(); resolve(value); };
      const form = h('form', { method: 'dialog' },
        h('h2', { text: '문서 닫기' }),
        h('p', { class: 'info', id: 'tabclose-text', text: `${tab.info.name}에 저장하지 않은 변경이 있습니다. 저장할까요?` }),
        h('div', { class: 'buttons' },
          h('button', { type: 'button', id: 'tabclose-cancel', text: '취소' }),
          h('button', { type: 'button', id: 'tabclose-discard', text: '저장 안 함' }),
          h('button', { type: 'submit', id: 'tabclose-save', class: 'primary', text: '저장' })));
      dlg.append(form);
      document.body.append(dlg);
      form.addEventListener('submit', e => { e.preventDefault(); dlg.close(); done('save'); });
      dlg.querySelector('#tabclose-discard').addEventListener('click', () => { dlg.close(); done('discard'); });
      dlg.querySelector('#tabclose-cancel').addEventListener('click', () => { dlg.close(); done('cancel'); });
      dlg.addEventListener('cancel', () => done('cancel')); // Esc
      dlg.showModal();
      dlg.querySelector('#tabclose-save').focus();
    });
  }

  // Close one tab. Asks first when it has unsaved changes. Resolves to whether the tab is closed.
  async function close(id, { force = false } = {}) {
    const tab = byId(id);
    if (!tab) return false;
    await chain; // (a switch that is on its way finishes first)
    if (!force && dirtyOf(tab)) {
      if (tab !== active) { if (!await switchTo(tab.id)) return false; }
      const answer = await ask(tab);
      if (answer === 'cancel') return false;
      if (answer === 'save') {
        if (!await host.saveForClose()) return false;
      } else {
        await host.discardAutosave(tab);
      }
    }
    return remove(tab);
  }

  const remove = tab => queue(async () => {
    const k = tabs.indexOf(tab);
    if (k < 0) return false;
    const wasActive = tab === active;
    tabs.splice(k, 1);
    host.call('POST', `/api/doc/${tab.id}/close`, {}).catch(() => {});
    if (wasActive) {
      active = null;
      const next = tabs[Math.min(k, tabs.length - 1)];
      if (next) await show(next);
      else await host.newBlank(openNow); // the last document closed: a blank one takes its place
    }
    render();
    return true;
  });

  // 다른 문서 모두 닫기: each one asks when it has changes; stops when the person cancels.
  async function closeOthers() {
    for (const t of tabs.filter(x => x !== active)) if (!await close(t.id)) return false;
    return true;
  }

  // ---------------------------------------------------------------- the list --

  function openList() {
    document.getElementById('doclist-dialog')?.remove();
    const dlg = h('dialog', { id: 'doclist-dialog', class: 'fmt-dialog' });
    const list = h('ul', { id: 'doclist', class: 'files doclist', role: 'listbox' });
    tabs.forEach((t, k) => {
      const li = h('li', { class: `doc-item${t === active ? ' on' : ''}`, tabindex: '0', role: 'option', 'data-id': t.id, title: t.info.path || '저장하지 않은 새 문서',
        'aria-selected': t === active ? 'true' : 'false' });
      li.append(h('span', { class: 'dl-no', text: String(k + 1) }), h('span', { class: 'dl-name', text: t.info.name }),
        h('span', { class: 'dl-dot', text: dirtyOf(t) ? '●' : '' }), h('span', { class: 'dl-path', text: t.info.path ? dirName(t.info.path) : '저장하지 않은 새 문서' }));
      const go = () => { dlg.close(); switchTo(t.id).then(() => editor.focus()); };
      li.addEventListener('click', go);
      li.addEventListener('keydown', e => { if (e.key === 'Enter') go(); });
      list.append(li);
    });
    dlg.append(h('form', { method: 'dialog' }, h('h2', { text: '문서 목록' }), list,
      h('div', { class: 'buttons' }, h('button', { type: 'submit', id: 'doclist-close', class: 'primary', text: '닫기' }))));
    document.body.append(dlg);
    dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
    dlg.showModal();
    (list.querySelector('.on') || list.firstElementChild)?.focus();
  }

  // -------------------------------------------------------------------- keys --

  // Ctrl+Tab / Ctrl+Shift+Tab switch, and so do Alt+PageDown / Alt+PageUp; Alt+W closes (Ctrl/⌘+W too, where the browser
  // lets the page see it). Browsers keep Ctrl+Tab and Ctrl/⌘+W for themselves in an ordinary window.
  window.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229 || document.querySelector('dialog[open]')) return;
    const mod = /Mac/.test(navigator.platform) ? e.metaKey : e.ctrlKey;
    let handled = true;
    if (e.ctrlKey && !e.altKey && !e.metaKey && e.key === 'Tab') step(e.shiftKey ? -1 : 1);
    else if (e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey && (e.key === 'PageDown' || e.key === 'PageUp')) step(e.key === 'PageDown' ? 1 : -1);
    else if (e.altKey && !mod && !e.shiftKey && e.code === 'KeyW') close(active?.id);
    else if (mod && !e.altKey && !e.shiftKey && e.code === 'KeyW') close(active?.id);
    else handled = false;
    if (handled) { e.preventDefault(); e.stopPropagation(); }
  }, true);

  // ---------------------------------------------------------------- startup --

  // The tabs of this window as the server remembers them (GET /api/docs) and the ids this browser tab kept: the active one
  // is the one in the address, else the one that was active.
  async function restore(wanted) {
    let known = [];
    try { known = await host.call('GET', '/api/docs'); } catch (err) { known = []; }
    const byKnown = new Map(known.map(d => [d.id, d]));
    const mem = stored();
    let ids = mem.ids.filter(id => byKnown.has(id));
    if (!ids.length && !wanted) ids = known.map(d => d.id); // a window that remembers nothing and has no address: the whole session
    if (wanted && byKnown.has(wanted) && !ids.includes(wanted)) ids.push(wanted);
    for (const id of ids) tabs.push({ id, info: infoOf(byKnown.get(id)), snap: null, banner: '', last: null });
    const first = wanted && byKnown.has(wanted) ? wanted : ids.includes(mem.active) ? mem.active : ids[ids.length - 1];
    return first || null;
  }

  window.addEventListener('hashchange', () => {
    const id = /doc=([\w-]+)/.exec(location.hash)?.[1];
    if (!id || id === active?.id) return;
    if (byId(id)) { switchTo(id); return; }
    host.call('GET', `/api/doc/${id}`).then(p => open(p)).catch(err => host.toast(err.message, 'error'));
  });

  const api = {
    get tabs() { return tabs; }, get active() { return active; }, find: byId, open, switchTo, next: () => step(1), prev: () => step(-1),
    openNow, close, closeOthers, closeActive: () => close(active?.id), openList, render, refreshActive, restore, anyDirty, isDirty: dirtyOf,
    stash, show, persist,
    // for tests and the autosave: forget unsaved changes of every tab (the beforeunload warning goes with them)
    markAllSaved() {
      for (const t of tabs) {
        if (t === active) editor.markSaved(editor.doc, {});
        else if (t.snap) t.snap.fields.saved = t.snap.fields.doc;
      }
      render();
    },
    // What the autosave stores for a tab (the model and the bookkeeping that names new objects): null when nothing is unsaved.
    stateOf(t) {
      if (t === active) return editor.dirty ? { doc: editor.doc, state: editor.snapshotState() } : null;
      const f = t.snap?.fields;
      if (!f || f.doc === f.saved) return null;
      return { doc: f.doc, state: { doc: f.doc, keyOfTmp: [...f.keyOfTmp], dirtyFields: [...f.dirtyFields], docId: t.id } };
    },
    // 보기 > ... : a new document opens in a new tab unless 환경 설정 says it replaces the shown one
    confirmReplace: (message, replaceMode) => !replaceMode || !editor.dirty || confirm(message),
  };
  editor.tabsUi = api;
  return api;
}
