// Equations (수식) in the editor: the 수식 dialog (Ctrl+N, M; toolbar button; double-click or Enter on a selected
// equation; 개체 속성 and the context menu), inserting a new equation and editing a known one.
//
// An equation item is an inline object item with `eq: {script, size, color, lineMode, baseLine, version, font}`
// (see app/equations.py). The script is drawn by eqlayout.js; a new or edited equation gets the box that layout
// measures (width, height, baseLine). New equations follow the new-control protocol (app/common.py): `tmp`, `cs`,
// `kind: 'equation'`, `c: "~<tmp>"`, `inline: true`.
//
// The editor class is extended in `installEquations` by wrapping a few hooks (mouse down, keys, overlay,
// object properties) so that selection works like it does for pictures without touching their code.

import * as M from './model.js';
import { flatten } from './layout.js';
import { layoutEquation, measureEquation, checkScript } from './eqlayout.js';
import { GROUPS } from './eqpalette.js';

const DEFAULT_VERSION = 'Equation Version 60';
const DEFAULT_FONT = 'HYhwpEQ';
export const EQ_FONTS = ['HYhwpEQ', 'HancomEQN'];
const MIN_PT = 1;
const MAX_PT = 200;
const PX = 96 / 7200;

const HISTORY_KEY = 'opendocs-hwp.equation-history';
const HISTORY_MAX = 20;

// Recent equations (localStorage; a missing or broken store just gives an empty list).
export function loadHistory() {
  try {
    const v = JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]');
    return Array.isArray(v) ? v.filter(x => typeof x === 'string').slice(0, HISTORY_MAX) : [];
  } catch (err) { return []; }
}
export function rememberEquation(script) {
  if (!script.trim()) return;
  try {
    const list = [script, ...loadHistory().filter(x => x !== script)].slice(0, HISTORY_MAX);
    localStorage.setItem(HISTORY_KEY, JSON.stringify(list));
  } catch (err) { /* private window or full store: no history */ }
}

// Where the caret goes next: the next empty `{}` after `from` (the caret lands between the braces), else -1.
export function nextBlank(text, from) {
  const m = /\{\s*\}/g;
  m.lastIndex = from;
  const r = m.exec(text);
  return r ? r.index + 1 : -1;
}

const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (v === true) el.setAttribute(k, '');
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids) el.append(kid);
  return el;
};

// SVG markup (own viewBox) of a script for the preview.
export function previewSvg(script, size, color) {
  const b = layoutEquation(script, { size, color });
  const pad = size * 0.15;
  const w = Math.max(b.w, size * 0.5) + 2 * pad;
  const hgt = Math.max(b.a + b.d, size * 0.8) + 2 * pad;
  const zoom = Math.min(2, 520 / (w * PX));
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${Math.round(w)} ${Math.round(hgt)}" width="${Math.round(w * PX * zoom)}" height="${Math.round(hgt * PX * zoom)}">${b.svg(pad, pad + b.a)}</svg>`;
}

