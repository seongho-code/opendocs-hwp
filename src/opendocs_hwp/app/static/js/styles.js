// 스타일 (F6): list, apply, add, edit and delete styles. The style table is `doc.styles`
// ([{id, name, engName, type: PARA|CHAR, next, paraShape, charShape, deleted?}], ids never move inside a session,
// a deleted style stays in the list with `deleted: true`; app/styles.py describes what the server does with it).
//
// Decisions (한글 does the same as far as known):
// - Editing a style's shapes restyles the paragraphs that use it, unless they override it: a paragraph follows
//   when its paragraph shape is still the style's old one, and a run follows when its character shape is still
//   the style's old one. Runs/paragraphs with any other shape keep it (direct formatting wins).
// - Character styles are not stored per run in the file, so editing one only changes the table.
// - A style is only deleted together with a replacement: its paragraphs take the replacement (with the same
//   "unless overridden" rule) and styles that had it as their next style point at the replacement.

import * as M from './model.js';
import { h, select, row, open } from './dlgkit.js';
import { openCharDialog, openParaDialog } from './dialogs.js';

const MAX_STYLES = 250;
const MAX_NAME = 60;

// `fn(paragraph)` → paragraph, over every paragraph of the document (cells, headers, notes ... too).
function mapList(paras, fn) {
  let changed = false;
  const out = paras.map(p => {
    let np = fn(p);
    let itemsChanged = false;
    const items = np.items.map(it => {
      if (!it.lists) return it;
      let lc = false;
      const lists = it.lists.map(l => {
        const r = mapList(l.paragraphs, fn);
        if (r === l.paragraphs) return l;
        lc = true;
        return { ...l, paragraphs: r };
      });
      if (!lc) return it;
      itemsChanged = true;
      return { ...it, lists };
    });
    if (itemsChanged) np = { ...np, items };
    if (np !== p) changed = true;
    return np;
  });
  return changed ? out : paras;
}

export function mapAllParas(doc, fn) {
  let changed = false;
  const sections = doc.sections.map(s => {
    const paragraphs = mapList(s.paragraphs, fn);
    if (paragraphs === s.paragraphs) return s;
    changed = true;
    return { ...s, paragraphs };
  });
  return changed ? { ...doc, sections } : doc;
}

export function countUses(doc, id) {
  let n = 0;
  mapAllParas(doc, p => { if (p.st === id) n += 1; return p; });
  return n;
}

// The paragraph moved from style `from` to style `to` (shapes follow unless overridden).
export function restyle(p, from, to, toId) {
  let np = p;
  if (to.paraShape !== from.paraShape && np.ps === from.paraShape) np = { ...np, ps: to.paraShape };
  if (toId !== undefined) np = { ...np, st: toId };
  if (to.charShape !== from.charShape) {
    const items = np.items.map(it => (it.cs === from.charShape ? { ...it, cs: to.charShape } : it));
    np = { ...np, items: M.mergeItems(items), ecs: np.ecs === from.charShape ? to.charShape : np.ecs };
  }
  return np;
}

const alive = doc => (doc.styles || []).filter(s => !s.deleted);

