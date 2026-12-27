// Bullets and paragraph numbering (한글's 서식 > 글머리표 / 문단 번호 / 수준).
//
// A paragraph's shape carries `heading = {type: NONE|OUTLINE|NUMBER|BULLET, id, level}`
// (level 0..6 for levels 1..7). Bullet/numbering definitions live in doc.bullets /
// doc.numberings and only grow, like shapes; saving adds the new ones (see
// app/common.py). Changing a level also moves the left margin by LEVEL_INDENT.

import * as M from './model.js';

export const LEVEL_INDENT = 2000; // HWPUNIT per level, applied to the left margin
export const MAX_LEVEL = 6;

export const BULLET_CHARS = ['●', '■', '◆', '▶', '✓', '-', '※', '○', '□', '◇', '★', '•'];

// What a numbering shows from level 2 on (한글's default 문단 번호 / 개요 번호).
const CASCADE = [['HANGUL_SYLLABLE', '^2.'], ['DIGIT', '^3)'], ['HANGUL_SYLLABLE', '^4)'], ['DIGIT', '(^5)'],
  ['HANGUL_SYLLABLE', '(^6)'], ['CIRCLED_DIGIT', '^7']];

export const NUMBER_PRESETS = [
  { label: '1. 가. 1) 가) (1) (가) ①', first: ['DIGIT', '^1.'] },
  { label: '1) 2) 3)', first: ['DIGIT', '^1)'] },
  { label: '(1) (2) (3)', first: ['DIGIT', '(^1)'] },
  { label: '가. 나. 다.', first: ['HANGUL_SYLLABLE', '^1.'] },
  { label: '가) 나) 다)', first: ['HANGUL_SYLLABLE', '^1)'] },
  { label: '① ② ③', first: ['CIRCLED_DIGIT', '^1'] },
  { label: 'I. II. III.', first: ['ROMAN_CAPITAL', '^1.'] },
  { label: 'A. B. C.', first: ['LATIN_CAPITAL', '^1.'] },
];

const NONE = { type: 'NONE', id: 0, level: 0 };
const headingOf = shape => shape.heading || NONE;
const isList = h => h.type === 'NUMBER' || h.type === 'BULLET';

export function levelsOf(preset) {
  return [preset.first, ...CASCADE].map(([numFormat, format], k) => ({
    level: k + 1, start: 1, align: 'LEFT', numFormat, format, textOffset: 50, textOffsetPercent: true, charShape: null,
    autoIndent: true, widthAdjust: 0, useInstWidth: true,
  }));
}

// Numbering 0: 한글's own, which no file defines: 1. / 1.1. / 1.1.1. ... Paragraphs of type NUMBER with id 0 and outline
// paragraphs of a section whose outline numbering is 0 share it and its counters [관찰: 한글 뷰어, HWPX and HWP].
const BUILTIN = { id: 0, start: 1, levels: Array.from({ length: 10 }, (_, k) => ({
  level: k + 1, start: 1, align: 'LEFT', numFormat: 'DIGIT', format: Array.from({ length: k + 1 }, (_x, i) => `^${i + 1}.`).join(''),
  textOffset: 50, textOffsetPercent: true, charShape: null, autoIndent: true, widthAdjust: 0, useInstWidth: true,
})) };
export const numberingOf = (doc, id) => doc.numberings?.[id] || (id === 0 ? BUILTIN : null);

// A new numbering made of `levels` (see app/numbering.py); its id.
export function addNumbering(doc, levels, start = 1) {
  if (!doc.numberings) doc.numberings = {};
  const id = nextId(doc.numberings);
  doc.numberings[id] = { id, start, levels };
  return id;
}

const nextId = table => Object.keys(table || {}).reduce((m, k) => Math.max(m, Number(k)), 0) + 1;

// Fields of a bullet definition (see app/numbering.py) and their defaults.
export const BULLET_DEFAULTS = { checkedChar: '', src: null, align: 'LEFT', textOffset: 50, textOffsetPercent: true, autoIndent: true,
  widthAdjust: 0, useInstWidth: false, charShape: null };
const BULLET_FIELDS = ['char', ...Object.keys(BULLET_DEFAULTS)];
const sameBullet = (a, b) => BULLET_FIELDS.every(k => (a[k] ?? BULLET_DEFAULTS[k]) === (b[k] ?? BULLET_DEFAULTS[k]));

