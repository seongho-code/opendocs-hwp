// 서식 > 스타일 > 가져오기 / 내보내기 (the buttons of the 스타일 dialog, F6, do the same): styles of another HWPX / HWP file
// brought into this document, and styles of this document written into another file or into a new document.
//
// The server (app/styleio.py) matches the shapes a style points at with the document's own and appends the missing ones
// (and the numbering or bullet of a numbered style), exactly like 문서 끼워 넣기; this module puts the answer into the
// document in one undo step: the extended definition lists, the new style list, and, for a style that was replaced, the
// paragraphs that follow the style (the same rule as editing a style: a paragraph follows when its shape is still the
// old style's one).

import { h } from './dlgkit.js';
import { mapAllParas, restyle } from './styles.js';

const DEF_KEYS = ['charShapes', 'paraShapes', 'tabDefs', 'borderFills', 'numberings', 'bullets'];
const ICON = '<path d="M4 4h12v4H4z M4 12h12v4H4z M10 8v4 M8 10l2 2 2-2"/>';
const ACTION_LABEL = { add: '추가', replace: '바꿈', skip: '건너뜀' };

// The document with the answer of styles/import in it.
export function applyImport(editor, res) {
  const old = editor.doc.styles || [];
  let doc = { ...editor.doc };
  for (const k of DEF_KEYS) if (res.defs[k] !== undefined) doc[k] = res.defs[k];
  doc.styles = res.styles;
  for (const act of res.actions) {
    if (act.action !== 'replace' || act.type !== 'PARA') continue;
    const from = old.find(s => s.id === act.id);
    const to = res.styles.find(s => s.id === act.id);
    if (from && to) doc = mapAllParas(doc, p => (p.st === act.id ? restyle(p, from, to) : p));
  }
  editor.commit(doc, editor.sel);
}

export const summarize = actions => {
  const n = k => actions.filter(a => a.action === k).length;
  return `${n('add')}개 추가, ${n('replace')}개 바꿈, ${n('skip')}개 건너뜀`;
};

export function defineStyleIoCommands(registry, app) {
  void app;
  registry.define([
    { id: 'format.style.import', label: '스타일 가져오기', menuLabel: '가져오기…', noRibbon: true, icon: ICON,
      tip: '다른 문서(HWPX, HWP)의 스타일을 골라 이 문서로 가져옵니다', run: ({ editor }) => editor.styleIoUi?.openImport(),
      enabled: ctx => !ctx.editor.readOnly, keepFocus: true },
    { id: 'format.style.export', label: '스타일 내보내기', menuLabel: '내보내기…', noRibbon: true, icon: ICON,
      tip: '이 문서의 스타일을 다른 문서에 쓰거나 스타일만 담은 새 문서를 만듭니다', run: ({ editor }) => editor.styleIoUi?.openExport(), keepFocus: true },
  ]);
}

const row = (label, ...controls) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);
const kindLabel = type => (type === 'CHAR' ? '글자' : '문단');

