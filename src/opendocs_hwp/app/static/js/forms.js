// 양식 개체 (form objects): check box, radio button, push button, edit box, combo box, list box and scroll bar.
//
// A form item is an inline object item with `kind: 'form'` and `form: 'check' | 'radio' | 'button' | 'edit' | 'combo' |
// 'list' | 'scroll'` plus the fields documented in app/forms.py (name, caption, value, ...). This module draws them
// (`renderForm`, called by render.js), reacts to clicks (toggle a check box, select a radio button of a group, type into
// an edit box, pick from a combo or list box, move a scroll bar; each one undo step), edits their properties in the
// 양식 개체 속성 dialog and inserts new ones (입력 → 양식 개체). New objects follow the new-control protocol.

import * as M from './model.js';
import { flatten, MM } from './layout.js';
import { fontStack, fontWeight } from './fonts.js';
import { h, row, number, select, open as openDialog } from './dlgkit.js';

const r1 = v => Math.round(v * 10) / 10;
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ESC[c]);

export const KINDS = [
  ['check', '선택 상자', 'CheckBox', 9921, 1984, '선택 상자'],
  ['radio', '라디오 단추', 'RadioButton', 8504, 1984, '라디오 단추'],
  ['button', '명령 단추', 'PushButton', 7087, 1984, '명령 단추'],
  ['edit', '입력 상자', 'Edit', 7087, 1984, ''],
  ['combo', '콤보 상자', 'ComboBox', 9921, 1984, ''],
  ['list', '목록 상자', 'ListBox', 9921, 4960, ''],
  ['scroll', '스크롤 막대', 'ScrollBar', 7087, 1984, ''],
];
const NEW = { check: ['#FFFFFF', 0], radio: ['#FFFFFF', 0], button: ['#F0F0F0', 4], edit: ['#FFFFFF', 5],
  combo: ['#F0F0F0', 5], list: ['#FFFFFF', 5], scroll: ['#F0F0F0', 0] };
const VALUE_LABEL = { UNCHECKED: '선택 안 됨', CHECKED: '선택됨', INDETERMINATE: '불확정' };

// ------------------------------------------------------------------ drawing --

// [관찰] borderType 4 (push button) is raised, 5 (edit, combo, list) sunken; 0 draws no frame. [추정] 1-3 are flat lines.
function frame(x, y, w, hh, type, line) {
  const t = 20;
  if (type === 4) {
    return `<path d="M${r1(x)} ${r1(y + hh)}V${r1(y)}H${r1(x + w)}" fill="none" stroke="#fff" stroke-width="${t}"/>` +
      `<path d="M${r1(x + w)} ${r1(y)}V${r1(y + hh)}H${r1(x)}" fill="none" stroke="#404040" stroke-width="${t}"/>` +
      `<rect x="${r1(x + t)}" y="${r1(y + t)}" width="${r1(w - 2 * t)}" height="${r1(hh - 2 * t)}" fill="none" stroke="#a0a0a0" stroke-width="${t / 2}"/>`;
  }
  if (type === 5) {
    return `<path d="M${r1(x)} ${r1(y + hh)}V${r1(y)}H${r1(x + w)}" fill="none" stroke="#808080" stroke-width="${t}"/>` +
      `<path d="M${r1(x + w)} ${r1(y)}V${r1(y + hh)}H${r1(x)}" fill="none" stroke="#fff" stroke-width="${t}"/>` +
      `<rect x="${r1(x + t)}" y="${r1(y + t)}" width="${r1(w - 2 * t)}" height="${r1(hh - 2 * t)}" fill="none" stroke="#404040" stroke-width="${t / 2}"/>`;
  }
  return `<rect x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(hh)}" fill="none" stroke="${line}" stroke-width="${t}"/>`;
}

function textAt(shape, x, y, str, { color, anchor = 'start', size = shape.size } = {}) {
  if (!str) return '';
  const face = shape.faces?.[0] || '';
  let style = `font-family:${esc(fontStack(face))};font-size:${r1(size)}px`;
  const wt = fontWeight(face, shape.bold);
  if (wt) style += `;font-weight:${wt}`;
  if (shape.italic) style += ';font-style:italic';
  return `<text x="${r1(x)}" y="${r1(y)}" text-anchor="${anchor}" style="${style}" fill="${color}">${esc(str)}</text>`;
}

