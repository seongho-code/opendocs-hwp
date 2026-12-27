// 검토 > 문서 비교: another HWPX / HWP file compared with this document, the differences shown as tracked changes in a new
// unsaved document (the server does the comparison, app/compare.py), and the 변경 내용 list of the side pane: every
// tracked change of the document (click to go there) and, for a comparison result, the formatting changes the file
// format cannot track (글자·문단 모양, 표 크기 ...).

import * as M from './model.js';
import * as T from './trackmodel.js';
import { h } from './dlgkit.js';
import { formatDate } from './track.js';

const ICON = '<path d="M3 4h6v12H3z M11 4h6v12h-6z M5 7h2 M5 10h2 M13 7h2 M13 10h2"/>';
const KIND = { Insert: '삽입', Delete: '삭제' };
const FORMAT_KIND = { char: '글자 모양', para: '문단 모양', style: '스타일', table: '표', object: '개체' };
const EXCERPT = 48;

// The place `at` = {sec, path: [para, k, list, para, ...]} of the server (k counts the controls of a paragraph) as a
// position {list, para} of this document, or null.
export function resolveAt(doc, at) {
  if (!at || !Array.isArray(at.path) || !doc.sections[at.sec]) return null;
  let paras = doc.sections[at.sec].paragraphs;
  let list = `s${at.sec}`;
  const path = at.path;
  for (let i = 0; ; i += 3) {
    const p = paras[path[i]];
    if (!p) return null;
    if (i === path.length - 1) return { list, para: path[i] };
    const it = p.items.filter(x => !('t' in x))[path[i + 1]];
    const l = it?.lists?.[path[i + 2]];
    if (!l) return null;
    list = `${it.c}:${path[i + 2]}`;
    paras = l.paragraphs;
  }
}

// Every tracked change of the document: [{tc, type, author, date, text, objects, at: {list, para, off}}] in the order
// of the places they are first found.
export function changeEntries(doc) {
  const out = new Map();
  for (const [list, info] of M.indexOf(doc).lists) {
    info.paragraphs.forEach((p, para) => {
      if (!T.hasMarks(p)) return;
      const states = T.itemStates(p);
      let off = 0;
      p.items.forEach((it, i) => {
        const n = M.itemLen(it);
        const here = () => ({ list, para, off });
        if (T.isMark(it)) {
          if (!out.has(it.tc)) out.set(it.tc, { tc: it.tc, text: '', objects: [], at: here() });
        } else if ('t' in it || T.TRACKED_CONTROLS.has(it.kind)) {
          for (const tc of new Set([...states[i].ins, ...states[i].del])) {
            let e = out.get(tc);
            if (!e) { e = { tc, text: '', objects: [], at: here() }; out.set(tc, e); }
            if ('t' in it) { if (e.text.length < EXCERPT) e.text += it.t; } else e.objects.push(it.kind);
          }
        }
        off += n;
      });
      const end = T.paraMarkState(p);
      for (const tc of [...end.ins, ...end.del]) {
        const e = out.get(tc);
        if (e) e.breaks = true;
      }
    });
  }
  const label = { table: '표', picture: '그림', shape: '도형', equation: '수식', ole: 'OLE 개체', form: '양식 개체', dutmal: '덧말', compose: '글자 겹침', footnote: '각주', endnote: '미주' };
  return [...out.values()].map(e => {
    const c = T.changeOf(doc, e.tc);
    const shown = e.text.replace(/[\t\n\u0000-\u001f]+/g, ' ').trim();
    const text = (shown ? shown.slice(0, EXCERPT) + (e.text.length > EXCERPT ? '…' : '') : '') +
      (e.objects.length ? `${shown ? ' ' : ''}[${[...new Set(e.objects)].map(k => label[k] || k).join(', ')}]` : '');
    return { ...e, text: text || (e.breaks ? '(문단 나눔)' : '(내용 없음)'), type: c?.type || 'Insert', author: c?.authorName || '?', date: c?.date || '', color: c?.color };
  });
}

// Fill `list` (a <ul>) with the changes of the editor's document and the formatting changes of a comparison.
export function buildChanges(editor, list) {
  list.textContent = '';
  const doc = editor.doc;
  const entries = changeEntries(doc);
  const formats = (editor.compareInfo?.formats || []).map(f => ({ ...f, pos: resolveAt(doc, f.at) }));
  const go = (at, off = 0) => {
    if (!at) return;
    const p = M.paragraphsOf(doc, at.list)[at.para];
    if (!p) return;
    editor.setSel({ list: at.list, para: at.para, off: Math.min(off ?? at.off ?? 0, M.paraLen(p)) });
    editor.focus();
  };
  const ins = entries.filter(e => e.type === 'Insert').length;
  const del = entries.length - ins;
  const info = editor.compareInfo;
  list.append(h('li', { class: 'chg-sum', id: 'chg-sum', text: `삽입 ${ins} · 삭제 ${del} · 서식 변경 ${formats.length}` + (info ? ` (${info.old} ↔ ${info.new})` : '') }));
  if (!entries.length) list.append(h('li', { class: 'empty', text: '이 문서에는 변경 내용(변경 추적)이 없습니다.' }));
  for (const e of entries) {
    const li = h('li', { class: `chg ${e.type === 'Insert' ? 'ins' : 'del'}`, tabindex: '0', 'data-tc': String(e.tc),
      title: `${e.author} · ${KIND[e.type] || e.type} · ${formatDate(e.date)}` });
    li.append(h('span', { class: 'ck', text: KIND[e.type] || e.type }), h('span', { class: 'ot', text: e.text }), h('span', { class: 'op', text: e.author }));
    if (e.color) li.style.borderLeft = `3px solid ${e.color}`;
    li.addEventListener('click', () => go(e.at));
    li.addEventListener('keydown', ev => { if (ev.key === 'Enter') go(e.at); });
    list.append(li);
  }
  if (formats.length) {
    list.append(h('li', { class: 'chg-head', text: `서식 변경 (${formats.length}${info?.summary?.formatsCut ? '+' : ''})` }));
    formats.forEach((f, k) => {
      const li = h('li', { class: 'chg fmt', tabindex: '0', 'data-fmt': String(k), title: f.desc });
      li.append(h('span', { class: 'ck', text: FORMAT_KIND[f.kind] || f.kind }), h('span', { class: 'ot', text: f.desc }));
      if (!f.pos) li.classList.add('nopos');
      li.addEventListener('click', () => go(f.pos, f.off));
      li.addEventListener('keydown', ev => { if (ev.key === 'Enter') go(f.pos, f.off); });
      list.append(li);
    });
  }
  for (const w of info?.warnings || []) list.append(h('li', { class: 'chg-warn', text: w }));
}

