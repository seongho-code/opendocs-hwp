// 메일 머지: merge fields in the template, the data, the preview that steps through the records in place, and the
// merge itself (done by the server, app/merge.py).
//
// A merge field is `fieldBegin {fieldType: 'MAILMERGE', name}` + the placeholder text `{{name}}` (shaded) + `fieldEnd`,
// made with the new-control protocol like the other fields (app/marks.py). Commands (도구 > 메일 머지): 메일 머지 표시
// 달기/고치기, 지우기, 만들기, 미리 보기.
//
// The preview does not touch the document: the editor swaps `doc` for a copy whose fields show the values of one record,
// is read-only meanwhile (`previewing`), and puts the real document back when the preview ends.

import * as M from './model.js';
import { h } from './dlgkit.js';

export const MERGE_SHADE = '#DCEBFF';
const NAME_MAX = 100;
const hasControl = s => [...s].some(c => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127);

// The same rules as app/marks.py check_merge_name.
export function checkMergeName(name) {
  if (!name) return '필드 이름을 쓰세요.';
  if (name.length > NAME_MAX) return `필드 이름은 ${NAME_MAX}자까지입니다.`;
  if (hasControl(name)) return '필드 이름에 제어 문자를 쓸 수 없습니다.';
  if (name !== name.trim()) return '필드 이름 앞뒤에 빈칸을 둘 수 없습니다.';
  if (/[{}]/.test(name)) return '필드 이름에 { } 를 쓸 수 없습니다.';
  return null;
}

const isMerge = it => !('t' in it) && it.kind === 'fieldBegin' && it.fieldType === 'MAILMERGE';

// Every merge field of the document: {name, list, para, bi, ei, from, to}, in document order.
export function mergeFieldsOf(doc) {
  const out = [];
  for (const [list, info] of M.indexOf(doc).lists) {
    info.paragraphs.forEach((p, para) => {
      for (const s of M.fieldSpans(p)) if (isMerge(s.begin)) out.push({ name: s.begin.name || '', list, para, bi: s.bi, ei: s.ei, from: s.from, to: s.to, begin: s.begin });
    });
  }
  return out;
}

export const mergeNamesOf = doc => [...new Set(mergeFieldsOf(doc).map(f => f.name).filter(Boolean))];

// The document with every merge field showing `values[name]` (missing names show nothing).
export function previewDoc(doc, values) {
  const edits = [];
  for (const [list, info] of M.indexOf(doc).lists) {
    info.paragraphs.forEach((p, para) => {
      const spans = M.fieldSpans(p).filter(s => isMerge(s.begin)).sort((a, b) => b.bi - a.bi);
      if (!spans.length) return;
      const items = p.items.slice();
      let limit = Infinity;
      for (const s of spans) {
        if (s.ei > limit) continue; // inside a field that was replaced already
        const value = values[s.begin.name] ?? '';
        items.splice(s.bi + 1, s.ei - s.bi - 1, ...(value ? [{ t: value, cs: s.begin.cs }] : []));
        limit = s.bi;
      }
      edits.push([list, para, { ...p, items: M.mergeItems(items) }]);
    });
  }
  let out = doc;
  for (const [list, para, p] of edits) out = M.withPara(out, list, para, p);
  return out;
}

