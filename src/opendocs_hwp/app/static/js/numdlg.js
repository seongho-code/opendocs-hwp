// 문단 번호 모양 / 개요 번호 모양 / 글머리표 모양 dialogs, picture bullets, checkbox bullets and the 개요 shortcuts.
//
// A definition (doc.numberings[id], doc.bullets[id]; fields in app/numbering.py) is shared by every paragraph whose
// shape points at it. Editing a definition therefore changes all those paragraphs, as 한글 does ("고치기"); making
// a new one only changes the selected paragraphs. Edited tables are replaced (not changed in place) so that the
// layout notices (layout.js shapesKey) and undo restores the old table; new definitions only grow the table like
// shapes (lists.js). The server writes both (hwpx_model.py / hwp5_model.py `_add_definitions`).
//
// 확인용 글머리표: a bullet with a `checkedChar`. [추정] The files only keep the character pair, not a per-paragraph
// checked flag we could write in both formats, so checking a paragraph swaps its bullet for the twin definition whose
// `char` and `checkedChar` are exchanged; a definition counts as "checked" when its `char` is a checked glyph.

import * as M from './model.js';
import { h, select, number, row, open } from './dlgkit.js';
import { flatten, formatNumber } from './layout.js';
import { charGroups, recentChars, rememberChars } from './charmap.js';
import * as Lists from './lists.js';

// -------------------------------------------------------------------------------------------- styles --

const CSS = `
dialog.num-dialog { width: min(720px, calc(100vw - 32px)); }
.num-dialog .nd-body { display: grid; grid-template-columns: 150px 1fr; gap: 12px; }
.num-dialog select.nd-levels { width: 100%; height: 100%; min-height: 220px; font-size: 12px; }
.num-dialog .nd-fields { display: grid; gap: 7px; align-content: start; }
.num-dialog .nd-fields .row { grid-template-columns: 110px 1fr; }
.num-dialog .nd-preview { margin-top: 10px; border: 1px solid var(--line); border-radius: 6px; padding: 6px 10px; background: #fff; max-height: 150px; overflow: auto; font-size: 13px; }
.num-dialog .nd-pv-line { white-space: pre; line-height: 1.5; }
.num-dialog .nd-pv-line .bi { display: inline-block; width: 1em; height: 1em; vertical-align: -0.15em; object-fit: contain; }
.num-dialog .nd-note { color: var(--muted); font-size: 12px; }
.num-dialog .nd-modes { display: flex; gap: 14px; align-items: center; margin-bottom: 8px; flex-wrap: wrap; }
.num-dialog .nd-picker { display: grid; grid-template-columns: 130px 1fr; gap: 6px; margin: 4px 0; }
.num-dialog .nd-picker select { height: 150px; font-size: 12px; }
.num-dialog .nd-grid { display: flex; flex-wrap: wrap; align-content: flex-start; gap: 2px; height: 150px; overflow: auto; border: 1px solid var(--line); border-radius: 5px; padding: 3px; background: #fff; }
.num-dialog .nd-grid button { width: 28px; height: 28px; padding: 0; font-size: 16px; }
.num-dialog .nd-quick { display: flex; flex-wrap: wrap; gap: 2px; }
.num-dialog .nd-quick button { width: 28px; height: 28px; padding: 0; font-size: 16px; }
.num-dialog .nd-quick button[aria-pressed="true"] { outline: 2px solid var(--accent); }
.menu .menu-custom { display: block; width: 100%; text-align: left; margin-top: 3px; border-top: 1px solid var(--line); border-radius: 0; }
`;

function installStyle() {
  if (document.getElementById('numdlg-style')) return;
  const el = document.createElement('style');
  el.id = 'numdlg-style';
  el.textContent = CSS;
  document.head.append(el);
}

// ----------------------------------------------------------------------------------------- helpers --

export const NUM_FORMATS = [['DIGIT', '1, 2, 3'], ['CIRCLED_DIGIT', '①, ②, ③'], ['ROMAN_CAPITAL', 'I, II, III'], ['ROMAN_SMALL', 'i, ii, iii'],
  ['LATIN_CAPITAL', 'A, B, C'], ['LATIN_SMALL', 'a, b, c'], ['CIRCLED_LATIN_CAPITAL', 'Ⓐ, Ⓑ, Ⓒ'], ['CIRCLED_LATIN_SMALL', 'ⓐ, ⓑ, ⓒ'],
  ['HANGUL_SYLLABLE', '가, 나, 다'], ['CIRCLED_HANGUL_SYLLABLE', '㉮, ㉯, ㉰'], ['HANGUL_JAMO', 'ㄱ, ㄴ, ㄷ'],
  ['CIRCLED_HANGUL_JAMO', '㉠, ㉡, ㉢'], ['HANGUL_PHONETIC', '일, 이, 삼'], ['IDEOGRAPH', '一, 二, 三'], ['CIRCLED_IDEOGRAPH', '㊀, ㊁, ㊂']];