// ----------------------------------------------------------------- commands --

export function defineCompareCommands(registry, app) {
  void app;
  registry.define([
    { id: 'review.compare', label: '문서 비교', menuLabel: '문서 비교…', noRibbon: true, icon: ICON,
      tip: '다른 문서와 비교해 달라진 곳을 변경 추적으로 보여 주는 새 문서를 만듭니다',
      run: ({ editor }) => editor.compareUi?.open(), enabled: ctx => !ctx.editor.previewing, keepFocus: true },
    { id: 'review.changes', label: '변경 내용 목록', menuLabel: '변경 내용 목록', noRibbon: true, icon: ICON,
      tip: '변경 내용과 서식 변경의 목록을 옆 창에 보입니다', run: ({ editor }) => editor.compareUi?.showList(), keepFocus: true },
  ]);
}

// ---------------------------------------------------------------------- UI --

const row = (label, ...controls) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);

export function setupCompareUi({ editor, toast, call, getInfo, pickFile, show, confirmOpen, outline }) {
  function open() {
    document.getElementById('compare-dialog')?.remove();
    const path = h('input', { id: 'cmp-path', type: 'text', spellcheck: 'false', autocomplete: 'off', placeholder: '비교할 문서 (HWPX, HWP)' });
    const pick = h('button', { type: 'button', id: 'cmp-pick', text: '고르기…' });
    const other = h('input', { type: 'radio', name: 'cmp-newer', id: 'cmp-newer-other', value: 'other', checked: true });
    const current = h('input', { type: 'radio', name: 'cmp-newer', id: 'cmp-newer-current', value: 'current' });
    const author = h('input', { id: 'cmp-author', type: 'text', maxlength: '60', spellcheck: 'false', autocomplete: 'off', value: editor.trackAuthor || '문서 비교' });
    const note = h('div', { class: 'cm-info', id: 'cmp-note',
      text: '결과는 저장하지 않은 새 문서입니다. 두 문서는 바뀌지 않습니다. 새 문서의 글이 본문이 되고 이전 문서의 글은 삭제로 표시됩니다.' });
    const err = h('div', { class: 'dlg-error', role: 'alert', id: 'cmp-error' });
    const dlg = h('dialog', { id: 'compare-dialog', class: 'fmt-dialog marks-dialog wide' });
    const buttons = h('div', { class: 'buttons' });
    const cancel = h('button', { type: 'button', id: 'cmp-cancel', text: '취소' });
    const ok = h('button', { type: 'submit', id: 'cmp-ok', class: 'primary', text: '비교' });
    buttons.append(cancel, ok);
    dlg.append(h('form', { method: 'dialog' }, h('h2', { text: '문서 비교' }),
      h('div', { class: 'grid' }, row('비교할 문서', path, pick),
        h('div', { class: 'row' }, h('span', { class: 'lbl', text: '어느 쪽이 새 문서인가' }),
          h('label', {}, other, ' 고른 문서가 새 문서 (지금 문서가 이전)'), h('label', {}, current, ' 지금 문서가 새 문서 (고른 문서가 이전)')),
        row('작성자', author), note),
      err, buttons));
    document.body.append(dlg);
    let busy = false;
    pick.addEventListener('click', async () => {
      const chosen = await pickFile({ title: '비교할 문서 고르기' });
      if (chosen) path.value = chosen;
    });
    cancel.addEventListener('click', () => dlg.close());
    dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
    dlg.querySelector('form').addEventListener('submit', async e => {
      e.preventDefault();
      if (busy) return;
      err.textContent = '';
      if (!path.value.trim()) { err.textContent = '비교할 문서를 고르세요.'; return; }
      if (!author.value.trim()) { err.textContent = '작성자 이름을 쓰세요.'; return; }
      if (!confirmOpen()) { err.textContent = '취소했습니다.'; return; }
      busy = true;
      ok.disabled = true;
      note.textContent = '비교하는 중…';
      try {
        const res = await call('POST', `/api/doc/${getInfo().id}/compare`, {
          model: editor.serialize(), path: path.value.trim(), author: author.value.trim(), newer: current.checked ? 'current' : 'other',
        });
        dlg.close();
        await show(res);
        outline.showTab('changes');
        const s = res.compare.summary;
        toast(`변경 내용 ${s.changes}건, 서식 변경 ${s.formats}건을 새 문서로 열었습니다.`);
      } catch (ex) {
        err.textContent = ex.message;
        note.textContent = '';
      } finally {
        busy = false;
        ok.disabled = false;
      }
    });
    dlg.showModal();
    path.focus();
  }

  const showList = () => { outline.showTab('changes'); };
  editor.compareUi = { open, showList };
  return editor.compareUi;
}
