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

function levelsOf(preset) {
  return [preset.first, ...CASCADE].map(([numFormat, format], k) => ({
    level: k + 1, start: 1, align: 'LEFT', numFormat, format, textOffset: 50, textOffsetPercent: true, charShape: null,
  }));
}

const nextId = table => Object.keys(table || {}).reduce((m, k) => Math.max(m, Number(k)), 0) + 1;

// The id of a bullet showing `char`; adds the definition when the document has none.
export function bulletId(doc, char) {
  if (!doc.bullets) doc.bullets = {};
  for (const [id, b] of Object.entries(doc.bullets)) if (b.char === char) return Number(id);
  const id = nextId(doc.bullets);
  doc.bullets[id] = { id, char };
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

function applyList(editor, type, id) {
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

// 한 수준 증가/감소 for the bullet, number and outline paragraphs among the selected.
export function shiftLevel(editor, delta) {
  editor.formatParas(shape => {
    const old = headingOf(shape);
    if (old.type === 'NONE') return null;
    const level = Math.max(0, Math.min(MAX_LEVEL, old.level + delta));
    if (level === old.level) return null;
    return headingChanges(shape, { ...old, level });
  });
}