// The id of a bullet equal to `def` ({char, ...fields}, or just the character); adds the definition when the
// document has none. A plain character matches a bullet that only shows that character.
export function bulletId(doc, def) {
  if (!doc.bullets) doc.bullets = {};
  const want = typeof def === 'string' ? { char: def } : def;
  for (const [id, b] of Object.entries(doc.bullets)) if (sameBullet(b, want)) return Number(id);
  const id = nextId(doc.bullets);
  doc.bullets[id] = { ...BULLET_DEFAULTS, ...want, id };
  return id;
}

// A numbering of `preset`. A new definition makes the numbering start at 1
// (한글 counts on for the same numbering id), so it is made unless `reuse` names
// a numbering of the same look that the list continues.
export function numberingId(doc, preset, reuse = 0) {
  if (!doc.numberings) doc.numberings = {};
  const same = n => n.levels?.[0]?.numFormat === preset.first[0] && n.levels[0].format === preset.first[1];
  if (reuse && doc.numberings[reuse] && same(doc.numberings[reuse])) return reuse;
  const id = nextId(doc.numberings);
  doc.numberings[id] = { id, start: 1, levels: levelsOf(preset) };
  return id;
}

// The preset a numbering matches (for the picker), or null.
export function presetOf(doc, id) {
  const l = doc.numberings?.[id]?.levels?.[0];
  return l ? NUMBER_PRESETS.find(p => p.first[0] === l.numFormat && p.first[1] === l.format) || null : null;
}

function headingChanges(shape, heading) {
  const old = headingOf(shape);
  const off = h => (isList(h) ? h.level * LEVEL_INDENT : 0);
  const out = { heading };
  const left = Math.max(0, shape.left + off(heading) - off(old));
  if (left !== shape.left) out.left = left;
  return out;
}

// The heading state of the selected paragraphs: {type, level} of the first one,
// and whether every one of them has that type.
export function stateOf(editor) {
  const { list, from, to } = editor.selectedParas();
  const paras = M.paragraphsOf(editor.doc, list);
  const first = headingOf(editor.env.ps(paras[from].ps));
  let all = true;
  for (let i = from; i <= to; i++) if (headingOf(editor.env.ps(paras[i].ps)).type !== first.type) all = false;
  return { type: first.type, level: first.level, id: first.id, all };
}

const last = { char: '●', preset: NUMBER_PRESETS[0] };

export function applyList(editor, type, id) {
  editor.formatParas(shape => {
    const old = headingOf(shape);
    const level = isList(old) || old.type === 'OUTLINE' ? Math.min(old.level, MAX_LEVEL) : 0;
    return headingChanges(shape, { type, id, level });
  });
}

// The toolbar button (no `char`) toggles the last bullet; a picked `char` is applied.
export function toggleBullet(editor, char = null) {
  const st = stateOf(editor);
  if (!char && st.type === 'BULLET' && st.all) {
    editor.formatParas(shape => headingChanges(shape, NONE));
    return;
  }
  if (char) last.char = char;
  applyList(editor, 'BULLET', bulletId(editor.doc, last.char));
}

export function toggleNumber(editor, preset = null) {
  const st = stateOf(editor);
  const doc = editor.doc;
  if (!preset && st.type === 'NUMBER' && st.all) {
    editor.formatParas(shape => headingChanges(shape, NONE));
    return;
  }
  if (preset) last.preset = preset;
  if (st.type === 'NUMBER' && st.all && presetOf(doc, st.id) === last.preset) return;
  // continue the numbering of the paragraph above when it has one
  const { list, from } = editor.selectedParas();
  const above = from > 0 ? headingOf(editor.env.ps(M.paragraphsOf(doc, list)[from - 1].ps)) : NONE;
  applyList(editor, 'NUMBER', numberingId(doc, last.preset, above.type === 'NUMBER' ? above.id : 0));
}

// ------------------------------------------------------------------ 개요 --
//
// 개요 N paragraphs: the paragraph shape of the 개요 N style carries heading {OUTLINE, id 0, level N-1}; the numbers come
// from the numbering the section names (`sections[k].outline`, edited by the 개요 번호 모양 dialog, numdlg.js).
// Applying a level applies the 개요 N style (paragraph and character shape, as 한글 does) when the document has it,
// else only the heading is set. 한 수준 증가/감소 of an outline paragraph moves to the next style the same way.

