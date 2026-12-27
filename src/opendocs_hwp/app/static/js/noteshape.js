// 각주/미주 모양 (쪽 → 각주/미주 모양): number shape, decoration characters, start number, numbering, position,
// separator line and spaces of the footnotes and endnotes of a section. They are `sections[k].noteShapes
// {footnote, endnote}` in the model (app/notes.py) and the layout follows them (layout.js noteShapeOf, noteNumber,
// noteGaps, noteRule): the numbers in the text and in the notes, the separator, the spaces, 쪽마다 새로 numbering and
// the endnotes at the end of the section. 위치 EACH_COLUMN / RIGHT_MOST_COLUMN and `beneath` are saved but the
// layout always puts the footnotes at the bottom of the page over the full width [추정: only multi-column text differs].

import { h, select, number, row, open } from './dlgkit.js';
import * as U from './units.js';
import { LINE_TYPES, WIDTHS, mm, toUnits } from './borders.js';
import { noteShapeOf } from './layout.js';

export const NOTE_FORMATS = [
  ['DIGIT', '1, 2, 3'], ['CIRCLED_DIGIT', '①, ②, ③'], ['ROMAN_CAPITAL', 'I, II, III'], ['ROMAN_SMALL', 'i, ii, iii'],
  ['LATIN_CAPITAL', 'A, B, C'], ['LATIN_SMALL', 'a, b, c'], ['CIRCLED_LATIN_CAPITAL', 'Ⓐ, Ⓑ, Ⓒ'],
  ['CIRCLED_LATIN_SMALL', 'ⓐ, ⓑ, ⓒ'], ['HANGUL_SYLLABLE', '가, 나, 다'], ['CIRCLED_HANGUL_SYLLABLE', '㉮, ㉯, ㉰'],
  ['HANGUL_JAMO', 'ㄱ, ㄴ, ㄷ'], ['CIRCLED_HANGUL_JAMO', '㉠, ㉡, ㉢'], ['HANGUL_PHONETIC', '일, 이, 삼'],
  ['IDEOGRAPH', '一, 二, 三'], ['CIRCLED_IDEOGRAPH', '㊀, ㊁, ㊂'],
  ['SYMBOL', '기호 (*, †, ‡, §)'], ['USER_CHAR', '사용자 문자'],
];
const FULL_LENGTH = 14692344;
const NUMBERINGS = [['CONTINUOUS', '앞 구역에 이어서'], ['ON_SECTION', '구역마다 새로 시작'], ['ON_PAGE', '쪽마다 새로 시작']];
const PLACES = {
  footnote: [['EACH_COLUMN', '각 단마다'], ['MERGED_COLUMN', '통단'], ['RIGHT_MOST_COLUMN', '가장 오른쪽 단']],
  endnote: [['END_OF_DOCUMENT', '문서의 마지막'], ['END_OF_SECTION', '구역의 마지막']],
};

// What a section without a stored shape starts from (the same as app/notes.py DEFAULT).
export const DEFAULT_SHAPES = {
  footnote: { format: 'DIGIT', userChar: '', prefix: '', suffix: ')', sup: false, start: 1, numbering: 'CONTINUOUS',
    place: 'EACH_COLUMN', beneath: false, lineLength: -1, lineType: 'SOLID', lineWidth: '0.12 mm', lineColor: '#000000',
    above: 850, below: 567, between: 283 },
  endnote: { format: 'DIGIT', userChar: '', prefix: '', suffix: ')', sup: false, start: 1, numbering: 'CONTINUOUS',
    place: 'END_OF_DOCUMENT', beneath: false, lineLength: 14692344, lineType: 'SOLID', lineWidth: '0.12 mm',
    lineColor: '#000000', above: 850, below: 567, between: 0 },
};

const methods = {
  // The shapes of section `si` (the file's, else the defaults).
  noteShapes(si = this.focusSection()) {
    return {
      footnote: { ...DEFAULT_SHAPES.footnote, ...noteShapeOf(this.doc, si, 'footnote') },
      endnote: { ...DEFAULT_SHAPES.endnote, ...noteShapeOf(this.doc, si, 'endnote') },
    };
  },

  // Set the shapes {footnote, endnote} of the sections `sis`. Returns false when nothing changes.
  setNoteShapes(sis, shapes) {
    let changed = false;
    const sections = this.doc.sections.map((s, i) => {
      if (!sis.includes(i)) return s;
      const old = this.noteShapes(i);
      const next = { footnote: shapes.footnote || old.footnote, endnote: shapes.endnote || old.endnote };
      if (JSON.stringify(next) === JSON.stringify(old) && s.noteShapes) return s;
      changed = true;
      return { ...s, noteShapes: next };
    });
    if (!changed) return false;
    this.commit({ ...this.doc, sections }, this.sel);
    return true;
  },
};

export function installNoteShapes(Editor) {
  Object.assign(Editor.prototype, methods);
}

// ------------------------------------------------------------------ UI --

const chk = (id, label, on) => h('label', { class: 'inline' }, h('input', { id, type: 'checkbox', checked: !!on }), ` ${label}`);