const methods = {
  mergeFieldAt(pos = this.sel.focus) {
    return this.fieldAround('MAILMERGE', pos);
  },

  // A new merge field at the caret: the field begin, the shaded placeholder `{{name}}` and the field end.
  insertMergeField(name) {
    const bad = checkMergeName(name);
    if (bad) return bad;
    if (this.previewing) return '미리 보기를 끝낸 뒤에 고치세요.';
    const { doc, pos } = this.withoutSelection();
    if (this.fieldAround('MAILMERGE', pos)) return '메일 머지 표시 안에는 다른 표시를 넣을 수 없습니다.';
    const cs = this.typingShape(doc, pos);
    const shaded = this.derive(doc.charShapes, cs, { shade: MERGE_SHADE });
    const tb = M.newTmp();
    const te = M.newTmp();
    const items = [
      { tmp: tb, c: `~${tb}`, cs, kind: 'fieldBegin', fieldType: 'MAILMERGE', name },
      { t: `{{${name}}}`, cs: shaded },
      { tmp: te, c: `~${te}`, cs, kind: 'fieldEnd', begin: tb },
    ];
    const r = M.insertChunks(doc, pos, [items]);
    this.commit(r.doc, { anchor: r.pos, focus: r.pos });
    return null;
  },

  // Rename the merge field around the caret (its placeholder text follows).
  editMergeField(name) {
    const bad = checkMergeName(name);
    if (bad) return bad;
    const f = this.mergeFieldAt();
    if (!f) return '메일 머지 표시 안에 커서를 놓으세요.';
    const p = M.paragraphsOf(this.doc, f.list)[f.para];
    const items = p.items.slice();
    const inner = items.slice(f.bi + 1, f.ei).find(it => 't' in it);
    const cs = inner?.cs ?? this.derive(this.doc.charShapes, f.begin.cs, { shade: MERGE_SHADE });
    items[f.bi] = { ...f.begin, name };
    items.splice(f.bi + 1, f.ei - f.bi - 1, { t: `{{${name}}}`, cs });
    const at = { list: f.list, para: f.para, off: f.from + name.length + 4 };
    this.commit(M.withPara(this.doc, f.list, f.para, { ...p, items: M.mergeItems(items) }), { anchor: at, focus: at });
    return null;
  },

  // Remove the merge field around the caret with its placeholder text.
  removeMergeField() {
    const f = this.mergeFieldAt();
    if (!f || this.previewing) return false;
    const p = M.paragraphsOf(this.doc, f.list)[f.para];
    const items = p.items.slice();
    items.splice(f.bi, f.ei - f.bi + 1);
    const at = { list: f.list, para: f.para, off: f.from - 1 };
    this.commit(M.withPara(this.doc, f.list, f.para, { ...p, items: M.mergeItems(items) }), { anchor: at, focus: at });
    return true;
  },

  mergeNames() {
    return mergeNamesOf(this.doc);
  },

  // ------------------------------------------------------------- preview --

  // Show record `index` of `source` ({fields, records}) in place of the merge fields. The document is read-only until
  // endMergePreview.
  startMergePreview(source, index = 0) {
    if (!source?.records?.length) return '미리 볼 레코드가 없습니다.';
    if (!this.previewing) {
      this.previewing = {
        dirty: this.doc !== this.saved,
        orig: { doc: this.doc, saved: this.saved, sel: this.sel, cellSel: this.cellSel, undoStack: this.undoStack,
          redoStack: this.redoStack, lastEdit: this.lastEdit, readOnly: this.readOnly },
        source, index: 0, base: this.doc,
      };
      this.readOnly = true;
    }
    this.previewing.source = source;
    return this.showMergeRecord(index);
  },

  showMergeRecord(index) {
    const pv = this.previewing;
    if (!pv) return null;
    const n = pv.source.records.length;
    pv.index = Math.max(0, Math.min(n - 1, index));
    const row = pv.source.records[pv.index];
    const values = Object.fromEntries(pv.source.fields.map((f, i) => [f, row[i] ?? '']));
    const doc = previewDoc(pv.base, values);
    M.stampLines(doc);
    this.doc = doc;
    this.saved = doc;
    this.cellSel = null;
    const here = this.sel.focus;
    const para = M.indexOf(doc).lists.get(here.list)?.paragraphs[here.para];
    const pos = para ? { ...here, off: Math.min(here.off, M.paraLen(para)) } : this.firstPos('s0', doc);
    this.sel = { anchor: pos, focus: pos };
    this.layout = null;
    this.update({ scroll: false });
    this.onPreview?.(this.previewing);
    return null;
  },

  stepMergePreview(delta) {
    if (this.previewing) this.showMergeRecord(this.previewing.index + delta);
  },

  endMergePreview({ restore = true } = {}) {
    const pv = this.previewing;
    if (!pv) return;
    this.previewing = null;
    this.readOnly = pv.orig.readOnly;
    if (restore) {
      Object.assign(this, { doc: pv.orig.doc, saved: pv.orig.saved, sel: pv.orig.sel, cellSel: pv.orig.cellSel,
        undoStack: pv.orig.undoStack, redoStack: pv.orig.redoStack, lastEdit: pv.orig.lastEdit });
      this.layout = null;
      this.update({ scroll: false });
    }
    this.onPreview?.(null);
  },

  // The entries the context menu adds for the caret.
  mergeContext() {
    const ui = this.mergeUi;
    if (!ui || !this.mergeFieldAt()) return [];
    return [{ id: 'merge-edit', label: '메일 머지 표시 고치기…', run: () => ui.field() },
      { id: 'merge-del', label: '메일 머지 표시 지우기', run: () => this.removeMergeField() }];
  },
};