const ALIGNS = [['LEFT', '왼쪽'], ['CENTER', '가운데'], ['RIGHT', '오른쪽']];
const UNITS = [['pct', '% (글자 크기)'], ['pt', 'pt']];
export const CHECKED_GLYPHS = new Set([...'☑☒✔✓✅■◼⬛●◉⊠']);
const QUICK_BULLETS = [...'●■◆▶✓-※○□◇★•☐☑'];
const QUICK_CHECKS = [['☐', '☑'], ['□', '☒'], ['○', '●'], ['◻', '◼']];
const MAX_FORMAT = 40;

const pt = units => Number((units / 100).toFixed(2));
const units = points => Math.round(Number(points) * 100);
const q = (d, id) => d.querySelector(`#${id}`);
const clone = o => JSON.parse(JSON.stringify(o));

// How many paragraphs point at a definition (type NUMBER/BULLET, or OUTLINE with the section's outline numbering).
function usesOf(doc, type, id) {
  const ids = new Set(doc.paraShapes.filter(ps => !ps.gap && ps.heading?.type === type && (type === 'OUTLINE' || ps.heading.id === id)).map(ps => ps.id));
  let n = 0;
  if (!ids.size) return 0;
  for (const l of M.indexOf(doc).lists.values()) for (const p of l.paragraphs) if (ids.has(p.ps)) n++;
  return n;
}

// The text a level shows when every number in it is at its start value (for the preview).
export function sampleText(levels, k) {
  return (levels[k].format || '').replace(/\^(\d+)/g, (_, d) => {
    const lv = levels[Number(d) - 1];
    return lv ? formatNumber(lv.start ?? 1, lv.numFormat) : '';
  });
}

// The character shape controls of a number level or bullet: state {on, size, color, bold, id} ↔ shape id.
function csState(doc, id) {
  const sh = id == null ? null : doc.charShapes[id];
  return { on: id != null, id, size: sh ? pt(sh.size) : 10, color: sh?.color || '#000000', bold: !!sh?.bold, touched: false };
}

function csRows(pfx, st) {
  return [
    row('번호/기호 글자 모양', h('label', { class: 'inline' }, h('input', { id: `${pfx}-cs-on`, type: 'checkbox', checked: st.on }), ' 지정')),
    row('크기 (pt) · 색', number(`${pfx}-cs-size`, st.size, { min: 1, max: 200, step: 0.5 }), h('input', { id: `${pfx}-cs-color`, type: 'color', value: st.color.toLowerCase() })),
    row('굵게', h('input', { id: `${pfx}-cs-bold`, type: 'checkbox', checked: st.bold })),
  ];
}

function csRead(d, pfx, st) {
  st.on = q(d, `${pfx}-cs-on`).checked;
  const size = Number(q(d, `${pfx}-cs-size`).value);
  const color = q(d, `${pfx}-cs-color`).value;
  const bold = q(d, `${pfx}-cs-bold`).checked;
  if (size !== st.size || color !== st.color || bold !== st.bold) st.touched = true;
  Object.assign(st, { size: size > 0 ? size : st.size, color, bold });
}

function csWrite(d, pfx, st) {
  q(d, `${pfx}-cs-on`).checked = st.on;
  q(d, `${pfx}-cs-size`).value = String(st.size);
  q(d, `${pfx}-cs-color`).value = st.color.toLowerCase();
  q(d, `${pfx}-cs-bold`).checked = st.bold;
}

// The character shape id for state `st`: none, the old one when untouched, else a shape derived from it.
function csResolve(editor, st) {
  if (!st.on) return null;
  if (st.id != null && !st.touched) return st.id;
  const base = st.id ?? 0;
  const want = { size: Math.round(st.size * 100), color: st.color, bold: st.bold };
  return editor.derive(editor.doc.charShapes, base, want);
}

