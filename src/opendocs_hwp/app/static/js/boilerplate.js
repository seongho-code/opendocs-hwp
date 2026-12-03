// 상용구 (boilerplate): saved snippets of text. 상용구 등록 (Alt+I) saves the selected text under a name, 상용구 (Ctrl+F3)
// lists them and inserts one at the caret.
//
// The list lives in this browser's `localStorage` only (never in a document and never in the repository): each entry is
// {id, name, text}. Inserting puts plain text. While the document the snippet was registered from is still open (same
// editor session), the snippet also remembers the character shapes of the selected text and inserts them as they
// were (kept in memory, not stored): a snippet from another document, or from an earlier session, is plain text because
// character shape numbers mean different things in another file.

import * as M from './model.js';
import { h, row, open as openDialog } from './dlgkit.js';

export const STORE_KEY = 'opendocs-hwp.boilerplates';
export const MAX_ITEMS = 200;
export const NAME_MAX = 40;
export const TEXT_MAX = 5000;

const rich = new Map(); // id -> {token, chunks}

export function loadList() {
  try {
    const list = JSON.parse(localStorage.getItem(STORE_KEY) || '[]');
    return Array.isArray(list) ? list.filter(e => e && typeof e.id === 'string' && typeof e.name === 'string' && typeof e.text === 'string') : [];
  } catch (err) {
    return [];
  }
}

function saveList(list) {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(list));
    return true;
  } catch (err) {
    return false;
  }
}

export function checkName(name, list, except = null) {
  if (!name.trim()) return '상용구 이름을 쓰세요.';
  if (name !== name.trim()) return '이름의 앞뒤에 빈칸을 쓸 수 없습니다.';
  if (name.length > NAME_MAX) return `이름은 ${NAME_MAX}자까지입니다.`;
  if ([...name].some(c => c.charCodeAt(0) < 32)) return '이름에 제어 문자를 쓸 수 없습니다.';
  if (list.some(e => e.name === name && e.id !== except)) return '같은 이름의 상용구가 이미 있습니다.';
  return null;
}