export function installMerge(Editor) {
  const proto = Editor.prototype;
  Object.assign(proto, methods);
  const context = proto.marksContext;
  proto.marksContext = function () {
    return [...context.call(this), ...this.mergeContext()];
  };
}

// ----------------------------------------------------------------- commands --

const ICON_FIELD = '<path d="M3 5h14v10H3z M6 8c-1 0-1.5.5-1.5 1.5S5 11 4.5 11.5 5 13 6 13 M14 8c1 0 1.5.5 1.5 1.5S15 11 15.5 11.5 15 13 14 13 M8 10h4"/>';

export function defineMergeCommands(registry, app) {
  const { toast } = app;
  const say = r => { if (r) toast(r, 'error'); };
  const ui = ed => ed.mergeUi;
  registry.define([
    { id: 'merge.field', label: '메일 머지 표시', menuLabel: '메일 머지 표시 달기…', tip: '메일 머지 표시 달기: 자료의 필드 이름을 문서에 표시한다', noRibbon: true, icon: ICON_FIELD,
      run: ({ editor }) => ui(editor)?.field(), enabled: ctx => !ctx.editor.previewing && !ctx.editor.readOnly },
    { id: 'merge.fieldDel', label: '메일 머지 표시 지우기', noRibbon: true, icon: ICON_FIELD,
      run: ({ editor }) => editor.removeMergeField(), enabled: ctx => !ctx.editor.previewing && !!ctx.editor.mergeFieldAt() },
    { id: 'merge.make', label: '메일 머지 만들기', menuLabel: '메일 머지 만들기…', tip: '메일 머지 만들기: 자료의 레코드마다 문서를 만든다', noRibbon: true, icon: ICON_FIELD,
      run: ({ editor }) => ui(editor)?.make() },
    { id: 'merge.preview', label: '메일 머지 미리 보기', tip: '메일 머지 미리 보기: 레코드를 넘기며 필드 자리에 값을 보여 준다 (저장하지 않음)', noRibbon: true, icon: ICON_FIELD,
      run: ({ editor }) => (editor.previewing ? editor.endMergePreview() : say(ui(editor)?.preview())),
      checked: ctx => !!ctx.editor.previewing, keepFocus: true },
  ]);
  void app;
}

// ---------------------------------------------------------------------- UI --

const row = (label, ...controls) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);
const input = (id, value = '', attrs = {}) => h('input', { id, type: 'text', value, spellcheck: 'false', autocomplete: 'off', ...attrs });

const KIND_LABEL = { csv: 'CSV', tsv: 'TSV', text: '붙여 넣은 자료', document: '문서의 표' };
export const DATA_EXTS = ['.csv', '.tsv', '.txt', '.hwp', '.hwpx'];