const methods = {
  liveStyles() { return alive(this.doc); },

  // An error text when `name` cannot be a style's name (not empty, not too long, no other style has it).
  styleNameProblem(name, exceptId = null) {
    if (typeof name !== 'string' || !name.trim()) return '스타일 이름을 입력하세요.';
    if (name.length > MAX_NAME) return `스타일 이름은 ${MAX_NAME}자까지 쓸 수 있습니다.`;
    if (/[\u0000-\u001f\u007f]/.test(name)) return '스타일 이름에 쓸 수 없는 글자가 있습니다.';
    if (alive(this.doc).some(s => s.name === name && s.id !== exceptId)) return `'${name}' 스타일이 이미 있습니다.`;
    return null;
  },

  // Add a style ({name, engName, type, next (id, or null for itself), paraShape, charShape}); {id} or {error}.
  addStyle(def) {
    const styles = this.doc.styles || [];
    if (alive(this.doc).length >= MAX_STYLES) return { error: `스타일은 ${MAX_STYLES}개까지 만들 수 있습니다.` };
    const problem = this.styleNameProblem(def.name);
    if (problem) return { error: problem };
    if ((def.engName || '').length > MAX_NAME) return { error: `영어 이름은 ${MAX_NAME}자까지 쓸 수 있습니다.` };
    const id = styles.length;
    const st = { id, name: def.name, engName: def.engName || '', type: def.type === 'CHAR' ? 'CHAR' : 'PARA',
      next: def.next ?? id, paraShape: def.paraShape, charShape: def.charShape };
    if (!this.doc.paraShapes[st.paraShape] || !this.doc.charShapes[st.charShape]) return { error: '모양을 찾을 수 없습니다.' };
    if (st.next !== id && !alive(this.doc).some(s => s.id === st.next)) return { error: '다음 스타일이 없습니다.' };
    this.commit({ ...this.doc, styles: [...styles, st] }, this.sel);
    return { id };
  },

  // Change `fields` (name, engName, next, paraShape, charShape) of style `id`; paragraphs that use it follow.
  updateStyle(id, fields) {
    const old = (this.doc.styles || []).find(s => s.id === id && !s.deleted);
    if (!old) return { error: '스타일을 찾을 수 없습니다.' };
    const next = { ...old, ...fields };
    const problem = this.styleNameProblem(next.name, id);
    if (problem) return { error: problem };
    if ((next.engName || '').length > MAX_NAME) return { error: `영어 이름은 ${MAX_NAME}자까지 쓸 수 있습니다.` };
    if (!alive(this.doc).some(s => s.id === next.next)) return { error: '다음 스타일이 없습니다.' };
    if (!this.doc.paraShapes[next.paraShape] || !this.doc.charShapes[next.charShape]) return { error: '모양을 찾을 수 없습니다.' };
    if (JSON.stringify(next) === JSON.stringify(old)) return { id };
    let doc = { ...this.doc, styles: this.doc.styles.map(s => (s.id === id ? next : s)) };
    if (old.type === 'PARA' && (old.paraShape !== next.paraShape || old.charShape !== next.charShape)) {
      doc = mapAllParas(doc, p => (p.st === id ? restyle(p, old, next) : p));
    }
    this.commit(doc, this.sel);
    return { id };
  },

  // Delete style `id`; its paragraphs move to style `to` (a style of the same kind).
  deleteStyle(id, to) {
    const styles = this.doc.styles || [];
    const gone = styles.find(s => s.id === id && !s.deleted);
    const repl = styles.find(s => s.id === to && !s.deleted);
    if (!gone) return { error: '스타일을 찾을 수 없습니다.' };
    if (id === 0) return { error: '바탕글 스타일은 지울 수 없습니다.' };
    if (!repl || repl.id === id || repl.type !== gone.type) return { error: '바꿀 스타일을 고르세요.' };
    let doc = { ...this.doc, styles: styles.map(s => (s.id === id ? { ...s, deleted: true }
      : s.next === id ? { ...s, next: to } : s)) };
    if (gone.type === 'PARA') doc = mapAllParas(doc, p => (p.st === id ? restyle(p, gone, repl, to) : p));
    this.commit(doc, this.sel);
    return { id: to };
  },

  // The shapes a style made from the caret's paragraph would get.
  styleSeed() {
    const p = this.para(this.sel.focus);
    return { paraShape: p.ps, charShape: this.currentCharShape(), next: p.st };
  },
};

export function installStyles(Editor) {
  Object.assign(Editor.prototype, methods);
}

// --------------------------------------------------------------- dialogs --

const ALIGN_LABEL = { JUSTIFY: '양쪽', LEFT: '왼쪽', RIGHT: '오른쪽', CENTER: '가운데', DISTRIBUTE: '배분', DISTRIBUTE_SPACE: '나눔' };
const pt = u => Number((u / 100).toFixed(2));

function paraInfo(ps) {
  if (!ps) return '';
  const line = ps.lineType === 'PERCENT' ? `${ps.lineValue}%` : `${pt(ps.lineValue)}pt`;
  const border = ps.borderFill ? ' · 테두리/배경' : '';
  return `${ALIGN_LABEL[ps.align] || ps.align} · 왼쪽 ${pt(ps.left)}pt · 들여쓰기 ${pt(ps.indent)}pt · 줄 간격 ${line}${border}`;
}

function charInfo(cs) {
  if (!cs) return '';
  return `${cs.faces?.[0] || ''} ${pt(cs.size)}pt${cs.bold ? ' · 진하게' : ''}${cs.italic ? ' · 기울임' : ''}${cs.underline && cs.underline !== 'NONE' ? ' · 밑줄' : ''} · ${cs.color}`;
}

const kindLabel = type => (type === 'CHAR' ? '글자' : '문단');