// The head fields (정렬, 너비 조정, 본문과의 간격, 자동 내어쓰기) as rows; offset unit % or pt.
function headRows(pfx, cur) {
  const percent = cur.textOffsetPercent !== false;
  return [
    row('정렬', select(`${pfx}-align`, ALIGNS, cur.align || 'LEFT')),
    row('너비 조정 (pt)', number(`${pfx}-width`, pt(cur.widthAdjust || 0), { min: -300, max: 300, step: 0.5 }),
      h('label', { class: 'inline' }, h('input', { id: `${pfx}-inst`, type: 'checkbox', checked: cur.useInstWidth !== false && pfx === 'nd' }), ' 문자열 너비에 따름')),
    row('본문과의 간격', number(`${pfx}-offset`, percent ? cur.textOffset ?? 50 : pt(cur.textOffset), { min: 0, max: 1000, step: percent ? 1 : 0.5 }),
      select(`${pfx}-offunit`, UNITS, percent ? 'pct' : 'pt')),
    row('자동 내어쓰기', h('input', { id: `${pfx}-autoindent`, type: 'checkbox', checked: cur.autoIndent !== false })),
  ];
}

function headRead(d, pfx, cur) {
  const percent = q(d, `${pfx}-offunit`).value === 'pct';
  const off = Number(q(d, `${pfx}-offset`).value);
  const width = Number(q(d, `${pfx}-width`).value);
  return {
    align: q(d, `${pfx}-align`).value,
    widthAdjust: Number.isFinite(width) ? units(width) : cur.widthAdjust || 0,
    useInstWidth: q(d, `${pfx}-inst`).checked,
    textOffsetPercent: percent,
    textOffset: Number.isFinite(off) ? (percent ? Math.round(off) : units(off)) : cur.textOffset,
    autoIndent: q(d, `${pfx}-autoindent`).checked,
  };
}

function headWrite(d, pfx, cur) {
  const percent = cur.textOffsetPercent !== false;
  q(d, `${pfx}-align`).value = cur.align || 'LEFT';
  q(d, `${pfx}-width`).value = String(pt(cur.widthAdjust || 0));
  q(d, `${pfx}-inst`).checked = cur.useInstWidth !== false && pfx === 'nd';
  q(d, `${pfx}-offunit`).value = percent ? 'pct' : 'pt';
  q(d, `${pfx}-offset`).value = String(percent ? cur.textOffset ?? 50 : pt(cur.textOffset));
  q(d, `${pfx}-autoindent`).checked = cur.autoIndent !== false;
}

// Replace a numbering/bullet table entry as one undoable edit. Every paragraph that uses it follows.
function commitDefinition(editor, key, id, def) {
  const doc = editor.doc;
  editor.commit({ ...doc, [key]: { ...(doc[key] || {}), [id]: def } }, editor.sel);
}

const sectionOf = (editor, list) => M.indexOf(editor.doc).lists.get(list)?.sec ?? 0;

// ------------------------------------------------------------------------ 문단/개요 번호 모양 --

