// Embedded OLE objects (입력 > OLE 개체): inserting a file as an object, saving the embedded file and replacing it.
//
// An embedded object is an item of `kind: 'ole'` without `chart` and `video`, with `embed: {name, type, size}` when a
// file can be taken out of it (see app/oleobj.py). `src` names both its picture and its data, so 바꾸기 only changes
// `src` (with `embed` and `className`) and undo brings the old file back. Laid out, selected, moved and sized like a
// picture. The file is uploaded first (POST /api/doc/<id>/object) and never opened or run by the page.

import * as M from './model.js';
import { caretRect } from './layout.js';
import { h, retireWithClose } from './dlgkit.js';

export const MAX_BYTES = 20 * 1024 * 1024; // the limit of every upload

const mb = n => `${(n / 1048576).toFixed(1)} MB`;
const checkFile = file => (!file ? '파일을 고르세요.' : !file.size ? '빈 파일입니다.'
  : file.size > MAX_BYTES ? `파일이 ${mb(file.size)}입니다. ${mb(MAX_BYTES)}까지만 넣을 수 있습니다.` : '');

// The dialog of 넣기 and 바꾸기: one file (and, when inserting, 글자처럼 취급). `done(info, inline)` puts it in.
function openDialog(editor, { title, ok: okLabel, inline: askInline, done }) {
  document.getElementById('ole-dialog')?.remove();
  const file = h('input', { type: 'file', id: 'ole-file' });
  const inline = h('input', { type: 'checkbox', id: 'ole-inline', checked: true });
  const err = h('div', { class: 'dlg-error', id: 'ole-error', role: 'alert' });
  const note = h('p', { class: 'video-note', id: 'ole-note',
    text: `엑셀·워드·파워포인트 문서는 그 형식의 개체로, 다른 파일은 파일 개체로 ${mb(MAX_BYTES)}까지 문서 안에 그대로 담깁니다. 실행 파일과 스크립트는 넣지 않습니다.` });
  const row = (label, ...controls) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);
  const dlg = h('dialog', { id: 'ole-dialog', class: 'fmt-dialog' });
  const ok = h('button', { type: 'submit', id: 'ole-dialog-ok', class: 'primary', text: okLabel });
  const form = h('form', { method: 'dialog' }, h('h2', { text: title }),
    h('div', { class: 'grid' }, row('파일', file),
      ...(askInline ? [row('', h('label', { class: 'inline' }, inline, ' 글자처럼 취급'))] : [])),
    note, err,
    h('div', { class: 'buttons' }, h('button', { type: 'button', id: 'ole-dialog-cancel', text: '취소' }), ok));
  dlg.append(form);
  document.body.append(dlg);
  let busy = false;
  form.addEventListener('submit', async ev => {
    ev.preventDefault();
    if (busy) return;
    const f = file.files?.[0];
    err.textContent = checkFile(f);
    if (err.textContent) return;
    busy = true;
    ok.disabled = true;
    try {
      const info = await editor.uploadObject(f);
      if (!dlg.open) return; // cancelled meanwhile
      done(info, inline.checked);
      dlg.close();
      if (info.warning) editor.toast?.(info.warning, 'warn');
    } catch (e) {
      err.textContent = e.message;
      busy = false;
      ok.disabled = false;
    }
  });
  dlg.querySelector('#ole-dialog-cancel').addEventListener('click', () => dlg.close());
  retireWithClose(dlg, editor);
  dlg.showModal();
  file.focus();
  return dlg;
}

const embedOf = info => ({ name: info.name, type: info.type, size: info.size });

const methods = {
  // {item, list, para, off, index} when the selection is one object that holds a file.
  selectedEmbedded() {
    const sel = this.selectedObject?.();
    return sel && sel.item.kind === 'ole' && sel.item.embed && !sel.item.chart && !sel.item.video ? sel : null;
  },

  // Insert an uploaded object at the caret (replacing the selection), at its natural size but no wider than the column.
  insertObject(info, { inline = true } = {}) {
    const { doc, pos } = this.withoutSelection();
    const box = this.sel.focus.list === pos.list ? caretRect(this.layout, this.strip(this.sel.focus)) : null;
    const maxW = box ? Math.max(box.rec.cx1 - box.rec.cx0, 1000) : 42520;
    const k = Math.min(1, maxW / info.width, 60000 / info.height);
    const tmp = M.newTmp();
    const item = {
      tmp, c: `~${tmp}`, cs: this.typingShape(doc, pos), kind: 'ole', inline,
      width: Math.max(1, Math.round(info.width * k)), height: Math.max(1, Math.round(info.height * k)), zOrder: this.nextZ(doc),
      outMargin: [0, 0, 0, 0], className: info.className, src: info.id, embed: embedOf(info),
      pos: { vertRelTo: 'PARA', vertAlign: 'TOP', horzRelTo: 'COLUMN', horzAlign: 'LEFT', vertOffset: 0, horzOffset: 0,
        flowWithText: true, textWrap: 'TOP_AND_BOTTOM', textFlow: 'BOTH_SIDES' },
    };
    const r = M.insertChunks(doc, pos, [[item]]);
    const start = { list: pos.list, para: pos.para, off: pos.off };
    this.commit(r.doc, { anchor: start, focus: { ...start, off: start.off + 1 } });
    return item;
  },

  openObjectFileDialog() {
    if (this.readOnly) return null;
    return openDialog(this, { title: 'OLE 개체 넣기', ok: '넣기', inline: true,
      done: (info, inline) => this.insertObject(info, { inline }) });
  },

  // 바꾸기: the selected object gets another file (and picture); its size and place stay.
  openReplaceObjectDialog() {
    if (this.readOnly) return null;
    const sel = this.selectedEmbedded();
    if (!sel) return null;
    const ctrl = sel.item.c;
    return openDialog(this, { title: '개체 파일 바꾸기', ok: '바꾸기', inline: false,
      done: info => {
        const at = M.indexOf(this.doc).ctrls.get(ctrl);
        if (!at) throw new Error('개체가 없어졌습니다.');
        const p = M.paragraphsOf(this.doc, at.list)[at.para];
        const items = p.items.slice();
        items[at.item] = { ...items[at.item], src: info.id, embed: embedOf(info), className: info.className };
        this.commit(M.withPara(this.doc, at.list, at.para, { ...p, items }), this.sel);
      } });
  },

  // 포함된 파일 저장: the file inside the object, as a download. The page never opens it.
  async saveEmbeddedFile() {
    const sel = this.selectedEmbedded();
    if (!sel) return;
    if (this.noCopy) { this.toast?.('복사가 제한된 문서라 포함된 파일을 저장할 수 없습니다.', 'error'); return; }
    try {
      const blob = await this.fetchObjectFile(sel.item.src);
      const a = h('a', { href: URL.createObjectURL(blob), download: sel.item.embed.name, id: 'ole-download' });
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 30000);
    } catch (e) {
      this.toast?.(`파일을 저장하지 못했습니다. ${e.message}`, 'error');
    }
  },
};

export function installObjectFiles(Editor) {
  Object.assign(Editor.prototype, methods);
}