// The selected entry of a combo or list box: its display text.
function shownText(it) {
  const items = it.items || [];
  const hit = items.find(i => i.value === it.selected);
  return hit ? hit.text : (it.selected || '');
}

export function renderForm(e, env) {
  const it = e.item;
  const { x, y, w, h: hh } = e;
  const shape = env.cs(it.charShape ?? it.cs) || env.cs(it.cs);
  const on = it.enabled !== false;
  const fore = on ? (it.foreColor || '#000000') : '#8a8a8a';
  const back = it.backColor || '#FFFFFF';
  const base = y + hh / 2 + shape.size * 0.33; // baseline of one centred line
  const line = '#404040';
  let s = '';
  const bg = (opaque = true) => (opaque ? `<rect x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(hh)}" fill="${back}"/>` : '');
  const clip = inner => `<svg x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(hh)}" overflow="hidden" viewBox="${r1(x)} ${r1(y)} ${r1(w)} ${r1(hh)}">${inner}</svg>`;
  switch (it.form) {
    case 'check':
    case 'radio': {
      s += bg(it.backStyle !== 'TRANSPARENT');
      const side = Math.min(hh * 0.62, shape.size * 0.95);
      const bx = x + side * 0.35;
      const by = y + (hh - side) / 2;
      const cx = bx + side / 2;
      const cy = by + side / 2;
      if (it.form === 'check') {
        s += `<rect x="${r1(bx)}" y="${r1(by)}" width="${r1(side)}" height="${r1(side)}" fill="#fff" stroke="${line}" stroke-width="20"/>`;
        if (it.value === 'CHECKED') {
          s += `<path d="M${r1(bx + side * 0.2)} ${r1(by + side * 0.52)}L${r1(bx + side * 0.42)} ${r1(by + side * 0.76)}L${r1(bx + side * 0.82)} ${r1(by + side * 0.22)}" fill="none" stroke="${fore}" stroke-width="${r1(side * 0.14)}" stroke-linecap="round" stroke-linejoin="round"/>`;
        } else if (it.value === 'INDETERMINATE') {
          s += `<rect x="${r1(bx + side * 0.25)}" y="${r1(by + side * 0.25)}" width="${r1(side * 0.5)}" height="${r1(side * 0.5)}" fill="#a0a0a0"/>`;
        }
      } else {
        s += `<circle cx="${r1(cx)}" cy="${r1(cy)}" r="${r1(side / 2)}" fill="#fff" stroke="${line}" stroke-width="20"/>`;
        if (it.value === 'CHECKED') s += `<circle cx="${r1(cx)}" cy="${r1(cy)}" r="${r1(side * 0.22)}" fill="${fore}"/>`;
      }
      s += clip(textAt(shape, bx + side + shape.size * 0.35, base, it.caption, { color: fore }));
      if (it.drawFrame && it.borderType) s += frame(x, y, w, hh, it.borderType, line);
      break;
    }
    case 'button': {
      s += bg(it.backStyle !== 'TRANSPARENT');
      s += frame(x, y, w, hh, it.drawFrame === false ? 0 : (it.borderType || 4), line);
      s += clip(textAt(shape, x + w / 2, base, it.caption, { color: fore, anchor: 'middle' }));
      break;
    }
    case 'edit': {
      s += bg();
      const pad = shape.size * 0.3;
      const lines = it.multiLine ? String(it.text || '').split(/\r?\n/) : [String(it.text || '').split(/\r?\n/)[0]];
      const ax = it.align === 'RIGHT' ? x + w - pad : it.align === 'CENTER' ? x + w / 2 : x + pad;
      const anchor = it.align === 'RIGHT' ? 'end' : it.align === 'CENTER' ? 'middle' : 'start';
      let t = '';
      lines.forEach((ln, k) => { t += textAt(shape, ax, it.multiLine ? y + pad + shape.size * (0.9 + 1.2 * k) : base, ln, { color: fore, anchor }); });
      s += clip(t);
      if (it.drawFrame !== false) s += frame(x, y, w, hh, it.borderType || 5, line);
      break;
    }
    case 'combo': {
      s += bg();
      const bw = Math.min(hh * 0.9, w / 3);
      s += clip(textAt(shape, x + shape.size * 0.3, base, shownText(it), { color: fore }));
      const bx = x + w - bw - 20;
      s += `<rect x="${r1(bx)}" y="${r1(y + 20)}" width="${r1(bw)}" height="${r1(hh - 40)}" fill="#e0e0e0"/>` + frame(bx, y + 20, bw, hh - 40, 4, line);
      const tx = bx + bw / 2;
      const ty = y + hh / 2;
      s += `<path d="M${r1(tx - bw * 0.22)} ${r1(ty - hh * 0.07)}H${r1(tx + bw * 0.22)}L${r1(tx)} ${r1(ty + hh * 0.13)}z" fill="${on ? '#202020' : '#8a8a8a'}"/>`;
      if (it.drawFrame !== false) s += frame(x, y, w, hh, it.borderType || 5, line);
      break;
    }
    case 'list': {
      s += bg();
      const rowH = shape.size * 1.3;
      let t = '';
      (it.items || []).forEach((i, k) => {
        const ty = y + 30 + rowH * k;
        if (ty > y + hh) return;
        const sel = i.value === it.selected && it.selected !== '';
        if (sel) t += `<rect x="${r1(x + 20)}" y="${r1(ty)}" width="${r1(w - 40)}" height="${r1(rowH)}" fill="#0a64c8"/>`;
        t += textAt(shape, x + shape.size * 0.3, ty + rowH * 0.78, i.text, { color: sel ? '#fff' : fore });
      });
      s += clip(t);
      if (it.drawFrame !== false) s += frame(x, y, w, hh, it.borderType || 5, line);
      break;
    }
    case 'scroll': {
      const vertical = it.scrollType === 'VERTICAL';
      const span = Math.max((it.max ?? 100) - (it.min ?? 0), 1);
      const frac = Math.min(Math.max(((it.value ?? 0) - (it.min ?? 0)) / span, 0), 1);
      s += `<rect x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(hh)}" fill="#ececec"/>`;
      const bs = vertical ? w : hh;
      const len = (vertical ? hh : w) - 2 * bs;
      const thumb = Math.max(bs, len * 0.2);
      const pos = bs + (len - thumb) * frac;
      const arrow = (cx, cy, dir) => {
        const a = bs * 0.2;
        const d = dir === 'l' ? `M${r1(cx + a)} ${r1(cy - a)}L${r1(cx - a)} ${r1(cy)}L${r1(cx + a)} ${r1(cy + a)}z`
          : dir === 'r' ? `M${r1(cx - a)} ${r1(cy - a)}L${r1(cx + a)} ${r1(cy)}L${r1(cx - a)} ${r1(cy + a)}z`
            : dir === 'u' ? `M${r1(cx - a)} ${r1(cy + a)}L${r1(cx)} ${r1(cy - a)}L${r1(cx + a)} ${r1(cy + a)}z`
              : `M${r1(cx - a)} ${r1(cy - a)}L${r1(cx)} ${r1(cy + a)}L${r1(cx + a)} ${r1(cy - a)}z`;
        return `<path d="${d}" fill="#303030"/>`;
      };
      if (vertical) {
        s += `<rect x="${r1(x)}" y="${r1(y + pos)}" width="${r1(w)}" height="${r1(thumb)}" fill="#f0f0f0"/>` + frame(x, y + pos, w, thumb, 4, line);
        s += frame(x, y, w, bs, 4, line) + arrow(x + w / 2, y + bs / 2, 'u');
        s += frame(x, y + hh - bs, w, bs, 4, line) + arrow(x + w / 2, y + hh - bs / 2, 'd');
      } else {
        s += `<rect x="${r1(x + pos)}" y="${r1(y)}" width="${r1(thumb)}" height="${r1(hh)}" fill="#f0f0f0"/>` + frame(x + pos, y, thumb, hh, 4, line);
        s += frame(x, y, bs, hh, 4, line) + arrow(x + bs / 2, y + hh / 2, 'l');
        s += frame(x + w - bs, y, bs, hh, 4, line) + arrow(x + w - bs / 2, y + hh / 2, 'r');
      }
      break;
    }
    default: break;
  }
  return `<g class="form-object" data-form="${esc(it.form)}">${s}</g>`;
}