// `outline`: edit the outline numbering of the caret's section; else the numbering of the caret's paragraph
// (edit) or a new one made from it (new).
export function openNumberingDialog(editor, { outline = false, toast = () => {} } = {}) {
  installStyle();
  const doc = editor.doc;
  const { list } = editor.selectedParas();
  const sec = sectionOf(editor, list);
  const para = editor.para(editor.sel.focus);
  const heading = editor.env.ps(para.ps).heading || { type: 'NONE', id: 0, level: 0 };
  let editId = null;
  if (outline) {
    editId = doc.sections[sec]?.outline;
    if (!doc.numberings?.[editId]) { toast('이 구역에는 개요 번호 모양이 없습니다.', 'error'); return null; }
  } else if (heading.type === 'NUMBER' && doc.numberings?.[heading.id]) editId = heading.id;
  const source = editId != null ? doc.numberings[editId] : { start: 1, levels: Lists.levelsOf(Lists.NUMBER_PRESETS[0]) };
  const work = clone({ start: source.start, levels: source.levels });
  work.levels.forEach(l => { l.cs = csState(doc, l.charShape); });
  let cur = Math.min(Math.max(outline ? heading.level : heading.type === 'NUMBER' ? heading.level : 0, 0), work.levels.length - 1);
  const uses = editId != null ? usesOf(doc, outline ? 'OUTLINE' : 'NUMBER', editId) : 0;

  const lv = work.levels[cur];
  const modes = outline ? [h('div', { class: 'nd-note', id: 'nd-uses',
    text: `구역 ${sec + 1}의 개요 번호입니다. 개요 문단 ${uses}개가 함께 바뀝니다.` })] : [h('div', { class: 'nd-modes' },
    editId != null ? h('label', { class: 'inline' }, h('input', { type: 'radio', name: 'nd-mode', id: 'nd-mode-edit', value: 'edit', checked: true }), ` 이 번호 모양 고치기 (쓰는 문단 ${uses}개 모두 바뀜)`) : '',
    h('label', { class: 'inline' }, h('input', { type: 'radio', name: 'nd-mode', id: 'nd-mode-new', value: 'new', checked: editId == null }), ' 새 번호 모양으로 만들어 적용'))];
  const fields = h('div', { class: 'nd-fields' },
    row('번호 모양', select('nd-numformat', NUM_FORMATS, lv.numFormat)),
    row('번호 서식', h('input', { id: 'nd-format', type: 'text', value: lv.format, maxlength: String(MAX_FORMAT), spellcheck: 'false', autocomplete: 'off' }),
      select('nd-insert', [['', '^n 넣기'], ...work.levels.map((_, k) => [`^${k + 1}`, `^${k + 1} (${k + 1}수준 번호)`])], '')),
    row('시작 번호', number('nd-start', lv.start, { min: 0, max: 65535 })),
    ...headRows('nd', lv),
    ...csRows('nd', lv.cs));
  const preview = h('div', { class: 'nd-preview', id: 'nd-preview', 'aria-label': '미리 보기' });
  const levels = h('select', { id: 'nd-level', class: 'nd-levels', size: String(Math.min(work.levels.length, 10)), 'aria-label': '수준' });

  const dlg = open(editor, {
    id: 'numbering-dialog', title: outline ? '개요 번호 모양' : '문단 번호 모양', okLabel: '설정',
    rows: [...modes, h('div', { class: 'nd-body' }, levels, fields), preview],
    onApply: d => {
      readFields(d);
      const bad = problem();
      if (bad) return bad;
      const done = work.levels.map(l => {
        const { cs, ...rest } = l;
        return { ...rest, charShape: csResolve(editor, cs) };
      });
      const mode = outline ? 'edit' : d.querySelector('input[name="nd-mode"]:checked')?.value;
      if (mode === 'edit') commitDefinition(editor, 'numberings', editId, { ...source, id: editId, start: work.start, levels: done });
      else {
        const id = Lists.addNumbering(editor.doc, done, work.start);
        Lists.applyList(editor, 'NUMBER', id);
      }
      return null;
    },
  });
  dlg.classList.add('num-dialog');

  const readFields = d => {
    const l = work.levels[cur];
    const start = Number(q(d, 'nd-start').value);
    Object.assign(l, headRead(d, 'nd', l), { numFormat: q(d, 'nd-numformat').value, format: q(d, 'nd-format').value,
      start: Number.isFinite(start) ? Math.round(start) : l.start });
    csRead(d, 'nd', l.cs);
  };
  const problem = () => {
    for (const [k, l] of work.levels.entries()) {
      if (l.format.length > MAX_FORMAT) return `${k + 1}수준: 번호 서식은 ${MAX_FORMAT}자까지입니다.`;
      for (const m of l.format.matchAll(/\^(\d+)/g)) if (Number(m[1]) < 1 || Number(m[1]) > work.levels.length) return `${k + 1}수준: ^${m[1]}에 해당하는 수준이 없습니다.`;
      if (!(l.start >= 0 && l.start <= 65535)) return `${k + 1}수준: 시작 번호는 0~65535입니다.`;
    }
    return null;
  };
  const paintLevels = () => {
    levels.replaceChildren(...work.levels.map((l, k) => h('option', { value: String(k), text: `${k + 1}수준  ${sampleText(work.levels, k)}`, selected: k === cur })));
    levels.value = String(cur);
  };
  const paintPreview = () => {
    preview.replaceChildren(...work.levels.map((l, k) => h('div', { class: 'nd-pv-line', text: `${' '.repeat(k * 2)}${sampleText(work.levels, k)} 본문 글 (${k + 1}수준)` })));
  };
  const show = k => {
    cur = k;
    const l = work.levels[k];
    q(dlg, 'nd-numformat').value = l.numFormat;
    q(dlg, 'nd-format').value = l.format;
    q(dlg, 'nd-start').value = String(l.start);
    headWrite(dlg, 'nd', l);
    csWrite(dlg, 'nd', l.cs);
  };
  const refresh = () => { readFields(dlg); paintLevels(); paintPreview(); };
  levels.addEventListener('change', () => { readFields(dlg); show(Number(levels.value)); paintLevels(); });
  for (const id of ['nd-numformat', 'nd-format', 'nd-start', 'nd-align', 'nd-width', 'nd-inst', 'nd-offset', 'nd-offunit', 'nd-autoindent',
    'nd-cs-on', 'nd-cs-size', 'nd-cs-color', 'nd-cs-bold']) {
    q(dlg, id).addEventListener(id === 'nd-format' || id === 'nd-start' ? 'input' : 'change', refresh);
  }
  q(dlg, 'nd-offunit').addEventListener('change', () => {
    // the same distance in the other unit (for a 10 pt character)
    const l = work.levels[cur];
    const wasPct = l.textOffsetPercent !== false;
    const nowPct = q(dlg, 'nd-offunit').value === 'pct';
    if (wasPct !== nowPct) {
      l.textOffset = wasPct ? Math.round(l.textOffset * 10) : Math.round(l.textOffset / 10);
      l.textOffsetPercent = nowPct;
      q(dlg, 'nd-offset').value = String(nowPct ? l.textOffset : pt(l.textOffset));
    }
  });
  q(dlg, 'nd-insert').addEventListener('change', e => {
    const input = q(dlg, 'nd-format');
    if (e.target.value) {
      const at = input.selectionStart ?? input.value.length;
      input.value = input.value.slice(0, at) + e.target.value + input.value.slice(input.selectionEnd ?? at);
      e.target.value = '';
      refresh();
    }
  });
  paintLevels();
  paintPreview();
  return dlg;
}

