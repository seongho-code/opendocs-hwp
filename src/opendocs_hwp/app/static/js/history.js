// 파일 > 문서 이력 (also under 보안): the versions kept in the file (server: history.py). The list shows each version's number, date,
// author and description; a version's text can be read, opened as a new unsaved document or compared with the document as it is
// now (the 문서 비교 result); a new version is the document saved with a description; one version or all can be deleted.
//
// What is stored: versions saved here hold the whole document ([추정] 한글 ignores them, see docs/editor-notes.md); 한글's own
// 이력 항목 are listed with the metadata that can be read; old versions cannot be rebuilt (not published). Only the text of
// the HWPML document 한글 keeps with the history (historylastdoc.hml) can be read.

import { h } from './dlgkit.js';
import { formatDate } from './track.js';
import { userInfo } from './docfields.js';

const ICON = '<path d="M10 4a6 6 0 11-5.2 3 M4 3v4h4 M10 7v3.5l2.5 1.5"/>';

export function defineHistoryCommands(registry, app) {
  void app;
  registry.define([
    { id: 'file.history', label: '문서 이력', menuLabel: '문서 이력 관리…', noRibbon: true, icon: ICON,
      tip: '문서에 저장된 버전을 보고, 새 버전을 저장하고, 현재 문서와 비교합니다', run: ({ editor }) => editor.historyUi?.open(),
      enabled: ctx => !ctx.editor.previewing, keepFocus: true },
  ]);
}

export function defaultAuthor(editor) {
  return (userInfo().name || editor.trackAuthor || editor.doc?.meta?.author || '').trim() || '사용자';
}