const methods = {
  // ----------------------------------------------------------- selection --

  // {item, list, para, off, index} when the selection is exactly one equation.
  selectedEquation(sel = this.sel, doc = this.doc) {
    if (M.collapsed(sel)) return null;
    const [s, e] = M.orderedSel(sel);
    if (s.list !== e.list || s.para !== e.para || e.off - s.off !== 1) return null;
    const hit = M.itemAt(M.paraAt(doc, s), s.off);
    if (!hit || hit.it.kind !== 'equation' || hit.start !== s.off) return null;
    return { item: hit.it, list: s.list, para: s.para, off: s.off, index: hit.index };
  },

  // Where an equation is drawn: {pageIndex, x, y, w, h}.
  equationRect(ctrl) {
    for (let i = 0; i < this.layout.pages.length; i++) {
      for (const e of flatten(this.layout.pages[i], this.env)) {
        if (e.k === 'object' && e.item?.kind === 'equation' && e.item.c === ctrl) return { pageIndex: i, x: e.x, y: e.y, w: e.w, h: e.h };
      }
    }
    return null;
  },

  equationAt(clientX, clientY) {
    const s = this.scale();
    for (let i = 0; i < this.pageEls.length; i++) {
      const r = this.pageEls[i].getBoundingClientRect();
      if (clientX < r.left || clientX > r.right || clientY < r.top || clientY > r.bottom) continue;
      const x = (clientX - r.left) / s;
      const y = (clientY - r.top) / s;
      let found = null;
      for (const e of flatten(this.layout.pages[i], this.env)) {
        if (e.k === 'object' && e.item?.kind === 'equation' && e.item.c && x >= e.x && x <= e.x + e.w && y >= e.y && y <= e.y + e.h) found = e;
      }
      return found ? found.item : null;
    }
    return null;
  },

  // ------------------------------------------------------------- editing --

  // The equation `ctrl` with new fields (one undo step); the cached line layout of its paragraph is dropped.
  setEquation(ctrl, { eq, width, height }) {
    const at = M.indexOf(this.doc).ctrls.get(ctrl);
    if (!at) return false;
    const p = M.paragraphsOf(this.doc, at.list)[at.para];
    const items = p.items.slice();
    const old = items[at.item];
    items[at.item] = { ...old, eq: { ...old.eq, ...eq }, width: width ?? old.width, height: height ?? old.height };
    this.commit(M.withPara(this.doc, at.list, at.para, { ...p, items, lines: null }), this.sel);
    return true;
  },

  // Insert a new equation at the caret (replacing the selection); the equation ends up selected.
  insertEquation({ script, size, color, baseLine, font }) {
    const { doc, pos } = this.withoutSelection();
    const box = measureEquation(script, size);
    const tmp = M.newTmp();
    const item = {
      tmp, c: `~${tmp}`, cs: this.typingShape(doc, pos), kind: 'equation', inline: true, width: box.width, height: box.height,
      zOrder: 0, outMargin: [56, 56, 0, 0],
      pos: { vertRelTo: 'PARA', vertAlign: 'TOP', horzRelTo: 'PARA', horzAlign: 'LEFT', vertOffset: 0, horzOffset: 0,
        flowWithText: true, textWrap: 'TOP_AND_BOTTOM' },
      eq: { script, size, color, lineMode: 'CHAR', baseLine: baseLine ?? box.baseLine, version: DEFAULT_VERSION, font: font || DEFAULT_FONT },
    };
    const r = M.insertChunks(doc, pos, [[item]]);
    const start = { list: pos.list, para: pos.para, off: pos.off };
    this.commit(r.doc, { anchor: start, focus: { ...start, off: start.off + 1 } });
    return item;
  },

  // The 수식 dialog: edits the selected equation, or makes a new one at the caret.
  openEquationDialog() {
    const sel = this.selectedEquation();
    return openEquationDialog(this, sel ? sel.item : null);
  },
};

// A size in pt of the character at the caret (the base size of a new equation), within the dialog's range.
function defaultSize(editor) {
  try {
    const { doc, pos } = editor.withoutSelection();
    const size = editor.env.cs(editor.typingShape(doc, pos)).size;
    return Math.min(Math.max(Math.round(size), MIN_PT * 100), MAX_PT * 100);
  } catch (err) {
    return 1000;
  }
}