// ----------------------------------------------------------------------------- 글머리표 모양 --

// The bullet definition fields {char, checkedChar, src, ...head} of the caret's paragraph, or defaults.
function currentBullet(editor) {
  const heading = editor.env.ps(editor.para(editor.sel.focus).ps).heading || { type: 'NONE' };
  const b = heading.type === 'BULLET' ? editor.doc.bullets?.[heading.id] : null;
  return b ? { id: heading.id, ...b } : null;
}

export function openBulletDialog(editor, { upload = null, toast = () => {} } = {}) {
  installStyle();
  const doc = editor.doc;
  const have = currentBullet(editor);
  const st = { char: have?.char || '●', checkedChar: have?.checkedChar || '', src: have?.src || null, ...Lists.BULLET_DEFAULTS, ...(have || {}) };
  st.cs = csState(doc, st.charShape);
  let kind = st.src ? 'image' : st.checkedChar ? 'check' : 'char';
  let editId = have ? have.id : null;
  const uses = id => usesOf(doc, 'BULLET', id);

  const charInput = h('input', { id: 'bd-char', type: 'text', value: st.char, maxlength: '2', spellcheck: 'false', autocomplete: 'off' });
  const checkedInput = h('input', { id: 'bd-checked', type: 'text', value: st.checkedChar || '☑', maxlength: '2', spellcheck: 'false', autocomplete: 'off' });
  const fileInput = h('input', { id: 'bd-file', type: 'file', accept: 'image/png,image/jpeg,image/gif,image/bmp,.png,.jpg,.jpeg,.gif,.bmp' });
  const imageInfo = h('span', { id: 'bd-image-info', class: 'nd-note', text: st.src ? '그림 글머리표입니다.' : '그림을 고르세요.' });
  const kinds = select('bd-kind', [['char', '글머리표 문자'], ['check', '확인용 글머리표 (☐ → ☑)'], ['image', '그림 글머리표']], kind);
  const quick = h('div', { class: 'nd-quick', id: 'bd-quick' });
  const cats = h('select', { id: 'bd-cats', size: '8' });
  const grid = h('div', { class: 'nd-grid', id: 'bd-grid' });
  const picker = h('div', { class: 'nd-picker', id: 'bd-picker', hidden: true }, cats, grid);
  const preview = h('div', { class: 'nd-preview', id: 'bd-preview', 'aria-label': '미리 보기' });
  const existing = Object.values(doc.bullets || {});
  const listBox = h('select', { id: 'bd-list' }, ...existing.map(b => h('option', { value: String(b.id), text: `${b.src ? '🖼' : b.char}  (${uses(b.id)}개 문단)`, selected: b.id === editId })));
  const modeRow = h('div', { class: 'nd-modes' },
    existing.length ? h('label', { class: 'inline' }, h('input', { type: 'radio', name: 'bd-mode', id: 'bd-mode-edit', value: 'edit', checked: editId != null }), ' 고치기') : '',
    existing.length ? listBox : '',
    h('label', { class: 'inline' }, h('input', { type: 'radio', name: 'bd-mode', id: 'bd-mode-new', value: 'new', checked: editId == null }), ' 새 글머리표'));
  const rows = [
    modeRow,
    row('종류', kinds),
    row('글머리표 문자', charInput, h('button', { type: 'button', id: 'bd-pick', text: '문자표…' })),
    row('', quick),
    picker,
    row('눌렀을 때 (확인)', checkedInput),
    row('그림', fileInput, imageInfo),
    ...headRows('bd', st),
    ...csRows('bd', st.cs),
  ];
  const dlg = open(editor, {
    id: 'bullet-dialog', title: '글머리표 모양', okLabel: '설정', rows: [...rows, preview],
    onApply: d => {
      read(d);
      const bad = problem();
      if (bad) return bad;
      const def = {
        char: [...st.char][0], checkedChar: kind === 'check' ? [...st.checkedChar][0] : '', src: kind === 'image' ? st.src : null,
        align: st.align, textOffset: st.textOffset, textOffsetPercent: st.textOffsetPercent, autoIndent: st.autoIndent,
        widthAdjust: st.widthAdjust, useInstWidth: st.useInstWidth, charShape: csResolve(editor, st.cs),
      };
      const mode = d.querySelector('input[name="bd-mode"]:checked')?.value;
      const target = Number(listBox.value);
      if (mode === 'edit' && doc.bullets?.[target]) {
        commitDefinition(editor, 'bullets', target, { ...doc.bullets[target], ...def });
        Lists.applyList(editor, 'BULLET', target);
      } else Lists.applyList(editor, 'BULLET', Lists.bulletId(editor.doc, def));
      return null;
    },
  });
  dlg.classList.add('num-dialog');

  const problem = () => {
    if (!st.char || [...st.char].length !== 1 || st.char.codePointAt(0) > 0xFFFF || st.char.codePointAt(0) < 0x20) return '글머리표 문자는 한 글자(기본 다국어 평면)여야 합니다.';
    if (kind === 'check' && ([...st.checkedChar].length !== 1 || st.checkedChar.codePointAt(0) > 0xFFFF)) return '확인했을 때 보일 문자를 한 글자로 쓰세요.';
    if (kind === 'image' && !st.src) return '그림을 고르세요.';
    return null;
  };
  const read = d => {
    st.char = charInput.value;
    st.checkedChar = checkedInput.value;
    kind = kinds.value;
    Object.assign(st, headRead(d, 'bd', st));
    csRead(d, 'bd', st.cs);
  };
  const paint = () => {
    read(dlg);
    q(dlg, 'bd-checked').closest('.row').hidden = kind !== 'check';
    fileInput.closest('.row').hidden = kind !== 'image';
    charInput.closest('.row').hidden = kind === 'image' && false;
    const first = [...st.char][0] || '';
    const line = (text, extra = '') => h('div', { class: 'nd-pv-line' }, ...(kind === 'image' && st.src
      ? [h('img', { class: 'bi', src: editor.binUrl(st.src), alt: '' })] : [kind === 'check' ? `${first}  ` : `${first} `]), `${text}${extra}`);
    preview.replaceChildren(line('첫째 항목'), line('둘째 항목'),
      ...(kind === 'check' ? [h('div', { class: 'nd-pv-line', text: `${[...st.checkedChar][0] || ''}  확인한 항목` })] : []));
    for (const b of quick.children) b.setAttribute('aria-pressed', b.textContent === first ? 'true' : 'false');
  };
  QUICK_BULLETS.forEach(ch => {
    const b = h('button', { type: 'button', text: ch, title: `글머리표 ${ch}`, 'data-char': ch });
    b.addEventListener('click', () => {
      charInput.value = ch;
      const pair = QUICK_CHECKS.find(([a]) => a === ch);
      if (pair) checkedInput.value = pair[1];
      paint();
    });
    quick.append(b);
  });
  const groups = [...(recentChars() ? [{ id: 'recent', label: '최근 사용한 문자', chars: recentChars() }] : []), ...charGroups()];
  groups.forEach((g, i) => cats.append(h('option', { value: String(i), text: g.label })));
  cats.value = '0';
  const fill = () => {
    grid.replaceChildren(...[...groups[Number(cats.value)].chars].map(ch => {
      const b = h('button', { type: 'button', text: ch, title: `U+${ch.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')}`, 'data-char': ch });
      b.addEventListener('click', () => { charInput.value = ch; rememberChars(ch); paint(); });
      return b;
    }));
  };
  cats.addEventListener('change', fill);
  fill();
  q(dlg, 'bd-pick').addEventListener('click', () => { picker.hidden = !picker.hidden; });
  fileInput.addEventListener('change', async () => {
    const file = fileInput.files?.[0];
    if (!file) return;
    if (!upload) { imageInfo.textContent = '이 화면에서는 그림을 올릴 수 없습니다.'; return; }
    try {
      const got = await upload(file);
      st.src = got.id;
      imageInfo.textContent = `${file.name} (${got.width}×${got.height})`;
      kinds.value = 'image';
      paint();
    } catch (err) {
      imageInfo.textContent = err.message;
      toast(err.message, 'error');
    }
  });
  const loadFrom = b => {
    Object.assign(st, Lists.BULLET_DEFAULTS, b);
    st.cs = csState(editor.doc, b.charShape ?? null);
    charInput.value = b.char;
    checkedInput.value = b.checkedChar || '☑';
    kinds.value = b.src ? 'image' : b.checkedChar ? 'check' : 'char';
    headWrite(dlg, 'bd', st);
    csWrite(dlg, 'bd', st.cs);
    imageInfo.textContent = b.src ? '그림 글머리표입니다.' : '그림을 고르세요.';
    paint();
  };
  listBox.addEventListener('change', () => {
    const b = doc.bullets[Number(listBox.value)];
    if (b) { const edit = q(dlg, 'bd-mode-edit'); if (edit) edit.checked = true; loadFrom(b); }
  });
  for (const id of ['bd-char', 'bd-checked', 'bd-kind', 'bd-align', 'bd-width', 'bd-inst', 'bd-offset', 'bd-offunit', 'bd-autoindent',
    'bd-cs-on', 'bd-cs-size', 'bd-cs-color', 'bd-cs-bold']) {
    q(dlg, id).addEventListener(id === 'bd-char' || id === 'bd-checked' ? 'input' : 'change', paint);
  }
  paint();
  return dlg;
}