// 스타일 추가 (id null) / 스타일 편집.
function openStyleEdit(editor, id, done) {
  const doc = editor.doc;
  const cur = id === null ? null : doc.styles.find(s => s.id === id);
  const seed = cur || { ...editor.styleSeed(), name: '', engName: '', type: 'PARA' };
  const state = { ps: seed.paraShape, cs: seed.charShape, psChanges: {}, csChanges: {} };
  const shapeOf = (table, id0, changes) => ({ ...table[id0], ...changes });
  const nextOptions = [...(cur ? [] : [['self', '(새 스타일 자신)']]), ...alive(doc).filter(s => s.type === 'PARA').map(s => [String(s.id), s.name])];
  const nextValue = cur ? String(cur.next) : 'self';
  if (cur && !nextOptions.some(([v]) => v === nextValue)) nextOptions.push([nextValue, doc.styles[cur.next]?.name || nextValue]);
  const rows = [
    row('스타일 이름', h('input', { id: 'se-name', value: cur?.name || '', maxlength: MAX_NAME, spellcheck: false, autocomplete: 'off' })),
    row('영어 이름', h('input', { id: 'se-eng', value: cur?.engName || '', maxlength: MAX_NAME, spellcheck: false, autocomplete: 'off' })),
    row('종류', select('se-kind', [['PARA', '문단 스타일'], ['CHAR', '글자 스타일']], seed.type)),
    row('다음 스타일', select('se-next', nextOptions, nextValue)),
    row('문단 모양', h('button', { type: 'button', id: 'se-para', text: '문단 모양…' }), h('span', { id: 'se-para-info', class: 'info' })),
    row('글자 모양', h('button', { type: 'button', id: 'se-char', text: '글자 모양…' }), h('span', { id: 'se-char-info', class: 'info' })),
  ];
  const dlg = open(editor, {
    id: 'style-edit-dialog', title: cur ? `스타일 편집 - ${cur.name}` : '스타일 추가', rows, okLabel: cur ? '설정' : '추가',
    onApply: d => {
      const q = qid => d.querySelector(`#${qid}`);
      let ps = state.ps;
      let cs = state.cs;
      if (Object.keys(state.psChanges).length) ps = editor.derive(editor.doc.paraShapes, ps, state.psChanges);
      if (Object.keys(state.csChanges).length) cs = editor.derive(editor.doc.charShapes, cs, state.csChanges);
      const nextVal = q('se-next').value;
      const type = q('se-kind').value;
      const fields = { name: q('se-name').value.trim(), engName: q('se-eng').value.trim(), paraShape: ps, charShape: cs,
        next: type === 'CHAR' ? (cur ? cur.next : 0) : nextVal === 'self' ? null : Number(nextVal) };
      const res = cur ? editor.updateStyle(cur.id, { ...fields, next: fields.next ?? cur.id }) : editor.addStyle({ ...fields, type });
      if (res.error) return res.error;
      done?.(res.id);
      return null;
    },
  });
  const q = qid => dlg.querySelector(`#${qid}`);
  const paint = () => {
    q('se-para-info').textContent = paraInfo(shapeOf(editor.doc.paraShapes, state.ps, state.psChanges));
    q('se-char-info').textContent = charInfo(shapeOf(editor.doc.charShapes, state.cs, state.csChanges));
    q('se-para').disabled = q('se-kind').value === 'CHAR';
    q('se-next').disabled = q('se-kind').value === 'CHAR';
  };
  q('se-kind').disabled = !!cur;
  q('se-para').addEventListener('click', () => {
    openParaDialog(editor, { shape: shapeOf(editor.doc.paraShapes, state.ps, state.psChanges),
      onChanges: c => { Object.assign(state.psChanges, c); paint(); } });
  });
  q('se-char').addEventListener('click', () => {
    openCharDialog(editor, { shape: shapeOf(editor.doc.charShapes, state.cs, state.csChanges),
      onChanges: c => { Object.assign(state.csChanges, c); paint(); } });
  });
  q('se-kind').addEventListener('change', paint);
  paint();
  q('se-name').focus();
  return dlg;
}