// ------------------------------------------------------------------ editor --

// Radios of the same group (radioGroupName, else groupName); an unnamed radio is alone.
function groupOf(it) {
  return it.radioGroupName || it.groupName || '';
}

const methods = {
  // Every form item of the document: [{item, at}].
  allForms(doc = this.doc) {
    const out = [];
    for (const [c, at] of M.indexOf(doc).ctrls) {
      const it = M.paragraphsOf(doc, at.list)[at.para].items[at.item];
      if (it && it.kind === 'form') out.push({ item: it, at, c });
    }
    return out;
  },

  // {item, rect: {pageIndex, x, y, w, h}} of the form object under a client point.
  formAt(clientX, clientY) {
    const s = this.scale();
    for (let i = 0; i < this.pageEls.length; i++) {
      const r = this.pageEls[i].getBoundingClientRect();
      if (clientX < r.left || clientX > r.right || clientY < r.top || clientY > r.bottom) continue;
      const x = (clientX - r.left) / s;
      const y = (clientY - r.top) / s;
      let found = null;
      for (const e of flatten(this.layout.pages[i], this.env)) {
        if (e.k === 'object' && e.item?.kind === 'form' && e.item.c && x >= e.x && x <= e.x + e.w && y >= e.y && y <= e.y + e.h) found = e;
      }
      return found ? { item: found.item, rect: { pageIndex: i, x: found.x, y: found.y, w: found.w, h: found.h }, px: x, py: y } : null;
    }
    return null;
  },

  formRect(ctrl) {
    for (let i = 0; i < this.layout.pages.length; i++) {
      for (const e of flatten(this.layout.pages[i], this.env)) {
        if (e.k === 'object' && e.item?.kind === 'form' && e.item.c === ctrl) return { pageIndex: i, x: e.x, y: e.y, w: e.w, h: e.h };
      }
    }
    return null;
  },

  // {item, ...} when the selection is exactly one form object.
  selectedForm(sel = this.sel, doc = this.doc) {
    if (M.collapsed(sel)) return null;
    const [s, e] = M.orderedSel(sel);
    if (s.list !== e.list || s.para !== e.para || e.off - s.off !== 1) return null;
    const hit = M.itemAt(M.paraAt(doc, s), s.off);
    if (!hit || hit.it.kind !== 'form' || hit.start !== s.off) return null;
    return { item: hit.it, list: s.list, para: s.para, off: s.off, index: hit.index };
  },

  // Change fields of form objects, one undo step: patches is [[ctrl, {fields}], ...]. The cached line layouts of the
  // paragraphs are dropped when a size changes.
  setForms(patches) {
    let doc = this.doc;
    for (const [ctrl, patch] of patches) {
      const at = M.indexOf(doc).ctrls.get(ctrl);
      if (!at) continue;
      const p = M.paragraphsOf(doc, at.list)[at.para];
      const items = p.items.slice();
      const old = items[at.item];
      const resized = ('width' in patch && patch.width !== old.width) || ('height' in patch && patch.height !== old.height);
      items[at.item] = { ...old, ...patch };
      doc = M.withPara(doc, at.list, at.para, { ...p, items, ...(resized ? { lines: null } : {}) });
    }
    if (doc === this.doc) return false;
    this.commit(doc, this.sel);
    return true;
  },

  setForm(ctrl, patch) {
    return this.setForms([[ctrl, patch]]);
  },

  // What a click does to a check box, radio button, list box or scroll bar (an edit or combo box opens an editor).
  clickForm(hit, e) {
    const it = hit.item;
    if (it.enabled === false) return;
    if (it.form === 'button' && this.doc.script !== undefined) this.notify?.('명령 단추의 매크로는 실행하지 않습니다(도구 > 문서 스크립트).');
    if (it.form === 'check') {
      const next = it.value === 'CHECKED' ? (it.triState ? 'INDETERMINATE' : 'UNCHECKED') : it.value === 'INDETERMINATE' ? 'UNCHECKED' : 'CHECKED';
      this.setForm(it.c, { value: next });
    } else if (it.form === 'radio') {
      if (it.value === 'CHECKED') return;
      const group = groupOf(it);
      const patches = [[it.c, { value: 'CHECKED' }]];
      if (group) {
        for (const f of this.allForms()) {
          if (f.item.c !== it.c && f.item.form === 'radio' && groupOf(f.item) === group && f.item.value === 'CHECKED') patches.push([f.item.c, { value: 'UNCHECKED' }]);
        }
      }
      this.setForms(patches);
    } else if (it.form === 'edit') {
      if (!it.readOnly) this.openFormEditor(it, hit.rect, e);
    } else if (it.form === 'combo') {
      this.openFormCombo(it, hit.rect);
    } else if (it.form === 'list') {
      const shape = this.env.cs(it.charShape ?? it.cs) || this.env.cs(it.cs);
      const k = Math.floor((hit.py - hit.rect.y - 30) / (shape.size * 1.3));
      const entry = (it.items || [])[k];
      if (entry && entry.value !== it.selected) this.setForm(it.c, { selected: entry.value });
    } else if (it.form === 'scroll') {
      const vertical = it.scrollType === 'VERTICAL';
      const span = (it.max ?? 100) - (it.min ?? 0);
      const bs = vertical ? hit.rect.w : hit.rect.h;
      const len = (vertical ? hit.rect.h : hit.rect.w) - 2 * bs;
      const at = (vertical ? hit.py - hit.rect.y : hit.px - hit.rect.x) - bs;
      if (len > 0 && at >= 0 && at <= len) this.setForm(it.c, { value: Math.round((it.min ?? 0) + span * at / len) });
      else if (at < 0 && (it.value ?? 0) > (it.min ?? 0)) this.setForm(it.c, { value: it.value - 1 });
      else if (at > len && (it.value ?? 0) < (it.max ?? 100)) this.setForm(it.c, { value: it.value + 1 });
    }
  },

  // The client rectangle of a rect in page units.
  formClientRect(rect) {
    const r = this.pageEls[rect.pageIndex].getBoundingClientRect();
    const s = this.scale();
    return { left: r.left + rect.x * s, top: r.top + rect.y * s, width: rect.w * s, height: rect.h * s };
  },

  closeFormPopup() {
    document.getElementById('form-popup')?.remove();
    this.formPopupKey = null;
  },

  // An input over an edit box; Enter (or leaving the box) writes the text as one undo step, Esc drops it.
  openFormEditor(it, rect) {
    this.closeFormPopup();
    const c = this.formClientRect(rect);
    const input = it.multiLine ? h('textarea', { id: 'form-popup', class: 'form-popup' }) : h('input', { id: 'form-popup', class: 'form-popup', type: 'text' });
    input.value = it.text || '';
    Object.assign(input.style, { position: 'fixed', left: `${c.left}px`, top: `${c.top}px`, width: `${c.width}px`, height: `${c.height}px`, zIndex: 50 });
    let done = false;
    const finish = save => {
      if (done) return;
      done = true;
      const v = input.value;
      input.remove();
      if (save && v !== (it.text || '')) this.setForm(it.c, { text: v });
      this.focus();
    };
    input.addEventListener('keydown', ev => {
      ev.stopPropagation();
      if (ev.key === 'Escape') { ev.preventDefault(); finish(false); }
      else if (ev.key === 'Enter' && (!it.multiLine || ev.ctrlKey)) { ev.preventDefault(); finish(true); }
    });
    input.addEventListener('blur', () => finish(true));
    document.body.append(input);
    input.focus();
    input.select();
  },

  // The drop-down list of a combo box under it.
  openFormCombo(it, rect) {
    this.closeFormPopup();
    const c = this.formClientRect(rect);
    const box = h('div', { id: 'form-popup', class: 'form-popup form-combo', role: 'listbox' });
    Object.assign(box.style, { position: 'fixed', left: `${c.left}px`, top: `${c.top + c.height}px`, minWidth: `${c.width}px`, zIndex: 50 });
    const items = it.items || [];
    if (!items.length) box.append(h('div', { class: 'form-opt empty', text: '(항목 없음)' }));
    items.forEach(i => {
      const opt = h('div', { class: `form-opt${i.value === it.selected ? ' on' : ''}`, role: 'option', 'data-value': i.value, text: i.text });
      opt.addEventListener('mousedown', ev => {
        ev.preventDefault();
        ev.stopPropagation();
        box.remove();
        if (i.value !== it.selected) this.setForm(it.c, { selected: i.value });
        this.focus();
      });
      box.append(opt);
    });
    const away = ev => {
      if (!box.contains(ev.target)) { box.remove(); document.removeEventListener('mousedown', away, true); }
    };
    document.addEventListener('mousedown', away, true);
    document.body.append(box);
  },

  // Insert a new form object at the caret (replacing the selection); it ends up selected.
  insertForm(kind, over = {}) {
    const spec = KINDS.find(k => k[0] === kind);
    if (!spec) return null;
    const { doc, pos } = this.withoutSelection();
    const taken = new Set(this.allForms(doc).map(f => f.item.name));
    let n = this.allForms(doc).filter(f => f.item.form === kind).length + 1;
    while (taken.has(`${spec[2]}${n}`)) n++;
    const tmp = M.newTmp();
    const [back, border] = NEW[kind];
    const item = {
      tmp, c: `~${tmp}`, cs: this.typingShape(doc, pos), kind: 'form', form: kind, inline: true, width: spec[3], height: spec[4],
      zOrder: 0, outMargin: [0, 0, 0, 0],
      pos: { vertRelTo: 'PARA', vertAlign: 'TOP', horzRelTo: 'COLUMN', horzAlign: 'LEFT', vertOffset: 0, horzOffset: 0,
        flowWithText: true, allowOverlap: true, textWrap: 'TOP_AND_BOTTOM' },
      name: `${spec[2]}${n}`, groupName: '', foreColor: '#000000', backColor: back, borderType: border, drawFrame: true,
      enabled: true, charShape: this.typingShape(doc, pos),
    };
    if (kind === 'check' || kind === 'radio' || kind === 'button') {
      Object.assign(item, { caption: `${spec[5]}${n}`, value: 'UNCHECKED', radioGroupName: '', backStyle: 'OPAQUE', triState: false });
    } else if (kind === 'edit') {
      Object.assign(item, { text: '', multiLine: false, align: 'LEFT', readOnly: false });
    } else if (kind === 'combo' || kind === 'list') {
      Object.assign(item, { items: [], selected: '' });
    } else if (kind === 'scroll') {
      Object.assign(item, { value: 0, min: 0, max: 100, scrollType: 'HORIZONTAL' });
    }
    Object.assign(item, over);
    const r = M.insertChunks(doc, pos, [[item]]);
    const start = { list: pos.list, para: pos.para, off: pos.off };
    this.commit(r.doc, { anchor: start, focus: { ...start, off: start.off + 1 } });
    return item;
  },

  openFormDialog() {
    const sel = this.selectedForm();
    return sel ? openFormDialog(this, sel.item) : null;
  },
};