// ----------------------------------------------------------------------- 확인용 글머리표 --

export const isCheckable = b => !!(b && b.checkedChar);
export const isChecked = b => isCheckable(b) && CHECKED_GLYPHS.has(b.char);

// Check or uncheck the bullet of paragraph `para` of `list` (and of the other selected paragraphs when it is selected).
// Returns true when something changed.
export function toggleCheck(editor, list = null, para = null) {
  const doc = editor.doc;
  const targets = [];
  if (list != null) targets.push({ list, para });
  else {
    const sel = editor.selectedParas();
    for (let i = sel.from; i <= sel.to; i++) targets.push({ list: sel.list, para: i });
  }
  // one answer for the group: the first paragraph decides whether the group is checked or unchecked
  const first = targets.map(t => paragraphBullet(editor, t)).find(Boolean);
  if (!first) return false;
  const want = !isChecked(first);
  let changed = false;
  let next = doc;
  for (const t of targets) {
    const b = paragraphBullet(editor, t, next);
    if (!b || isChecked(b) === want) continue;
    const id = Lists.bulletId(next, { ...b, char: b.checkedChar, checkedChar: b.char });
    const p = M.paragraphsOf(next, t.list)[t.para];
    const ps = editor.derive(next.paraShapes, p.ps, { heading: { ...editor.env.ps(p.ps).heading, id } });
    next = M.withPara(next, t.list, t.para, { ...p, ps });
    changed = true;
  }
  if (changed) editor.commit(next, editor.sel);
  return changed;
}