export function openEquationDialog(editor, item) {
  document.getElementById('equation-dialog')?.remove();
  const eq = item?.eq || null;
  const size0 = eq ? eq.size : defaultSize(editor);
  const area = h('textarea', { id: 'eq-script', rows: '5', spellcheck: 'false', autocomplete: 'off', class: 'eq-script', wrap: 'off' });
  area.value = eq ? eq.script : '';
  const back = h('div', { class: 'eq-backdrop', 'aria-hidden': 'true' });
  const preview = h('div', { id: 'eq-preview', class: 'eq-preview' });
  const err = h('div', { id: 'eq-error', class: 'eq-error' });
  const warn = h('div', { id: 'eq-warn', class: 'eq-warn' });
  const size = h('input', { id: 'eq-size', type: 'number', min: String(MIN_PT), max: String(MAX_PT), step: '0.5', class: 'num', value: String(size0 / 100) });
  const color = h('input', { id: 'eq-color', type: 'color', value: (eq?.color || '#000000').toLowerCase() });
  const baseIn = h('input', { id: 'eq-baseline', type: 'number', min: '0', max: '100', step: '1', class: 'num', value: String(eq ? eq.baseLine : 0) });
  // [관찰] the viewer draws HYhwpEQ and HancomEQN equations right in both formats, any other face (Batang ...) garbled. A font
  // this file already has stays as an extra choice so that opening and pressing 설정 loses nothing.
  const fontNow = eq ? (eq.font || DEFAULT_FONT) : DEFAULT_FONT;
  const fontIn = h('select', { id: 'eq-font' }, ...[...new Set([...EQ_FONTS, fontNow])].map(f =>
    h('option', { value: f, text: EQ_FONTS.includes(f) ? f : `${f} (이 문서의 글꼴)` })));
  fontIn.value = fontNow;
  let baseTouched = false;

  const insertText = text => {
    const at = text.indexOf('|');
    const t = text.replace('|', '');
    const a = area.selectionStart;
    const b = area.selectionEnd;
    area.setRangeText(t, a, b, 'end');
    const caret = a + (at < 0 ? t.length : at);
    area.setSelectionRange(caret, caret);
    area.focus();
    update();
  };
  // palette: one tab per group, the buttons of the chosen group below
  const tabs = h('div', { class: 'eq-tabs', role: 'tablist' });
  const panel = h('div', { class: 'eq-palette', id: 'eq-palette' });
  const showGroup = id => {
    for (const t of tabs.children) t.classList.toggle('active', t.dataset.group === id);
    panel.textContent = '';
    const g = GROUPS.find(x => x[0] === id) || GROUPS[0];
    for (const [label, text, title] of g[2]) {
      const b = h('button', { type: 'button', class: 'eq-tpl', title: title || text.replace('|', '').trim(), 'data-tpl': text, text: label });
      b.addEventListener('mousedown', e => e.preventDefault());
      b.addEventListener('click', () => insertText(text));
      panel.append(b);
    }
  };
  for (const [id, name] of GROUPS) {
    const t = h('button', { type: 'button', class: 'eq-tab', 'data-group': id, text: name, role: 'tab' });
    t.addEventListener('click', () => showGroup(id));
    tabs.append(t);
  }
  showGroup(GROUPS[0][0]);

  // recent equations and copying the script
  const histSel = h('select', { id: 'eq-history', class: 'eq-history', title: '최근 수식' });
  const fillHistory = () => {
    histSel.textContent = '';
    histSel.append(h('option', { value: '', text: '최근 수식…' }));
    for (const x of loadHistory()) histSel.append(h('option', { value: x, text: x.length > 48 ? `${x.slice(0, 48)}…` : x }));
  };
  fillHistory();
  histSel.addEventListener('change', () => {
    if (histSel.value) { area.value = histSel.value; update(); area.focus(); }
    histSel.value = '';
  });
  const copyBtn = h('button', { type: 'button', id: 'eq-copy', text: '스크립트 복사' });
  copyBtn.addEventListener('click', async () => {
    let ok = false;
    try { await navigator.clipboard.writeText(area.value); ok = true; } catch (e) { /* fall back below */ }
    if (!ok) {
      const keep = [area.selectionStart, area.selectionEnd];
      area.select();
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      area.setSelectionRange(keep[0], keep[1]);
    }
    copyBtn.textContent = ok ? '복사했습니다' : '복사할 수 없습니다';
    setTimeout(() => { copyBtn.textContent = '스크립트 복사'; }, 1500);
  });

  const dlg = h('dialog', { id: 'equation-dialog', class: 'fmt-dialog eq-dialog' });
  const form = h('form', { method: 'dialog' }, h('h2', { text: '수식 편집' }),
    tabs, panel, h('div', { class: 'eq-wrap' }, back, area), warn,
    h('div', { class: 'eq-tools' }, histSel, copyBtn),
    h('div', { class: 'eq-label', text: '미리 보기' }), preview, err,
    h('div', { class: 'grid' },
      h('label', { class: 'row' }, h('span', { class: 'lbl', text: '글자 크기 (pt)' }), size),
      h('label', { class: 'row' }, h('span', { class: 'lbl', text: '글자 색' }), color),
      h('label', { class: 'row' }, h('span', { class: 'lbl', text: '기준선 (%)' }), baseIn),
      h('label', { class: 'row' }, h('span', { class: 'lbl', text: '글꼴 이름' }), fontIn)),
    h('div', { class: 'buttons' }, h('button', { type: 'button', id: 'equation-dialog-cancel', text: '취소' }),
      h('button', { type: 'submit', id: 'equation-dialog-ok', class: 'primary', text: item ? '설정' : '넣기' })));
  dlg.append(form);
  document.body.append(dlg);

  const points = () => {
    const v = Number(size.value);
    return Number.isFinite(v) && v >= MIN_PT && v <= MAX_PT ? Math.round(v * 100) : null;
  };
  const baseline = () => {
    const v = Number(baseIn.value);
    return baseIn.value !== '' && Number.isInteger(v) && v >= 0 && v <= 100 ? v : null;
  };
  const escHtml = t => t.replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
  // the backdrop repeats the script with the offending braces marked (the textarea above it is transparent)
  function mark() {
    const text = area.value;
    const bad = checkScript(text);
    let html = '';
    let at = 0;
    for (const p of bad) {
      if (p.at < at) continue;
      html += escHtml(text.slice(at, p.at)) + `<mark class="eq-bad">${escHtml(text.slice(p.at, p.at + Math.max(1, p.len)))}</mark>`;
      at = p.at + Math.max(1, p.len);
    }
    back.innerHTML = html + escHtml(text.slice(at)) + '\n';
    back.scrollTop = area.scrollTop;
    back.scrollLeft = area.scrollLeft;
    warn.textContent = bad.length ? bad.map(p => {
      const before = text.slice(0, p.at).split('\n');
      return `${before.length}줄 ${before[before.length - 1].length + 1}칸: ${p.msg}`;
    }).join(' / ') : '';
    return bad;
  }
  function update() {
    const units = points();
    err.textContent = units === null ? `글자 크기는 ${MIN_PT}~${MAX_PT} pt 사이여야 합니다.` : '';
    if (baseline() === null) err.textContent = '기준선은 0~100 사이의 정수여야 합니다.';
    mark();
    try {
      const b = layoutEquation(area.value, { size: units ?? size0, color: color.value.toUpperCase() });
      preview.innerHTML = previewSvg(area.value, units ?? size0, color.value.toUpperCase());
      preview.classList.toggle('bad', !!b.error);
      if (b.error && !err.textContent) err.textContent = `수식을 그릴 수 없습니다: ${b.error} (저장하면 스크립트는 그대로 들어갑니다.)`;
      if (!baseTouched && !eq) baseIn.value = String(measureEquation(area.value, units ?? size0).baseLine);
    } catch (e) {
      preview.textContent = '';
      err.textContent = `수식을 그릴 수 없습니다: ${e.message}`;
    }
  }
  area.addEventListener('input', update);
  area.addEventListener('scroll', () => { back.scrollTop = area.scrollTop; back.scrollLeft = area.scrollLeft; });
  // Tab jumps to the next empty {} blank after the caret; Shift+Tab and Tab without a blank behave as usual
  area.addEventListener('keydown', e => {
    if (e.key === 'Tab' && !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey) {
      const at = nextBlank(area.value, area.selectionEnd);
      if (at >= 0) { e.preventDefault(); area.setSelectionRange(at, at); }
    }
  });
  size.addEventListener('input', update);
  color.addEventListener('input', update);
  baseIn.addEventListener('input', () => { baseTouched = true; update(); });
  update();

  form.addEventListener('submit', ev => {
    ev.preventDefault();
    const units = points();
    const script = area.value;
    if (!script.trim()) { err.textContent = '수식을 입력하세요.'; return; }
    if (units === null || baseline() === null) { update(); return; }
    const font = fontIn.value.trim() || DEFAULT_FONT;
    const col = color.value.toUpperCase();
    rememberEquation(script);
    if (item) {
      const patch = { eq: { script, size: units, color: col, font } };
      const changed = script !== eq.script || units !== eq.size;
      if (changed) {
        const box = measureEquation(script, units);
        patch.eq.baseLine = baseTouched ? baseline() : box.baseLine;
        patch.width = box.width;
        patch.height = box.height;
      } else {
        patch.eq.baseLine = baseline();
      }
      const same = !changed && col === eq.color && font === (eq.font ?? DEFAULT_FONT) && patch.eq.baseLine === eq.baseLine;
      if (!same) editor.setEquation(item.c, patch);
    } else {
      editor.insertEquation({ script, size: units, color: col, baseLine: baseTouched ? baseline() : undefined, font });
    }
    dlg.close();
  });
  dlg.querySelector('#equation-dialog-cancel').addEventListener('click', () => dlg.close());
  dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
  dlg.showModal();
  area.focus();
  area.setSelectionRange(area.value.length, area.value.length);
  return dlg;
}

