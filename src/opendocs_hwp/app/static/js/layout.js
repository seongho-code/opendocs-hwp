// Layout: paragraphs → lines, tables, pages. Every length is in HWPUNIT
// (1/7200 inch), the unit of the document itself.
//
// layoutDocument(doc, env) returns pages; flatten(page) turns a page into an
// absolute display list used both for drawing and for hit testing.

import { width100, glyphScale, langOf, isCJK, shownChar, ksWidth, spaceEm } from './fonts.js';
import { zeroWidth, OBJECT_KINDS, paraSig } from './model.js';
import { numberingOf } from './lists.js';
import { chainsOf } from './linkbox.js';
import { addParaBoxes, visibleBorderFill } from './parabox.js';
import { hasMarks, itemStates, displayFor, hidesParaMark, trackShapeId, trackShape, TRACKED_CONTROLS } from './trackmodel.js';

// Text left out of the view of the tracked changes (변경 내용 표시: 최종본 / 원본) is laid out as zero-width
// hidden atoms (`trk`), see atomsOf.
const HIDDEN_TRACK = { kind: 'trackHidden' };
import { tabWidth } from './tabs.js';
import { zoneRects } from './tables.js';
import { numberLines, lineNumberEntries } from './linenumber.js';
import { dutmalLayout, composeLayout, hasTextObj } from './textobj-draw.js';
import { splitAt, keepNeed } from './keeps.js';
import { isVertical, fillsSquare, lineRect, thickOf } from './vertical.js';

// useStored: break lines where the file's stored line layout says (off: measure only).
const INVISIBLE = new Set(['secd', 'cold', 'header', 'footer', 'pageNum', 'pageHiding', 'newNum', 'bookmark', 'fieldEnd']);
export const options = { useStored: true };

export const MM = 7200 / 25.4;

// ---------------------------------------------------------------- numbers --

const CIRCLED = '①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳';
const HANGUL_SYLLABLE = '가나다라마바사아자차카타파하';
const CIRCLED_HANGUL_SYLLABLE = '㉮㉯㉰㉱㉲㉳㉴㉵㉶㉷㉸㉹㉺㉻';
const HANGUL_JAMO = 'ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ';
const CIRCLED_HANGUL_JAMO = '㉠㉡㉢㉣㉤㉥㉦㉧㉨㉩㉪㉫㉬㉭';
const HANGUL_PHONETIC = ['일', '이', '삼', '사', '오', '육', '칠', '팔', '구', '십'];
const IDEOGRAPH = '一二三四五六七八九十';
const CIRCLED_IDEOGRAPH = '㊀㊁㊂㊃㊄㊅㊆㊇㊈㊉';

function roman(n) {
  if (n <= 0 || n >= 4000) return String(n);
  const table = [[1000, 'M'], [900, 'CM'], [500, 'D'], [400, 'CD'], [100, 'C'], [90, 'XC'], [50, 'L'], [40, 'XL'],
    [10, 'X'], [9, 'IX'], [5, 'V'], [4, 'IV'], [1, 'I']];
  let s = '';
  for (const [v, r] of table) while (n >= v) { s += r; n -= v; }
  return s;
}

function latin(n) {
  let s = '';
  while (n > 0) { n -= 1; s = String.fromCharCode(65 + (n % 26)) + s; n = Math.floor(n / 26); }
  return s || 'A';
}

const cyc = (set, n) => set[(n - 1) % set.length] ?? String(n);

export function formatNumber(n, fmt) {
  switch (fmt) {
    case 'CIRCLED_DIGIT': return CIRCLED[n - 1] ?? String(n);
    case 'ROMAN_CAPITAL': return roman(n);
    case 'ROMAN_SMALL': return roman(n).toLowerCase();
    case 'LATIN_CAPITAL': return latin(n);
    case 'LATIN_SMALL': return latin(n).toLowerCase();
    case 'CIRCLED_LATIN_CAPITAL': return n >= 1 && n <= 26 ? String.fromCharCode(0x24b6 + n - 1) : latin(n);
    case 'CIRCLED_LATIN_SMALL': return n >= 1 && n <= 26 ? String.fromCharCode(0x24d0 + n - 1) : latin(n).toLowerCase();
    case 'HANGUL_SYLLABLE': return cyc(HANGUL_SYLLABLE, n);
    case 'CIRCLED_HANGUL_SYLLABLE': return cyc(CIRCLED_HANGUL_SYLLABLE, n);
    case 'HANGUL_JAMO': return cyc(HANGUL_JAMO, n);
    case 'CIRCLED_HANGUL_JAMO': return cyc(CIRCLED_HANGUL_JAMO, n);
    case 'HANGUL_PHONETIC': return n <= 10 ? HANGUL_PHONETIC[n - 1] : String(n);
    case 'IDEOGRAPH': return n <= 10 ? IDEOGRAPH[n - 1] : String(n);
    case 'CIRCLED_IDEOGRAPH': return n <= 10 ? CIRCLED_IDEOGRAPH[n - 1] : String(n);
    default: return String(n);
  }
}

// ----------------------------------------------------------- note shapes --

// 각주/미주 모양 of a section (`sections[k].noteShapes.footnote|endnote`, app/notes.py); null: the file has none.
const NOTE_RULES = { [-1]: 14173, [-2]: 5669 }; // see noteRule
export const noteShapeOf = (doc, si, kind) => doc.sections[si]?.noteShapes?.[kind] || null;

const NOTE_SYMBOLS = ['*', '†', '‡', '§']; // [추정] 한글's four symbols, repeated after the fourth

// The number of a note as its shape writes it (no prefix/suffix).
export function noteNumber(n, shape) {
  if (!shape) return String(n);
  if (shape.format === 'SYMBOL') return NOTE_SYMBOLS[(n - 1) % 4].repeat(Math.floor((n - 1) / 4) + 1);
  if (shape.format === 'USER_CHAR') return (shape.userChar || '*').repeat(Math.min(n, 10));
  return formatNumber(n, shape.format);
}

// The number with its 앞/뒤 장식 문자 ("1)"): in the note and at its place in the text. [관찰: 한글 뷰어]
export const noteMark = (n, shape) => `${shape?.prefix || ''}${noteNumber(n, shape)}${shape?.suffix || ''}`;

// The spaces of the note area (above the separator, below it, between notes); the old constants without a shape.
export function noteGaps(doc, si, kind) {
  const s = noteShapeOf(doc, si, kind);
  return { above: s?.above ?? NOTE_GAP_ABOVE, below: s?.below ?? NOTE_GAP_BELOW, between: s?.between ?? NOTE_BETWEEN };
}

// The space under the last line of a list that its line spacing adds. [관찰: 한글 뷰어] it does not count for the
// footnotes: the last note ends at the edge of the body.
function trailing(R) {
  const lines = R.entries[R.entries.length - 1]?.L.lines;
  const last = lines?.[lines.length - 1];
  return last ? Math.max(last.height - last.ascent - last.descent, 0) : 0;
}

// The separator line above the notes: {w, line}; line null draws the default black one. The negative lengths are
// 한글's choices [관찰: 한글 뷰어]: -1 = 5 cm, -2 = 2 cm, -3 = a third of the column, -4 = the column; 0 draws none.
export function noteRule(doc, si, kind, bodyW) {
  const s = noteShapeOf(doc, si, kind);
  if (!s) return { w: Math.min(NOTE_RULES[-1], bodyW), line: null };
  const n = s.lineLength;
  const len = Math.min(n >= 0 ? n : n === -3 ? bodyW / 3 : NOTE_RULES[n] ?? bodyW, bodyW);
  return { w: len, line: len ? { type: s.lineType, width: Number.parseFloat(s.lineWidth) || 0.12, color: s.lineColor } : null };
}

// ------------------------------------------------------------ environment --

// Per document version: shapes, paragraph numbers, note numbers.
export function makeEnv(doc, { binUrl = () => '', trackView = 'all' } = {}) {
  const virtual = new Map(); // "<shape>|<i|d>|<color>" (text of a tracked change) → shape
  const env = {
    doc,
    binUrl,
    trackView,
    prefixes: new Map(), // paragraph object → {text, cs}
    labels: new Map(), // control key → text shown for it (note numbers, auto numbers)
    noteNo: new Map(), // note control key → its number
    noteText: new Map(), // note control key → the number as text, without 장식 문자
    autoSup: new Map(), // auto number control key → superscript by the note shape
    pageNotes: false, // some section numbers its footnotes per page (labels follow the layout)
    sectionEndnotes: false, // some section puts its endnotes at its end
    cs(id) {
      if (typeof id === 'string') {
        let sh = virtual.get(id);
        if (!sh) virtual.set(id, (sh = trackShape(this.cs(Number.parseInt(id, 10)), id)));
        return sh;
      }
      return doc.charShapes[id] || doc.charShapes[0];
    },
    ps(id) { return doc.paraShapes[id] || doc.paraShapes[0]; },
    bf(id) { return doc.borderFills[id] || null; },
  };
  numberingPass(doc, env);
  env.chains = chainsOf(doc); // 글상자 연결 (js/linkbox.js)
  env.chainFlows = new Map();
  env.hyphenW = a => (a?.size || 1000) * 0.35;
  env.shapesKey = [doc.charShapes, doc.paraShapes, doc.borderFills, doc.numberings, doc.bullets, doc.tabDefs].map(idOf).join('/') +
    `/${trackView}:${doc.track?.changes?.length ?? 0}:${doc.track?.authors?.length ?? 0}`;
  env.labelsKey = [...env.labels.values()].join(',');
  return env;
}

const objectIds = new WeakMap();
let objectSerial = 0;
function idOf(o) {
  if (!o || typeof o !== 'object') return 0;
  if (!objectIds.has(o)) objectIds.set(o, ++objectSerial);
  return objectIds.get(o);
}

// The prefix (number or bullet shown before a paragraph's text) of a definition's head: {text, cs, gap, gapUnits,
// autoIndent, align, widthAdjust, image}. A picture bullet (`src`) draws the image as wide as the character is high;
// a checkable bullet (`checkedChar`) shows `text` as given (the editor swaps the definition to check it, see
// numdlg.js). `sig` makes layouts of equal prefixes share a cache entry.
function headBox(head, text, cs) {
  const percent = head.textOffsetPercent !== false;
  const out = { text, cs: head.charShape ?? cs, gap: percent ? head.textOffset ?? 50 : null, gapUnits: percent ? null : head.textOffset,
    autoIndent: head.autoIndent !== false, align: head.align || 'LEFT', widthAdjust: head.widthAdjust || 0, image: head.src || null };
  out.sig = `${out.image || out.text}/${out.cs}/${out.autoIndent ? 'h' : ''}/${out.gap}/${out.gapUnits}/${out.align}/${out.widthAdjust}`;
  return out;
}

function numberingPass(doc, env) {
  const counters = new Map();
  let footnotes = 0;
  let endnotes = 0;
  const objects = { TABLE: 0, PICTURE: 0, EQUATION: 0 };

  const prefixFor = (p, sec, ctr) => {
    const ps = env.ps(p.ps);
    const h = ps.heading || { type: 'NONE' };
    if (h.type === 'NONE') return;
    const firstText = p.items.find(it => 't' in it);
    const cs = firstText ? firstText.cs : p.ecs;
    if (h.type === 'BULLET') {
      const b = doc.bullets[h.id];
      if (b) env.prefixes.set(p, headBox(b, b.char, cs));
      return;
    }
    const id = h.type === 'OUTLINE' ? sec.outline : h.id;
    const num = numberingOf(doc, id);
    if (!num || !num.levels.length) return;
    const level = Math.min(h.level || 0, num.levels.length - 1);
    let c = ctr.get(id);
    if (!c) ctr.set(id, (c = []));
    const head = num.levels[level];
    c[level] = c[level] === undefined ? (head.start ?? 1) : c[level] + 1;
    c.length = level + 1;
    const text = (head.format || '').replace(/\^(\d+)/g, (_, d) => {
      const lv = Number(d) - 1;
      const lh = num.levels[lv];
      if (!lh) return '';
      return formatNumber(c[lv] ?? lh.start ?? 1, lh.numFormat);
    });
    if (!text) return;
    env.prefixes.set(p, headBox(head, text, cs));
  };

  const visit = (paragraphs, sec, ctr, note) => {
    for (const p of paragraphs) {
      prefixFor(p, sec, ctr);
      for (const it of p.items) {
        if ('t' in it) continue;
        if (it.kind === 'newNum') {
          // 새 번호로 시작: the next number of that kind is `number`
          const n = (it.number ?? 1) - 1;
          if (it.numType === 'FOOTNOTE') footnotes = n;
          else if (it.numType === 'ENDNOTE') endnotes = n;
          else if (it.numType in objects) objects[it.numType] = n;
        } else if (it.kind === 'footnote') {
          footnotes += 1;
          env.noteNo.set(it.c, footnotes);
          env.labels.set(it.c, noteMark(footnotes, sec.noteShapes?.footnote));
          env.noteText.set(it.c, noteNumber(footnotes, sec.noteShapes?.footnote));
        } else if (it.kind === 'endnote') {
          endnotes += 1;
          env.noteNo.set(it.c, endnotes);
          env.labels.set(it.c, noteMark(endnotes, sec.noteShapes?.endnote));
          env.noteText.set(it.c, noteNumber(endnotes, sec.noteShapes?.endnote));
        } else if (it.kind === 'autoNum') {
          let n = it.number || 1;
          const inNote = (it.numType === 'FOOTNOTE' || it.numType === 'ENDNOTE') && note;
          if (inNote) n = env.noteNo.get(note) || n;
          else if (it.numType in objects) { objects[it.numType] += 1; n = objects[it.numType]; }
          const shape = inNote ? sec.noteShapes?.[it.numType === 'FOOTNOTE' ? 'footnote' : 'endnote'] : null;
          if (shape) {
            env.labels.set(it.c, noteMark(n, shape));
            env.autoSup.set(it.c, !!shape.sup);
          } else {
            const label = it.numType === 'PAGE' ? '1' : formatNumber(n, it.format);
            env.labels.set(it.c, `${it.prefix || ''}${label}${it.suffix || ''}`);
          }
        }
        if (it.lists) {
          const isNote = it.kind === 'footnote' || it.kind === 'endnote';
          for (const l of it.lists) visit(l.paragraphs, sec, isNote || it.kind === 'table' ? new Map() : ctr, isNote ? it.c : note);
        }
      }
    }
  };
  doc.sections.forEach((sec, idx) => {
    const fs = sec.noteShapes?.footnote;
    const es = sec.noteShapes?.endnote;
    // the first section starts at its start number; later ones continue, or start over (구역마다/쪽마다 새로)
    if (fs) {
      if (idx === 0 || fs.numbering !== 'CONTINUOUS') footnotes = (fs.start || 1) - 1;
      if (fs.numbering === 'ON_PAGE') env.pageNotes = true;
    }
    if (es) {
      if (idx === 0 || es.numbering !== 'CONTINUOUS') endnotes = (es.start || 1) - 1;
      if (es.place === 'END_OF_SECTION') env.sectionEndnotes = true;
    }
    visit(sec.paragraphs, sec, counters, null);
  });
}

// ----------------------------------------------------------- characters --

const NO_START = new Set('!%),.:;?]}¢°’”‰′″℃、。々〉》」』】〕〗〙〛ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ・ー！％），．：；？］｝～…·');
const NO_END = new Set('$([{£¥‘“〈《「『【〔〖〘〚＄（［｛￡￥');

function faceOf(shape, lang) {
  return shape.faces[lang] || shape.faces[0] || '';
}

// The size a character of `shape` is drawn at (relative size, super/subscript).
export function drawSize(shape, lang) {
  let size = shape.size * (shape.relSize?.[lang] ?? 100) / 100;
  if (shape.sup || shape.sub) size *= 0.6;
  return size;
}

// [관찰] The ordinary space is 0.5 em of the drawn size plus the 자간 (fonts.js spaceEm), whatever face is drawn: 맑은
// 고딕 bold 20pt with 자간 -14 % advances 720, not the substitute's own 0.26 em space. [관찰] 장평 applies to it like to
// other characters: in 한글's preview pictures 43 leading spaces of 굴림체 at 장평 90 % put the text within 2 px of this
// rule (32 leading spaces of a Latin-only face, HCI Poppy at 95 % and 자간 -7 %, started the text about 18 px further
// right, unexplained). The glyphScale stretch does not apply (that corrects a substitute's hangul, not its space). The no-break
// space (묶음 빈칸, hp:nbSpace, U+00A0) is laid out as the ordinary space. The fixed-width space (고정폭 빈칸, hp:fwSpace,
// U+2007) is always 0.5 em, as its name says, whatever useFontSpace is. Only U+0020 stretches in a justified line
// and is dropped at a line end (`space`); the other two are fixed text.
const NBSP = '\u00a0';
const FWSP = '\u2007';
const SHY = '\u00ad';

function charWidth(ch, shape, lang) {
  const size = drawSize(shape, lang);
  const face = faceOf(shape, lang);
  const ratio = (shape.ratio?.[lang] ?? 100) / 100 * glyphScale(face, lang);
  const spacing = (shape.spacing?.[lang] ?? 0) / 100;
  if (ch === SHY) return 0;
  if (ch === ' ' || ch === NBSP || ch === FWSP) {
    const em = ch === FWSP ? 0.5 : spaceEm(face, shape.bold, shape.italic, shape.useFontSpace);
    return em * size * (shape.ratio?.[lang] ?? 100) / 100 + spacing * shape.size;
  }
  // an advance known for a substituted face (fonts.js ksWidth: a KS face's cell, 맑은 고딕's hangul, 함초롬's widths):
  // 장평 applies, the substitute's glyphScale does not (the glyph is drawn inside the advance)
  const ks = ksWidth(face, ch);
  if (ks !== null) return ks * size * (shape.ratio?.[lang] ?? 100) / 100 + spacing * shape.size;
  return width100(face, shape.bold, shape.italic, shownChar(ch)) / 100 * size * ratio + spacing * shape.size;
}

// The 자간 part of a character's advance (the rest is the glyph's own width, which a squeezed line scales).
function charSpacing(ch, shape, lang) {
  if (ch === SHY) return 0;
  return (shape.spacing?.[lang] ?? 0) / 100 * shape.size;
}

export function textWidth(text, shape) {
  let w = 0;
  for (const ch of text) w += charWidth(ch, shape, langOf(ch.codePointAt(0)));
  return w;
}

// ------------------------------------------------------------------ grid --
// 줄 격자 / 글자 격자 / 원고지 정서법 (sections[k].grid = {line, char, wonggoji}, HWPUNIT, 0 = off). The grid of the
// caret's section is `env.grid` while a body paragraph is laid out (null: no grid), see gridOf.
// [추정] 한글's exact rules are not public; these follow the 원고지 conventions:
//  * 글자 격자: every character takes a cell of `char`; half-width characters (Latin letters, digits, ASCII
//    punctuation and the space) take half a cell, two of them share a cell, and a lone one takes the whole cell
//    (the next full-width character starts on a cell boundary). The glyph is centred in its cell part.
//  * 원고지 정서법: only lower-case Latin letters and digits go two to a cell; capitals, punctuation and the space
//    take a cell each.
//  * 줄 격자: a line's height is rounded up to a multiple of `line` (paragraphs that use the section's grid:
//    ParaShape.snapToGrid), so lines of different paragraphs stay on the same rows; space before/after paragraphs
//    is rounded up too. The text is centred in its row.
//  * Justified/distributed lines are left aligned (the cells fix the positions).