const newId = () => `bp${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;

const methods = {
  // The selection as paragraphs of text items: [[item, ...], ...], or null when it holds more than text in one list.
  selectionChunks() {
    if (M.collapsed(this.sel)) return null;
    const [s, e] = M.orderedSel(this.sel);
    if (s.list !== e.list) return null;
    const paras = M.paragraphsOf(this.doc, s.list);
    const chunks = [];
    for (let k = s.para; k <= e.para; k++) {
      const p = paras[k];
      const from = k === s.para ? s.off : 0;
      const to = k === e.para ? e.off : M.paraLen(p);
      const mid = M.sliceItems(p.items, from, to);
      if (!mid.every(it => 't' in it)) return null;
      chunks.push(mid.map(it => ({ t: it.t, cs: it.cs })));
    }
    return chunks;
  },

  selectionText() {
    const chunks = this.selectionChunks();
    return chunks ? chunks.map(c => c.map(it => it.t).join('')).join('\n') : '';
  },

  // 상용구 등록: the selected text under `name`. Returns an error message or null.
  registerBoilerplate(name) {
    const chunks = this.selectionChunks();
    if (!chunks) return '글만 고른 상태에서 상용구로 등록할 수 있습니다.';
    const text = chunks.map(c => c.map(it => it.t).join('')).join('\n');
    if (!text) return '상용구로 등록할 글을 고르세요.';
    if (text.length > TEXT_MAX) return `상용구는 ${TEXT_MAX}자까지입니다.`;
    const list = loadList();
    const bad = checkName(name, list);
    if (bad) return bad;
    if (list.length >= MAX_ITEMS) return `상용구는 ${MAX_ITEMS}개까지 등록할 수 있습니다.`;
    const entry = { id: newId(), name, text };
    list.push(entry);
    if (!saveList(list)) return '이 브라우저에 상용구를 저장할 수 없습니다.';
    rich.set(entry.id, { token: this.keyOfTmp, chunks });
    return null;
  },

  // Insert the snippet `id` at the caret (over the selection): with its character shapes when it was registered from
  // this document, else as plain text. Returns an error message or null.
  insertBoilerplate(id) {
    const entry = loadList().find(e => e.id === id);
    if (!entry) return '상용구를 찾을 수 없습니다.';
    const r = rich.get(id);
    if (r && r.token === this.keyOfTmp) {
      const { doc, pos } = this.withoutSelection();
      const res = M.insertChunks(doc, pos, r.chunks.map(c => c.map(it => ({ ...it }))));
      this.commit(res.doc, { anchor: res.pos, focus: res.pos });
    } else {
      this.insertText(entry.text);
    }
    return null;
  },
};

export function openRegisterDialog(editor, toast) {
  const text = editor.selectionText();
  if (!text) {
    toast('상용구로 등록할 글을 먼저 고르세요.', 'error');
    return null;
  }
  const first = text.split('\n')[0].replace(/\s+/g, ' ').trim();
  const name = h('input', { id: 'bp-name', type: 'text', value: [...first].slice(0, 20).join(''), spellcheck: 'false', autocomplete: 'off', maxlength: String(NAME_MAX) });
  const view = h('pre', { class: 'bp-preview', id: 'bp-add-preview', text: text.length > 400 ? `${text.slice(0, 400)}…` : text });
  const dlg = openDialog(editor, {
    id: 'boilerplate-add-dialog', title: '상용구 등록', okLabel: '등록', extra: view, rows: [row('이름', name)],
    onApply: () => {
      const bad = editor.registerBoilerplate(name.value);
      if (!bad) toast(`상용구 "${name.value}"을(를) 등록했습니다.`);
      return bad;
    },
  });
  name.select();
  return dlg;
}

export function openListDialog(editor, toast) {
  let list = loadList();
  const filter = h('input', { id: 'bp-filter', type: 'search', placeholder: '이름 찾기', spellcheck: 'false', autocomplete: 'off' });
  const sel = h('select', { id: 'bp-list', size: '8', class: 'bp-list', 'aria-label': '상용구 목록' });
  const view = h('pre', { class: 'bp-preview', id: 'bp-preview' });
  const rename = h('input', { id: 'bp-rename', type: 'text', spellcheck: 'false', autocomplete: 'off', maxlength: String(NAME_MAX) });
  const note = h('div', { class: 'info', id: 'bp-note' });
  const del = h('button', { type: 'button', id: 'bp-delete', text: '지우기' });
  const ren = h('button', { type: 'button', id: 'bp-rename-btn', text: '이름 바꾸기' });
  const current = () => list.find(e => e.id === sel.value) || null;
  const fill = () => {
    const q = filter.value.trim().toLowerCase();
    const keep = sel.value;
    sel.replaceChildren(...list.filter(e => !q || e.name.toLowerCase().includes(q) || e.text.toLowerCase().includes(q))
      .map(e => h('option', { value: e.id, text: e.name })));
    if ([...sel.options].some(o => o.value === keep)) sel.value = keep;
    else if (sel.options.length) sel.selectedIndex = 0;
    show();
  };
  const show = () => {
    const e = current();
    view.textContent = e ? (e.text.length > 600 ? `${e.text.slice(0, 600)}…` : e.text) : '';
    rename.value = e ? e.name : '';
    del.disabled = ren.disabled = !e;
    note.textContent = list.length ? `${list.length}개의 상용구 (이 브라우저에만 저장됩니다)` : '등록된 상용구가 없습니다. 글을 고른 뒤 상용구 등록(Alt+I)을 쓰세요.';
  };
  const extra = h('div', { class: 'bp-extra' }, view, h('div', { class: 'bp-tools' }, rename, ren, del), note);
  const dlg = openDialog(editor, {
    id: 'boilerplate-dialog', title: '상용구', okLabel: '넣기', extra, rows: [row('찾기', filter), row('목록', sel)],
    onApply: () => {
      const e = current();
      return e ? editor.insertBoilerplate(e.id) : '넣을 상용구를 고르세요.';
    },
  });
  sel.addEventListener('change', show);
  sel.addEventListener('dblclick', () => dlg.querySelector('#boilerplate-dialog-ok').click());
  filter.addEventListener('input', fill);
  del.addEventListener('click', () => {
    const e = current();
    if (!e) return;
    list = list.filter(x => x.id !== e.id);
    rich.delete(e.id);
    saveList(list);
    fill();
  });
  ren.addEventListener('click', () => {
    const e = current();
    if (!e) return;
    const bad = checkName(rename.value, list, e.id);
    if (bad) { toast(bad, 'error'); return; }
    e.name = rename.value;
    saveList(list);
    fill();
  });
  fill();
  sel.focus();
  return dlg;
}

export function installBoilerplate(Editor) {
  const proto = Editor.prototype;
  Object.assign(proto, methods);

  // Alt+I (상용구 등록) and Ctrl+F3 (상용구 목록)
  const marksKey = proto.marksKey;
  proto.marksKey = function (e) {
    const ui = this.boilerplateUi;
    if (ui && !e.metaKey && !e.shiftKey) {
      if (e.altKey && !e.ctrlKey && e.code === 'KeyI') { e.preventDefault(); ui.register(); return true; }
      if (e.ctrlKey && !e.altKey && e.code === 'F3') { e.preventDefault(); ui.list(); return true; }
    }
    return marksKey.call(this, e);
  };
}

export function setupBoilerplateUi({ editor, toast }) {
  const ui = {
    register: () => openRegisterDialog(editor, toast),
    list: () => openListDialog(editor, toast),
  };
  editor.boilerplateUi = ui;
  return ui;
}