function rowsFor(p, kind, s) {
  // 한글 writes -4 or a huge number (the longest line) for 'whole width'; the others see noteRule in layout.js
  const n = s.lineLength;
  const lenMode = n < 0 && n > -4 ? String(n) : n === 0 ? '0' : n < 0 || n >= FULL_LENGTH / 2 ? 'full' : 'custom';
  return [
    row('번호 모양', select(`${p}-format`, NOTE_FORMATS.some(f => f[0] === s.format) ? NOTE_FORMATS : [...NOTE_FORMATS, [s.format, s.format]], s.format)),
    row('사용자 문자', h('input', { id: `${p}-userChar`, type: 'text', maxlength: '1', value: s.userChar, class: 'num' })),
    row('앞 장식 문자', h('input', { id: `${p}-prefix`, type: 'text', maxlength: '1', value: s.prefix, class: 'num' })),
    row('뒤 장식 문자', h('input', { id: `${p}-suffix`, type: 'text', maxlength: '1', value: s.suffix, class: 'num' })),
    row('', chk(`${p}-sup`, '주석 안의 번호를 위 첨자로', s.sup)),
    row('시작 번호', number(`${p}-start`, s.start, { min: 1, max: 65535 })),
    row('번호 매기기', select(`${p}-numbering`, kind === 'footnote' ? NUMBERINGS : NUMBERINGS.slice(0, 2), s.numbering)),
    row('위치', select(`${p}-place`, PLACES[kind], s.place)),
    row('', chk(`${p}-beneath`, '본문 바로 아래에 이어서 놓기', s.beneath)),
    row('구분선 종류', select(`${p}-lineType`, LINE_TYPES, s.lineType)),
    row('구분선 굵기', select(`${p}-lineWidth`, WIDTHS.map(w => [`${w} mm`, `${w} mm`]), s.lineWidth)),
    row('구분선 색', h('input', { id: `${p}-lineColor`, type: 'color', value: s.lineColor })),
    row('구분선 길이', select(`${p}-lineMode`, [['-1', '5 cm'], ['-2', '2 cm'], ['-3', '단 너비의 1/3'], ['full', '단 너비'],
      ['custom', U.tr('길이 지정 (mm)')], ['0', '없음']], lenMode),
      number(`${p}-lineMm`, lenMode === 'custom' ? mm(s.lineLength) : U.fromMm(40), { min: 0, max: U.fromMm(400), step: U.step() })),
    row(U.tr('구분선 위 간격 (mm)'), number(`${p}-above`, mm(s.above), { min: 0, max: U.fromMm(100), step: U.step() })),
    row(U.tr('구분선 아래 간격 (mm)'), number(`${p}-below`, mm(s.below), { min: 0, max: U.fromMm(100), step: U.step() })),
    row(U.tr('주석 사이 간격 (mm)'), number(`${p}-between`, mm(s.between), { min: 0, max: U.fromMm(100), step: U.step() })),
  ];
}

function readShape(d, p, old) {
  const q = k => d.querySelector(`#${p}-${k}`);
  const units = (k, what) => {
    const v = Number(q(k).value);
    if (!Number.isFinite(v) || v < 0) throw new Error(`${what}을(를) 0 이상으로 쓰세요.`);
    const u = toUnits(v);
    if (u > 32767) throw new Error(`${what}이(가) 너무 큽니다.`);
    return u;
  };
  const start = Math.round(Number(q('start').value));
  if (!(start >= 1 && start <= 65535)) throw new Error('시작 번호는 1에서 65535 사이여야 합니다.');
  const format = q('format').value;
  if (format === 'USER_CHAR' && !q('userChar').value) throw new Error('사용자 문자를 넣으세요.');
  const mode = q('lineMode').value;
  const lineLength = mode === 'custom' ? toUnits(Number(q('lineMm').value)) : mode !== 'full' ? Number(mode) : old.lineLength === -4 ? -4 : FULL_LENGTH;
  if (!Number.isFinite(lineLength)) throw new Error('구분선 길이를 숫자로 쓰세요.');
  return {
    format, userChar: q('userChar').value, prefix: q('prefix').value, suffix: q('suffix').value, sup: q('sup').checked,
    start, numbering: q('numbering').value, place: q('place').value, beneath: q('beneath').checked, lineLength,
    lineType: q('lineType').value, lineWidth: q('lineWidth').value, lineColor: q('lineColor').value.toLowerCase(),
    above: units('above', '구분선 위 간격'), below: units('below', '구분선 아래 간격'), between: units('between', '주석 사이 간격'),
  };
}

export function openNoteShapeDialog(editor) {
  const si = editor.focusSection();
  const cur = editor.noteShapes(si);
  return open(editor, {
    id: 'noteshape-dialog', title: `각주/미주 모양 (${si + 1}구역)`, okLabel: '설정',
    tabs: [
      ['각주', rowsFor('fn', 'footnote', cur.footnote)],
      ['미주', rowsFor('en', 'endnote', cur.endnote)],
      ['적용', [row('', chk('ns-all', '모든 구역에 적용', false))]],
    ],
    onApply: d => {
      const shapes = { footnote: readShape(d, 'fn', cur.footnote), endnote: readShape(d, 'en', cur.endnote) };
      const all = d.querySelector('#ns-all').checked;
      editor.setNoteShapes(all ? editor.doc.sections.map((_, i) => i) : [si], shapes);
      return null;
    },
  });
}

export function defineNoteCommands(registry, app) {
  registry.define([
    { id: 'page.noteShape', el: 'pg-noteshape', label: '각주/미주 모양', menuLabel: '각주/미주 모양…',
      tip: '각주/미주 모양 (번호 모양, 장식 문자, 구분선, 간격, 위치)', run: () => openNoteShapeDialog(app.editor), keepFocus: true,
      icon: '<path d="M4 4h12 M4 8h12 M4 13h5 M4 16h12"/><path d="M4 11.5h6" stroke-dasharray="1.5 1"/>' },
  ]);
}