function paragraphBullet(editor, t, doc = editor.doc) {
  const p = M.paragraphsOf(doc, t.list)[t.para];
  const shape = doc.paraShapes[p.ps];
  const h2 = shape?.heading;
  const b = h2?.type === 'BULLET' ? doc.bullets?.[h2.id] : null;
  return isCheckable(b) ? b : null;
}

// The line entry (flatten) whose bullet is under the pointer, for a checkable bullet only.
function bulletAt(editor, clientX, clientY) {
  const s = editor.scale();
  for (let i = 0; i < editor.pageEls.length; i++) {
    const r = editor.pageEls[i].getBoundingClientRect();
    if (clientY < r.top || clientY > r.bottom || clientX < r.left || clientX > r.right) continue;
    const x = (clientX - r.left) / s;
    const y = (clientY - r.top) / s;
    for (const e of flatten(editor.layout.pages[i], editor.env)) {
      const pre = e.k === 'line' && e.line.prefix;
      if (!pre || y < e.y || y > e.y + Math.max(e.line.height, e.line.ascent + e.line.descent)) continue;
      const x0 = e.x + e.line.x0 + (pre.dx || 0);
      if (x >= x0 - 20 && x <= x0 + pre.tw + 20 && paragraphBullet(editor, { list: e.list, para: e.pi })) return e;
    }
  }
  return null;
}

