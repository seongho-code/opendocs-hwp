// 덧말 넣기 (ruby text, Ctrl+N, T) and 글자 겹치기 (compose characters) in the editor: the dialogs, inserting a new one
// at the caret or over the selected text, editing and removing a known one.
//
// The items are inline objects (app/textobj.py): `{tmp, c: "~tmp", cs, kind: 'dutmal', inline: true, dutmal: {main, sub,
// pos, align, ratio, option, style}}` and `{..., kind: 'compose', compose: {text, frame, spread, size, prs}}`. Layout and
// drawing are in textobj-draw.js. Selecting works like it does for equations: a click selects the one-character range,
// double click or Enter opens the dialog.

import * as M from './model.js';
import { flatten, textWidth } from './layout.js';
import { h, row, select, number, open as openDialog } from './dlgkit.js';
import { fontStyle, textFill } from './render.js';
import { dutmalLayout, composeLayout, renderTextObj, hasTextObj, FRAME_LABELS, POS_LABELS, ALIGN_LABELS } from './textobj-draw.js';
import { mapItem } from './marks.js';

const NONE = 4294967295;
const TEXT_MAX = 200;
const COMPOSE_MAX = 10;
const PX = 96 / 7200;
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = s => String(s).replace(/[&<>"']/g, c => ESC[c]);
const r1 = v => Math.round(v * 10) / 10;
const hasControl = s => [...s].some(c => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127);

export const TEXTOBJ_KINDS = ['dutmal', 'compose'];

// The same rules the server applies (app/textobj.py).
export function checkDutmal(d) {
  for (const [k, what] of [['main', '본말'], ['sub', '덧말']]) {
    if (!d[k]) return `${what}을(를) 쓰세요.`;
    if (d[k].length > TEXT_MAX) return `${what}은(는) ${TEXT_MAX}자까지입니다.`;
    if (hasControl(d[k])) return `${what}에 제어 문자를 쓸 수 없습니다.`;
  }
  if (!Number.isInteger(d.ratio) || d.ratio < 0 || d.ratio > 200) return '덧말 크기 비율은 0~200% 사이의 정수입니다.';
  return null;
}

export function checkCompose(c) {
  if (!c.text) return '겹칠 글자를 쓰세요.';
  if ([...c.text].length > COMPOSE_MAX) return `겹칠 글자는 ${COMPOSE_MAX}자까지입니다.`;
  if (hasControl(c.text)) return '겹칠 글자에 제어 문자를 쓸 수 없습니다.';
  if (!Number.isInteger(c.size) || c.size < -9 || c.size > 9) return '안쪽 글자 크기는 -9~9 사이의 정수입니다.';
  return null;
}

// SVG markup (own viewBox) of a 덧말 / 글자 겹치기 with the character shape `cs`, for the previews.
export function previewSvg(editor, kind, fields, cs) {
  const it = { kind, cs, [kind]: fields };
  const O = (kind === 'dutmal' ? dutmalLayout : composeLayout)(it, editor.env, textWidth);
  const pad = O.tx.S * 0.2;
  const W = O.w + 2 * pad;
  const H = O.h + 2 * pad;
  const e = { x: pad, y: pad, w: O.w, h: O.h, item: it, tx: O.tx };
  const zoom = Math.min(2.2, 420 / (W * PX), 130 / (H * PX));
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${Math.round(W)} ${Math.round(H)}" width="${Math.round(W * PX * zoom)}" ` +
    `height="${Math.round(H * PX * zoom)}">${renderTextObj(e, editor.env, { esc, r1, fontStyle, textFill })}</svg>`;
}

const methods = {
  // {item, list, para, off, index} when the selection is exactly one 덧말 / 글자 겹치기 (of `kind`, or either).
  selectedTextObj(kind = null, sel = this.sel, doc = this.doc) {
    if (M.collapsed(sel)) return null;
    const [s, e] = M.orderedSel(sel);
    if (s.list !== e.list || s.para !== e.para || e.off - s.off !== 1) return null;
    const hit = M.itemAt(M.paraAt(doc, s), s.off);
    if (!hit || hit.start !== s.off || !TEXTOBJ_KINDS.includes(hit.it.kind) || (kind && hit.it.kind !== kind)) return null;
    return { item: hit.it, list: s.list, para: s.para, off: s.off, index: hit.index };
  },

  textObjAt(clientX, clientY) {
    const s = this.scale();
    for (let i = 0; i < this.pageEls.length; i++) {
      const r = this.pageEls[i].getBoundingClientRect();
      if (clientX < r.left || clientX > r.right || clientY < r.top || clientY > r.bottom) continue;
      const x = (clientX - r.left) / s;
      const y = (clientY - r.top) / s;
      let found = null;
      for (const e of flatten(this.layout.pages[i], this.env)) {
        if (e.k === 'object' && hasTextObj(e.item) && e.item.c && x >= e.x && x <= e.x + e.w && y >= e.y && y <= e.y + e.h) found = e;
      }
      return found ? found.item : null;
    }
    return null;
  },

  textObjRect(ctrl) {
    for (let i = 0; i < this.layout.pages.length; i++) {
      for (const e of flatten(this.layout.pages[i], this.env)) {
        if (e.k === 'object' && hasTextObj(e.item) && e.item.c === ctrl) return { pageIndex: i, x: e.x, y: e.y, w: e.w, h: e.h };
      }
    }
    return null;
  },

  // The plain text of the selection when it is text within one paragraph, else ''.
  selectedPlainText() {
    if (M.collapsed(this.sel)) return '';
    const [s, e] = M.orderedSel(this.sel);
    if (s.list !== e.list || s.para !== e.para) return '';
    const mid = M.sliceItems(M.paraAt(this.doc, s).items, s.off, e.off);
    return mid.every(it => 't' in it) ? mid.map(it => it.t).join('') : '';
  },

  // The kind's fields of the known item `ctrl`, changed (one undo step); the cached lines of its paragraph are dropped.
  setTextObj(ctrl, kind, fields) {
    const at = M.indexOf(this.doc).ctrls.get(ctrl);
    if (!at) return false;
    const p = M.paragraphsOf(this.doc, at.list)[at.para];
    const items = p.items.slice();
    const old = items[at.item];
    if (old.kind !== kind) return false;
    items[at.item] = { ...old, [kind]: { ...old[kind], ...fields } };
    this.commit(M.withPara(this.doc, at.list, at.para, { ...p, items, lines: null }), this.sel);
    return true;
  },

  // A new 덧말 / 글자 겹치기 at the caret (replacing the selection); it ends up selected.
  insertTextObj(kind, fields) {
    const { doc, pos } = this.withoutSelection();
    const cs = this.typingShape(doc, pos);
    const tmp = M.newTmp();
    const body = kind === 'compose' ? { ...fields, prs: [cs, ...Array(COMPOSE_MAX - 1).fill(NONE)] } : fields;
    const item = { tmp, c: `~${tmp}`, cs, kind, inline: true, [kind]: body };
    const r = M.insertChunks(doc, pos, [[item]]);
    const start = { list: pos.list, para: pos.para, off: pos.off };
    this.commit(r.doc, { anchor: start, focus: { ...start, off: start.off + 1 } });
    return item;
  },

  // Take the 덧말 / 글자 겹치기 away; its main text stays as plain text.
  removeTextObj(ctrl) {
    const loc = M.indexOf(this.doc).ctrls.get(ctrl);
    if (!loc) return false;
    const old = M.paragraphsOf(this.doc, loc.list)[loc.para].items[loc.item];
    const text = (old.kind === 'dutmal' ? old.dutmal?.main : old.compose?.text) || '';
    const r = mapItem(this.doc, ctrl, it => (text ? { t: text, cs: it.cs } : null));
    const pos = { list: r.list, para: r.para, off: r.off + text.length };
    this.commit(r.doc, { anchor: pos, focus: pos });
    return true;
  },

  openDutmalDialog() {
    return openDutmalDialog(this, this.selectedTextObj('dutmal')?.item || null);
  },

  openComposeDialog() {
    return openComposeDialog(this, this.selectedTextObj('compose')?.item || null);
  },

  textObjContext() {
    const out = [];
    const cur = this.selectedTextObj();
    if (cur) {
      const dutmal = cur.item.kind === 'dutmal';
      out.push({ id: 'textobj-edit', label: dutmal ? '덧말 고치기…' : '글자 겹치기 고치기…', run: () => (dutmal ? this.openDutmalDialog() : this.openComposeDialog()) });
      out.push({ id: 'textobj-del', label: dutmal ? '덧말 지우기' : '글자 겹치기 지우기', run: () => this.removeTextObj(cur.item.c) });
    } else if (this.selectedPlainText()) {
      out.push({ id: 'dutmal-new', label: '덧말 넣기…', run: () => this.openDutmalDialog() });
      out.push({ id: 'compose-new', label: '글자 겹치기…', run: () => this.openComposeDialog() });
    }
    return out;
  },
};

function previewBox(id) {
  return h('div', { id, class: 'textobj-preview', 'aria-label': '미리 보기' });
}

function removeButton(label, onClick) {
  const b = h('button', { type: 'button', class: 'textobj-remove', text: label });
  b.addEventListener('click', onClick);
  return b;
}

export function openDutmalDialog(editor, item) {
  const cur = item?.dutmal || null;
  const text = cur ? '' : editor.selectedPlainText();
  const cs = item?.cs ?? editor.typingShape(editor.doc, editor.sel.focus);
  const main = h('input', { id: 'dm-main', type: 'text', value: cur?.main ?? text.replace(/\s+/g, ' ').slice(0, TEXT_MAX), spellcheck: 'false', autocomplete: 'off' });
  const sub = h('input', { id: 'dm-sub', type: 'text', value: cur?.sub ?? '', spellcheck: 'false', autocomplete: 'off' });
  const pos = select('dm-pos', POS_LABELS, cur?.pos ?? 'TOP');
  const align = select('dm-align', ALIGN_LABELS, cur?.align ?? 'CENTER');
  const ratio = number('dm-ratio', cur?.ratio ?? 50, { min: 0, max: 200 });
  const preview = previewBox('dm-preview');
  const read = () => ({ main: main.value, sub: sub.value, pos: pos.value, align: align.value, ratio: Number(ratio.value),
    option: cur?.option ?? 0, style: cur?.style ?? 0 });
  const update = () => {
    const d = read();
    try { preview.innerHTML = d.main && d.sub ? previewSvg(editor, 'dutmal', d, cs) : ''; } catch (err) { preview.textContent = ''; }
  };
  const extra = h('div', { class: 'textobj-extra' }, preview,
    h('div', { class: 'info', text: '덧말 크기 비율 0은 기본(50%)입니다.' }));
  const dlg = openDialog(editor, {
    id: 'dutmal-dialog', title: cur ? '덧말 고치기' : '덧말 넣기', okLabel: cur ? '고치기' : '넣기', extra,
    rows: [row('본말', main), row('덧말', sub), row('덧말 위치', pos), row('정렬', align), row('덧말 크기 비율 (%)', ratio)],
    onApply: () => {
      const d = read();
      const bad = checkDutmal(d);
      if (bad) return bad;
      if (item) editor.setTextObj(item.c, 'dutmal', d);
      else editor.insertTextObj('dutmal', d);
      return null;
    },
  });
  if (item) {
    dlg.querySelector('.buttons').prepend(removeButton('지우기', () => { editor.removeTextObj(item.c); dlg.close(); }));
  }
  for (const el of [main, sub, pos, align, ratio]) el.addEventListener('input', update);
  update();
  (cur || !text ? main : sub).focus();
  return dlg;
}

export function openComposeDialog(editor, item) {
  const cur = item?.compose || null;
  const text = cur ? '' : editor.selectedPlainText();
  const cs = item?.cs ?? editor.typingShape(editor.doc, editor.sel.focus);
  const chars = h('input', { id: 'cp-text', type: 'text', value: cur?.text ?? [...text].slice(0, COMPOSE_MAX).join(''), spellcheck: 'false', autocomplete: 'off' });
  const frame = select('cp-frame', FRAME_LABELS, cur?.frame ?? 'SHAPE_CIRCLE');
  const spread = select('cp-spread', [['0', '겹침 (같은 자리에 겹쳐 씀)'], ['1', '펼침 (나란히 씀)']], cur?.spread ? '1' : '0');
  const size = number('cp-size', cur?.size ?? -3, { min: -9, max: 9 });
  const preview = previewBox('cp-preview');
  const read = () => ({ text: chars.value, frame: frame.value, spread: spread.value === '1', size: Number(size.value) });
  const update = () => {
    const c = read();
    try { preview.innerHTML = c.text ? previewSvg(editor, 'compose', c, cs) : ''; } catch (err) { preview.textContent = ''; }
  };
  const extra = h('div', { class: 'textobj-extra' }, preview,
    h('div', { class: 'info', text: `겹칠 글자는 ${COMPOSE_MAX}자까지, 안쪽 글자 크기는 한글이 저장하는 단계 값입니다 (기본 -3).` }));
  const dlg = openDialog(editor, {
    id: 'compose-dialog', title: cur ? '글자 겹치기 고치기' : '글자 겹치기', okLabel: cur ? '고치기' : '넣기', extra,
    rows: [row('겹칠 글자', chars), row('겹치기 종류', frame), row('글자 배열', spread), row('안쪽 글자 크기', size)],
    onApply: () => {
      const c = read();
      const bad = checkCompose(c);
      if (bad) return bad;
      if (item) editor.setTextObj(item.c, 'compose', c);
      else editor.insertTextObj('compose', c);
      return null;
    },
  });
  if (item) {
    dlg.querySelector('.buttons').prepend(removeButton('지우기', () => { editor.removeTextObj(item.c); dlg.close(); }));
  }
  for (const el of [chars, frame, spread, size]) el.addEventListener('input', update);
  update();
  chars.focus();
  return dlg;
}

export function installTextObj(Editor) {
  const proto = Editor.prototype;
  Object.assign(proto, methods);

  const mouse = proto.pictureMouseDown;
  proto.pictureMouseDown = function (e) {
    if (!this.tool && !e.shiftKey) {
      const item = this.textObjAt(e.clientX, e.clientY);
      if (item) {
        this.selectPicture(item.c);
        if (e.detail >= 2) (item.kind === 'dutmal' ? this.openDutmalDialog() : this.openComposeDialog());
        return true;
      }
    }
    return mouse.call(this, e);
  };

  const objectKey = proto.objectKey;
  proto.objectKey = function (e) {
    const cur = this.selectedTextObj();
    if (cur && e.key === 'Enter' && !e.shiftKey && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      if (cur.item.kind === 'dutmal') this.openDutmalDialog(); else this.openComposeDialog();
      return true;
    }
    return objectKey.call(this, e);
  };

  // Ctrl+N, T (한글's 덧말 넣기), after the chord that marks.js starts with Ctrl+N
  const marksKey = proto.marksKey;
  proto.marksKey = function (e) {
    const chord = this.markChord && Date.now() - this.markChord.time < 2000 ? this.markChord.key : null;
    if (chord === 'N' && e.code === 'KeyT' && !e.altKey && !e.metaKey && !e.shiftKey && !e.ctrlKey) {
      this.markChord = null;
      this.noteChord = 0; // the footnote chord (Ctrl+N, N) must not stay armed
      e.preventDefault();
      this.openDutmalDialog();
      return true;
    }
    return marksKey.call(this, e);
  };

  const handles = proto.pictureHandles;
  proto.pictureHandles = function (i) {
    let s = handles.call(this, i);
    const sel = this.selectedTextObj();
    const rect = sel?.item.c && this.textObjRect(sel.item.c);
    if (rect && rect.pageIndex === i) s += `<rect class="pic-frame" x="${rect.x}" y="${rect.y}" width="${rect.w}" height="${rect.h}"/>`;
    return s;
  };

  const props = proto.openObjectDialog;
  proto.openObjectDialog = function () {
    const cur = this.selectedTextObj();
    if (cur) { if (cur.item.kind === 'dutmal') this.openDutmalDialog(); else this.openComposeDialog(); return true; }
    return props.call(this);
  };

  const context = proto.marksContext;
  proto.marksContext = function () {
    return [...context.call(this), ...this.textObjContext()];
  };
}