// The grid that applies to the body of section `sec` (null when it has none).
export function gridOf(sec) {
  const g = sec?.grid;
  if (!g || !(g.line > 0 || g.char > 0)) return null;
  return { line: g.line > 0 ? g.line : 0, char: g.char > 0 ? g.char : 0, wonggoji: !!g.wonggoji };
}

const gridKey = g => (g ? `${g.line}/${g.char}/${g.wonggoji ? 1 : 0}` : '');

export function isNarrowChar(ch, wonggoji) {
  const code = ch.codePointAt(0);
  if (wonggoji) return (code >= 0x61 && code <= 0x7a) || (code >= 0x30 && code <= 0x39);
  return code <= 0x24f || (code >= 0xff61 && code <= 0xff9f);
}

function gridAtoms(atoms, cell, wonggoji) {
  let pend = null;
  const centre = (a, room) => { a.gx = Math.max((room - (a.gw || 0)) / 2, 0); };
  const flush = () => {
    if (pend) { pend.w = cell; centre(pend, cell); pend = null; }
  };
  for (const a of atoms) {
    if (a.type === 'ch') {
      a.gw = a.w;
      a.sp = 0;
      if (isNarrowChar(a.ch, wonggoji)) {
        a.w = cell / 2;
        centre(a, cell / 2);
        if (pend) pend = null;
        else pend = a;
        continue;
      }
      flush();
      a.w = cell;
      centre(a, cell);
    } else if (a.type !== 'hidden' && a.type !== 'anchor') flush();
  }
}

const snapUp = (v, g) => (g > 0 && v > 0 ? Math.ceil(v / g - 1e-6) * g : v);

// ------------------------------------------------------------- paragraph --

const paraCache = new WeakMap();
let layoutSerial = 0;

function atomsOf(p, env, width) {
  const atoms = [];
  let off = 0;
  const tracked = hasMarks(p) ? itemStates(p) : null; // tracked changes: the state of every item
  let itemNo = -1;
  for (const it of p.items) {
    itemNo += 1;
    if ('t' in it) {
      const disp = tracked ? displayFor(env.doc, tracked[itemNo], env.trackView) : null;
      if (disp?.hide) {
        for (let k = 0; k < it.t.length; k++) {
          const len = it.t.codePointAt(k) > 0xffff ? 2 : 1;
          atoms.push({ type: 'hidden', off, len, cs: it.cs, item: HIDDEN_TRACK, w: 0, size: env.cs(it.cs).size, trk: true });
          off += len;
          k += len - 1;
        }
        continue;
      }
      const csId = disp ? trackShapeId(it.cs, disp.kind, disp.color) : it.cs;
      const shape = env.cs(csId);
      const t = it.t;
      for (let k = 0; k < t.length; k++) {
        let ch = t[k];
        const code = t.codePointAt(k);
        if (code > 0xffff) ch = t.slice(k, k + 2);
        const len = ch.length;
        const lang = langOf(code);
        const a = { type: 'ch', off, len, ch, cs: csId, lang, size: drawSize(shape, lang), w: 0 };
        if (ch === '\t') a.type = 'tab';
        else if (ch === '\n') a.type = 'br';
        else {
          a.w = charWidth(ch, shape, lang);
          a.sp = charSpacing(ch, shape, lang);
          a.space = ch === ' ';
          a.cjk = isCJK(code);
          // 세로쓰기: an upright character takes its square, whatever its width is when it lies flat
          if (env.vert && fillsSquare(ch, env.vert)) a.w = a.size + a.sp;
        }
        atoms.push(a);
        off += len;
        k += len - 1;
      }
      continue;
    }
    const shape = env.cs(it.cs);
    const a = { type: 'hidden', off, len: 1, cs: it.cs, item: it, w: 0, size: shape.size };
    // an object in a tracked range the view leaves out (a deleted table in the final view ...) takes no room
    const tdisp = tracked && TRACKED_CONTROLS.has(it.kind) ? displayFor(env.doc, tracked[itemNo], env.trackView) : null;
    if (tdisp?.hide) {
      // nothing to lay out
    } else if (OBJECT_KINDS.has(it.kind)) {
      let obj = objectLayout(it, env, width);
      obj.trk = tdisp ? { kind: tdisp.kind, color: tdisp.color } : null; // drawn with a coloured frame (render.js 'trk')
      if (env.vert) obj = turnedObject(obj);
      if (it.inline) {
        const m = marginsOf(it, env.vert);
        a.type = 'obj';
        a.obj = obj;
        a.w = obj.w + m[0] + m[1];
        a.h = (obj.fullH ?? obj.h) + m[2] + m[3];
      } else {
        a.type = 'anchor';
        a.obj = obj;
      }
    } else if (it.kind === 'footnote' || it.kind === 'endnote' || it.kind === 'autoNum') {
      const label = env.labels.get(it.c) || '';
      const sup = it.kind !== 'autoNum' || (env.autoSup.get(it.c) ?? it.sup);
      const lshape = sup ? { ...shape, sup: true } : shape;
      a.type = 'label';
      a.label = label;
      a.sup = sup;
      a.size = drawSize(lshape, 1);
      a.w = textWidth(label, lshape);
      a.page = it.kind === 'autoNum' && it.numType === 'PAGE';
    }
    atoms.push(a);
    off += 1;
  }
  if (env.grid?.char) gridAtoms(atoms, env.grid.char, env.grid.wonggoji);
  if (env.ps(p.ps).breakLatin === 'HYPHENATION') {
    // runs of Latin letters: a hyphenated word may break after its second letter and before its second to last
    let from = -1;
    for (let k = 0; k <= atoms.length; k++) {
      const at = atoms[k];
      if (at && at.type === 'ch' && !at.cjk && /\p{L}/u.test(at.ch)) {
        if (from < 0) from = k;
      } else if (from >= 0) {
        for (let m = from; m < k; m++) { atoms[m].runIdx = m - from; atoms[m].runLen = k - from; }
        from = -1;
      }
    }
  }
  return atoms;
}

// true: the line may end between a and b; 'hy': only with a hyphen after a (breakLatin HYPHENATION).
function canBreakBetween(a, b, ps) {
  if (!a || !b) return true;
  if (a.space || a.type === 'tab' || a.type === 'obj' || b.type === 'obj') return true;
  if (b.space) return false;
  if (a.type !== 'ch' || b.type !== 'ch') return false;
  if (NO_START.has(b.ch) || NO_END.has(a.ch)) return false;
  if (a.runLen && a.runLen === b.runLen && b.runIdx === a.runIdx + 1 && a.runIdx >= 1 && b.runLen - b.runIdx >= 2) return 'hy';
  if (a.cjk || b.cjk) {
    // [관찰] 한글: KEEP_WORD = 글자 단위(CJK 글자 사이에서 끊는다), BREAK_WORD = 어절 단위.
    if (ps.breakNonLatin === 'KEEP_WORD') return true;
    return false;
  }
  if (ps.breakLatin === 'BREAK_WORD') return true;
  return a.ch === '-' || a.ch === '/' ;
}

// An object in vertical text stays upright: along the line it takes its height, across the lines its width.
const turnedObject = O => ({ kind: 'turned', inner: O, w: O.fullH ?? O.h, h: O.w, item: O.item });

// 바깥 여백 [left, right, top, bottom] of an object as the list sees them: in vertical text "left" is the top margin
// (along the line) and "top" the right one (the first line's side).
function marginsOf(it, vert) {
  const m = it.outMargin || [0, 0, 0, 0];
  return vert ? [m[2], m[3], m[1], m[0]] : m;
}

// Height above and below the baseline of an inline object: an equation sits on its stored base line (percent of its
// height); anything else is laid out like one big character, 85% above the baseline and 15% below.
// [관찰] 한글 stores baseline = 0.85 × height for a line holding only a 글자처럼 취급 table or picture, and draws the
// object from the line's top, so its bottom is the line's bottom, not the baseline.
export function objectBase(b) {
  const it = b.item;
  if (b.obj?.base) return b.obj.base; // 덧말 / 글자 겹치기 (js/textobj-draw.js)
  if (b.obj?.kind === 'turned') return { a: b.h * 0.85, d: b.h * 0.15 };
  const m = it?.outMargin || [0, 0, 0, 0];
  const bl = it?.kind === 'equation' ? it.eq?.baseLine : 0;
  if (!bl || !b.obj) return { a: b.h * 0.85, d: b.h * 0.15 };
  return { a: b.obj.h * bl / 100 + m[2], d: b.obj.h * (100 - bl) / 100 + m[3] };
}

function lineMetrics(boxes, p, env, ps) {
  let text = 0;
  let obj = 0;
  let objD = 0;
  for (const b of boxes) {
    if (b.type === 'ch' || b.type === 'tab' || b.type === 'br' || b.type === 'label') text = Math.max(text, b.type === 'label' ? env.cs(b.cs).size : b.size);
    else if (b.type === 'obj') {
      const ob = objectBase(b);
      obj = Math.max(obj, ob.a);
      objD = Math.max(objD, ob.d);
    }
  }
  if (!text) text = boxes.length ? env.cs(boxes[0].cs).size : env.cs(p.ecs).size;
  const ascent = Math.max(text * 0.85, obj);
  const descent = Math.max(text * 0.15, objD);
  const content = ascent + descent;
  let height;
  switch (ps.lineType) {
    case 'FIXED': height = ps.lineValue; break;
    case 'BETWEEN_LINES': height = content + ps.lineValue; break;
    case 'AT_LEAST': height = Math.max(content, ps.lineValue); break;
    default: height = content + text * ((ps.lineValue ?? 160) - 100) / 100;
  }
  return { ascent, descent, text, height: Math.max(height, 1) };
}

// [추정] The number area is as wide as the number plus 너비 조정 (widthAdjust); the number is aligned inside it
// (정렬) and the text starts a gap (본문과의 간격) after the area.
function prefixBox(prefix, env) {
  if (!prefix) return null;
  const shape = env.cs(prefix.cs);
  let w = prefix.image ? drawSize(shape, 0) : textWidth(prefix.text, shape);
  // 세로쓰기: the characters of the number that take a full square (js/vertical.js)
  if (env.vert && !prefix.image) for (const ch of prefix.text) if (fillsSquare(ch, env.vert)) w += shape.size - textWidth(ch, shape);
  const gap = prefix.gapUnits ?? shape.size * (prefix.gap ?? 50) / 100;
  const area = Math.max(0, w + (prefix.widthAdjust || 0));
  const dx = prefix.align === 'RIGHT' ? area - w : prefix.align === 'CENTER' ? (area - w) / 2 : 0;
  return { text: prefix.text, cs: prefix.cs, w: area + gap, tw: w, size: shape.size, dx: Math.max(dx, 0), image: prefix.image };
}

// Lines from the stored line segments of an unedited paragraph, or null when they do not
// apply (edited, other width, placeholder written by a program, no matching positions).
function storedLines(p, width, env, ps, atoms, pre, firstX, restX) {
  const segs = p.lines;
  if (env.grid || !options.useStored || !segs || p.lineSig !== paraSig(p) || atoms.some(a => a.trk)) return null;
  const n = atoms.length;
  const total = n ? atoms[n - 1].off + atoms[n - 1].len : 0;
  const tol = Math.max(120, width * 0.004);
  const startAt = [];
  // [관찰] 한글 may store a segment without the paragraph's indent (x = left margin, width = all of the room; seen for
  // positive and negative 들여쓰기/내어쓰기): the indent is then applied inside the segment (`lead`).
  const lead = [];
  let a = 0;
  for (let k = 0; k < segs.length; k++) {
    const seg = segs[k];
    while (a < n && atoms[a].off < seg.start) a++;
    if (seg.start !== (a < n ? atoms[a].off : total)) return null;
    startAt.push(a);
    const x0 = k === 0 ? firstX : restX;
    const shared = (k > 0 && segs[k - 1].vpos === seg.vpos) || (k + 1 < segs.length && segs[k + 1].vpos === seg.vpos);
    const avail = width - ps.right - x0;
    if (seg.x + seg.width > width + tol || seg.x < -tol) return null;
    const inset = x0 - ps.left;
    if (!shared && Math.abs(seg.width - avail) > tol) {
      if (!inset || Math.abs(seg.width - (avail + inset)) > tol || Math.abs(seg.x - ps.left) > tol) return null;
      lead.push(inset);
    } else {
      lead.push(0);
    }
  }
  if (segs.length === 1) {
    // a placeholder segment for a paragraph 한글 has not laid out yet
    let nat = 0;
    for (const at of atoms) if (at.type === 'ch') nat += at.w;
    if (nat > segs[0].width * 1.5) return null;
  }
  const sec = env.tabStop || 8000;
  const lines = [];
  segs.forEach((seg, k) => {
    const i = startAt[k];
    const j = k + 1 < segs.length ? startAt[k + 1] : n;
    const first = k === 0;
    const x0 = seg.x + lead[k];
    const avail = Math.max(seg.width - lead[k], 1);
    const preW = first && pre ? pre.w : 0;
    let x = preW;
    const widths = [];
    let forced = false;
    for (let m = i; m < j; m++) {
      const at = atoms[m];
      let w = at.w;
      if (at.type === 'tab') {
        const t = tabWidth(atoms, m, x, x0, ps, env, x0 + avail, first);
        w = t.w;
        at.leader = t.leader;
        at.custom = t.custom;
      } else if (at.type === 'br') {
        w = 0;
        forced = true;
      }
      widths.push(w);
      x += w;
    }
    let end = i;
    for (let m = i; m < j; m++) {
      const at = atoms[m];
      if (!(at.space || at.type === 'br' || at.type === 'hidden' || at.type === 'anchor')) end = m + 1;
    }
    let text = 0;
    for (let m = i; m < end; m++) text += widths[m - i];
    // our fonts are wider than the document's: squeeze the line into its stored width. The glyphs (and their
    // advances) are scaled and the 자간 is kept, so heavy titles with a negative 자간 do not overlap; a line that
    // would need less than 60% falls back to scaling everything. Justified lines are not squeezed more than needed:
    // they end up exactly as wide as the room, and `align` then has nothing to distribute.
    const room = avail - preW;
    let sq = 1;
    if (text > room + 0.5 && text > 0) {
      let glyph = 0;
      let fixed = 0;
      for (let m = i; m < end; m++) {
        const at = atoms[m];
        if (at.type === 'ch') {
          glyph += widths[m - i] - (at.sp || 0);
          fixed += at.sp || 0;
        } else {
          fixed += widths[m - i];
        }
      }
      if (glyph > 0 && (room - fixed) / glyph >= 0.6) {
        sq = (room - fixed) / glyph;
        for (let m = i; m < j; m++) {
          const at = atoms[m];
          if (at.type === 'ch') widths[m - i] = (widths[m - i] - (at.sp || 0)) * sq + (at.sp || 0);
        }
      } else {
        sq = Math.max(room / text, 0.6);
        for (let m = 0; m < widths.length; m++) widths[m] *= sq;
      }
    }
    const boxes = [];
    let bx = x0 + preW;
    for (let m = i; m < j; m++) {
      const box = { ...atoms[m], x: bx, w: widths[m - i] };
      if (sq !== 1 && box.type === 'ch') box.sq = sq;
      boxes.push(box);
      bx += widths[m - i];
    }
    const next = segs[k + 1];
    const metrics = lineMetrics(boxes, p, env, ps);
    lines.push({ start: i < n ? atoms[i].off : total, end: j < n ? atoms[j].off : total, x0, avail, boxes, forced,
      prefix: first ? pre : null, ...metrics, ascent: seg.baseline, descent: Math.max(seg.height - seg.baseline, 0),
      text: seg.textHeight, height: next && next.vpos === seg.vpos ? 0 : Math.max(seg.height + seg.spacing, 1),
      vpos: seg.vpos, stored: true });
  });
  lines[lines.length - 1].last = true;
  for (const line of lines) align(line, ps);
  return lines;
}

// Free horizontal intervals [x0, x1] of a text row at local y..y+h between `left` and `right`, around the
// rectangles `obs` ({x0, y0, x1, y1, flow}); or {skip}: no room, move down by that much.
function rowSlots(obs, left, right, y, h, minW) {
  const hit = obs.filter(o => o.y1 > y && o.y0 < y + h);
  if (!hit.length) return { slots: [{ x0: left, avail: Math.max(right - left, 1) }] };
  let free = [[left, right]];
  for (const o of hit) {
    free = free.flatMap(([a, b]) => {
      if (o.x1 <= a || o.x0 >= b) return [[a, b]];
      const out = [];
      if (o.x0 > a) out.push([a, o.x0]);
      if (o.x1 < b) out.push([o.x1, b]);
      return out;
    });
  }
  free = free.filter(([a, b]) => b - a >= minW);
  if (!free.length) return { skip: Math.max(Math.max(...hit.map(o => o.y1)) - y, 1) };
  const flow = hit[0].flow;
  if (flow === 'LEFT_ONLY') free = [free[0]];
  else if (flow === 'RIGHT_ONLY') free = [free[free.length - 1]];
  else if (flow === 'LARGEST_ONLY') free = [free.reduce((m, f) => (f[1] - f[0] > m[1] - m[0] ? f : m))];
  return { slots: free.map(([a, b]) => ({ x0: a, avail: b - a })) };
}

