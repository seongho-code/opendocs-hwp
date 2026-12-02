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
import { layoutEquation, measureEquation } from './eqlayout.js';

const DEFAULT_VERSION = 'Equation Version 60';
const DEFAULT_FONT = 'HYhwpEQ';
const MIN_PT = 1;
const MAX_PT = 200;
const PX = 96 / 7200;

// buttons of the dialog: [label, text inserted; "|" marks the caret]
const TEMPLATES = [
  ['분수', '{|} over {}'], ['제곱근', 'sqrt {|}'], ['n제곱근', 'root {|} of {}'], ['위 첨자', '^{|}'], ['아래 첨자', '_{|}'],
  ['합', 'sum _{k=1} ^{|n}'], ['곱', 'prod _{k=1} ^{|n}'], ['적분', 'int _{|a} ^{b}'], ['극한', 'lim _{|x -> 0}'],
  ['괄호', 'left ( {|} right )'], ['행렬', 'matrix {|a & b # c & d}'], ['경우', 'cases {|x # y}'], ['벡터', 'vec {|a}'],
  ['위 줄', 'bar {|x}'],
];
const SYMBOLS = [['α', 'alpha'], ['β', 'beta'], ['γ', 'gamma'], ['δ', 'delta'], ['θ', 'theta'], ['λ', 'lambda'],
  ['μ', 'mu'], ['π', 'pi'], ['σ', 'sigma'], ['φ', 'phi'], ['ω', 'omega'], ['Δ', 'Delta'], ['Σ', 'Sigma'], ['Ω', 'Omega'],
  ['×', 'times'], ['÷', 'div'], ['±', 'pm'], ['≤', 'le'], ['≥', 'ge'], ['≠', 'ne'], ['≈', 'approx'], ['∞', 'inf'],
  ['→', 'rarrow'], ['⇒', 'RARROW'], ['∂', 'partial'], ['∇', 'nabla']];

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
  insertEquation({ script, size, color }) {
    const { doc, pos } = this.withoutSelection();
    const box = measureEquation(script, size);
    const tmp = M.newTmp();
    const item = {
      tmp, c: `~${tmp}`, cs: this.typingShape(doc, pos), kind: 'equation', inline: true, width: box.width, height: box.height,
      zOrder: 0, outMargin: [56, 56, 0, 0],
      pos: { vertRelTo: 'PARA', vertAlign: 'TOP', horzRelTo: 'PARA', horzAlign: 'LEFT', vertOffset: 0, horzOffset: 0,
        flowWithText: true, textWrap: 'TOP_AND_BOTTOM' },
      eq: { script, size, color, lineMode: 'CHAR', baseLine: box.baseLine, version: DEFAULT_VERSION, font: DEFAULT_FONT },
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
  const area = h('textarea', { id: 'eq-script', rows: '5', spellcheck: 'false', autocomplete: 'off', class: 'eq-script' });
  area.value = eq ? eq.script : '';
  const preview = h('div', { id: 'eq-preview', class: 'eq-preview' });
  const err = h('div', { id: 'eq-error', class: 'eq-error' });
  const size = h('input', { id: 'eq-size', type: 'number', min: String(MIN_PT), max: String(MAX_PT), step: '0.5', class: 'num', value: String(size0 / 100) });
  const color = h('input', { id: 'eq-color', type: 'color', value: (eq?.color || '#000000').toLowerCase() });
  const palette = h('div', { class: 'eq-palette' });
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
  for (const [label, text] of TEMPLATES) {
    palette.append(h('button', { type: 'button', class: 'eq-tpl', title: text.replace('|', ''), text: label }));
    palette.lastChild.addEventListener('click', () => insertText(text));
  }
  const symbols = h('div', { class: 'eq-palette eq-symbols' });
  for (const [glyph, word] of SYMBOLS) {
    symbols.append(h('button', { type: 'button', class: 'eq-tpl', title: word, text: glyph }));
    symbols.lastChild.addEventListener('click', () => insertText(`${word} `));
  }
  const dlg = h('dialog', { id: 'equation-dialog', class: 'fmt-dialog eq-dialog' });
  const form = h('form', { method: 'dialog' }, h('h2', { text: '수식 편집' }),
    palette, symbols, area, h('div', { class: 'eq-label', text: '미리 보기' }), preview, err,
    h('div', { class: 'grid' },
      h('label', { class: 'row' }, h('span', { class: 'lbl', text: '글자 크기 (pt)' }), size),
      h('label', { class: 'row' }, h('span', { class: 'lbl', text: '글자 색' }), color)),
    h('div', { class: 'buttons' }, h('button', { type: 'button', id: 'equation-dialog-cancel', text: '취소' }),
      h('button', { type: 'submit', id: 'equation-dialog-ok', class: 'primary', text: item ? '설정' : '넣기' })));
  dlg.append(form);
  document.body.append(dlg);

  const points = () => {
    const v = Number(size.value);
    return Number.isFinite(v) && v >= MIN_PT && v <= MAX_PT ? Math.round(v * 100) : null;
  };
  function update() {
    const units = points();
    err.textContent = units === null ? `글자 크기는 ${MIN_PT}~${MAX_PT} pt 사이여야 합니다.` : '';
    try {
      preview.innerHTML = previewSvg(area.value, units ?? size0, color.value.toUpperCase());
    } catch (e) {
      preview.textContent = '';
      err.textContent = `수식을 그릴 수 없습니다: ${e.message}`;
    }
  }
  area.addEventListener('input', update);
  size.addEventListener('input', update);
  color.addEventListener('input', update);
  update();

  form.addEventListener('submit', ev => {
    ev.preventDefault();
    const units = points();
    const script = area.value;
    if (!script.trim()) { err.textContent = '수식을 입력하세요.'; return; }
    if (units === null) { update(); return; }
    const col = color.value.toUpperCase();
    if (item) {
      const patch = { eq: { script, size: units, color: col } };
      if (script !== eq.script || units !== eq.size) {
        const box = measureEquation(script, units);
        patch.eq.baseLine = box.baseLine;
        patch.width = box.width;
        patch.height = box.height;
      }
      if (script !== eq.script || units !== eq.size || col !== eq.color) editor.setEquation(item.c, patch);
    } else {
      editor.insertEquation({ script, size: units, color: col });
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