// ------------------------------------------------------------------ dialog --

const mm = v => Number((v / MM).toFixed(2));
const units = v => Math.round(Number(v) * MM);

export function openFormDialog(editor, it) {
  document.getElementById('form-dialog')?.remove();
  const kind = it.form;
  const rows = [];
  const f = {};
  const text = (id, label, value) => { f[id] = h('input', { id: `fo-${id}`, type: 'text', value: value ?? '', class: 'wide' }); rows.push(row(label, f[id])); };
  text('name', '이름', it.name);
  text('groupName', '그룹 이름', it.groupName);
  if (['check', 'radio', 'button'].includes(kind)) {
    text('caption', '설명 글', it.caption);
    if (kind !== 'button') {
      f.value = select('fo-value', Object.entries(VALUE_LABEL).filter(([v]) => it.triState || v !== 'INDETERMINATE' || it.value === v), it.value);
      rows.push(row('값', f.value));
    }
    if (kind === 'radio') text('radioGroupName', '라디오 단추 그룹', it.radioGroupName);
  }
  if (kind === 'edit') {
    f.text = h('textarea', { id: 'fo-text', rows: '3', class: 'wide' });
    f.text.value = it.text || '';
    rows.push(row('내용', f.text));
  }
  if (kind === 'combo' || kind === 'list') {
    f.items = h('textarea', { id: 'fo-items', rows: '5', class: 'wide', placeholder: '한 줄에 항목 하나 (표시 글|값)' });
    f.items.value = (it.items || []).map(i => (i.value === i.text ? i.text : `${i.text}|${i.value}`)).join('\n');
    rows.push(row('항목', f.items));
    f.selected = h('input', { id: 'fo-selected', type: 'text', value: it.selected ?? '', class: 'wide' });
    rows.push(row('선택한 값', f.selected));
  }
  f.width = number('fo-width', mm(it.width), { min: 0.1, max: 2000, step: 0.1 });
  f.height = number('fo-height', mm(it.height), { min: 0.1, max: 2000, step: 0.1 });
  rows.push(row('너비 (mm)', f.width), row('높이 (mm)', f.height));
  f.foreColor = h('input', { id: 'fo-foreColor', type: 'color', value: (it.foreColor || '#000000').toLowerCase() });
  f.backColor = h('input', { id: 'fo-backColor', type: 'color', value: (it.backColor || '#ffffff').toLowerCase() });
  rows.push(row('글자 색', f.foreColor), row('배경 색', f.backColor));
  f.drawFrame = h('input', { id: 'fo-drawFrame', type: 'checkbox' });
  f.drawFrame.checked = it.drawFrame !== false;
  f.enabled = h('input', { id: 'fo-enabled', type: 'checkbox' });
  f.enabled.checked = it.enabled !== false;
  rows.push(row('테두리 그리기', f.drawFrame), row('사용 가능', f.enabled));
  return openDialog(editor, {
    id: 'form-dialog', title: '양식 개체 속성', rows, okLabel: '설정',
    onApply() {
      const patch = {};
      const same = (k, v) => { if (v !== it[k]) patch[k] = v; };
      for (const k of ['name', 'groupName', 'caption', 'radioGroupName']) if (f[k]) same(k, f[k].value);
      if (f.value) same('value', f.value.value);
      if (f.text) same('text', f.text.value);
      if (f.items) {
        const items = f.items.value.split('\n').filter(l => l.trim() !== '').map(l => {
          const k = l.indexOf('|');
          return k < 0 ? { text: l, value: l } : { text: l.slice(0, k), value: l.slice(k + 1) };
        });
        if (JSON.stringify(items) !== JSON.stringify(it.items || [])) patch.items = items;
        same('selected', f.selected.value);
      }
      const w = units(f.width.value);
      const hh = units(f.height.value);
      if (!(w >= 1 && hh >= 1)) return '크기를 확인하세요.';
      same('width', w);
      same('height', hh);
      same('foreColor', f.foreColor.value.toUpperCase());
      same('backColor', f.backColor.value.toUpperCase());
      same('drawFrame', f.drawFrame.checked);
      same('enabled', f.enabled.checked);
      if (Object.keys(patch).length) editor.setForm(it.c, patch);
      return null;
    },
  });
}