// ------------------------------------------------------------------------------ setup / commands --

export function setupNumberingUi({ editor, upload, toast }) {
  installStyle();
  // a click on a checkbox bullet checks it (capture: before the editor places the caret)
  editor.pagesEl.addEventListener('mousedown', e => {
    if (e.button !== 0 || e.shiftKey || e.detail > 1) return;
    const hit = bulletAt(editor, e.clientX, e.clientY);
    if (!hit) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    editor.focus();
    toggleCheck(editor, hit.list, hit.pi);
  }, true);
  // 한글's style shortcuts [추정]: Ctrl+3..9 → 개요 1..7 (Ctrl+1 바탕글, Ctrl+2 본문)
  window.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229 || document.querySelector('dialog[open]')) return;
    const digit = /^(?:Digit|Numpad)([1-9])$/.exec(e.code)?.[1] ?? (/^[1-9]$/.test(e.key) ? e.key : null);
    if (!e.ctrlKey || e.altKey || e.shiftKey || e.metaKey || !digit) return;
    if (document.activeElement && document.activeElement !== editor.input && document.activeElement !== document.body
      && /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement.tagName)) return;
    e.preventDefault();
    applyDigit(editor, Number(digit));
  });
  return { openNumbering: o => openNumberingDialog(editor, { toast, ...o }), openBullet: () => openBulletDialog(editor, { upload, toast }) };
}

// Ctrl+1 바탕글, Ctrl+2 본문, Ctrl+3..9 개요 1..7.
export function applyDigit(editor, digit) {
  if (digit >= 3) { Lists.applyOutline(editor, digit - 2); return; }
  const name = digit === 1 ? '바탕글' : '본문';
  const st = (editor.doc.styles || []).find(s => !s.deleted && s.type === 'PARA' && s.name === name);
  if (st) editor.applyStyle(st.id);
}

export function defineNumberingCommands(registry, app) {
  const cmds = [
    { id: 'format.numdlg', label: '문단 번호 모양', menuLabel: '문단 번호 모양…', tip: '문단 번호 모양: 수준별 번호 모양·서식·시작 번호·정렬·간격을 고치거나 새로 만듭니다',
      icon: '<path d="M3 5h2v4 M3 13h3l-3 3h3 M9 6h8 M9 14h8"/>', run: () => app.numbering().openNumbering({ outline: false }) },
    { id: 'format.outlinedlg', label: '개요 번호 모양', menuLabel: '개요 번호 모양…', tip: '개요 번호 모양: 구역의 개요 1~7 번호를 고칩니다',
      icon: '<path d="M3 4h3 M7 4h10 M5 9h3 M9 9h8 M7 14h3 M11 14h6"/>', run: () => app.numbering().openNumbering({ outline: true }) },
    { id: 'format.bulletdlg', label: '글머리표 모양', menuLabel: '글머리표 모양…', tip: '글머리표 모양: 문자·그림·확인용 글머리표를 고르거나 만듭니다',
      icon: '<circle cx="4" cy="6" r="1.4"/><path d="M8 6h9 M4 12h.1 M8 12h9"/><path d="M3 15l1 1 2-3"/>', run: () => app.numbering().openBullet() },
    { id: 'format.check', label: '확인용 글머리표 확인/해제', menuLabel: '확인용 글머리표 확인/해제', noRibbon: true, shortcut: '글머리표를 누르기',
      run: ({ editor }) => toggleCheck(editor), enabled: ctx => { const b = ctx.editor.doc.bullets?.[ctx.st?.paraShape?.heading?.id]; return ctx.st?.paraShape?.heading?.type === 'BULLET' && isCheckable(b); } },
    ...[0, 1, 2, 3, 4, 5, 6, 7].map(n => ({
      id: `format.outline.${n}`, label: n ? `개요 ${n}` : '개요 없음', menuLabel: n ? `개요 ${n}` : '개요 해제 (바탕글)', noRibbon: true,
      shortcut: n ? `Ctrl+${n + 2}` : undefined,
      run: ({ editor }) => Lists.applyOutline(editor, n),
      checked: ctx => (n ? ctx.st?.paraShape?.heading?.type === 'OUTLINE' && ctx.st.paraShape.heading.level === n - 1 : false),
    })),
  ];
  registry.define(cmds);
}