export function setupMergeUi({ editor, registry, toast, $, call, getInfo, pickFile, pickFolder, show, confirmOpen }) {
  const src = { spec: null, data: null, label: '' }; // the data read: spec is what the server is sent again

  const api = (path, body) => call('POST', `/api/doc/${getInfo().id}/${path}`, body);
  const baseName = p => p.split('/').pop();

  async function readSource(spec) {
    const data = await api('merge/source', spec);
    src.spec = spec;
    src.data = data;
    src.label = spec.path ? baseName(spec.path) : KIND_LABEL.text;
    editor.mergeSource = data;
    return data;
  }

  // ------------------------------------------------------------ modal shell --
  function modal({ id, title, body, okLabel = '확인', ok, extra = [], wide = false }) {
    document.getElementById(id)?.remove();
    const err = h('div', { class: 'dlg-error', role: 'alert', id: `${id}-error` });
    const buttons = h('div', { class: 'buttons' });
    const dlg = h('dialog', { id, class: `fmt-dialog marks-dialog${wide ? ' wide' : ''}` });
    const form = h('form', { method: 'dialog' }, h('h2', { text: title }), body, err, buttons);
    let busy = false;
    const guard = fn => async () => {
      if (busy) return;
      busy = true;
      err.textContent = '';
      try { const msg = await fn(dlg); if (msg) err.textContent = msg; } catch (e) { err.textContent = e.message; } finally { busy = false; }
    };
    for (const [label, bid, handler] of extra) {
      const b = h('button', { type: 'button', id: `${id}-${bid}`, text: label });
      b.addEventListener('click', guard(handler));
      buttons.append(b);
    }
    const cancel = h('button', { type: 'button', id: `${id}-cancel`, text: ok ? '취소' : '닫기' });
    buttons.append(cancel);
    if (ok) buttons.append(h('button', { type: 'submit', id: `${id}-ok`, class: 'primary', text: okLabel }));
    dlg.append(form);
    document.body.append(dlg);
    form.addEventListener('submit', e => {
      e.preventDefault();
      if (ok) guard(async d => { const msg = await ok(d); if (msg === false) return null; if (!msg) d.close(); return msg; })();
    });
    cancel.addEventListener('click', () => dlg.close());
    dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
    dlg.showModal();
    return dlg;
  }

  const summary = data => `${src.label} · ${KIND_LABEL[data.kind] || ''}${data.encoding ? ` · ${data.encoding}` : ''} · 필드 ${data.fields.length}개 · 레코드 ${data.records.length}개`;

  // ------------------------------------------------------ merge field dialog --
  function field() {
    if (editor.previewing) { toast('미리 보기를 끝낸 뒤에 고치세요.', 'error'); return; }
    const cur = editor.mergeFieldAt();
    const name = input('mf-name', cur ? cur.begin.name || '' : '', { list: 'mf-names' });
    const names = h('datalist', { id: 'mf-names' });
    const list = h('select', { id: 'mf-list', size: '6', class: 'bm-list' });
    const note = h('div', { class: 'cm-info', id: 'mf-note' });
    const fill = () => {
      const fields = src.data?.fields || [];
      names.replaceChildren(...fields.map(f => h('option', { value: f })));
      list.replaceChildren(...fields.map(f => h('option', { value: f, text: f })));
      listRow.hidden = !fields.length;
      note.textContent = src.data ? summary(src.data) : '아직 자료를 읽지 않았습니다. 이름을 직접 쓰거나 자료 파일을 읽어 고르세요.';
    };
    const listRow = h('div', { class: 'row list' }, h('span', { class: 'lbl', text: '자료의 필드' }), list);
    list.addEventListener('change', () => { name.value = list.value; });
    list.addEventListener('dblclick', () => document.getElementById('merge-field-dialog-ok')?.click());
    const body = h('div', { class: 'grid' }, row('필드 이름', name, names), listRow, note);
    fill();
    modal({
      id: 'merge-field-dialog', title: cur ? '메일 머지 표시 고치기' : '메일 머지 표시 달기', okLabel: cur ? '고치기' : '달기', body,
      ok: () => (cur ? editor.editMergeField(name.value.trim()) : editor.insertMergeField(name.value.trim())),
      extra: [
        ['자료 파일 읽기…', 'load', async () => {
          const path = await pickFile({ title: '메일 머지 자료 고르기', exts: DATA_EXTS });
          if (!path) return null;
          await readSource({ path });
          fill();
          return null;
        }],
        ...(cur ? [['지우기', 'remove', d => { editor.removeMergeField(); d.close(); return null; }]] : []),
      ],
    });
    name.focus();
    name.select();
  }

  // -------------------------------------------------------------- make dialog --
  function make() {
    if (editor.previewing) editor.endMergePreview();
    const names = editor.mergeNames();
    const path = input('mg-path', src.spec?.path || '', { placeholder: '자료 파일 (CSV, TSV, 한글 문서의 표)' });
    const pick = h('button', { type: 'button', id: 'mg-pick', text: '고르기…' });
    const area = h('textarea', { id: 'mg-text', rows: '3', spellcheck: 'false', placeholder: '또는 여기에 붙여 넣기: 첫 줄은 필드 이름, 탭이나 쉼표로 나눔' });
    const useText = h('button', { type: 'button', id: 'mg-use-text', text: '붙여 넣은 자료 쓰기' });
    const info = h('div', { class: 'cm-info', id: 'mg-summary' });
    const warn = h('ul', { class: 'mg-warn', id: 'mg-warn' });
    const match = h('div', { class: 'cm-info', id: 'mg-match' });
    const modeDoc = h('input', { type: 'radio', name: 'mg-mode', id: 'mg-mode-doc', value: 'document', checked: true });
    const modeFiles = h('input', { type: 'radio', name: 'mg-mode', id: 'mg-mode-files', value: 'files' });
    const folder = input('mg-folder', '', { placeholder: '파일을 저장할 폴더' });
    const folderPick = h('button', { type: 'button', id: 'mg-folder-pick', text: '고르기…' });
    const nameField = h('select', { id: 'mg-name-field' });
    const format = h('select', { id: 'mg-format' });
    for (const [v, l] of [['', '틀 문서와 같게'], ['hwpx', 'HWPX (.hwpx)'], ['hwp', 'HWP 5.0 (.hwp)']]) format.append(h('option', { value: v, text: l }));
    const from = h('input', { id: 'mg-from', type: 'number', min: '1', value: '1', class: 'num' });
    const to = h('input', { id: 'mg-to', type: 'number', min: '1', value: '1', class: 'num' });
    const result = h('div', { class: 'cm-info', id: 'mg-result' });
    const filesRows = [row('저장할 폴더', folder, folderPick), row('파일 이름', nameField), row('파일 형식', format)];
    const sync = () => { for (const r of filesRows) r.hidden = !modeFiles.checked; };
    modeDoc.addEventListener('change', sync);
    modeFiles.addEventListener('change', sync);

    const refresh = () => {
      const data = src.data;
      if (!data) { info.textContent = '자료를 읽지 않았습니다.'; match.textContent = ''; warn.replaceChildren(); return; }
      info.textContent = summary(data);
      warn.replaceChildren(...data.warnings.map(w => h('li', { text: w })));
      nameField.replaceChildren(h('option', { value: '', text: '(번호로 이름 붙임)' }), ...data.fields.map(f => h('option', { value: f, text: f })));
      const missing = names.filter(n => !data.fields.includes(n));
      match.textContent = !names.length ? '이 문서에는 메일 머지 표시가 없습니다. 도구 > 메일 머지 > 메일 머지 표시 달기로 먼저 만드세요.'
        : missing.length ? `자료에 없는 필드: ${missing.join(', ')} (빈 값으로 채웁니다)` : `문서의 필드 ${names.length}개가 모두 자료에 있습니다.`;
      from.value = '1';
      to.value = String(Math.max(1, data.records.length));
      to.max = String(Math.max(1, data.records.length));
      from.max = to.max;
    };
    const load = async spec => {
      try { await readSource(spec); path.value = spec.path || path.value; } catch (e) { return e.message; }
      refresh();
      return null;
    };
    pick.addEventListener('click', async () => {
      const chosen = await pickFile({ title: '메일 머지 자료 고르기', exts: DATA_EXTS });
      if (!chosen) return;
      const msg = await load({ path: chosen });
      document.getElementById('merge-dialog-error').textContent = msg || '';
    });
    path.addEventListener('keydown', async e => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      const msg = await load({ path: path.value.trim() });
      document.getElementById('merge-dialog-error').textContent = msg || '';
    });
    useText.addEventListener('click', async () => {
      const msg = await load({ text: area.value });
      document.getElementById('merge-dialog-error').textContent = msg || '';
    });
    folderPick.addEventListener('click', async () => {
      const chosen = await pickFolder({ title: '파일을 저장할 폴더 고르기' });
      if (chosen) folder.value = chosen;
    });

    const body = h('div', { class: 'grid' },
      row('자료 파일', path, pick), row('붙여 넣기', area), h('div', { class: 'row' }, h('span', { class: 'lbl' }), useText),
      info, warn, match,
      h('div', { class: 'row' }, h('span', { class: 'lbl', text: '만들 곳' }),
        h('label', {}, modeDoc, ' 새 문서 하나 (레코드마다 쪽을 나눔)'), h('label', {}, modeFiles, ' 레코드마다 파일 하나')),
      ...filesRows,
      row('레코드 범위', from, h('span', { text: ' 부터 ' }), to, h('span', { text: ' 까지' })),
      result);
    refresh();
    sync();

    const request = () => {
      if (!src.data || !src.spec) return null;
      const lo = Number(from.value);
      const hi = Number(to.value);
      if (!Number.isInteger(lo) || !Number.isInteger(hi) || lo < 1 || hi < lo || hi > src.data.records.length) return null;
      return { source: src.spec, range: { from: lo, to: hi } };
    };

    modal({
      id: 'merge-dialog', title: '메일 머지 만들기', okLabel: '만들기', wide: true, body,
      extra: [['미리 보기', 'preview', d => {
        if (!src.data) return '먼저 자료를 읽으세요.';
        const r = request();
        if (!r) return '레코드 범위가 올바르지 않습니다.';
        d.close();
        return preview(r.range.from - 1);
      }]],
      ok: async d => {
        const r = request();
        if (!src.data) return '먼저 자료를 읽으세요.';
        if (!r) return '레코드 범위가 올바르지 않습니다.';
        if (!names.length) return '이 문서에는 메일 머지 표시가 없습니다.';
        const mode = modeFiles.checked ? 'files' : 'document';
        const body = { model: editor.serialize(), ...r, mode };
        if (mode === 'files') {
          if (!folder.value.trim()) return '파일을 저장할 폴더를 고르세요.';
          Object.assign(body, { folder: folder.value.trim(), nameField: nameField.value || undefined, format: format.value || undefined });
        } else if (!confirmOpen()) {
          return '취소했습니다.';
        }
        result.textContent = '만드는 중…';
        let res;
        try { res = await api('merge', body); } catch (e) { result.textContent = ''; return e.message; }
        const notes = res.warnings?.length ? ` 경고 ${res.warnings.length}건: ${res.warnings.slice(0, 3).join(' ')}` : '';
        if (mode === 'files') {
          result.textContent = `${res.count}개 파일을 ${res.folder}에 만들었습니다.${notes}`;
          toast(`${res.count}개 파일을 만들었습니다.${notes}`, res.warnings?.length ? 'error' : 'info');
          return false; // the dialog stays open: the files are listed in it, and more can be made
        }
        show(res);
        toast(`${res.count}건을 새 문서로 열었습니다.${notes}`, res.warnings?.length ? 'error' : 'info');
        return null;
      },
    });
  }

  // ----------------------------------------------------------------- preview --
  const bar = h('div', { id: 'merge-bar', hidden: true, role: 'status' });
  const barTitle = h('span', { class: 'mb-title', text: '메일 머지 미리 보기' });
  const prev = h('button', { type: 'button', id: 'mg-prev', text: '◂', title: '이전 레코드', 'aria-label': '이전 레코드' });
  const idx = h('input', { type: 'number', id: 'mg-index', min: '1', value: '1', class: 'num', 'aria-label': '레코드 번호' });
  const total = h('span', { id: 'mg-total', text: '/ 0' });
  const next = h('button', { type: 'button', id: 'mg-next', text: '▸', title: '다음 레코드', 'aria-label': '다음 레코드' });
  const label = h('span', { id: 'mg-label', class: 'mb-label' });
  const close = h('button', { type: 'button', id: 'mg-close', text: '미리 보기 끝' });
  bar.append(barTitle, prev, idx, total, next, label, close);
  editor.scroller.parentNode.insertBefore(bar, editor.scroller);
  for (const b of [prev, next, close]) b.addEventListener('mousedown', e => e.preventDefault());
  prev.addEventListener('click', () => editor.stepMergePreview(-1));
  next.addEventListener('click', () => editor.stepMergePreview(1));
  close.addEventListener('click', () => { editor.endMergePreview(); editor.focus(); });
  idx.addEventListener('change', () => editor.showMergeRecord(Number(idx.value) - 1));
  idx.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); editor.showMergeRecord(Number(idx.value) - 1); editor.focus(); } });
  window.addEventListener('keydown', e => {
    if (e.key === 'Escape' && editor.previewing && !document.querySelector('dialog[open]')) { editor.endMergePreview(); editor.focus(); }
  });
  editor.onPreview = pv => {
    bar.hidden = !pv;
    document.body.classList.toggle('merge-previewing', !!pv);
    if (!pv) return;
    const n = pv.source.records.length;
    idx.max = String(n);
    idx.value = String(pv.index + 1);
    total.textContent = `/ ${n}`;
    prev.disabled = pv.index <= 0;
    next.disabled = pv.index >= n - 1;
    const row = pv.source.records[pv.index];
    label.textContent = row.find(v => v) || '';
    registry.refresh();
  };

  // Start the preview with the data read before; without data the make dialog opens to read some.
  function preview(index = 0) {
    if (!src.data) { make(); return null; }
    const names = editor.mergeNames();
    if (!names.length) return '이 문서에는 메일 머지 표시가 없습니다.';
    const msg = editor.startMergePreview(src.data, index);
    const missing = names.filter(n => !src.data.fields.includes(n));
    if (!msg && missing.length) toast(`자료에 없는 필드: ${missing.join(', ')} (빈 값으로 보입니다)`, 'error');
    return msg;
  }

  editor.mergeUi = { field, make, preview };
  return { field, make, preview, source: () => src.data };
}