export function setupHistoryUi({ editor, toast, call, getInfo, show, save, outline, confirmOpen }) {
  const api = (name, body = {}) => call('POST', `/api/doc/${getInfo().id}/history/${name}`, body);

  async function open() {
    document.getElementById('history-dialog')?.remove();
    const dlg = h('dialog', { id: 'history-dialog', class: 'fmt-dialog marks-dialog wide history-dialog' });
    const list = h('ul', { id: 'hist-list', class: 'hist-list' });
    list.style.cssText = 'list-style:none;padding:0;margin:6px 0;max-height:200px;overflow:auto;border:1px solid #8886;';
    const text = h('pre', { id: 'hist-text', class: 'hist-text', text: '' });
    text.style.cssText = 'max-height:180px;overflow:auto;white-space:pre-wrap;margin:6px 0;padding:4px;border:1px solid #8886;font-size:12px;';
    const note = h('div', { class: 'cm-info', id: 'hist-note' });
    const err = h('div', { class: 'dlg-error', role: 'alert', id: 'hist-error' });
    const desc = h('input', { id: 'hist-desc', type: 'text', maxlength: '2000', size: '36', placeholder: '이 버전의 설명', autocomplete: 'off' });
    const author = h('input', { id: 'hist-author', type: 'text', maxlength: '200', size: '12', value: defaultAuthor(editor), autocomplete: 'off' });
    const btn = (id, label, cls = '') => h('button', { type: 'button', id, text: label, class: cls });
    const saveBtn = btn('hist-save', '새 버전 저장', 'primary');
    const viewBtn = btn('hist-view', '내용 보기');
    const openBtn = btn('hist-open', '새 문서로 열기');
    const cmpBtn = btn('hist-compare', '현재 문서와 비교');
    const delBtn = btn('hist-delete', '삭제');
    const clearBtn = btn('hist-clear', '모두 지우기');
    const closeBtn = btn('hist-close', '닫기');
    let versions = [];
    let selected = null;
    let armed = null;
    const sel = () => versions.find(v => v.n === selected && v.kind === 'opendocs') || null;

    const sync = () => {
      const v = versions.find(x => x.n === selected);
      const mine = !!sel();
      for (const b of [viewBtn, openBtn, cmpBtn]) b.disabled = !mine;
      delBtn.disabled = !mine;
      clearBtn.disabled = versions.length === 0;
      delBtn.textContent = armed === 'delete' ? '정말 삭제' : '삭제';
      clearBtn.textContent = armed === 'clear' ? '정말 모두 지우기' : '모두 지우기';
      viewBtn.disabled = !v?.hasText;
      if (v && !mine && !v.hasText) text.textContent = '한글이 저장한 이력 항목입니다. 번호·날짜·작성자·설명만 읽을 수 있고, 본문은 복원할 수 없습니다.';
    };
    function draw() {
      list.textContent = '';
      if (!versions.length) list.append(h('li', { class: 'empty', text: '저장된 이력이 없습니다. [새 버전 저장]으로 지금 문서를 첫 버전으로 남기세요.' }));
      for (const v of versions) {
        const li = h('li', { class: `hist-item${v.n === selected ? ' on' : ''}`, tabindex: '0', 'data-n': String(v.n), 'data-kind': v.kind });
        li.style.cssText = 'display:grid;grid-template-columns:3em 11em 8em 1fr 6em;gap:6px;padding:3px 6px;cursor:pointer;' + (v.n === selected ? 'background:#3b82f633;' : '');
        li.append(h('span', { class: 'hn', text: v.kind === 'lastdoc' ? '-' : String(v.n) }), h('span', { class: 'hd', text: v.date ? formatDate(v.date) : '-' }),
          h('span', { class: 'ha', text: v.author || '-' }), h('span', { class: 'hs', text: v.desc || '(설명 없음)' }),
          h('span', { class: 'hk', text: v.kind === 'opendocs' ? '이 편집기' : v.readable ? '한글' : '한글(읽을 수 없음)' }));
        li.dataset.kind = v.kind;
        const pick = () => { selected = v.n; armed = null; draw(); view(); };
        li.addEventListener('click', pick);
        li.addEventListener('keydown', e => { if (e.key === 'Enter') pick(); });
        list.append(li);
      }
      sync();
    }
    async function refresh(res) {
      const r = res || await api('list');
      versions = r.versions;
      if (r.note) note.textContent = r.note;
      if (!versions.some(v => v.n === selected)) selected = null;
      text.textContent = '';
      draw();
    }
    async function view() {
      err.textContent = '';
      const v = versions.find(x => x.n === selected);
      if (!v?.hasText) { sync(); return; }
      try {
        const r = await api('text', v.kind === 'opendocs' ? { n: selected } : { n: selected, kind: v.kind });
        text.textContent = r.text || '(본문이 비어 있습니다)';
      } catch (ex) { err.textContent = ex.message; }
    }
    const guarded = fn => async () => {
      err.textContent = '';
      try { await fn(); } catch (ex) { err.textContent = ex.message; }
    };

    saveBtn.addEventListener('click', guarded(async () => {
      if (!desc.value.trim()) { err.textContent = '버전의 설명을 쓰세요.'; return; }
      if (!author.value.trim()) { err.textContent = '작성자를 쓰세요.'; return; }
      const info = getInfo();
      if (!info.path) { err.textContent = '저장하지 않은 문서입니다. 먼저 저장한 뒤 버전을 남기세요.'; return; }
      saveBtn.disabled = true;
      const res = await save(null, { version: { description: desc.value.trim(), author: author.value.trim() } });
      saveBtn.disabled = false;
      if (res && res.history) { desc.value = ''; selected = Math.max(...res.history.filter(v => v.kind === 'opendocs').map(v => v.n)); await refresh({ versions: res.history }); await view(); }
    }));
    viewBtn.addEventListener('click', guarded(view));
    openBtn.addEventListener('click', guarded(async () => {
      if (!sel()) return;
      if (!confirmOpen()) { err.textContent = '취소했습니다.'; return; }
      const res = await api('open', { n: selected });
      dlg.close();
      await show(res);
      toast(`버전 ${selected}을(를) 새 문서로 열었습니다.`);
    }));
    cmpBtn.addEventListener('click', guarded(async () => {
      if (!sel()) return;
      if (!confirmOpen()) { err.textContent = '취소했습니다.'; return; }
      cmpBtn.disabled = true;
      note.textContent = '비교하는 중…';
      try {
        const res = await api('compare', { n: selected, model: editor.serialize(), author: author.value.trim() || defaultAuthor(editor), newer: 'current' });
        dlg.close();
        await show(res);
        outline?.showTab('changes');
        const s = res.compare.summary;
        toast(`버전과 지금 문서의 차이: 변경 내용 ${s.changes}건, 서식 변경 ${s.formats}건`);
      } finally { cmpBtn.disabled = false; }
    }));
    delBtn.addEventListener('click', guarded(async () => {
      if (!sel()) return;
      if (armed !== 'delete') { armed = 'delete'; sync(); return; }
      armed = null;
      const r = await api('delete', { n: selected });
      selected = null;
      await refresh(r);
      toast('버전을 지웠습니다.');
    }));
    clearBtn.addEventListener('click', guarded(async () => {
      if (armed !== 'clear') { armed = 'clear'; sync(); return; }
      armed = null;
      const r = await api('clear');
      await refresh(r);
      toast('이력을 모두 지웠습니다.');
    }));
    closeBtn.addEventListener('click', () => dlg.close());
    dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
    dlg.append(h('form', { method: 'dialog' }, h('h2', { text: '문서 이력 관리' }),
      h('div', { class: 'cm-info', text: `${getInfo()?.name || ''}` }),
      h('div', { class: 'row' }, h('label', {}, '설명 ', desc), h('label', {}, ' 작성자 ', author), saveBtn),
      list, text, note, err,
      h('div', { class: 'buttons' }, viewBtn, openBtn, cmpBtn, delBtn, clearBtn, closeBtn)));
    dlg.querySelector('form').addEventListener('submit', e => e.preventDefault());
    document.body.append(dlg);
    dlg.showModal();
    desc.focus();
    try { await refresh(); } catch (ex) { err.textContent = ex.message; }
    return dlg;
  }

  editor.historyUi = { open };
  return editor.historyUi;
}