const OUTLINE_NAME = /^(?:개요|Outline)\s*(\d+)$/i;
export const MAX_OUTLINE = 9;

// The 개요 `n` (1..10) style of the document whose shape really is an outline of that level, or null.
export function outlineStyle(doc, n) {
  for (const st of doc.styles || []) {
    if (st.deleted || st.type !== 'PARA') continue;
    const m = OUTLINE_NAME.exec(st.name || '') || OUTLINE_NAME.exec(st.engName || '');
    const h = m && Number(m[1]) === n ? doc.paraShapes[st.paraShape]?.heading : null;
    if (h && h.type === 'OUTLINE' && h.level === n - 1) return st;
  }
  return null;
}

// The deepest level (0-based) a paragraph of heading `h` in list `list` can have.
export function maxLevel(doc, h, list) {
  if (!h || h.type !== 'OUTLINE') return MAX_LEVEL;
  const sec = M.indexOf(doc).lists.get(list)?.sec ?? 0;
  const num = doc.numberings?.[doc.sections[sec]?.outline];
  return Math.max(MAX_LEVEL, Math.min(MAX_OUTLINE, (num?.levels.length ?? 7) - 1));
}

// `p` with style `st` applied the way Editor.applyStyle does for one paragraph.
function styled(doc, p, st) {
  const csOk = doc.charShapes[st.charShape] && !doc.charShapes[st.charShape].gap;
  const items = csOk ? p.items.map(it => (M.zeroWidth(it) ? it : { ...it, cs: st.charShape })) : p.items;
  return { ...p, st: st.id, ps: doc.paraShapes[st.paraShape] ? st.paraShape : p.ps, items: M.mergeItems(items), ecs: csOk ? st.charShape : p.ecs };
}

// Change every selected paragraph with fn(paragraph, doc) → paragraph, as one edit.
function mapSelected(editor, fn) {
  let doc = editor.doc;
  for (const { s, e } of editor.formatTargets()) {
    const paras = M.paragraphsOf(doc, s.list).slice();
    let changed = false;
    for (let pi = s.para; pi <= e.para; pi++) {
      const next = fn(paras[pi], doc, s.list);
      if (next !== paras[pi]) { paras[pi] = next; changed = true; }
    }
    if (changed) doc = M.withList(doc, s.list, paras);
  }
  if (doc !== editor.doc) editor.commitKeepBlock(doc);
}

function outlinePara(editor, p, doc, n) {
  const st = outlineStyle(doc, n);
  if (st) return styled(doc, p, st);
  const shape = editor.env.ps(p.ps);
  return { ...p, ps: editor.derive(doc.paraShapes, p.ps, headingChanges(shape, { type: 'OUTLINE', id: 0, level: n - 1 })) };
}

// Make the selected paragraphs 개요 `n` (1..10); n = 0 takes the outline off (the first style, 바탕글).
export function applyOutline(editor, n) {
  mapSelected(editor, (p, doc) => {
    if (n > 0) return outlinePara(editor, p, doc, n);
    const shape = editor.env.ps(p.ps);
    if (headingOf(shape).type !== 'OUTLINE') return p;
    const base = (doc.styles || []).find(st => st.id === 0 && !st.deleted);
    return base ? styled(doc, p, base) : { ...p, ps: editor.derive(doc.paraShapes, p.ps, headingChanges(shape, NONE)) };
  });
}

// 한 수준 증가/감소 for the bullet, number and outline paragraphs among the selected.
export function shiftLevel(editor, delta) {
  mapSelected(editor, (p, doc, list) => {
    const shape = editor.env.ps(p.ps);
    const old = headingOf(shape);
    if (old.type === 'NONE') return p;
    const level = Math.max(0, Math.min(maxLevel(doc, old, list), old.level + delta));
    if (level === old.level) return p;
    if (old.type === 'OUTLINE') return outlinePara(editor, p, doc, level + 1);
    return { ...p, ps: editor.derive(doc.paraShapes, p.ps, headingChanges(shape, { ...old, level })) };
  });
}