// ------------------------------------------------------------------ install --

export function installForms(Editor) {
  const proto = Editor.prototype;
  Object.assign(proto, methods);

  const mouse = proto.pictureMouseDown;
  proto.pictureMouseDown = function (e) {
    if (!this.tool && !e.shiftKey) {
      const hit = this.formAt(e.clientX, e.clientY);
      if (hit) {
        this.closeFormPopup();
        this.selectPicture(hit.item.c);
        if (e.detail >= 2) this.openFormDialog();
        else this.clickForm({ ...hit, item: this.selectedForm()?.item || hit.item }, e);
        return true;
      }
    }
    return mouse.call(this, e);
  };

  const objectKey = proto.objectKey;
  proto.objectKey = function (e) {
    if (this.selectedForm() && e.key === 'Enter' && e.altKey) {
      e.preventDefault();
      this.openFormDialog();
      return true;
    }
    return objectKey.call(this, e);
  };

  const handles = proto.pictureHandles;
  proto.pictureHandles = function (i) {
    let s = handles.call(this, i);
    const sel = this.selectedForm();
    const rect = sel?.item.c && this.formRect(sel.item.c);
    if (rect && rect.pageIndex === i) s += `<rect class="pic-frame" x="${rect.x}" y="${rect.y}" width="${rect.w}" height="${rect.h}"/>`;
    return s;
  };

  const props = proto.openObjectDialog;
  proto.openObjectDialog = function () {
    if (this.selectedForm()) { this.openFormDialog(); return true; }
    return props.call(this);
  };
}