function openStyleDelete(editor, id, done) {
  const doc = editor.doc;
  const gone = doc.styles.find(s => s.id === id);
  const choices = alive(doc).filter(s => s.id !== id && s.type === gone.type);
  const uses = gone.type === 'PARA' ? countUses(doc, id) : 0;
  const rows = [
    h('p', { class: 'note', text: gone.type === 'PARA'
      ? `'${gone.name}' 스타일을 쓰는 문단 ${uses}개가 아래에서 고른 스타일로 바뀝니다.`
      : `'${gone.name}' 글자 스타일을 지웁니다.` }),
    row('바꿀 스타일', select('sdel-repl', choices.map(s => [String(s.id), s.name]), String(choices.find(s => s.id === 0)?.id ?? choices[0]?.id))),
  ];
  return open(editor, {
    id: 'style-delete-dialog', title: `스타일 지우기 - ${gone.name}`, rows, okLabel: '지우기',
    onApply: d => {
      const res = editor.deleteStyle(id, Number(d.querySelector('#sdel-repl').value));
      if (res.error) return res.error;
      done?.(res.id);
      return null;
    },
  });
}

export function openStyleDialog(editor) {
  document.getElementById('style-dialog')?.remove();
  const dlg = h('dialog', { id: 'style-dialog', class: 'fmt-dialog style-dialog' });
  const list = h('select', { id: 'sd-list', size: 12, class: 'style-list' });
  const info = h('div', { id: 'sd-info', class: 'info' });
  const btn = (id, text, extra = {}) => h('button', { type: 'button', id, text, ...extra });
  const fill = (select_ = null) => {
    list.textContent = '';
    for (const st of alive(editor.doc)) list.append(h('option', { value: String(st.id), text: `${st.name}  (${kindLabel(st.type)})` }));
    const want = select_ ?? editor.para(editor.sel.focus).st;
    list.value = String(want);
    if (list.selectedIndex < 0) list.selectedIndex = 0;
    show();
  };
  const current = () => editor.doc.styles.find(s => s.id === Number(list.value));
  const show = () => {
    const st = current();
    if (!st) return;
    const next = editor.doc.styles[st.next];
    info.textContent = '';
    for (const text of [`${st.name} / ${st.engName || '-'}`, st.type === 'PARA' ? `다음 스타일: ${next?.name ?? '-'}` : '글자 스타일',
      st.type === 'PARA' ? `문단 모양: ${paraInfo(editor.doc.paraShapes[st.paraShape])}` : '', `글자 모양: ${charInfo(editor.doc.charShapes[st.charShape])}`]) {
      if (text) info.append(h('div', { text }));
    }
    dlg.querySelector('#sd-delete').disabled = st.id === 0;
  };
  const buttons = h('div', { class: 'buttons' },
    btn('sd-add', '추가…'), btn('sd-edit', '편집…'), btn('sd-delete', '지우기…'),
    btn('sd-import', '가져오기…', { title: '다른 문서의 스타일을 가져옵니다' }), btn('sd-export', '내보내기…', { title: '이 문서의 스타일을 다른 문서로 내보냅니다' }),
    h('span', { class: 'grow' }), btn('sd-close', '닫기'), btn('sd-apply', '적용', { class: 'primary' }));
  dlg.append(h('form', { method: 'dialog' }, h('h2', { text: '스타일' }), list, info, buttons));
  document.body.append(dlg);
  list.addEventListener('change', show);
  list.addEventListener('dblclick', () => dlg.querySelector('#sd-apply').click());
  dlg.querySelector('#sd-apply').addEventListener('click', () => {
    const st = current();
    if (st) editor.applyStyle(st.id);
    dlg.close();
  });
  dlg.querySelector('#sd-close').addEventListener('click', () => dlg.close());
  dlg.querySelector('#sd-add').addEventListener('click', () => openStyleEdit(editor, null, id => fill(id)));
  dlg.querySelector('#sd-edit').addEventListener('click', () => { const st = current(); if (st) openStyleEdit(editor, st.id, id => fill(id)); });
  dlg.querySelector('#sd-import').addEventListener('click', () => editor.styleIoUi?.openImport(() => fill()));
  dlg.querySelector('#sd-export').addEventListener('click', () => editor.styleIoUi?.openExport());
  dlg.querySelector('#sd-delete').addEventListener('click', () => { const st = current(); if (st) openStyleDelete(editor, st.id, id => fill(id)); });
  dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
  dlg.querySelector('form').addEventListener('submit', e => e.preventDefault());
  fill();
  dlg.showModal();
  list.focus();
  return dlg;
}

// F6 and the toolbar button; `onChange()` rebuilds the style box of the format bar.
export function setupStylesUi({ editor, $ }) {
  const button = $('#fmt-styledlg');
  button.addEventListener('mousedown', e => e.preventDefault());
  button.addEventListener('click', () => openStyleDialog(editor));
  editor.input.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'F6' && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey) {
      e.preventDefault();
      e.stopImmediatePropagation();
      openStyleDialog(editor);
    }
  }, true);
}