// `obs`: rectangles in paragraph coordinates (x from the column's left edge, y from the first line's top) that
// the text goes around (objects with 어울림 wrapping). Lines of a row that is split by an object share one y:
// all but the last get height 0 (as the stored line segments do).
// `from`: lay out only what starts at this offset or after it (a paragraph that goes on in a linked text box); the
// file's stored lines are not used then, nor with `measure` (they belong to another width).
function layoutLines(p, width, env, prefix, obs = null, from = 0, measure = false) {
  const ps = env.ps(p.ps);
  const sec = env.tabStop || 8000;
  const atoms = atomsOf(p, env, width);
  const pre = prefixBox(prefix, env);
  const firstX = ps.left + Math.max(ps.indent, 0);
  // 자동 내어쓰기 (autoIndent): wrapped lines of a numbered/bulleted paragraph start where the text after the
  // number/bullet starts on the first line
  const restX = pre && prefix.autoIndent !== false ? firstX + pre.w : ps.left + Math.max(-ps.indent, 0);
  const fixed = from || measure ? null : storedLines(p, width, env, ps, atoms, pre, firstX, restX);
  if (fixed) return { lines: fixed, atoms, ps, stored: true };
  const lines = [];
  let i = 0;
  const n = atoms.length;
  while (i < n && atoms[i].off < from) i++;
  let first = !from;
  let yAcc = 0; // local y of the next row
  let lead = 0; // space above the first row: an object is in the way
  // One line from atom i into [x0, x0 + avail]; returns {j, forced, line}.
  const single = ps.lineWrap === 'SQUEEZE' || ps.lineWrap === 'KEEP'; // 한 줄로 입력
  const shrink = env.grid?.char ? 0 : (ps.condense || 0) / 100; // 최소 공백: spaces may shrink by this share to fit one more word
  const fill = (x0, avail, isFirst) => {
    let x = isFirst && pre ? pre.w : 0;
    let j = i;
    let forced = false;
    let hyphen = false;
    let spaces = 0;
    const widths = [];
    const cands = []; // places the line may end: {j, x, hy}
    while (j < n) {
      const a = atoms[j];
      if (a.type === 'br') {
        widths.push(0);
        j += 1;
        forced = true;
        break;
      }
      let w = a.w;
      if (a.type === 'tab') {
        const t = tabWidth(atoms, j, x, x0, ps, env, x0 + avail, isFirst);
        w = t.w;
        a.leader = t.leader;
        a.custom = t.custom;
      }
      if (!single && x + w > avail + spaces * shrink && j > i && !a.space && a.type !== 'hidden' && a.type !== 'anchor') {
        // the last place the line may end (a hyphen needs room too)
        for (let c = cands.length - 1; c >= 0; c--) {
          const cand = cands[c];
          if (cand.j <= i || (cand.hy && cand.x + env.hyphenW(atoms[cand.j - 1]) > avail)) continue;
          j = cand.j;
          widths.length = j - i;
          hyphen = cand.hy;
          break;
        }
        break;
      }
      widths.push(w);
      x += w;
      if (a.space) spaces += w;
      j += 1;
      const cb = j < n ? canBreakBetween(atoms[j - 1], atoms[j], ps) : false;
      if (cb) cands.push({ j, x, hy: cb === 'hy' });
    }
    while (j < n && (atoms[j].space || atoms[j].type === 'hidden' || atoms[j].type === 'anchor') && !forced) {
      widths.push(atoms[j].w);
      j += 1;
    }
    // spaces shrink (최소 공백) or, on a one-line paragraph, everything squeezes, when the line is too wide
    let sq = 1;
    let text = 0;
    let gaps = 0;
    for (let k = 0; k < widths.length; k++) if (!atoms[i + k].space && atoms[i + k].type !== 'hidden') text = k + 1;
    let total = isFirst && pre ? pre.w : 0;
    for (let k = 0; k < text; k++) {
      total += widths[k];
      if (atoms[i + k].space) gaps += widths[k];
    }
    if (total > avail + 0.5 && !hyphen) {
      if (single && ps.lineWrap === 'SQUEEZE') {
        sq = Math.max(avail / total, 0.4);
        for (let k = 0; k < widths.length; k++) widths[k] *= sq;
      } else if (shrink && gaps) {
        const f = Math.max(1 - (total - avail) / gaps, 1 - shrink);
        for (let k = 0; k < text; k++) if (atoms[i + k].space) widths[k] *= f;
      }
    }
    const boxes = [];
    let bx = x0 + (isFirst && pre ? pre.w : 0);
    for (let k = i; k < j; k++) {
      const a = atoms[k];
      const w = widths[k - i] ?? 0;
      boxes.push(sq !== 1 ? { ...a, x: bx, w, sq } : { ...a, x: bx, w });
      bx += w;
    }
    const start = n ? (atoms[i]?.off ?? atoms[n - 1].off + atoms[n - 1].len) : 0;
    const end = j < n ? atoms[j].off : (n ? atoms[n - 1].off + atoms[n - 1].len : 0);
    const metrics = lineMetrics(boxes, p, env, ps);
    return { j, forced, line: { start, end, x0, avail, boxes, forced, hyphen, prefix: isFirst ? pre : null, ...metrics } };
  };
  for (;;) {
    const x0 = first ? firstX : restX;
    const avail = Math.max(width - ps.right - x0, 1);
    let slots = [{ x0, avail }];
    if (obs && obs.length) {
      const prev = lines.length ? lines[lines.length - 1] : null;
      const hEst = (prev ? Math.max(prev.height, prev.ascent + prev.descent) : (atoms[i]?.size || 1000) * 1.6);
      const minW = Math.max(atoms[i]?.w || 0, 500);
      const r = rowSlots(obs, x0, x0 + avail, yAcc, hEst, minW);
      if (r.skip) {
        if (prev) prev.height += r.skip;
        else lead += r.skip;
        yAcc += r.skip;
        continue;
      }
      slots = r.slots;
    }
    const row = [];
    let forced = false;
    for (let si = 0; si < slots.length; si++) {
      const r = fill(slots[si].x0, slots[si].avail, first && si === 0);
      row.push(r.line);
      i = r.j;
      forced = r.forced;
      if (i >= n || forced) break;
    }
    if (row.length > 1) {
      const h = Math.max(...row.map(l => l.height));
      row.forEach((l, k) => { l.height = k === row.length - 1 ? h : 0; });
    }
    lines.push(...row);
    yAcc += row.reduce((m, l) => m + l.height, 0);
    first = false;
    if (i >= n) {
      if (forced) {
        // a line break at the very end leaves an empty last line
        const m = lineMetrics([], p, env, ps);
        lines.push({ start: lines[lines.length - 1].end, end: lines[lines.length - 1].end, x0: restX,
          avail: Math.max(width - ps.right - restX, 1), boxes: [], forced: false, prefix: null, ...m });
      }
      break;
    }
  }
  lines[lines.length - 1].last = true;
  const grid = env.grid;
  for (const line of lines) {
    if (grid?.line && ps.snapToGrid !== false) {
      // 줄 격자: the row is a whole number of grid steps and the text sits in its middle
      const rows = snapUp(Math.max(line.height, line.ascent + line.descent), grid.line);
      const pad = (rows - line.ascent - line.descent) / 2;
      if (line.height > 0 && pad > 0) { line.ascent += pad; line.descent += pad; }
      if (line.height > 0) line.height = rows;
    }
    align(line, ps, !!grid?.char);
  }
  return { lines, atoms, ps, lead };
}

function align(line, ps, cells = false) {
  const boxes = line.boxes;
  let endIdx = boxes.length;
  while (endIdx > 0 && (boxes[endIdx - 1].space || boxes[endIdx - 1].type === 'br' || boxes[endIdx - 1].type === 'hidden' || boxes[endIdx - 1].type === 'anchor')) endIdx -= 1;
  if (!endIdx) return;
  const used = boxes[endIdx - 1].x + boxes[endIdx - 1].w - line.x0;
  const extra = line.avail - used;
  if (extra <= 0.5) return;
  const mode = ps.align;
  const shift = (from, dx) => { for (let k = from; k < boxes.length; k++) boxes[k].x += dx; };
  if (mode === 'CENTER') shift(0, extra / 2);
  else if (mode === 'RIGHT') shift(0, extra);
  else if (cells) return;
  else if (mode === 'JUSTIFY' || mode === 'DISTRIBUTE' || mode === 'DISTRIBUTE_SPACE') {
    if (mode === 'JUSTIFY' && (line.last || line.forced)) return;
    if (boxes.some(b => b.type === 'tab' && b.custom)) return; // tab stops fix the positions
    const startIdx = line.prefix ? 0 : 0;
    const spaces = [];
    for (let k = startIdx; k < endIdx - 1; k++) if (boxes[k].space) spaces.push(k);
    if (spaces.length && mode !== 'DISTRIBUTE') {
      const per = extra / spaces.length;
      for (const k of spaces) {
        boxes[k].w += per;
        shift(k + 1, per);
      }
    } else if (mode !== 'DISTRIBUTE_SPACE' || !spaces.length) {
      const visible = [];
      for (let k = 0; k < endIdx - 1; k++) if (boxes[k].type !== 'hidden' && boxes[k].type !== 'anchor') visible.push(k);
      if (!visible.length) return;
      const per = extra / visible.length;
      for (const k of visible) {
        boxes[k].w += per;
        shift(k + 1, per);
      }
    }
  }
}

// Layout of one paragraph at a given width. Cached per paragraph object.
export function layoutParagraph(p, width, env, obs = null, from = 0, measure = false) {
  const prefix = (!from && env.prefixes.get(p)) || null;
  let labels = '';
  for (const it of p.items) {
    if ('t' in it) continue;
    if (env.labels.has(it.c)) labels += env.labels.get(it.c) + (env.autoSup.get(it.c) ? '^,' : ',');
    if (it.lists) labels += `[${env.labelsKey}]`;
    // a linked text box shows text of another box: its layout follows that flow
    const linked = env.chains?.byCtrl.get(it.c);
    if (linked) labels += `[ch${chainFlow(env, linked.chain).serial}]`;
  }
  const obsKey = obs && obs.length ? obs.map(o => `${Math.round(o.x0)},${Math.round(o.y0)},${Math.round(o.x1)},${Math.round(o.y1)},${o.flow}`).join(';') : '';
  const key = `${options.useStored && !measure ? 's' : 'm'}|${from}|${width}|${prefix ? prefix.sig ?? `${prefix.text}/${prefix.cs}/${prefix.autoIndent !== false ? 'h' : ''}` : ''}|${labels}|${env.tabStop || 8000}|${gridKey(env.grid)}|${obsKey}|${env.vert || ''}`;
  let byKey = paraCache.get(p);
  if (!byKey) paraCache.set(p, (byKey = new Map()));
  const hit = byKey.get(key);
  if (hit && hit.env === env.shapesKey) return hit.L;
  const { lines, atoms, ps, stored, lead } = layoutLines(p, width, env, prefix, obs, from, measure);
  // a paragraph the view shows nothing of, its mark included, takes no room (최종본 / 원본 of tracked changes)
  const gone = !prefix && hasMarks(p) && hidesParaMark(p, env.trackView) && atoms.every(a => a.type === 'hidden');
  if (gone) for (const line of lines) { line.height = 0; line.ascent = 0; line.descent = 0; }
  const blocks = [];
  const floats = [];
  const wraps = []; // objects the text of this paragraph (and the next ones) goes around
  for (const a of atoms) {
    if (a.type !== 'anchor') continue;
    const it = a.item;
    const wrap = it.pos?.textWrap || 'TOP_AND_BOTTOM';
    const vrel = it.pos?.vertRelTo || 'PARA';
    if (wrap === 'BEHIND_TEXT' || wrap === 'IN_FRONT_OF_TEXT' || vrel === 'PAPER' || vrel === 'PAGE') floats.push(a);
    else if (wrap === 'SQUARE' || wrap === 'TIGHT' || wrap === 'THROUGH') {
      // [관찰] a paragraph of nothing but a wrapped table that leaves no room beside it (it fills the column)
      // has no text line in 한글 and the next paragraph starts below the table: it is a block
      const m = it.outMargin || [0, 0, 0, 0];
      if (a.obj.kind === 'table' && atoms.every(x => x.type === 'hidden' || x.type === 'anchor') && width - a.obj.w - m[0] - m[1] < 2000) blocks.push(a);
      else floats.push(a);
    } else blocks.push(a);
    if (wrap === 'SQUARE' || wrap === 'TIGHT' || wrap === 'THROUGH') wraps.push(a);
  }
  // [관찰] a paragraph that only holds objects placed above/below the text: 한글 keeps its empty line at
  // the objects' top (stored segment width 0), so the line adds no height after them
  const objectOnly = blocks.length > 0 && atoms.every(a => a.type === 'hidden' || a.type === 'anchor');
  // 문단 테두리: the box gap above/below the text is room of its own (a file's stored layout already has it)
  const gap = !stored && visibleBorderFill(env.bf(ps.borderFill)) ? ps.borderOffset || [0, 0, 0, 0] : [0, 0, 0, 0];
  const gl = env.grid && ps.snapToGrid !== false ? env.grid.line : 0;
  const L = { id: ++layoutSerial, p, width, lines, ps, before: gone ? 0 : snapUp((ps.before || 0) + (lead || 0) + gap[2], gl), after: gone ? 0 : snapUp((ps.after || 0) + gap[3], gl),
    blocks, floats, wraps, stored: !!stored, objectOnly };
  if (byKey.size > 6) byKey.clear();
  byKey.set(key, { L, env: env.shapesKey });
  return L;
}

// [관찰] a paragraph of nothing but a table above/below the text (자리 차지, relative to the paragraph): 한글 puts the
// table at the paragraph's top, without the paragraph's 문단 위 간격, and the next paragraph's first line right below
// the table's 바깥 여백, without that paragraph's 문단 위 간격 either (a 한글-saved form with 500 above both: the line
// after the table is stored exactly 141 = 바깥 여백 below it; another form: the same for the paragraph after). The
// table is an obstacle the text is pushed past, not a line of its own. Seen in the body, for paragraphs without
// stored lines (한글 writes none for them); cells keep the old spacing [추정].
function obstacleOnly(L) {
  return L.objectOnly && !L.stored && L.blocks.every(b => b.obj.kind === 'table' &&
    (b.item.pos?.textWrap || 'TOP_AND_BOTTOM') === 'TOP_AND_BOTTOM' && (b.item.pos?.vertRelTo || 'PARA') === 'PARA');
}

// --------------------------------------------------------------- objects --

const tableCache = new WeakMap();

const IDENTITY = [1, 0, 0, 0, 1, 0];
const GROW_SLACK = 10; // HWPUNIT of rounding that does not make a text box grow

// 2×3 affine matrices [a b c; d e f]: x' = a·x + b·y + c, y' = d·x + e·y + f.
export function matMul(p, q) {
  return [p[0] * q[0] + p[1] * q[3], p[0] * q[1] + p[1] * q[4], p[0] * q[2] + p[1] * q[5] + p[2],
    p[3] * q[0] + p[4] * q[3], p[3] * q[1] + p[4] * q[4], p[3] * q[2] + p[4] * q[5] + p[5]];
}

export function matApply(m, x, y) {
  return [m[0] * x + m[1] * y + m[2], m[3] * x + m[4] * y + m[5]];
}