export function installEquations(Editor) {
  const proto = Editor.prototype;
  Object.assign(proto, methods);

  const mouse = proto.pictureMouseDown;
  proto.pictureMouseDown = function (e) {
    if (!this.tool && !e.shiftKey) {
      const item = this.equationAt(e.clientX, e.clientY);
      if (item) {
        this.selectPicture(item.c);
        if (e.detail >= 2) this.openEquationDialog();
        return true;
      }
    }
    return mouse.call(this, e);
  };

  const objectKey = proto.objectKey;
  proto.objectKey = function (e) {
    if (this.selectedEquation() && ((e.key === 'Enter' && !e.shiftKey && !e.ctrlKey && !e.metaKey) || (e.key === 'Enter' && e.altKey))) {
      e.preventDefault();
      this.openEquationDialog();
      return true;
    }
    return objectKey.call(this, e);
  };

  // Ctrl+N, M (한글's 수식 만들기) after the note chord of furniture.js
  const furnitureKey = proto.furnitureKey;
  proto.furnitureKey = function (e) {
    const chord = this.noteChord && Date.now() - this.noteChord < 2000;
    if (chord && e.code === 'KeyM' && !e.altKey && !e.metaKey && !e.ctrlKey) {
      e.preventDefault();
      this.noteChord = 0;
      this.openEquationDialog();
      return true;
    }
    return furnitureKey.call(this, e);
  };

  const handles = proto.pictureHandles;
  proto.pictureHandles = function (i) {
    let s = handles.call(this, i);
    const sel = this.selectedEquation();
    const rect = sel?.item.c && this.equationRect(sel.item.c);
    if (rect && rect.pageIndex === i) s += `<rect class="pic-frame" x="${rect.x}" y="${rect.y}" width="${rect.w}" height="${rect.h}"/>`;
    return s;
  };

  const props = proto.openObjectDialog;
  proto.openObjectDialog = function () {
    if (this.selectedEquation()) { this.openEquationDialog(); return true; }
    return props.call(this);
  };
}

// The toolbar button (and nothing else: keys and mouse go through the editor hooks above).
export function setupEquationUi(editor) {
  const b = document.getElementById('tb-equation');
  if (!b) return;
  b.addEventListener('mousedown', e => e.preventDefault());
  b.addEventListener('click', () => {
    editor.openEquationDialog();
  });
}