export function setupStyleIoUi({ editor, toast, call, getInfo, show, pickFile }) {
  const api = (path, body) => call('POST', `/api/doc/${getInfo().id}/${path}`, body);
  const defsOf = () => Object.fromEntries([...DEF_KEYS, 'styles'].map(k => [k, editor.doc[k]]));
  const aliveNames = () => new Map((editor.doc.styles || []).filter(s => !s.deleted).map(s => [s.name, s]));

  // A dialog with a list of styles to tick. `entries`: [{id, name, type, para, char, next, heading}]
  function styleList(entries, taken, id) {
    const list = h('ul', { class: 'sio-list', id: `${id}-list` });
    const boxes = [];
    for (const e of entries) {
      const box = h('input', { type: 'checkbox', 'data-id': String(e.id), id: `${id}-box-${e.id}` });
      const same = taken?.get(e.name);
      const flag = same ? (same.type === e.type ? '같은 이름 있음' : '같은 이름 있음(종류가 달라 건너뜀)') : '';
      const li = h('li', {}, h('label', {}, box, h('span', { class: 'sn', text: e.name }), h('span', { class: 'sk', text: `${kindLabel(e.type)}${e.heading ? ` · ${e.heading}` : ''}` }),
        flag ? h('span', { class: 'sf', text: flag }) : '', h('span', { class: 'si', text: [e.para, e.char].filter(Boolean).join(' / ') })));
      list.append(li);
      boxes.push(box);
    }
    return { list, boxes, ids: () => boxes.filter(b => b.checked).map(b => Number(b.dataset.id)) };
  }

  function modal({ id, title, body, okLabel, ok, extra = [] }) {
    document.getElementById(id)?.remove();
    const err = h('div', { class: 'dlg-error', role: 'alert', id: `${id}-error` });
    const buttons = h('div', { class: 'buttons' });
    const dlg = h('dialog', { id, class: 'fmt-dialog marks-dialog wide' });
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
    const cancel = h('button', { type: 'button', id: `${id}-cancel`, text: '취소' });
    cancel.addEventListener('click', () => dlg.close());
    buttons.append(cancel, h('button', { type: 'submit', id: `${id}-ok`, class: 'primary', text: okLabel }));
    form.addEventListener('submit', e => {
      e.preventDefault();
      guard(async d => { const msg = await ok(d); if (!msg) d.close(); return msg; })();
    });
    dlg.append(form);
    document.body.append(dlg);
    dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
    dlg.showModal();
    return dlg;
  }

  const modeRows = (id, verb) => {
    const replace = h('input', { type: 'radio', name: `${id}-mode`, id: `${id}-replace`, value: 'replace', checked: true });
    const skip = h('input', { type: 'radio', name: `${id}-mode`, id: `${id}-skip`, value: 'skip' });
    return { replace, skip, row: h('div', { class: 'row' }, h('span', { class: 'lbl', text: '같은 이름의 스타일' }),
      h('label', {}, replace, ` ${verb}`), h('label', {}, skip, ' 건너뜀 (그대로 둠)')) };
  };

  // ---------------------------------------------------------------- import --
  function openImport(done) {
    const path = h('input', { id: 'sio-path', type: 'text', spellcheck: 'false', autocomplete: 'off', placeholder: '스타일을 가져올 문서 (HWPX, HWP)' });
    const pick = h('button', { type: 'button', id: 'sio-pick', text: '고르기…' });
    const holder = h('div', { class: 'sio-holder', id: 'sio-holder' });
    const info = h('div', { class: 'cm-info', id: 'sio-info', text: '문서를 고르면 스타일 목록이 나옵니다.' });
    const mode = modeRows('sio', '바꿈 (그 스타일을 쓰는 문단이 새 모양을 따름)');
    let loaded = null;   // {path, list}
    const load = async p => {
      const res = await api('styles/other', { path: p });
      const entries = res.styles;
      const taken = aliveNames();
      loaded = { path: p, ...styleList(entries, taken, 'sio') };
      holder.replaceChildren(loaded.list);
      info.textContent = `${res.name} (${res.format === 'hwp' ? 'HWP 5.0' : 'HWPX'}) · 스타일 ${entries.length}개 — 가져올 스타일에 표시하세요.`;
      return null;
    };
    pick.addEventListener('click', async () => {
      const chosen = await pickFile({ title: '스타일을 가져올 문서 고르기' });
      if (!chosen) return;
      path.value = chosen;
      try { await load(chosen); } catch (e) { document.getElementById('style-import-dialog-error').textContent = e.message; }
    });
    const marks = on => () => { for (const b of loaded?.boxes || []) b.checked = on; return null; };
    const body = h('div', { class: 'grid' }, row('문서', path, pick), info, holder, mode.row);
    modal({
      id: 'style-import-dialog', title: '스타일 가져오기', okLabel: '가져오기', body,
      extra: [['목록 읽기', 'load', async () => (path.value.trim() ? load(path.value.trim()) : '문서를 고르세요.')],
        ['모두 표시', 'all', marks(true)], ['모두 해제', 'none', marks(false)]],
      ok: async () => {
        if (!loaded) return '먼저 문서를 고르고 목록을 읽으세요.';
        const ids = loaded.ids();
        if (!ids.length) return '가져올 스타일에 표시하세요.';
        const res = await api('styles/import', { path: loaded.path, ids, mode: mode.skip.checked ? 'skip' : 'replace', defs: defsOf() });
        applyImport(editor, res);
        toast(`스타일을 가져왔습니다: ${summarize(res.actions)}`);
        done?.(res);
        return null;
      },
    });
    path.focus();
  }

  // ---------------------------------------------------------------- export --
  function openExport() {
    const entries = (editor.doc.styles || []).filter(s => !s.deleted).map(s => ({ id: s.id, name: s.name, type: s.type, para: '', char: '', heading: '' }));
    const chooser = styleList(entries, null, 'sx');
    const toFile = h('input', { type: 'radio', name: 'sx-to', id: 'sx-to-file', value: 'file', checked: true });
    const toNew = h('input', { type: 'radio', name: 'sx-to', id: 'sx-to-new', value: 'new' });
    const path = h('input', { id: 'sx-path', type: 'text', spellcheck: 'false', autocomplete: 'off', placeholder: '스타일을 쓸 문서 (이미 있는 HWPX, HWP)' });
    const pick = h('button', { type: 'button', id: 'sx-pick', text: '고르기…' });
    const mode = modeRows('sx', '바꿈');
    const sync = () => { fileRow.hidden = !toFile.checked; };
    toFile.addEventListener('change', sync);
    toNew.addEventListener('change', sync);
    const fileRow = row('쓸 문서', path, pick);
    pick.addEventListener('click', async () => {
      const chosen = await pickFile({ title: '스타일을 쓸 문서 고르기' });
      if (chosen) path.value = chosen;
    });
    const body = h('div', { class: 'grid' },
      h('div', { class: 'cm-info', text: '내보낼 스타일에 표시하세요. 모양(글자·문단 모양, 번호·글머리표)이 함께 갑니다.' }), chooser.list,
      h('div', { class: 'row' }, h('span', { class: 'lbl', text: '내보낼 곳' }),
        h('label', {}, toFile, ' 이미 있는 다른 문서에 쓰기 (확인한 뒤 바로 저장)'), h('label', {}, toNew, ' 이 스타일만 담은 새 문서 만들기')),
      fileRow, mode.row);
    modal({
      id: 'style-export-dialog', title: '스타일 내보내기', okLabel: '내보내기', body,
      extra: [['모두 표시', 'all', () => { chooser.boxes.forEach(b => { b.checked = true; }); return null; }],
        ['모두 해제', 'none', () => { chooser.boxes.forEach(b => { b.checked = false; }); return null; }]],
      ok: async () => {
        const ids = chooser.ids();
        if (!ids.length) return '내보낼 스타일에 표시하세요.';
        const m = mode.skip.checked ? 'skip' : 'replace';
        if (toNew.checked) {
          const res = await api('styles/export', { model: editor.serialize(), ids, mode: m });
          await show(res);
          toast(`스타일 ${res.actions.length}개를 담은 새 문서를 열었습니다.`);
          return null;
        }
        if (!path.value.trim()) return '스타일을 쓸 문서를 고르세요.';
        const plan = await api('styles/export', { model: editor.serialize(), ids, mode: m, path: path.value.trim() });
        if (!confirm(`${plan.name}에 스타일을 씁니다 (${summarize(plan.actions)}). 그 파일에 바로 저장하며 되돌릴 수 없습니다. 계속할까요?`)) return '취소했습니다.';
        const done = await api('styles/export', { model: editor.serialize(), ids, mode: m, path: path.value.trim(), confirm: true });
        toast(`${done.name}에 스타일을 썼습니다: ${summarize(done.actions)}`);
        return null;
      },
    });
  }

  editor.styleIoUi = { openImport, openExport };
  return editor.styleIoUi;
}

export { ACTION_LABEL };