export function bboxOf(m, box) {
  const pts = [[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]].map(([x, y]) => matApply(m, x, y));
  const xs = pts.map(q => q[0]);
  const ys = pts.map(q => q[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

// Where the text of a text box goes: the box of shape `sh` (matrix `m`) less its margins. `along` is the line length,
// `across` the room the lines fill.
function boxRoom(it, sh, m, lst) {
  const [x0, y0, x1, y1] = bboxOf(m, sh.box || [0, 0, sh.orig?.[0] || it.width, sh.orig?.[1] || it.height]);
  const [ml, mr, mt, mb] = sh.text.margin || [283, 283, 283, 283];
  const vert = isVertical(lst.textDir) ? lst.textDir : '';
  const along = vert ? y1 - y0 - mt - mb : x1 - x0 - ml - mr;
  const across = vert ? x1 - x0 - ml - mr : y1 - y0 - mt - mb;
  return { x0, y0, x1, y1, ml, mr, mt, mb, vert, along: Math.max(along, 200), across, vAlign: lst.vAlign };
}

// Where the text of a placed list ends: its lines, the tables and objects between them and the objects that float
// from its paragraphs. [관찰: 한글 뷰어] a text box counts all of them; the line spacing below the last line and the
// last paragraph's 문단 아래 간격 it does not (R.inner).
function textExtent(R) {
  let end = R.inner;
  for (const e of R.entries) {
    e.L.lines.forEach((line, i) => { end = Math.max(end, e.lineYs[i] + line.ascent + line.descent); });
    for (const f of e.floats) {
      const pos = f.item.pos || {};
      // [추정] objects placed against the paper or the page, or from their paragraph's middle or bottom, do not count
      if ((pos.vertRelTo || 'PARA') === 'PARA' && (pos.vertAlign || 'TOP') === 'TOP') end = Math.max(end, e.top + (pos.vertOffset || 0) + (f.obj.fullH ?? f.obj.h));
    }
  }
  return end;
}

// Text that does not fit a text box makes 한글 show the box taller (never narrower, wider or shorter); the file keeps
// the size it has. [관찰: 한글 뷰어] not in a box of vertical text, a box of a group, a box of protected size, or a
// linked box that has a next one. A 첫 글자 장식 keeps the size made for its lines [추정].
const grows = (it, sh, b, linked) => sh === it.shape && !sh.children?.length && sh.type !== 'container' && !b.vert &&
  !it.sizeLocked && !it.dropcap && (!linked || linked.k === linked.chain.length - 1);

function shapeLayout(it, env) {
  const texts = [];
  let tall = 0; // the height the object is shown with when its text needs more than it has
  let grow = 1; // and how much its drawing is stretched downwards for that
  const linked = env.chains?.byCtrl.get(it.c);
  const flow = linked && chainFlow(env, linked.chain);
  const visit = (sh, parent) => {
    const m = matMul(parent, sh.m || IDENTITY);
    if (sh.text && it.lists?.[sh.text.list]) {
      const lst = it.lists[sh.text.list];
      const b = boxRoom(it, sh, m, lst);
      const R = flow ? flow.boxes[linked.k] : placeList(`${it.c}:${sh.text.list}`, lst.paragraphs, b.along, env, b.vert);
      const free = b.across - R.inner;
      const off = Math.max(b.vAlign === 'CENTER' ? free / 2 : b.vAlign === 'BOTTOM' ? free : 0, 0);
      const chain = flow ? { flow: it.c } : null;
      if (grows(it, sh, b, linked)) {
        const need = textExtent(R) + b.mt + b.mb;
        // (a box 한글 saved may have its component already stretched and hp:sz not: then only the height changes)
        if (need > (it.height || 1) + GROW_SLACK && b.y1 > b.y0) {
          tall = Math.round(need);
          grow = Math.max(need / (b.y1 - b.y0), 1);
        }
      }
      // vertical: x is the right edge of the text (세로 정렬 위 = at the right, where the text starts)
      texts.push(b.vert ? { R, x: b.x1 - b.mr - off, y: b.y0 + b.mt, ...chain } : { R, x: b.x0 + b.ml, y: b.y0 * grow + b.mt + off, ...chain });
    }
    for (const ch of sh.children || []) visit(ch, m);
  };
  if (it.shape) visit(it.shape, IDENTITY);
  return { kind: 'shape', w: it.width || 1, h: tall || it.height || 1, item: it, texts, flowList: flow ? linked.chain[0].list : null,
    ...(tall ? { grow } : null) };
}

// ------------------------------------------------------- linked text boxes --

const flowCache = new WeakMap(); // the head's paragraphs → Map key → flow
let flowSerial = 0;

// The text of a chain shared out to its boxes: {serial, boxes: [a placed list per box], over}. A line (with what
// stands above it in its paragraph: tables, objects) goes to the next box when it does not fit; the last box takes
// all that is left and may overflow (`over`; shapeLayout then shows it taller), so no text is ever out of sight.
export function chainFlow(env, chain) {
  let hit = env.chainFlows.get(chain);
  if (hit) return hit;
  const head = chain[0];
  const rooms = chain.map(b => boxRoom(b.item, b.item.shape, b.item.shape.m || IDENTITY, b.lst));
  const paragraphs = head.lst.paragraphs;
  const key = `${head.list}|${rooms.map(r => `${r.along},${r.across},${r.vert}`).join(';')}|${env.shapesKey}|${env.labelsKey}|` +
    paragraphs.map(p => env.prefixes.get(p)?.text ?? '').join(',');
  let byKey = flowCache.get(paragraphs);
  if (!byKey) flowCache.set(paragraphs, (byKey = new Map()));
  hit = byKey.get(key);
  if (!hit) {
    if (byKey.size > 6) byKey.clear();
    byKey.set(key, (hit = flowChain(env, head, paragraphs, rooms)));
  }
  env.chainFlows.set(chain, hit);
  return hit;
}

function flowChain(env, head, paragraphs, rooms) {
  const outer = env.vert;
  const boxes = [];
  let pi = 0;
  let from = 0; // offset in paragraph `pi` where the next box goes on
  let over = false;
  for (let k = 0; k < rooms.length; k++) {
    const room = rooms[k];
    const last = k === rooms.length - 1;
    env.vert = room.vert;
    const width = room.along;
    const entries = [];
    let y = 0;
    let end = 0; // where the ink of the box ends
    while (pi < paragraphs.length) {
      const L = layoutParagraph(paragraphs[pi], width, env, null, from, true);
      const top = y;
      let at = y + (from ? 0 : L.before);
      const linesTop = at;
      const blocks = [];
      for (const b of from ? [] : L.blocks) {
        const it = b.item;
        const m = marginsOf(it, room.vert);
        at += m[2] + Math.max(it.pos?.vertOffset || 0, 0);
        const home = [blockX({ ...it, pos: { ...(it.pos || {}), horzAlign: 'LEFT', horzOffset: 0 } }, b.obj.w, 0, width, 0, width), at - Math.max(it.pos?.vertOffset || 0, 0)];
        blocks.push({ a: b, x: blockX(it, b.obj.w, 0, width, 0, width) + marginDx(it), y: at, home: room.vert ? null : home });
        at += (b.obj.fullH ?? b.obj.h) + m[3];
      }
      // how many lines fit, each ending where its letters end (the spacing below the last one may stick out)
      const lineYs = [];
      let ink = at;
      let n = 0;
      if (L.objectOnly) {
        let h = 0;
        for (const line of L.lines) { lineYs.push(linesTop + h); h += line.height; }
        at = Math.max(at, linesTop + h);
        ink = at;
        n = L.lines.length;
        if (!last && ink > room.across + 1) n = 0;
      } else {
        for (const line of L.lines) {
          const bottom = at + line.ascent + line.descent;
          if (!last && bottom > room.across + 1) break;
          lineYs.push(at);
          ink = Math.max(ink, bottom);
          at += line.height;
          n += 1;
        }
      }
      if (!n && L.lines.length) {
        // nothing of the paragraph fits: the next box takes it, unless this one is empty and no later one is taller
        const need = L.objectOnly ? at : at + L.lines[0].ascent + L.lines[0].descent;
        if (entries.length || rooms.slice(k + 1).some(r => r.across + 1 >= need)) break;
        if (L.objectOnly) n = L.lines.length;
        else {
          lineYs.push(at);
          ink = at + L.lines[0].ascent + L.lines[0].descent;
          at += L.lines[0].height;
          n = 1;
        }
      }
      const whole = n === L.lines.length;
      const part = whole ? L : (L.parts ||= new Map()).get(n) || L.parts.set(n, { ...L, id: ++layoutSerial, lines: L.lines.slice(0, n), after: 0 }).get(n);
      y = at + (whole ? L.after : 0);
      end = ink;
      entries.push({ pi, L: part, top, blocks, lineYs, floats: from ? [] : L.floats });
      if (!whole) { from = L.lines[n].start; break; }
      pi += 1;
      from = 0;
    }
    if (last) over = end > room.across + 1;
    boxes.push({ listId: head.list, width, height: y, inner: end, vert: room.vert, entries });
  }
  env.vert = outer;
  return { serial: ++flowSerial, boxes, over };
}

// The flows of the document's chains, to tell whether anything a linked box shows has changed.
function chainSig(env) {
  return env.chains.chains.map(c => chainFlow(env, c).serial).join(',');
}

function captionOf(it, env, objW) {
  const cap = it.caption;
  const lst = cap && it.lists?.[cap.list];
  if (!lst) return null;
  const side = cap.side || 'BOTTOM';
  const w = side === 'LEFT' || side === 'RIGHT' ? (cap.width || 8504) : objW;
  const R = placeList(`${it.c}:${cap.list}`, lst.paragraphs, Math.max(w, 500), env);
  return { R, side, gap: cap.gap ?? 850, w, h: R.height };
}

function objectLayout(it, env, width) {
  let O;
  if (it.kind === 'table') O = layoutTable(it, env);
  else if (it.kind === 'shape') O = shapeLayout(it, env);
  else if (hasTextObj(it)) O = (it.kind === 'dutmal' ? dutmalLayout : composeLayout)(it, env, textWidth); // 덧말, 글자 겹치기
  else O = { kind: it.kind, w: it.width || 1, h: it.height || 1, item: it };
  const cap = captionOf(it, env, O.w);
  if (!cap) return O;
  if (it.kind === 'table') return { ...O, cap, fullH: O.h + cap.h + cap.gap };
  let ox = 0, oy = 0, cx = 0, cy = 0, w = O.w, h = O.h;
  if (cap.side === 'TOP') { oy = cap.h + cap.gap; h = O.h + oy; w = Math.max(O.w, cap.w); }
  else if (cap.side === 'LEFT') { ox = cap.w + cap.gap; w = O.w + ox; h = Math.max(O.h, cap.h); }
  else if (cap.side === 'RIGHT') { cx = O.w + cap.gap; w = cx + cap.w; h = Math.max(O.h, cap.h); }
  else { cy = O.h + cap.gap; h = cy + cap.h; w = Math.max(O.w, cap.w); }
  return { kind: 'captioned', body: O, ox, oy, cap, cx, cy, w, h, item: it };
}

export function layoutTable(it, env) {
  const hit = tableCache.get(it);
  if (hit && hit.env === env.shapesKey && hit.labels === env.labelsKey) return hit.T;
  const rows = Math.max(it.rows || 1, 1);
  const cols = Math.max(it.cols || 1, 1);
  const indexed = (it.lists || []).map((c, k) => ({ c, k })).filter(x => !x.c.caption);
  const cells = indexed.map(x => x.c);
  const xb = new Array(cols + 1).fill(null);
  xb[0] = 0;
  for (let changed = true; changed;) {
    changed = false;
    for (const c of cells) {
      const a = c.col;
      const b = Math.min(c.col + c.colSpan, cols);
      if (xb[a] !== null && xb[b] === null) { xb[b] = xb[a] + c.width; changed = true; }
      else if (xb[b] !== null && xb[a] === null) { xb[a] = xb[b] - c.width; changed = true; }
    }
  }
  for (let k = 1; k <= cols; k++) {
    if (xb[k] !== null) continue;
    let m = k + 1;
    while (m <= cols && xb[m] === null) m += 1;
    const right = m <= cols ? xb[m] : (xb[k - 1] + ((it.width || cols * 5000) - xb[k - 1]) / (cols - k + 1) * (cols - k + 1));
    const step = (right - xb[k - 1]) / (m - k + 1);
    for (let q = k; q < m && q <= cols; q++) xb[q] = xb[q - 1] + step;
  }
  const inner = it.inMargin || [510, 510, 141, 141];
  const placed = indexed.map(({ c, k }) => {
    const m = c.margin || inner;
    const w = xb[Math.min(c.col + c.colSpan, cols)] - xb[c.col];
    const listId = `${it.c}:${k}`;
    // a vertical cell is laid out when the row heights are known: they are the length of its lines
    if (isVertical(c.textDir)) return { cell: c, k, listId, w, m, vert: c.textDir, content: null, need: 0 };
    const content = placeList(listId, c.paragraphs, Math.max(w - m[0] - m[1], 100), env);
    return { cell: c, k, listId, w, m, content, need: content.inner + m[2] + m[3] };
  });
  const rh = new Array(rows).fill(0);
  for (const pc of placed) {
    if (pc.cell.rowSpan === 1 && pc.cell.row < rows) rh[pc.cell.row] = Math.max(rh[pc.cell.row], pc.cell.height || 0, pc.need);
  }
  for (const pc of placed) {
    const c = pc.cell;
    if (c.rowSpan <= 1) continue;
    const r1 = Math.min(c.row + c.rowSpan, rows);
    const target = Math.max(c.height || 0, pc.need);
    let sum = 0;
    const zero = [];
    for (let r = c.row; r < r1; r++) { sum += rh[r]; if (!rh[r]) zero.push(r); }
    if (zero.length && sum < target) {
      const per = (target - sum) / zero.length;
      for (const r of zero) rh[r] = per;
      sum = target;
    }
    if (sum < target) rh[r1 - 1] += target - sum;
  }
  for (let r = 0; r < rows; r++) if (!rh[r]) rh[r] = 1000;
  // [추정] a vertical cell whose columns do not fit its width makes its row higher (longer lines, fewer of them)
  for (const pc of placed) {
    if (!pc.vert) continue;
    const c = pc.cell;
    const r1 = Math.min(c.row + c.rowSpan, rows);
    let height = 0;
    for (let r = c.row; r < r1; r++) height += rh[r];
    const need = verticalLength(pc, height - pc.m[2] - pc.m[3], env);
    if (need + pc.m[2] + pc.m[3] > height) rh[r1 - 1] += need + pc.m[2] + pc.m[3] - height;
  }
  const yb = [0];
  for (let r = 0; r < rows; r++) yb.push(yb[r] + rh[r]);
  for (const pc of placed) {
    const c = pc.cell;
    pc.x = xb[c.col];
    pc.y = yb[c.row];
    pc.h = yb[Math.min(c.row + c.rowSpan, rows)] - yb[c.row];
    if (pc.vert) pc.content = placeList(pc.listId, c.paragraphs, Math.max(pc.h - pc.m[2] - pc.m[3], 100), env, pc.vert);
    const free = (pc.vert ? pc.w - pc.m[0] - pc.m[1] : pc.h - pc.m[2] - pc.m[3]) - pc.content.inner;
    const off = c.vAlign === 'CENTER' ? free / 2 : c.vAlign === 'BOTTOM' ? free : 0;
    // vertical: 세로 정렬 moves the columns (위 = at the right, where the text starts)
    if (pc.vert) { pc.dy = pc.m[2]; pc.dx = Math.max(off, 0); } else pc.dy = pc.m[2] + off;
  }
  let headerRows = 0;
  if (it.repeatHeader) {
    for (let r = 0; r < rows; r++) {
      const inRow = placed.filter(pc => pc.cell.row === r);
      if (inRow.length && inRow.every(pc => pc.cell.header)) headerRows = r + 1;
      else break;
    }
  }
  // cells in row order (the usual file): where the cells of each row start, so that a page slice of a table that is
  // hundreds of rows long looks at its own rows and not at every cell (emitTable)
  let rowFirst = null;
  let maxSpan = 1;
  if (placed.every((pc, i) => pc.cell.row >= 0 && pc.cell.row < rows && (i === 0 || pc.cell.row >= placed[i - 1].cell.row))) {
    rowFirst = new Array(rows + 1).fill(placed.length);
    for (let i = placed.length - 1; i >= 0; i--) {
      rowFirst[placed[i].cell.row] = i;
      maxSpan = Math.max(maxSpan, placed[i].cell.rowSpan || 1);
    }
    for (let r = rows - 1; r >= 0; r--) if (rowFirst[r] > rowFirst[r + 1]) rowFirst[r] = rowFirst[r + 1];
  }
  const T = { kind: 'table', item: it, w: xb[cols], h: yb[rows], xb, yb, rows, cols, cells: placed, headerRows, rowFirst, maxSpan,
    zones: zoneRects(placed.map(pc => pc.cell)) };
  tableCache.set(it, { T, env: env.shapesKey, labels: env.labelsKey });
  return T;
}

// A paragraph list laid out without page breaks (cells, headers, notes).
const listCache = new WeakMap();

// The line length (at least `from`) at which the columns of a vertical cell fit between its left and right margins.
function verticalLength(pc, from, env) {
  const room = pc.w - pc.m[0] - pc.m[1];
  const fits = len => placeList(pc.listId, pc.cell.paragraphs, len, env, pc.vert).inner <= room + 0.5;
  let lo = Math.max(from, 100);
  if (fits(lo)) return from;
  let hi = lo;
  do { lo = hi; hi *= 2; } while (hi < 200000 && !fits(hi));
  if (!fits(hi)) return from; // no length helps (too many paragraphs): the columns stick out
  while (hi - lo > 100) {
    const mid = Math.round((lo + hi) / 2);
    if (fits(mid)) hi = mid; else lo = mid;
  }
  return hi;
}

// `vert`: '' or the 세로쓰기 mode of the list (js/vertical.js). `width` is then the length of the lines, `height` and
// `inner` are what the lines take from right to left, and every position in the result is in the list's logical frame.
export function placeList(listId, paragraphs, width, env, vert = '') {
  let byWidth = listCache.get(paragraphs);
  const key = `${listId}|${width}|${vert}`;
  if (byWidth) {
    const hit = byWidth.get(key);
    if (hit && hit.env === env.shapesKey && hit.labels === env.labelsKey) return hit.R;
  } else {
    listCache.set(paragraphs, (byWidth = new Map()));
  }
  const outer = env.vert;
  env.vert = vert;
  let y = 0;
  let anchor = null; // y of stored vpos 0 while the list is as loaded
  let dirty = false;
  const entries = [];
  paragraphs.forEach((p, pi) => {
    const L = layoutParagraph(p, width, env);
    const top = y;
    y += L.before;
    if (!L.stored && !L.objectOnly) dirty = true;
    const linesTop = y;
    const blocks = [];
    for (const b of L.blocks) {
      const it = b.item;
      const m = marginsOf(it, vert);
      y += m[2] + Math.max(it.pos?.vertOffset || 0, 0);
      const home = [blockX({ ...it, pos: { ...(it.pos || {}), horzAlign: 'LEFT', horzOffset: 0 } }, b.obj.w, 0, width, 0, width), y - Math.max(it.pos?.vertOffset || 0, 0)];
      blocks.push({ a: b, x: blockX(it, b.obj.w, 0, width, 0, width) + marginDx(it), y, home: vert ? null : home });
      y += (b.obj.fullH ?? b.obj.h) + m[3];
      anchor = null;
    }
    const lineYs = [];
    if (L.objectOnly) {
      let h = 0;
      for (const line of L.lines) {
        lineYs.push(linesTop + h);
        h += line.height;
      }
      y = Math.max(y, linesTop + h);
    } else {
      for (const line of L.lines) {
        if (L.stored && !dirty) {
          if (anchor === null) anchor = y - line.vpos;
          y = anchor + line.vpos;
        }
        lineYs.push(y);
        y += line.height;
      }
    }
    y += L.after;
    entries.push({ pi, L, top, blocks, lineYs, floats: L.floats });
  });
  // 한글 does not count the line spacing below the last line of a list
  // (a cell is as tall as its margins plus the text).
  const lastE = entries[entries.length - 1];
  if (lastE && lastE.L.lines.length && !lastE.L.objectOnly) {
    const ll = lastE.L.lines[lastE.L.lines.length - 1];
    y -= Math.max(ll.height - ll.ascent - ll.descent, 0);
  }
  // [관찰] 한글 does not count the 문단 아래 간격 of the last paragraph either when it sizes a cell or a text box and
  // places its text vertically (a two-line cell with 10pt after-spacing keeps the row height 한글 stored, and its
  // text stays centered). ``height`` keeps it for the lists that stack (notes, headers); ``inner`` leaves it out.
  const trail = lastE ? lastE.L.after || 0 : 0;
  const R = { listId, width, height: y, inner: y - trail, vert, entries };
  byWidth.set(key, { R, env: env.shapesKey, labels: env.labelsKey });
  env.vert = outer;
  return R;
}

// Position of an object that does not take part in the text flow.
// The position an object would have with zero offsets and top/left alignment: dragging an object sets its
// offsets from here.
function homeXY(it, w, h, paraTop, colX, colW, g) {
  const zero = { ...it, pos: { ...(it.pos || {}), vertAlign: 'TOP', horzAlign: 'LEFT', vertOffset: 0, horzOffset: 0 } };
  return floatXY(zero, w, h, paraTop, colX, colW, g);
}

function floatXY(it, w, h, paraTop, colX, colW, g) {
  const pos = it.pos || {};
  let base = paraTop;
  let ref = 0;
  if (pos.vertRelTo === 'PAPER') { base = 0; ref = g.height; }
  else if (pos.vertRelTo === 'PAGE') { base = g.body.y; ref = g.body.h; }
  let fy = base + (pos.vertOffset || 0);
  if (ref && pos.vertAlign === 'CENTER') fy = base + (ref - h) / 2 + (pos.vertOffset || 0);
  else if (ref && pos.vertAlign === 'BOTTOM') fy = base + ref - h - (pos.vertOffset || 0);
  return [blockX(it, w, colX, colW, g.body.x, g.body.w, g.width), fy];
}

// [관찰] 한글 keeps a table's 바깥 여백 on the side it is aligned to: a left aligned table in the column starts
// 바깥 여백 왼쪽 to the right of the column edge (an outMargin of 283 = 1 mm moves it 3 px in the 724 px preview,
// seen in two 한글-saved files), a right aligned one ends 바깥 여백 오른쪽 before it. Positions relative to the paper
// or the page body are exact offsets [추정].
export function marginDx(it) {
  const m = it.outMargin;
  const pos = it.pos || {};
  if (!m || it.kind !== 'table' || pos.horzRelTo === 'PAPER' || pos.horzRelTo === 'PAGE') return 0;
  if (pos.horzAlign === 'CENTER') return 0;
  return pos.horzAlign === 'RIGHT' || pos.horzAlign === 'OUTSIDE' ? -(m[1] || 0) : (m[0] || 0);
}

// x of a block object from its horizontal position settings.
function blockX(it, w, colX, colW, bodyX, bodyW, pageW) {
  const pos = it.pos || {};
  let base = colX;
  let ref = colW;
  if (pos.horzRelTo === 'PAPER') { base = 0; ref = pageW ?? colW; }
  else if (pos.horzRelTo === 'PAGE') { base = bodyX; ref = bodyW; }
  const off = pos.horzOffset || 0;
  switch (pos.horzAlign) {
    case 'CENTER': return base + (ref - w) / 2 + off;
    case 'RIGHT': case 'OUTSIDE': return base + ref - w - off;
    default: return base + off;
  }
}

// ----------------------------------------------------------------- pages --

// Unequal column widths (and the gaps between) that add up to this are relative sizes, as 한글 stores them
// (app/columns.py); any other total is HWPUNIT.
export const COLUMN_RELATIVE_TOTAL = 32768;

// Column rectangles of a column definition (item.cols; null: one column) in a page geometry. `xs`/`ws` are in
// reading order (a right-to-left definition lists the rightmost column first); `seps` are the x of the
// separator lines between neighbouring columns.
export function columnsOf(def, g) {
  const W = g.body.w;
  const n = Math.max(def?.count || 1, 1);
  const line = def?.line && def.line.type !== 'NONE' ? def.line : null;
  if (n < 2) return { n: 1, xs: [g.body.x], ws: [W], line: null, seps: [], type: 'NEWSPAPER' };
  let ws;
  let gaps;
  if (def.same || !def.widths?.length) {
    const gap = def.gap || 0;
    ws = Array(n).fill(Math.max((W - gap * (n - 1)) / n, 500));
    gaps = Array(n).fill(gap);
  } else {
    ws = def.widths.slice(0, n);
    gaps = (def.gaps?.length ? def.gaps : Array(n).fill(def.gap || 0)).slice(0, n);
    while (ws.length < n) ws.push(ws[ws.length - 1] || W / n);
    while (gaps.length < n) gaps.push(def.gap || 0);
    const total = ws.reduce((a, b) => a + b, 0) + gaps.slice(0, n - 1).reduce((a, b) => a + b, 0);
    if (Math.abs(total - COLUMN_RELATIVE_TOTAL) <= 2 * n) {
      const k = W / total;
      ws = ws.map(v => v * k);
      gaps = gaps.map(v => v * k);
    }
  }
  let xs = [];
  let x = g.body.x;
  for (let k = 0; k < n; k++) {
    xs.push(x);
    x += ws[k] + gaps[k];
  }
  const seps = [];
  for (let k = 0; k + 1 < n; k++) seps.push((xs[k] + ws[k] + xs[k + 1]) / 2);
  if (def.layout === 'RIGHT') {
    xs = xs.reverse();
    ws = ws.slice().reverse();
  }
  return { n, xs, ws, line, seps, type: def.type || 'NEWSPAPER', layout: def.layout || 'LEFT' };
}

export function geometry(sec) {
  const pg = sec.page;
  let W = pg.width;
  let H = pg.height;
  if (pg.landscape && W < H) [W, H] = [H, W];
  const x = pg.left + (pg.gutter || 0);
  const w = Math.max(W - pg.left - pg.right - (pg.gutter || 0), 1000);
  const top = pg.top;
  const body = { x, y: top + pg.header, w, h: Math.max(H - top - pg.header - pg.bottom - pg.footer, 1000) };
  return {
    width: W, height: H, body,
    headerBox: { x, y: top, w, h: pg.header },
    footerBox: { x, y: H - pg.bottom - pg.footer, w, h: pg.footer },
  };
}

// The geometry the text of a section flows in. A section of 세로쓰기 [관찰: 한글 뷰어] keeps the shape of the paper,
// its margins turn a quarter turn clockwise (left -> top, top -> right, right -> bottom, bottom -> left) and the text
// flows like that of a horizontal section whose frame is turned the same way (js/vertical.js): lines run down, follow
// each other from the right, a 다단 column lies below the one before it. Header and footer stay horizontal bands,
// unless the section asks for them to be turned too (textDirHead): then the whole page is a horizontal page of the
// swapped paper size, turned. `body` is the flow's (logical) rectangle, `turn` takes it to the page, `phys` is the
// geometry on the page.
export function flowGeometry(sec) {
  const g = geometry(sec);
  if (!isVertical(sec.textDir)) return g;
  const { width: W, height: H } = g;
  const pg = sec.page;
  const vert = sec.textDir;
  if (sec.textDirHead) {
    const flow = geometry({ ...sec, page: { ...pg, width: H, height: W, landscape: false } });
    const rect = b => ({ x: W - b.y - b.h, y: b.x, w: b.h, h: b.w });
    return { ...flow, width: W, height: H, vert, whole: true, turn: { X: W, Y: 0, ox: 0, oy: 0, mode: vert },
      phys: { width: W, height: H, body: rect(flow.body), headerBox: rect(flow.headerBox), footerBox: rect(flow.footerBox) } };
  }
  const left = pg.left + (pg.gutter || 0);
  const x = pg.bottom;
  const w = Math.max(W - pg.bottom - pg.top, 1000);
  const body = { x, y: left + pg.header, w, h: Math.max(H - left - pg.header - pg.footer - pg.right, 1000) };
  const phys = { width: W, height: H, body, headerBox: { x, y: left, w, h: pg.header }, footerBox: { x, y: H - pg.right - pg.footer, w, h: pg.footer } };
  return { width: W, height: H, body: { x: body.x, y: body.y, w: body.h, h: body.w }, vert, phys,
    turn: { X: body.x + body.w, Y: body.y, ox: body.x, oy: body.y, mode: vert } };
}

// Where the paper's top right corner (its origin for objects placed against the paper) is in the flow.
const paperOrigin = g => [g.turn.ox - g.turn.Y, g.turn.oy - (g.width - g.turn.X)];

// floatXY in the flow of a section: in 세로쓰기 everything is placed in the turned frame [관찰: 한글 뷰어], where the
// paper is as wide as the page is high.
function flowXY(it, w, h, paraTop, colX, colW, g) {
  if (!g.turn) return floatXY(it, w, h, paraTop, colX, colW, g);
  const [x0, y0] = paperOrigin(g);
  const [x, y] = floatXY(it, w, h, paraTop, colX, colW, { width: g.height, height: g.width, body: g.body });
  return [x + (it.pos?.horzRelTo === 'PAPER' ? x0 : 0), y + (it.pos?.vertRelTo === 'PAPER' ? y0 : 0)];
}

const NOTE_GAP_ABOVE = 850;
const NOTE_GAP_BELOW = 567;
const NOTE_BETWEEN = 283;

function pickFurniture(active, number) {
  const side = number % 2 === 0 ? 'EVEN' : 'ODD';
  return active[side] || active.BOTH || null;
}

// ---------------------------------------------------------- incremental --
//
// layoutDocument(doc, env, prev) may start from the previous layout of (nearly) the same document: while it flows
// the paragraphs of the body it records, before each one, a snapshot of its whole state (`snap`). The next layout
// restarts at the snapshot of the first paragraph that changed (the page it was on is cut back to that point, the
// pages before are reused as they are) and goes on until its state equals the snapshot the old layout had before the
// same (unchanged) paragraph, a "re-synchronisation": from there on everything would come out the same, so the old
// pages after it are taken over. The result is exactly what a full layout gives (tests/test_editor_perf.py checks it).
// The old layout is consumed: its pages are edited in place.

// The master pages are laid out when a page is drawn (flatten), never while the body flows: the shell ignores them
// (pageKey notices a changed master page instead).
const shellKeys = o => Object.keys(o).filter(k => k !== 'masterPages');
const sameShell = (a, b) => {
  const ka = shellKeys(a);
  if (ka.length !== shellKeys(b).length) return false;
  for (const k of ka) if (k !== 'paragraphs' && a[k] !== b[k]) return false;
  return true;
};

const samePrefixes = (a, b) => {
  for (const [p, v] of b) {
    const o = a.get(p);
    if (o !== undefined && (o.sig !== v.sig || o.text !== v.text)) return false;
  }
  return true;
};

// What can be reused of `prev` for `doc`: {k0, a0, snap, last, tail, delta} or null (lay everything out).
function planIncremental(doc, env, prev) {
  const ck = prev?.ck;
  if (!ck || ck.useStored !== options.useStored || ck.secs.length !== doc.sections.length) return null;
  const pe = prev.env;
  if (env.pageNotes || env.sectionEndnotes) return null; // numbers / places that follow the layout: lay out everything
  if (pe.shapesKey !== env.shapesKey || pe.labelsKey !== env.labelsKey || !samePrefixes(pe.prefixes, env.prefixes)) return null;
  // a linked text box may be drawn on a page before the edit, or far after it: then everything is laid out
  if (chainSig(pe) !== chainSig(env)) return null;
  let k0 = -1;
  let last = -1;
  const diff = [];
  for (let k = 0; k < doc.sections.length; k++) {
    const sec = doc.sections[k];
    const old = ck.secs[k];
    if (!sameShell(sec, old.sec)) return null;
    if (sec.paragraphs === old.paras) continue;
    if (k0 < 0) k0 = k;
    last = k;
    const a = sec.paragraphs;
    const b = old.paras;
    let pre = 0;
    const n = Math.min(a.length, b.length);
    while (pre < n && a[pre] === b[pre]) pre++;
    let suf = 0;
    while (suf < n - pre && a[a.length - 1 - suf] === b[b.length - 1 - suf]) suf++;
    diff[k] = { pre, tail: a.length - suf, delta: b.length - a.length };
  }
  if (k0 < 0) return { same: true };
  // restart a little earlier: a snapshot must exist, and 다음 문단과 함께 looks at the paragraphs that follow
  const paras = doc.sections[k0].paragraphs;
  const snaps = ck.secs[k0].snaps;
  let a0 = Math.min(diff[k0].pre, paras.length - 1, snaps.length - 1);
  while (a0 > 0 && (!snaps[a0] || env.ps(paras[a0 - 1].ps).keepWithNext)) a0 -= 1;
  if (a0 < 0 || !snaps[a0]) return null;
  return { k0, a0, snap: snaps[a0], last, diff };
}

// The lines and nested objects of a table cell, as table-local [top, bottom] ranges (cut points go between them).
function cellSpans(T, pc) {
  if (pc.spans) return pc.spans;
  // the columns of a vertical cell all run from its top to its bottom: a page break cannot go through them
  if (pc.vert) return (pc.spans = [[T.yb[pc.cell.row], T.yb[Math.min(pc.cell.row + pc.cell.rowSpan, T.rows)]]]);
  const base = T.yb[pc.cell.row] + pc.dy;
  const out = [];
  for (const e of pc.content.entries) {
    for (const b of e.blocks) out.push([base + b.y, base + b.y + (b.a.obj.fullH ?? b.a.obj.h)]);
    e.L.lines.forEach((line, li) => out.push([base + e.lineYs[li], base + e.lineYs[li] + Math.max(line.ascent + line.descent, 1)]));
  }
  return (pc.spans = out);
}

// Where a table piece that starts at table-local `t0` may end when it cannot go below `limit`: at `limit`, or higher
// so that no line (or nested object) of a cell is cut. A cell none of whose remaining lines fit keeps all of them for
// the next piece. Returns t0 when nothing fits.
function cutAt(T, t0, limit) {
  let c = limit;
  for (let again = true, guard = 0; again && guard < 50; guard++) {
    again = false;
    for (const pc of T.cells) {
      const top = T.yb[pc.cell.row];
      const bot = T.yb[Math.min(pc.cell.row + pc.cell.rowSpan, T.rows)];
      if (!(top < c && c < bot)) continue;
      for (const [a, b] of cellSpans(T, pc)) {
        if (!(a < c - 0.5 && c < b - 0.5)) continue;
        // the first line still to show cannot be cut off from the cell's start: the whole cell waits
        const first = !cellSpans(T, pc).some(([a2, b2]) => a2 >= t0 - 0.5 && b2 <= a + 0.5 && a2 < a - 0.5);
        const to = first && top > t0 + 0.5 ? top : a;
        if (to < c) { c = to; again = true; }
        break;
      }
    }
  }
  return c;
}

export function layoutDocument(doc, env, prev = null) {
  let L = layoutCore(doc, env, prev);
  // footnotes numbered per page (쪽마다 새로): the numbers follow the pages, so lay out again with them
  for (let pass = 0; env.pageNotes && pass < 2 && relabelPageNotes(L); pass++) L = layoutCore(doc, env, null);
  noteLastPages(L);
  numberLines(doc, L.pages);
  return L;
}

function relabelPageNotes(L) {
  const { env, doc } = L;
  let changed = false;
  const set = (key, text) => { if (env.labels.get(key) !== text) { env.labels.set(key, text); changed = true; } };
  for (const page of L.pages) {
    const shape = noteShapeOf(doc, page.si, 'footnote');
    if (shape?.numbering !== 'ON_PAGE') continue;
    let n = (shape.start || 1) - 1;
    for (const note of page.notes) {
      n += 1;
      env.noteNo.set(note.item.c, n);
      set(note.item.c, noteMark(n, shape));
      env.noteText.set(note.item.c, noteNumber(n, shape));
      for (const p of note.item.lists?.[0]?.paragraphs || []) {
        for (const it of p.items) {
          if (!('t' in it) && it.kind === 'autoNum' && it.numType === 'FOOTNOTE') set(it.c, noteMark(n, shape));
        }
      }
    }
  }
  if (changed) env.labelsKey = [...env.labels.values()].join(',');
  return changed;
}

// 바탕쪽 of 마지막 쪽: the last page of every section (the display list of a page depends on it).
function noteLastPages(L) {
  const last = new Map();
  for (const p of L.pages) last.set(p.si, p);
  const old = L.env.lastPages;
  L.env.lastPages = last;
  const first = L.env.masterEdit ? firstMasterPage(L) : -1;
  L.env.masterFirst = first;
  if (old) for (const [si, p] of last) if (old.get(si) !== p && hasExtended(L.doc, si)) { delete p.flat; delete p.idx; }
}

function layoutCore(doc, env, prev = null) {
  const plan = prev ? planIncremental(doc, env, prev) : null;
  if (plan?.same) return { ...prev, env, doc };
  const ckSecs = [];
  let ckFinal = null;
  let spliced = false;
  let pages = [];
  let pageNo = 0;
  let headers = { BOTH: null, ODD: null, EVEN: null };
  let footers = { BOTH: null, ODD: null, EVEN: null };
  let pageNum = null;
  let page = null;
  let y = 0;
  let empty = true;
  let g = null;
  let si = 0;
  let secGrid = null; // 줄/글자 격자 of the section being laid out
  // columns: the definition in force, the current column and the region they started at
  let cols = null;
  let colsKey = '';
  let col = 0;
  let cx = 0;
  let cw = 0;
  let regionTop = 0;
  let regionMax = 0;
  let rowTop = 0; // where the next column starts (the region's top; in a parallel region, the current row's)
  let regionIdx = 0; // index in page.items where this page's part of the region begins
  let regionSerial = 0; // serial of the region's first column on this page
  let regionForced = false; // a column break was made inside the region
  let regionMeasured = false; // some line of the region was laid out by measuring, not from the file's positions
  let serial = 0; // reading order of columns, over the whole document
  // unedited text keeps 한글's vertical positions (anchor = y of vpos 0); lastV: vpos of the previous line
  let anchor = null;
  let lastV = null;
  let lastH = 0; // height of that line
  let pushed = false; // the paragraph above was only a table the text is pushed past (obstacleOnly)
  let dirty = false;

  const syncCols = () => {
    cx = cols.xs[col];
    cw = cols.ws[col];
    serial += 1;
  };
  // 배분 다단: spread the lines of the region's last page evenly over its columns (the smallest column height
  // that fits them all). Only plain lines of one list are moved; stored positions of an unedited region are trusted.
  const balanceRegion = () => {
    if (cols.type !== 'BALANCED_NEWSPAPER' || cols.n < 2 || regionForced || !regionMeasured) return;
    const mine = page.items.slice(regionIdx);
    if (!mine.length || !mine.every(e => e.k === 'line' && e.zone === 'body' && !e.float)) return;
    const order = [...new Set(mine.map(e => e.cs))].sort((a, b) => a - b);
    const slots = [];
    for (const cs of order) {
      let end = regionTop;
      for (const e of mine.filter(x => x.cs === cs)) {
        const h = e.L.lines[e.li].height;
        slots.push({ e, lead: Math.max(e.y - end, 0), h });
        end = e.y + h;
      }
    }
    const need = s => s.lead + s.h;
    const total = slots.reduce((a, s) => a + need(s), 0);
    const fits = H => {
      let cur = 0;
      let used = 1;
      for (const s of slots) {
        if (cur + need(s) > H && cur > 0) { used += 1; cur = 0; }
        cur += need(s);
      }
      return used <= cols.n;
    };
    let lo = Math.max(...slots.map(need));
    let hi = total;
    while (lo < hi) {
      const mid = Math.floor((lo + hi) / 2);
      if (fits(mid)) hi = mid; else lo = mid + 1;
    }
    let c = 0;
    let cur = 0;
    let tallest = 0;
    for (const s of slots) {
      if (cur + need(s) > lo && cur > 0) { c += 1; cur = 0; }
      s.e.x = s.e.cx0 = cols.xs[c];
      s.e.cx1 = cols.xs[c] + cols.ws[c];
      s.e.cs = regionSerial + c;
      s.e.y = regionTop + cur + s.lead;
      cur += need(s);
      tallest = Math.max(tallest, cur);
    }
    serial = Math.max(serial, regionSerial + c);
    regionMax = regionTop + tallest;
    y = regionTop + tallest;
    col = c;
  };
  // Separator lines of the columns that ended at `y`; `last`: the region ends here (not at a page end).
  const finishRegion = (last = false) => {
    if (!page || cols.n < 2) return;
    if (last) balanceRegion();
    if (!cols.line) return;
    const y1 = Math.max(regionMax, y);
    if (y1 <= regionTop) return;
    page.items.push({ k: 'colsep', xs: cols.seps, y0: regionTop, y1, line: cols.line, cs: serial });
  };
  const newPage = () => {
    if (page) finishRegion(false);
    pageNo += 1;
    page = { index: pages.length, si, number: pageNo, width: g.width, height: g.height, g: g.phys || g,
      flow: g.phys ? g : null, items: [], notes: [],
      notesH: 0, header: pickFurniture(headers, pageNo), footer: pickFurniture(footers, pageNo), pageNum, hide: null };
    pages.push(page);
    y = g.body.y;
    empty = true;
    col = 0;
    regionTop = y;
    regionMax = y;
    rowTop = y;
    regionIdx = 0;
    regionForced = false;
    regionMeasured = false;
    anchor = null;
    lastV = null;
    lastH = 0;
    syncCols();
    regionSerial = serial;
  };
  // Next column, or the next page after the last column.
  const advance = () => {
    if (col + 1 < cols.n) {
      regionMax = Math.max(regionMax, y);
      col += 1;
      y = rowTop;
      empty = true;
      anchor = null;
      lastV = null;
      lastH = 0;
      syncCols();
    } else {
      newPage();
    }
  };
  // 단 나누기: the next column from its top. In a parallel region the last column goes on to a new row.
  const breakColumn = () => {
    regionForced = true;
    if (cols.type === 'PARALLEL' && col + 1 >= cols.n) {
      regionMax = Math.max(regionMax, y);
      col = 0;
      rowTop = regionMax;
      y = rowTop;
      empty = true;
      anchor = null;
      lastV = null;
      lastH = 0;
      syncCols();
      if (y >= bottom()) newPage();
    } else {
      advance();
    }
  };
  const setCols = (def, force = false) => {
    const same = !force && cols && def.n === cols.n && def.xs.every((v, k) => Math.abs(v - cols.xs[k]) < 1) &&
      def.ws.every((v, k) => Math.abs(v - cols.ws[k]) < 1) && JSON.stringify(def.line) === JSON.stringify(cols.line) &&
      def.type === cols.type;
    if (same) return;
    if (page) {
      finishRegion(true);
      y = Math.max(y, regionMax);
    }
    cols = def;
    colsKey = JSON.stringify(def);
    col = 0;
    regionTop = y;
    regionMax = y;
    rowTop = y;
    regionIdx = page ? page.items.length : 0;
    regionForced = false;
    regionMeasured = false;
    anchor = null;
    lastV = null;
    lastH = 0;
    syncCols();
    regionSerial = serial;
  };
  // [관찰: 한글 뷰어] in 세로쓰기 with columns a footnote stands at the end of its own column, which alone gets shorter
  const perColumn = () => !!g.vert && cols.n > 1;
  const columnNotes = () => {
    const gaps = noteGapsHere();
    const mine = page.notes.filter(n => n.cs === serial);
    return mine.length ? mine.reduce((t, n) => t + n.R.height + gaps.between, gaps.above + gaps.below) - trailing(mine[mine.length - 1].R) : 0;
  };
  const spare = () => (page.notes.length ? trailing(page.notes[page.notes.length - 1].R) : 0);
  const bottom = () => g.body.y + g.body.h - (perColumn() ? columnNotes() : page.notesH - spare());
  const furniture = it => {
    if (it.kind === 'header' || it.kind === 'footer') {
      // copy on write: snapshots keep the sets as they were
      const set = { ...(it.kind === 'header' ? headers : footers), [it.apply || 'BOTH']: it };
      if ((it.apply || 'BOTH') === 'BOTH') { set.ODD = null; set.EVEN = null; }
      if (it.kind === 'header') headers = set; else footers = set;
      page.header = pickFurniture(headers, page.number);
      page.footer = pickFurniture(footers, page.number);
    } else if (it.kind === 'pageNum') {
      pageNum = it;
      page.pageNum = it;
    }
  };

  // 새 번호로 시작 (page numbers restart on the page that holds the control) and 감추기 (what the page leaves out)
  const pageControls = p => {
    const ctl = [];
    for (const it of p.items) if (!('t' in it) && (it.kind === 'newNum' || it.kind === 'pageHiding')) ctl.push(it);
    return ctl.length ? () => {
      for (const it of ctl) {
        if (it.kind === 'newNum') {
          if (it.numType !== 'PAGE') continue;
          pageNo = it.number ?? 1;
          page.number = pageNo;
          page.header = pickFurniture(headers, pageNo);
          page.footer = pickFurniture(footers, pageNo);
        } else if (it.hide) {
          page.hide = { ...(page.hide || {}) };
          for (const [k, v] of Object.entries(it.hide)) if (v) page.hide[k] = true;
        }
      }
    } : null;
  };

  const noteGapsHere = () => noteGaps(doc, page.si, 'footnote');
  const noteHeight = (line, L) => {
    const gaps = noteGapsHere();
    let h = 0;
    for (const b of line.boxes) {
      if (b.type !== 'label' || b.item.kind !== 'footnote') continue;
      const lst = b.item.lists?.[0];
      if (!lst) continue;
      const R = placeList(`${b.item.c}:0`, lst.paragraphs, perColumn() ? cw : g.body.w, env, g.vert || '');
      h += R.height + gaps.between;
    }
    if (h && !(perColumn() ? page.notes.some(n => n.cs === serial) : page.notes.length)) h += gaps.above + gaps.below;
    return h;
  };
  const addNotes = line => {
    const gaps = noteGapsHere();
    for (const b of line.boxes) {
      if (b.type !== 'label' || b.item.kind !== 'footnote') continue;
      const lst = b.item.lists?.[0];
      if (!lst) continue;
      const own = perColumn();
      const R = placeList(`${b.item.c}:0`, lst.paragraphs, own ? cw : g.body.w, env, g.vert || '');
      if (own) {
        page.notes.push({ item: b.item, R, cs: serial, x: cx, w: cw });
        continue;
      }
      if (!page.notes.length) page.notesH += gaps.above + gaps.below;
      page.notes.push({ item: b.item, R });
      page.notesH += R.height + gaps.between;
    }
  };

  // [관찰] pageBreak CELL ("셀 단위로 나눔"): the cells of a row are cut at the page bottom, each at a line boundary;
  // what did not fit goes on from the top of the next page (a cell with less content shows empty space there).
  // The table is placed as pieces of table-local y ranges [t0, t1) (a piece is {r0, r1, t0, t1, repeat}).
  const placeCut = (T, it, x, list, pi, zone) => {
    const total = T.yb[T.rows];
    let t0 = 0;
    let repeat = 0;
    while (t0 < total - 0.5) {
      const head = repeat ? T.yb[repeat] : 0;
      const room = bottom() - y - head;
      let t1 = total;
      if (t0 + room < total - 0.5) t1 = cutAt(T, t0, t0 + room);
      if (t1 <= t0 + 0.5) {
        if (!empty) {
          advance();
          dirty = true;
          repeat = t0 > 0 ? T.headerRows : 0;
          continue;
        }
        // nothing fits on an empty page: the next row (or what is left of it) overflows
        t1 = T.yb.find(v => v > t0 + 0.5) ?? total;
      }
      let r0 = 0;
      while (r0 + 1 < T.rows && T.yb[r0 + 1] <= t0 + 0.5) r0 += 1;
      let r1 = r0 + 1;
      while (r1 < T.rows && T.yb[r1] < t1 - 0.5) r1 += 1;
      page.items.push({ k: 'table', T, x, y, r0, r1, t0, t1, repeat, list, pi, zone });
      y += head + t1 - t0;
      empty = false;
      t0 = t1;
      if (t0 < total - 0.5) {
        advance();
        repeat = T.headerRows && t0 >= T.yb[T.headerRows] ? T.headerRows : 0;
      }
    }
  };
  const placeTable = (a, list, pi, zone) => {
    const it = a.item;
    const T = a.obj;
    const m = it.outMargin || [0, 0, 0, 0];
    const x = blockX(it, T.w, cx, cw, g.body.x, g.body.w, g.width) + marginDx(it);
    y += m[2] + Math.max(it.pos?.vertOffset || 0, 0);
    const cap = T.cap;
    if (cap && cap.side === 'TOP') {
      if (y + cap.h > bottom() && !empty) advance();
      page.items.push({ k: 'caption', R: cap.R, x, y, zone });
      y += cap.h + cap.gap;
    }
    if (it.pageBreak === 'CELL' && T.rows > 0) {
      placeCut(T, it, x, list, pi, zone);
    } else {
    let r = 0;
    let repeat = 0;
    while (r < T.rows) {
      const head = repeat ? T.yb[repeat] : 0;
      let r1 = r;
      while (r1 < T.rows && y + head + (T.yb[r1 + 1] - T.yb[r]) <= bottom()) r1 += 1;
      if (r1 === r) {
        if (!empty) {
          advance();
          dirty = true;
          repeat = r > 0 ? T.headerRows : 0;
          continue;
        }
        r1 = r + 1; // a row taller than the page: let it overflow
      }
      page.items.push({ k: 'table', T, x, y, r0: r, r1, repeat, list, pi, zone });
      y += head + T.yb[r1] - T.yb[r];
      empty = false;
      r = r1;
      if (r < T.rows) {
        advance();
        dirty = true;
        repeat = T.headerRows && r >= T.headerRows ? T.headerRows : 0;
      }
    }
    }
    if (cap && cap.side !== 'TOP') {
      y += cap.gap;
      if (y + cap.h > bottom() && !empty) advance();
      page.items.push({ k: 'caption', R: cap.R, x, y, zone });
      y += cap.h;
    }
    y += m[3];
  };
  const placeObject = (a, list, pi, zone) => {
    const it = a.item;
    // (in 세로쓰기 the object stays upright in a box of the turned flow; a table is not cut at the page end)
    const m = marginsOf(it, g.vert);
    const off = Math.max(it.pos?.vertOffset || 0, 0);
    const h = a.obj.h + m[2] + m[3] + off;
    if (y + h > bottom() && !empty) advance();
    const paper = g.turn && it.pos?.horzRelTo === 'PAPER' ? paperOrigin(g)[0] : 0;
    const x = paper + blockX(it, a.obj.w, cx, cw, g.body.x, g.body.w, g.turn ? g.height : g.width);
    const home = g.vert ? null : [blockX({ ...it, pos: { ...(it.pos || {}), horzAlign: 'LEFT', horzOffset: 0 } }, a.obj.w, cx, cw, g.body.x, g.body.w, g.width),
      y + m[2]];
    y += m[2] + off;
    page.items.push({ k: 'object', O: a.obj, x, y, list, pi, zone, home });
    y += a.obj.h + m[3];
    empty = false;
  };
  const placeFloat = (a, paraTop, list, pi) => {
    const it = a.item;
    const pos = it.pos || {};
    const [fx, fy] = flowXY(it, a.obj.w, a.obj.h, paraTop, cx, cw, g);
    const entry = a.obj.kind === 'table'
      ? { k: 'table', T: a.obj, x: fx, y: fy, r0: 0, r1: a.obj.rows, repeat: 0, list, pi, float: true }
      : { k: 'object', O: a.obj, x: fx, y: fy, list, pi, float: true,
        home: g.vert ? null : homeXY(it, a.obj.w, a.obj.h, paraTop, cx, cw, g) };
    entry.behind = pos.textWrap === 'BEHIND_TEXT';
    page.items.push(entry);
  };

  // The whole state of the flow (see "incremental" above).
  const snapshot = (wraps = null) => ({
    page, pageIdx: page.index, items: page.items.length, notes: page.notes.length, notesH: page.notesH, number: page.number,
    header: page.header, footer: page.footer, pnum: page.pageNum, hide: page.hide, pageNo, headers, footers, pageNum, y, empty,
    col, cols, colsKey, cx, cw, regionTop, regionMax, rowTop, regionIdx, regionSerial, regionForced, regionMeasured, serial,
    anchor, lastV, lastH, pushed, dirty, g, si, wraps,
  });
  const sameFurniture = (a, b) => a === b || (a.BOTH === b.BOTH && a.ODD === b.ODD && a.EVEN === b.EVEN);
  const sameHide = (a, b) => a === b || (!!a && !!b && JSON.stringify(a) === JSON.stringify(b));
  const sameWraps = (a, b) => {
    if (a.length !== b.length) return false;
    for (let k = 0; k < a.length; k++) {
      const u = a[k];
      const v = b[k];
      if (u.pg !== v.pg || u.serial !== v.serial || u.x0 !== v.x0 || u.y0 !== v.y0 || u.x1 !== v.x1 || u.y1 !== v.y1 || u.flow !== v.flow) return false;
    }
    return true;
  };
  const liveWraps = list => list.filter(o => o.pg === page.index && o.serial === serial);
  // Is the flow, right now, in the state `o` was taken in?
  const sameState = (o, wraps) => o.pageIdx === page.index && o.y === y && o.pageNo === pageNo && o.empty === empty && o.col === col &&
    o.cx === cx && o.cw === cw && o.number === page.number && o.serial === serial && o.anchor === anchor && o.lastV === lastV && o.lastH === lastH && o.pushed === pushed &&
    o.dirty === dirty && o.notes === page.notes.length && o.notesH === page.notesH && o.regionTop === regionTop &&
    o.regionMax === regionMax && o.rowTop === rowTop && o.regionSerial === regionSerial && o.regionForced === regionForced &&
    o.regionMeasured === regionMeasured && o.colsKey === colsKey && o.si === si && o.pageNum === pageNum &&
    sameFurniture(o.headers, headers) && sameFurniture(o.footers, footers) && sameHide(o.hide, page.hide) &&
    o.header === page.header && o.footer === page.footer && o.pnum === page.pageNum && sameWraps(o.wraps, wraps);
  // Go back to the state of `o`: the page it was on is cut back to what it held then.
  const restore = (o, copy = null) => {
    pages = pages.slice(0, o.pageIdx + 1);
    if (copy) {
      // the old page stays as it was (its rest may be taken over later); this layout gets a cut-back copy of it
      const was = o.page;
      page = { ...was, items: was.items.slice(0, o.items), notes: was.notes.slice(0, o.notes) };
      pages[o.pageIdx] = page;
      for (let k = copy.from - 1; k >= 0; k--) { // the snapshots before it on that page belong to the copy
        const t = copy.snaps[k];
        if (!t) continue;
        if (t.page !== was) break;
        t.page = page;
      }
      o = { ...o, page };
    } else {
      page = o.page;
      page.items.length = o.items;
      page.notes.length = o.notes;
    }
    page.notesH = o.notesH;
    page.number = o.number;
    page.header = o.header;
    page.footer = o.footer;
    page.pageNum = o.pnum;
    page.hide = o.hide;
    delete page.flat;
    delete page.idx;
    ({ pageNo, headers, footers, pageNum, y, empty, col, cols, colsKey, cx, cw, regionTop, regionMax, rowTop, regionIdx, regionSerial,
      regionForced, regionMeasured, serial, anchor, lastV, lastH, pushed, dirty, g, si } = o);
  };
  // The old layout from `o` on is what this one would give: take its pages over.
  // `shift`: {list, by} when paragraphs were added/removed: the entries of that list after them get new indices.
  const splice = (o, snaps, from, fin, shift) => {
    const old = o.page;
    const now = page;
    const dItems = now.items.length - o.items;
    const dNotes = now.notes.length - o.notes;
    const renumber = arr => {
      for (const e of arr) if (e.list === shift.list && e.pi !== undefined) e.pi -= shift.by;
    };
    if (shift) {
      renumber(old.items.slice(o.items));
      for (let k = old.index + 1; k <= fin.pageIdx; k++) {
        const pg = prev.pages[k];
        renumber(pg.items);
        if (pg.flat) renumber(pg.flat);
        if (pg.idx) {
          renumber(pg.idx.lines);
          pg.idx.byPara = groupLines(pg.idx.lines);
        }
      }
    }
    for (let k = o.items; k < old.items.length; k++) now.items.push(old.items[k]);
    for (let k = o.notes; k < old.notes.length; k++) now.notes.push(old.notes[k]);
    now.notesH = old.notesH;
    now.number = old.number;
    now.header = old.header;
    now.footer = old.footer;
    now.pageNum = old.pageNum;
    now.hide = old.hide;
    // the snapshots on this page point at the new page object now
    for (const t of [...snaps.slice(from), fin]) {
      if (t && t.page === old) { t.page = now; t.items += dItems; t.notes += dNotes; }
    }
    for (let k = old.index + 1; k <= fin.pageIdx; k++) pages.push(prev.pages[k]);
    spliced = true;
    restore(fin);
    delete page.flat;
    delete page.idx;
  };

  const flow = (list, paragraphs, zone, rec = null) => {
    anchor = null;
    lastV = null;
    lastH = 0;
    dirty = false;
    let activeWraps = []; // 어울림 objects placed so far: {pg, serial, x0, y0, x1, y1, flow} in page units
    let from = 0;
    if (rec?.resume) { // start from the snapshot of the first changed paragraph
      restore(rec.resume, { from: rec.start, snaps: rec.snaps });
      activeWraps = [...rec.resume.wraps];
      from = rec.start;
    }
    for (let pi = from; pi < paragraphs.length; pi++) {
      const p = paragraphs[pi];
      if (rec) {
        const old = rec.tail !== undefined && pi >= rec.tail ? rec.old[pi + rec.delta] : null;
        if (old && sameState(old, liveWraps(activeWraps))) {
          rec.snaps = rec.snaps.concat(rec.old.slice(pi + rec.delta));
          splice(old, rec.snaps, pi, prev.ck.final, rec.delta ? { list, by: rec.delta } : null);
          return;
        }
        rec.snaps[pi] = cols.type === 'BALANCED_NEWSPAPER' && cols.n > 1 ? null : snapshot(liveWraps(activeWraps));
      }
      for (const it of p.items) if (!('t' in it) && it.kind === 'cold' && it.cols && zone === 'body') setCols(columnsOf(it.cols, g), true);
      const lay = (q, w, o) => {
        env.grid = zone === 'body' ? secGrid : null;
        env.vert = g.vert || '';
        try { return layoutParagraph(q, w, env, o); } finally { env.grid = null; env.vert = ''; }
      };
      const L0 = lay(p, cw);
      let L = L0;
      if ((p.pageBreak || L.ps.pageBreakBefore) && !empty) newPage();
      else if (p.columnBreak && !empty) breakColumn();
      for (const it of p.items) if (!('t' in it) && (it.kind === 'header' || it.kind === 'footer' || it.kind === 'pageNum')) furniture(it);
      if (!L.stored && !L.objectOnly) dirty = true;
      // 한글 began a new page where the first stored line goes back: before the paragraph's block objects are placed
      if (!empty && L.stored && !dirty && !L.objectOnly && L.blocks.length && L.lines.length && lastV !== null &&
          (L.lines[0].vpos < lastV || (L.lines[0].vpos === lastV && lastH > 0))) advance();
      // 다음 문단과 함께 (keeps.js): not for lines that keep 한글's own positions
      if (!empty && !L.objectOnly && !(L.stored && !dirty) && L.ps.keepWithNext) {
        const need = keepNeed(paragraphs, pi, q => (q === pi ? L : lay(paragraphs[q], cw)));
        if (need > 0 && y + need > bottom() && need <= g.body.h) advance();
      }
      const paraTop = y;
      const paraPage = page;
      const applyControls = pageControls(p);
      // objects the text goes around: those of this paragraph and the ones above that still reach down here
      const mine = [];
      for (const a of L0.wraps) {
        if (L0.blocks.includes(a)) continue; // a table that fills the column is a block, not an obstacle
        const [fx, fy] = flowXY(a.item, a.obj.w, a.obj.h, paraTop, cx, cw, g);
        const m = marginsOf(a.item, g.vert);
        mine.push({ pg: paraPage.index, serial, x0: fx - m[0], y0: fy - m[2], x1: fx + a.obj.w + m[1],
          y1: fy + (a.obj.fullH ?? a.obj.h) + m[3], flow: a.item.pos?.textFlow || 'BOTH_SIDES' });
      }
      if (!L0.stored) {
        const first = paraTop + L0.before;
        const obs = [...activeWraps.filter(o => o.pg === paraPage.index && o.serial === serial && o.y1 > first), ...mine];
        if (obs.length) {
          L = lay(p, cw, obs.map(o => ({ x0: o.x0 - cx, y0: o.y0 - first, x1: o.x1 - cx, y1: o.y1 - first, flow: o.flow })));
        }
      }
      activeWraps.push(...mine);
      const obstacle = obstacleOnly(L);
      if (!obstacle && !pushed) y += L.before;
      pushed = obstacle;
      const top = { y, page, x: cx, w: cw, cs: serial };
      let blank = true; // no visible text and no objects: an empty line (한글 lets it stand past the bottom)
      for (const it of p.items) if ('t' in it ? it.t.trim() !== '' : !INVISIBLE.has(it.kind)) { blank = false; break; }
      // one stored or measured line, placed on the page
      const putLine = (line, li) => {
        let snap = L.stored && !dirty;
        if (snap) {
          // 한글 started a new column or page where the stored position goes back (or stays, after a line with height)
          if (lastV !== null && (line.vpos < lastV || (line.vpos === lastV && lastH > 0)) && !empty) advance();
          else if (!empty && !blank && (anchor === null ? y : anchor + line.vpos) + line.ascent + line.descent > bottom() + 1) {
            // our page is fuller than 한글's (e.g. an edited table above grew): measure from here on
            dirty = true;
            snap = false;
          }
        }
        if (!snap) {
          regionMeasured = true;
          const need = line.ascent + line.descent + noteHeight(line, L);
          if (y + need > bottom() && !empty) advance();
        }
        if (snap) {
          if (anchor === null) anchor = y - line.vpos;
          y = anchor + line.vpos;
          lastV = line.vpos;
          lastH = line.height;
        }
        if (li === 0 && !L.objectOnly) applyControls?.();
        page.items.push({ k: 'line', list, pi, L, li, x: cx, y, zone, cx0: cx, cx1: cx + cw, cs: serial, ptop: paraTop });
        addNotes(line);
        y += line.height;
        empty = false;
      };
      // [관찰] with 한글's own line positions, a text line that ends before the top of a block object anchored in
      // the same paragraph stays above it; the object keeps its place relative to the paragraph's top
      let above = 0;
      if (L.stored && !dirty && !L.objectOnly && L.blocks.length && L.lines.length) {
        const off = Math.min(...L.blocks.map(b => Math.max(b.item.pos?.vertOffset || 0, 0)));
        const v0 = L.lines[0].vpos;
        while (above < L.lines.length && L.lines[above].vpos + L.lines[above].ascent + L.lines[above].descent <= v0 + off + 1) above++;
      }
      const yTop = y;
      if (above) {
        if (splitAt(L, bottom() - y, g.body.h) < above) above = 0;
        else for (let li = 0; li < above; li++) putLine(L.lines[li], li);
        y = anchor !== null && page === top.page ? anchor + L.lines[0].vpos : yTop; // the paragraph's top is where its first line is
      }
      // lines kept above the blocks were placed from 한글's positions: the next paragraph keeps that anchor (한글's
      // own spacing around the object may differ a little from ours) as long as the object stayed on the page
      const keep = above ? { anchor, lastV, lastH, page, serial } : null;
      for (const b of L.blocks) {
        if (b.obj.kind === 'table') placeTable(b, list, pi, zone);
        else placeObject(b, list, pi, zone);
        anchor = null;
        lastV = null;
        lastH = 0;
      }
      if (keep && keep.page === page && keep.serial === serial) ({ anchor, lastV, lastH } = keep);
      if (L.objectOnly) {
        applyControls?.();
        // the empty line stays at the objects' top, on the page where they start
        let at = top;
        if (top.page !== page || top.cs !== serial) {
          const own = e => e.list === list && e.pi === pi && (e.k === 'table' || e.k === 'object' || e.k === 'caption');
          if (!top.page.items.some(own)) {
            for (let k = top.page.index + 1; k < pages.length; k++) {
              const e = pages[k].items.find(own);
              if (e) {
                at = { y: e.y, page: pages[k], x: e.x, w: top.w, cs: pages[k] === page ? serial : top.cs };
                break;
              }
            }
          }
        }
        let h = 0;
        L.lines.forEach((line, li) => {
          at.page.items.push({ k: 'line', list, pi, L, li, x: at.x, y: at.y + h, zone, cx0: at.x, cx1: at.x + at.w, cs: at.cs, ptop: paraTop });
          h += line.height;
        });
        if (at.page === page && at.cs === serial) y = Math.max(y, at.y + h);
        empty = false;
      }
      // 과부/고아 줄 보호 and 문단 보호 (keeps.js): the first line that starts the next page
      const breakAt = !L.objectOnly && !(L.stored && !dirty) ? splitAt(L, bottom() - y, g.body.h) : L.lines.length;
      if (!L.objectOnly) L.lines.forEach((line, li) => {
        if (li < above) return;
        if (li === breakAt && !empty) advance();
        putLine(line, li);
      });
      if (!obstacle) y += L.after;
      for (const f of L.floats) {
        const keep = page;
        page = paraPage;
        placeFloat(f, paraTop, list, pi);
        page = keep;
      }
    }
  };

  const endnotesOf = sec => {
    const out = [];
    const collect = paragraphs => {
      for (const p of paragraphs) for (const it of p.items) {
        if ('t' in it) continue;
        if (it.kind === 'endnote') out.push(it);
        if (it.lists && it.kind !== 'endnote') for (const l of it.lists) collect(l.paragraphs);
      }
    };
    collect(sec.paragraphs);
    return out;
  };
  // The endnotes of `list` after the text so far, under a separator line, with the spaces of section `sk`'s shape.
  const flowEndnotes = (list, sk) => {
    if (!list.length) return;
    const gaps = noteGaps(doc, sk, 'endnote');
    setCols(columnsOf(null, g));
    y += gaps.above;
    if (y > bottom()) newPage();
    const rule = noteRule(doc, sk, 'endnote', g.body.w);
    if (rule.w) page.items.push({ k: 'rule', x: g.body.x, y, w: rule.w, line: rule.line });
    y += gaps.below;
    for (const it of list) {
      if (it.lists?.[0]) flow(`${it.c}:0`, it.lists[0].paragraphs, 'endnote');
      y += gaps.between;
    }
  };

  if (plan) pages = prev.pages;
  doc.sections.forEach((sec, k) => {
    if (spliced) return;
    if (plan && k < plan.k0) {
      ckSecs.push(prev.ck.secs[k]);
      return;
    }
    const rec = { snaps: [], paras: sec.paragraphs };
    const resume = plan && k === plan.k0;
    if (resume) {
      rec.resume = plan.snap;
      rec.start = plan.a0;
      rec.snaps = prev.ck.secs[k].snaps.slice(0, plan.a0);
      env.tabStop = sec.tabStop || 8000;
      secGrid = gridOf(sec);
    } else {
      si = k;
      secGrid = gridOf(sec);
      g = flowGeometry(sec);
      env.tabStop = sec.tabStop || 8000;
      if (sec.pageStart) pageNo = sec.pageStart - 1;
      setCols(columnsOf(null, g));
      newPage();
    }
    if (plan && k >= plan.last) { // the paragraphs after the last change may be taken over once the flow is back in step
      const d = plan.diff[k];
      rec.tail = d ? d.tail : 0;
      rec.delta = d ? d.delta : 0;
      rec.old = prev.ck.secs[k].snaps;
    }
    ckSecs.push({ sec, paras: sec.paragraphs, snaps: rec.snaps, rec });
    flow(`s${k}`, sec.paragraphs, 'body', rec);
    ckSecs[ckSecs.length - 1].snaps = rec.snaps;
    // 미주 위치 '구역의 끝': this section's endnotes follow its text
    if (!spliced && noteShapeOf(doc, k, 'endnote')?.place === 'END_OF_SECTION') flowEndnotes(endnotesOf(sec), k);
  });
  if (spliced) {
    // the sections after the one the flow got back in step in are the old ones
    for (let k = ckSecs.length; k < doc.sections.length; k++) ckSecs.push(prev.ck.secs[k]);
    ckFinal = prev.ck.final;
  } else {
    if (page) finishRegion(true);
    ckFinal = snapshot();
  }

  // the other endnotes follow the text of the last section
  const endnotes = [];
  doc.sections.forEach((sec, k) => {
    if (noteShapeOf(doc, k, 'endnote')?.place !== 'END_OF_SECTION') endnotes.push(...endnotesOf(sec));
  });
  flowEndnotes(endnotes, doc.sections.length - 1);
  for (const c of ckSecs) delete c.rec;
  return { pages, env, doc, ck: { useStored: options.useStored, secs: ckSecs, final: ckFinal } };
}

// ----------------------------------------------------------- master pages --

// The section whose master pages a section shows: its own, or the nearest section before it that has any
// (한글's "앞 구역 바탕쪽 사용": a section without master pages of its own).
export function masterOwner(doc, si) {
  for (let k = si; k >= 0; k--) if (doc.sections[k]?.masterPages?.length) return k;
  return -1;
}

function hasExtended(doc, si) {
  const o = masterOwner(doc, si);
  return o >= 0 && doc.sections[o].masterPages.some(m => m.type === 'LAST_PAGE' || m.type === 'OPTIONAL_PAGE');
}

// The master pages drawn on `page`: [{mp, si, k}]. 양쪽/홀수/짝수 first (홀수/짝수 over 양쪽), then 마지막 쪽 or
// 임의 쪽 [추정: it replaces the page's own master page unless it asks for 겹침 (pageDuplicate)].
export function mastersOn(doc, page, env) {
  const o = masterOwner(doc, page.si);
  if (o < 0) return [];
  const mps = doc.sections[o].masterPages;
  const at = type => mps.findIndex(m => m.type === type);
  const side = page.number % 2 === 0 ? 'EVEN' : 'ODD';
  let base = at(side);
  if (base < 0) base = at('BOTH');
  let special = mps.findIndex(m => m.type === 'OPTIONAL_PAGE' && m.pageNumber === page.number);
  if (special < 0 && env.lastPages?.get(page.si) === page) special = at('LAST_PAGE');
  const pick = k => ({ mp: mps[k], si: o, k });
  if (special >= 0) return mps[special].pageDuplicate && base >= 0 ? [pick(base), pick(special)] : [pick(special)];
  return base >= 0 ? [pick(base)] : [];
}

// Edit mode: the first page that shows the master page being edited (the caret lives there).
function firstMasterPage(L) {
  const m = L.env.masterEdit;
  for (const p of L.pages) if (mastersOn(L.doc, p, L.env).some(e => e.si === m.si && e.k === m.k)) return p.index;
  return -1;
}

// What besides the document makes the display list of a page differ (a cached list is used only for the same key).
const midMap = new WeakMap();
let midCount = 0;
const mid = o => { let n = midMap.get(o); if (!n) { n = ++midCount; midMap.set(o, n); } return n; };
export function pageKey(page, env) {
  let k = '';
  for (const m of mastersOn(env.doc, page, env)) k += `M${mid(m.mp)}`;
  if (env.masterEdit) k += `E${env.masterEdit.si}:${env.masterEdit.k}:${env.masterFirst === page.index ? 1 : 0}`;
  if (page.ln) k += `N${page.ln.first},${page.ln.countBy},${page.ln.distance}`;
  if (hasExtended(env.doc, page.si)) k += env.lastPages?.get(page.si) === page ? 'L' : '';
  return k;
}

// ---------------------------------------------------------- display list --

// Absolute drawing/hit-testing entries of a page:
//   {k:'line', list, pi, L, li, line, x, y, zone, depth, cx0, cx1}
//   {k:'cell', x, y, w, h, bf, list, ctrl, depth, zone}
//   {k:'zone', x, y, w, h, bf, zone}   a cell zone: its background (before the cells), then its lines (after them)
//   {k:'picture'|'object', x, y, w, h, item}
//   {k:'text', x, y, text, cs, anchor}
//   {k:'rule', x, y, w}
export function flatten(page, env) {
  const key = pageKey(page, env);
  if (page.flat && page.flatKey === key) return page.flat;
  page.flatKey = key;
  delete page.idx;
  const out = [];
  const hide = page.hide || {};
  const bg = pageBorder(page, env, hide);
  if (bg) out.push(bg);
  // 바탕쪽 behind the body (in front of it when the page asks for it); 감추기 바탕쪽 leaves it out
  const masterFront = [];
  const masterOut = [];
  if (!hide.masterPage) {
    for (const { mp, si, k } of mastersOn(env.doc, page, env)) {
      const g0 = page.g;
      const R = placeList(`m${si}:${k}`, mp.paragraphs, g0.body.w, env);
      const editing = env.masterEdit && env.masterEdit.si === si && env.masterEdit.k === k && env.masterFirst === page.index;
      zGroups = [];
      curSerial = 0;
      const mine = [];
      emitList(R, g0.body.x, g0.body.y, mine, env, 0, editing ? 'master' : 'masterView', g0.body.x, g0.body.x + g0.body.w, page);
      for (const e of mine) e.master = true; // printing may leave a master page's pictures out (워터마크)
      (mp.pageFront ? masterFront : masterOut).push(...zOrdered(mine, zGroups));
    }
  }
  out.push(...masterOut);
  if (env.masterEdit) out.push({ k: 'dimStart' });
  const behind = page.items.filter(e => e.behind);
  const front = page.items.filter(e => !e.behind);
  zGroups = [];
  // 세로쓰기: what the flow placed is turned with the body
  const turned = page.flow?.turn || null;
  const emitFlow = (e, at) => {
    if (turned && (e.k === 'rule' || e.k === 'colsep')) {
      out.push({ ...e, vert: { X: turned.X + turned.oy, Y: turned.Y - turned.ox } });
      return;
    }
    turn = turned;
    emit(e, out, env, 0, at);
    turn = null;
  };
  for (const e of behind) emitFlow(e);
  // header and footer
  curSerial = 0;
  const g = page.g;
  const whole = page.flow?.whole ? page.flow : null; // 세로쓰기 with header and footer turned too
  const hg = whole || g;
  for (const [ctrl, box, zone] of [[page.header, hg.headerBox, 'header'], [page.footer, hg.footerBox, 'footer']]) {
    if (!ctrl || !ctrl.lists?.[0] || hide[zone]) continue;
    const lst = ctrl.lists[0];
    const R = placeList(`${ctrl.c}:0`, lst.paragraphs, box.w, env, whole?.vert || '');
    const free = box.h - R.height;
    const dy = lst.vAlign === 'BOTTOM' ? free : lst.vAlign === 'CENTER' ? free / 2 : 0;
    turn = whole?.turn || null;
    emitList(R, box.x, box.y + Math.max(dy, 0), out, env, 0, zone, box.x, box.x + box.w, page);
    turn = null;
  }
  for (const e of front) emitFlow(e, page);
  // footnotes at the bottom of the body
  curSerial = 0;
  if (page.notes.length) {
    const gaps = noteGaps(env.doc, page.si, 'footnote');
    const body = (page.flow || g).body; // 세로쓰기: footnotes at the end of the turned body, its left side
    // one block at the end of the body; in 세로쓰기 with columns one at the end of each column that has notes
    const blocks = new Map();
    for (const n of page.notes) {
      const key = n.cs ?? 0;
      if (!blocks.has(key)) blocks.set(key, []);
      blocks.get(key).push(n);
    }
    for (const notes of blocks.values()) {
      const x = notes[0].x ?? body.x;
      const w = notes[0].w ?? body.w;
      const high = notes[0].x === undefined ? page.notesH : notes.reduce((t, n) => t + n.R.height + gaps.between, gaps.above + gaps.below);
      const rule = noteRule(env.doc, page.si, 'footnote', w);
      let y = body.y + body.h - high + gaps.above + trailing(notes[notes.length - 1].R);
      if (rule.w) emitFlow({ k: 'rule', x, y, w: Math.min(rule.w, w), line: rule.line });
      y += gaps.below;
      for (const n of notes) {
        turn = turned;
        emitList(n.R, x, y, out, env, 0, 'footnote', x, x + w, page);
        turn = null;
        y += n.R.height + gaps.between;
      }
    }
  }
  // page number
  const pn = page.pageNum;
  if (pn && pn.pos && pn.pos !== 'NONE' && !hide.pageNum) {
    const side = pn.sideChar ? `${pn.sideChar} ` : '';
    const text = `${side}${pn.prefix || ''}${formatNumber(page.number, pn.format)}${pn.suffix || ''}${pn.sideChar ? ` ${pn.sideChar}` : ''}`;
    const cs = pageNumberShape(env);
    const size = env.cs(cs).size;
    let pos = pn.pos;
    if (pos.startsWith('OUTSIDE') || pos.startsWith('INSIDE')) {
      const odd = page.number % 2 === 1;
      const outside = pos.startsWith('OUTSIDE');
      pos = `${pos.endsWith('TOP') ? 'TOP' : 'BOTTOM'}_${odd === outside ? 'RIGHT' : 'LEFT'}`;
    }
    const box = pos.startsWith('TOP') ? hg.headerBox : hg.footerBox;
    // [관찰] a page number at the bottom sits on the bottom of the footer area (한글 preview of a file with 쪽 번호
    // 가운데 아래: the digits' center is 6.8 pt above the footer's lower edge, our old place was 21 pt higher);
    // the baseline is 0.33 em above the edge. The top positions keep the old, centered place [추정].
    // [관찰] a 한글-saved form with a 0 footer margin: the number hangs below the body into the bottom margin, its
    // baseline 1.45 em below the footer area's top; so a footer area too short for the number does not push it up.
    const y = pos.startsWith('TOP') ? box.y + box.h / 2 + size * 0.35
      : Math.max(box.y + box.h - size * 0.33, box.y + size * 1.45);
    const anchor = pos.endsWith('LEFT') ? 'start' : pos.endsWith('RIGHT') ? 'end' : 'middle';
    const x = anchor === 'start' ? box.x : anchor === 'end' ? box.x + box.w : box.x + box.w / 2;
    out.push({ k: 'text', x, y, text, cs, anchor, ...(whole ? { vert: { X: whole.turn.X, Y: whole.turn.Y } } : {}) });
  }
  if (page.ln) {
    const cs = lineNumberShape(env);
    const numbers = lineNumberEntries(page, cs, page.flow ? env.cs(cs).size : 0);
    // 세로쓰기: at the top of each line, turned with it
    const v = turned && { X: turned.X + turned.oy, Y: turned.Y - turned.ox };
    out.push(...(v ? numbers.map(n => ({ ...n, vert: v })) : numbers));
  }
  // z-order first: it moves entries by the indices recorded while drawing; the boxes go in after
  const ordered = zOrdered(out, zGroups);
  if (masterFront.length) ordered.push(...masterFront);
  page.flat = addParaBoxes(ordered, env);
  return page.flat;
}

// Floating objects (with the text of a text box) are drawn in the order of their zOrder: the groups of entries
// that belong to one floating object trade places, everything else stays where it is.
let zGroups = [];

function zOrdered(out, groups) {
  groups.sort((a, b) => a.start - b.start);
  const top = [];
  let end = -1;
  for (const g of groups) {
    if (g.start >= end && g.end > g.start) {
      top.push(g);
      end = g.end;
    }
  }
  if (top.length < 2) return out;
  const rank = g => [g.behind ? 0 : 1, g.z];
  const sorted = top.map((g, i) => ({ g, i })).sort((a, b) => {
    const ra = rank(a.g);
    const rb = rank(b.g);
    return ra[0] - rb[0] || ra[1] - rb[1] || a.i - b.i;
  });
  if (sorted.every((s, k) => s.i === k)) return out;
  const res = [];
  let at = 0;
  top.forEach((slot, k) => {
    res.push(...out.slice(at, slot.start), ...out.slice(sorted[k].g.start, sorted[k].g.end));
    at = slot.end;
  });
  res.push(...out.slice(at));
  return res;
}

function floating(out, item, draw) {
  const start = out.length;
  draw();
  zGroups.push({ start, end: out.length, z: item?.zOrder || 0, behind: item?.pos?.textWrap === 'BEHIND_TEXT' });
}

// The page border/background that applies to `page` ({k:'pageBorder', fill, border, bf}).
function pageBorder(page, env, hide = {}) {
  const sec = env.doc.sections[page.si];
  const pb = sec?.pageBorder;
  if (!pb) return null;
  const used = e => {
    const bf = e && env.bf(e.borderFill);
    if (!bf) return null;
    const sides = Object.entries(bf.sides || {}).filter(([k, v]) => k !== 'diagonal' && v.type !== 'NONE');
    return bf.fill || bf.gradient || bf.image || sides.length ? bf : null;
  };
  const side = page.number % 2 === 0 ? 'EVEN' : 'ODD';
  let entry = pb[side];
  let bf = used(entry);
  if (!bf) { entry = pb.BOTH; bf = used(entry); }
  if (!bf) return null;
  const g = page.g;
  const [ol, or, ot, ob] = entry.offset || [1417, 1417, 1417, 1417];
  let border;
  // [관찰] page borders stored 종이 기준 (HWP attribute bit 0 = 1, HWPX textBorder="PAPER") in a 한글-saved form and in
  // reader_writer_PageFunctions.hwpx: 한글's preview draws them `offset` outside the body on all four sides (left
  // 8504 - 1417, top 5668 + 4252 - 1417), not `offset` in from the paper edge. CONTENT, never seen in a file, is
  // taken to be the other place, from the paper edge [추정]. The value stored is not changed.
  if (entry.textBorder === 'CONTENT') border = { x: ol, y: ot, w: g.width - ol - or, h: g.height - ot - ob };
  else {
    const top = entry.headerInside ? g.headerBox.y : g.body.y;
    const bottom = entry.footerInside ? g.footerBox.y + g.footerBox.h : g.body.y + g.body.h;
    border = { x: g.body.x - ol, y: top - ot, w: g.body.w + ol + or, h: bottom - top + ot + ob };
  }
  let fill = { x: 0, y: 0, w: g.width, h: g.height };
  if (entry.fillArea === 'PAGE') {
    const top = entry.headerInside ? g.headerBox.y : g.body.y;
    const bottom = entry.footerInside ? g.footerBox.y + g.footerBox.h : g.body.y + g.body.h;
    fill = { x: g.body.x, y: top, w: g.body.w, h: bottom - top };
  } else if (entry.fillArea === 'BORDER') fill = border;
  // 감추기: no background (fill) and/or no border lines
  if (hide.fill) bf = { ...bf, fill: null, gradient: null, image: null };
  if (hide.border) bf = { ...bf, sides: {} };
  if (hide.fill && hide.border) return null;
  return { k: 'pageBorder', bf, fill, border };
}

function pageNumberShape(env) {
  const st = env.doc.styles.find(s => s.name === '쪽 번호');
  return st ? st.charShape : 0;
}

// [추정] 줄 번호 are drawn with the 줄 번호 style 한글 gives every new document, else with 바탕글.
function lineNumberShape(env) {
  const st = env.doc.styles.find(s => s.name === '줄 번호') || env.doc.styles[0];
  return st ? st.charShape : 0;
}

let curSerial = 0; // reading-order id of the column being emitted

function emit(e, out, env, depth, page) {
  curSerial = e.cs ?? 0;
  if (e.k === 'line') {
    emitLine(e.L, e.li, e.x, e.y, e.list, e.pi, out, env, depth, e.zone, e.cx0, e.cx1, page, e.ptop);
  } else if (e.k === 'table') {
    emitTable(e.T, e.x, e.y, e.r0, e.r1, e.repeat, out, env, depth, e.zone || 'body', page, e.t0, e.t1);
    if (e.T.trk) out.push({ k: 'trk', x: e.x, y: e.y, w: e.T.w, h: (e.repeat ? e.T.yb[e.repeat] : 0) + (e.t1 ?? e.T.yb[e.r1]) - (e.t0 ?? e.T.yb[e.r0]), ...e.T.trk });
  } else if (e.k === 'object') {
    if (e.float) floating(out, e.O.item, () => emitObject(e.O, e.x, e.y, out, env, depth, e.zone || 'body', page, e.home));
    else emitObject(e.O, e.x, e.y, out, env, depth, e.zone || 'body', page, e.home);
  } else if (e.k === 'caption') {
    emitList(e.R, e.x, e.y, out, env, depth, e.zone || 'body', e.x, e.x + e.R.width, page);
  } else if (e.k === 'rule' || e.k === 'colsep') {
    out.push(e);
  }
}

// The turn of the vertical list being emitted ({X, Y, mode}: js/vertical.js), null in horizontal text.
let turn = null;

// A vertical list: its text area has the top right corner (X, Y).
function emitTurned(R, X, Y, out, env, depth, zone, page) {
  const outer = turn;
  turn = { X, Y, ox: 0, oy: 0, mode: R.vert };
  emitList(R, 0, 0, out, env, depth, zone, 0, R.width, page);
  turn = outer;
}

function emitObject(O, x, y, out, env, depth, zone, page, home = null) {
  if (O.kind === 'turned') { // upright again, in its box of the logical frame
    const t = turn;
    turn = null;
    emitObject(O.inner, t.X - (y - t.oy) - O.h, t.Y + (x - t.ox), out, env, depth, zone, page);
    turn = t;
    return;
  }
  if (O.trk) out.push({ k: 'trk', x, y, w: O.w, h: O.h, ...O.trk });
  if (O.kind === 'captioned') {
    emitObject(O.body, x + O.ox, y + O.oy, out, env, depth, zone, page, home && [home[0] + O.ox, home[1] + O.oy]);
    emitList(O.cap.R, x + O.cx, y + O.cy, out, env, depth + 1, zone, x + O.cx, x + O.cx + O.cap.R.width, page);
  } else if (O.kind === 'table') {
    const top = O.cap?.side === 'TOP';
    emitTable(O, x, y + (top ? O.cap.h + O.cap.gap : 0), 0, O.rows, 0, out, env, depth + 1, zone, page);
    if (O.cap) emitList(O.cap.R, x, top ? y : y + O.h + O.cap.gap, out, env, depth + 1, zone, x, x + O.cap.R.width, page);
  } else if (O.kind === 'shape') {
    out.push({ k: 'shape', x, y, w: O.w, h: O.h, item: O.item, home, ...(O.flowList ? { flow: O.flowList } : null), ...(O.grow ? { grow: O.grow } : null) });
    for (const t of O.texts) {
      const outer = chainBox;
      chainBox = t.flow || outer;
      if (t.R.vert) emitTurned(t.R, x + t.x, y + t.y, out, env, depth + 1, zone, page);
      else emitList(t.R, x + t.x, y + t.y, out, env, depth + 1, zone, x + t.x, x + t.x + t.R.width, page);
      chainBox = outer;
    }
  } else {
    out.push({ k: O.kind === 'picture' || O.kind === 'ole' ? 'picture' : 'object', x, y, w: O.w, h: O.h, item: O.item, tx: O.tx, home });
  }
}

let chainBox = null; // the linked text box being drawn

function emitLine(L, li, x, y, list, pi, out, env, depth, zone, cx0, cx1, page, ptop = null) {
  const line = L.lines[li];
  const rec = { k: 'line', list, pi, L, li, line, x, y, zone, depth, cx0, cx1, page: page?.number, cser: curSerial, ptop: turn ? null : ptop };
  if (turn) { // x, y, cx0, cx1 and the height bh become the box of the line on the page
    const { X, Y, ox, oy, mode } = turn;
    const v = { X, Y, x: x - ox, y: y - oy, cx0: cx0 - ox, cx1: cx1 - ox, mode };
    rec.vert = v;
    const thick = thickOf(line);
    Object.assign(rec, { x: X - v.y - thick, y: Y + v.cx0, cx0: X - v.y - thick, cx1: X - v.y, bh: cx1 - cx0 });
  }
  if (chainBox) rec.chain = chainBox; // the linked box that shows the line
  out.push(rec);
  for (const b of line.boxes) {
    if (b.type !== 'obj') continue;
    const it = b.item;
    const m = marginsOf(it, turn);
    const ox = x + b.x + m[0];
    // never above the line's top: a stored baseline was set for the object's height in 한글, and ours may be taller
    const oy = y + Math.max(line.ascent - objectBase(b).a, 0) + m[2];
    emitObject(b.obj, ox, oy, out, env, depth, zone, page);
  }
}

// `clip` [from, to): only what starts in that range of the list's own y (a cell cut by a page break)
function emitList(R, x, y, out, env, depth, zone, cx0, cx1, page, clip = null) {
  const inClip = v => !clip || (v >= clip[0] && v < clip[1]);
  for (const e of R.entries) {
    for (const b of e.blocks) if (inClip(b.y)) emitObject(b.a.obj, x + b.x, y + b.y, out, env, depth, zone, page, b.home && [x + b.home[0], y + b.home[1]]);
    e.L.lines.forEach((line, li) => { if (inClip(e.lineYs[li])) emitLine(e.L, li, x, y + e.lineYs[li], R.listId, e.pi, out, env, depth, zone, cx0, cx1, page, y + e.top); });
    for (const f of e.floats) {
      if (clip && clip[0] > e.top) continue;
      if (!page?.g) continue;
      // [추정] a floating object of vertical text is placed against the text area as on a horizontal page
      const t = turn;
      const obj = f.obj.kind === 'turned' ? f.obj.inner : f.obj;
      // (in a section of 세로쓰기 the list may be the flow itself: a footnote or an endnote; the text area is then the body)
      const [top, left, wide] = !t ? [y + e.top, x, cx1 - cx0] : t.ox || t.oy ? [page.g.body.y, page.g.body.x, page.g.body.w] : [t.Y, t.X - R.inner, R.inner];
      const [fx, fy] = floatXY(f.item, obj.w, obj.h, top, left, wide, page.g);
      turn = null;
      floating(out, f.item, () => emitObject(obj, fx, fy, out, env, depth, zone, page, homeXY(f.item, obj.w, obj.h, top, left, wide, page.g)));
      turn = t;
    }
  }
}

function emitTable(T, x, y, r0, r1, repeat, out, env, depth, zone, page, t0 = null, t1 = null) {
  const pieces = [];
  if (repeat) pieces.push([0, repeat, 0, null, null]);
  pieces.push([r0, r1, repeat ? T.yb[repeat] : 0, t0, t1]);
  for (const [a, b, dy0, ta, tb] of pieces) {
    const top = ta ?? T.yb[a];
    const clipBottom = tb ?? T.yb[b];
    // A zone (셀 영역) is one big cell over its rectangle: its background under the cells, so that a cell with a fill of
    // its own shows it [추정], and its lines over theirs.
    const zones = [];
    for (const z of T.zones) {
      const bf = env.bf(z.bf);
      const zy = Math.max(T.yb[z.r0], top);
      const zh = Math.min(T.yb[Math.min(z.r1 + 1, T.rows)], clipBottom) - zy;
      if (!bf || zh <= 0) continue;
      const zx = T.xb[z.c0];
      zones.push({ k: 'zone', x: x + zx, y: y + dy0 + zy - top, w: T.xb[Math.min(z.c1 + 1, T.cols)] - zx, h: zh, bf, zone });
    }
    for (const e of zones) out.push({ ...e, bf: { ...e.bf, sides: {} } });
    // (the cells that can touch rows a..b-1: starting at most maxSpan-1 rows above a, before row b)
    const from = T.rowFirst ? T.rowFirst[Math.max(a - T.maxSpan + 1, 0)] : 0;
    const to = T.rowFirst ? T.rowFirst[Math.min(b, T.rows)] : T.cells.length;
    for (let ci = from; ci < to; ci++) {
      const pc = T.cells[ci];
      const c = pc.cell;
      const cr1 = c.row + c.rowSpan;
      if (cr1 <= a || c.row >= b) continue;
      const cy = Math.max(T.yb[c.row], top);
      const ch = Math.min(T.yb[Math.min(cr1, T.rows)], clipBottom) - cy;
      if (ch <= 0) continue;
      const cx = x + pc.x;
      const yy = y + dy0 + cy - top;
      out.push({ k: 'cell', x: cx, y: yy, w: pc.w, h: ch, bf: env.bf(c.borderFill), list: pc.listId, ctrl: T.item.c, depth: depth + 1, zone });
      if (pc.vert) { // drawn whole, on the page its top is on
        if (c.row >= a && (ta === null || T.yb[c.row] >= top - 0.5)) emitTurned(pc.content, cx + pc.w - pc.m[1] - pc.dx, yy + pc.dy, out, env, depth + 1, zone, page);
      } else if (ta !== null) {
        // a table cut inside rows: the lines of the cell that lie in this piece
        emitList(pc.content, cx + pc.m[0], y + dy0 + T.yb[c.row] - top + pc.dy, out, env, depth + 1, zone, cx, cx + pc.w, page,
          [top - T.yb[c.row] - pc.dy - 0.5, clipBottom - T.yb[c.row] - pc.dy - 0.5]);
      } else if (c.row >= a) {
        emitList(pc.content, cx + pc.m[0], y + dy0 + T.yb[c.row] - top + pc.dy, out, env, depth + 1, zone, cx, cx + pc.w, page);
      }
    }
    for (const e of zones) out.push({ ...e, bf: { sides: e.bf.sides, diag: e.bf.diag } });
  }
}

// ----------------------------------------------------- positions & hits --

export function xAt(line, off) {
  for (const b of line.boxes) if (b.off >= off) return b.x;
  const last = line.boxes[line.boxes.length - 1];
  if (!last) return line.x0 + (line.prefix ? line.prefix.w : 0);
  return last.type === 'br' ? last.x : last.x + last.w;
}

export function offAt(line, x) {
  for (const b of line.boxes) {
    if (b.type === 'hidden' || b.type === 'anchor') continue;
    if (b.type === 'br') return b.off;
    if (x < b.x + b.w / 2) return b.off;
  }
  const last = line.boxes[line.boxes.length - 1];
  if (last && last.type === 'br') return last.off;
  return line.end;
}

// The line and cell entries of one page (cached on the page; a page that an incremental layout keeps keeps them).
function pageRecords(page, pageIndex, env) {
  if (page.idx && page.idx.pageIndex === pageIndex) return page.idx;
  const lines = [];
  const cells = [];
  for (const e of flatten(page, env)) {
    if (e.k === 'line') { if (e.zone !== 'masterView') lines.push({ ...e, pageIndex }); }
    else if (e.k === 'cell') cells.push({ ...e, pageIndex });
  }
  page.idx = { pageIndex, lines, cells, byPara: groupLines(lines) };
  return page.idx;
}

// The line records of one page (js/spell.js draws under the words of the pages that are seen).
export const linesOfPage = (layout, i) => (layout.pages[i] ? pageRecords(layout.pages[i], i, layout.env).lines : []);

// The lines of each paragraph, by "<list>#<paragraph>".
function groupLines(lines) {
  const byPara = new Map();
  for (const rec of lines) {
    const key = `${rec.list}#${rec.pi}`;
    const hit = byPara.get(key);
    if (hit) hit.push(rec); else byPara.set(key, [rec]);
  }
  for (const list of byPara.values()) inOrder(list);
  return byPara;
}

// The lines of a paragraph in linked text boxes come box by box, and a later box may lie on an earlier page.
function inOrder(list) {
  return list[0].chain ? list.sort((a, b) => a.line.start - b.line.start) : list;
}

// All line entries of all pages, and per paragraph, in order. `byPara` is made at once, `cells` and `all` when
// first used (they are only needed for the occasional selection or search).
export function indexLines(layout) {
  if (layout.lineIndex) return layout.lineIndex;
  const recs = layout.pages.map((page, pageIndex) => pageRecords(page, pageIndex, layout.env));
  // The lines of one paragraph: asked for one at a time (the caret, a few paragraphs of a selection) they are looked up
  // in the pages' own indexes (a keystroke in a document of 17 000 paragraphs must not merge all of them);
  // a caller that asks for many (select all, find) gets the merged index at once.
  const merged = new Map();
  let full = false;
  const mergeAll = () => {
    full = true;
    merged.clear();
    for (const { byPara: m } of recs) {
      for (const [key, list] of m) {
        const hit = merged.get(key);
        if (hit) inOrder((hit.push(...list), hit)); else merged.set(key, list.length === 1 ? [list[0]] : list.slice());
      }
    }
  };
  const byPara = {
    get(key) {
      if (full) return merged.get(key);
      let hit = merged.get(key);
      if (hit === undefined) {
        hit = null;
        for (const r of recs) {
          const list = r.byPara.get(key);
          if (list) hit = hit ? inOrder(hit.concat(list)) : list.length === 1 ? [list[0]] : list.slice();
        }
        merged.set(key, hit);
        if (merged.size > 64) mergeAll();
      }
      return hit || undefined;
    },
    has(key) { return this.get(key) !== undefined; },
  };
  let cells = null;
  let all = null;
  layout.lineIndex = {
    byPara,
    get cells() {
      if (!cells) {
        cells = new Map();
        for (const r of recs) {
          for (const c of r.cells) {
            const hit = cells.get(c.list);
            if (hit) hit.push(c); else cells.set(c.list, [c]);
          }
        }
      }
      return cells;
    },
    get all() {
      if (!all) {
        all = [];
        for (const r of recs) for (const rec of r.lines) all.push(rec);
      }
      return all;
    },
  };
  return layout.lineIndex;
}

// The line record showing `pos` (prefers the next line at a shared boundary
// unless pos.stick === 'end').
export function lineFor(layout, pos) {
  const recs = indexLines(layout).byPara.get(`${pos.list}#${pos.para}`);
  if (!recs || !recs.length) return null;
  let found = null;
  for (const r of recs) {
    const { start, end } = r.line;
    if (pos.off < start) continue;
    if (pos.off < end || (pos.off === end && (r.line.last || pos.stick === 'end'))) return r;
    if (pos.off === end) found = found || r;
  }
  return found || recs[recs.length - 1];
}

export function caretRect(layout, pos) {
  const r = lineFor(layout, pos);
  if (!r) return null;
  const at = xAt(r.line, pos.off);
  const box = lineRect(r, at, at);
  // vertical text: the caret lies across the column (w wide; h = w for callers that only need a height)
  if (r.vert) return { pageIndex: r.pageIndex, x: box.x, y: box.y, w: box.w, h: box.w, vert: true, rec: r };
  return { pageIndex: r.pageIndex, x: box.x, y: box.y, h: box.h, rec: r };
}
