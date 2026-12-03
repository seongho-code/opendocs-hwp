// The matching engine of 찾기/바꾸기, free of the DOM so that node can test it (tests/find_check.mjs).
//
//   compileQuery(query, options) -> {error} | {find(text) -> [{a, b, text, groups}], expand(replacement, match)}
//   findInDoc(doc, spec, ctx)    -> {error, matches: [{list, para, a, b, text, groups}]}   (document order)
//   findControls(doc, kind)      -> [{list, para, a, b}]                                   (조판 부호 찾기)
//
// Offsets are the model's (UTF-16 units, a control counts as one). A match never crosses a paragraph boundary or a
// control (a control is the character U+FFFC in the flat text of a paragraph).
//
// Options: matchCase, wholeWord, ignoreSpace (띄어쓰기 무시), choseong (한글 초성), multi (쉼표로 나눈 여러 낱말, any of),
// mode: 'text' | 'wild' (`?` one character, `*` any run, `\?` `\*` literal) | 'regex' (JavaScript, `$1` groups in the
// replacement). 온전한 낱말: the match is not stuck to a letter, digit or underscore (any language) on either side, so
// 한글 treats "학교" in "학교에서" as part of a bigger word: a particle (조사) does not separate a word [추정].

import * as M from './model.js';

export const CTRL = '￼';
const WORD = '[\\p{L}\\p{N}_]';
const SP = '[ \\t\\u00a0\\u2007]';

// The 19 initial consonants (초성) in syllable order.
const CHOSEONG = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ';

export const choseongOf = ch => {
  const c = ch.codePointAt(0);
  return c >= 0xac00 && c <= 0xd7a3 ? CHOSEONG[Math.floor((c - 0xac00) / 588)] : '';
};

const escapeRe = ch => ch.replace(/[\\^$.*+?()[\]{}|/]/g, '\\$&');

// Regex source matching one literal character `ch` (under the options): an initial consonant also matches every syllable
// that starts with it.
function charSource(ch, o) {
  if (o.choseong) {
    const k = CHOSEONG.indexOf(ch);
    if (k >= 0) {
      const lo = 0xac00 + k * 588;
      return `[${ch}\\u${lo.toString(16)}-\\u${(lo + 587).toString(16)}]`;
    }
  }
  return escapeRe(ch);
}

// One word of the query as regex source. Wildcards are capture groups (`$1` in the replacement) unless `groups` is off.
function wordSource(word, o, groups) {
  const chars = [...word];
  const parts = [];
  for (let i = 0; i < chars.length; i++) {
    const ch = chars[i];
    if (o.mode === 'wild' && ch === '\\' && (chars[i + 1] === '?' || chars[i + 1] === '*' || chars[i + 1] === '\\')) {
      parts.push(escapeRe(chars[++i]));
    } else if (o.mode === 'wild' && ch === '?') {
      parts.push(groups ? '([^\\n])' : '[^\\n]');
    } else if (o.mode === 'wild' && ch === '*') {
      const lazy = i < chars.length - 1; // a trailing `*` takes as much as it can
      parts.push(groups ? `([^\\n]*${lazy ? '?' : ''})` : `[^\\n]*${lazy ? '?' : ''}`);
    } else if (/\s/.test(ch)) {
      if (!o.ignoreSpace) parts.push(escapeRe(ch));
    } else {
      parts.push(charSource(ch, o));
    }
  }
  return o.ignoreSpace ? parts.join(`${SP}*`) : parts.join('');
}

export function compileQuery(query, options = {}) {
  const o = { mode: 'text', ...options };
  if (!query) return { error: null, empty: true, find: () => [], expand: r => r };
  if (query.includes(CTRL)) return { error: null, find: () => [], expand: r => r };
  let source;
  let groups = false;
  if (o.mode === 'regex') {
    source = query;
    groups = true;
  } else {
    let words = [query];
    if (o.multi) words = query.split(/[,，]/).map(w => w.trim()).filter(Boolean);
    if (!words.length) return { error: null, empty: true, find: () => [], expand: r => r };
    groups = words.length === 1 && o.mode === 'wild';
    const srcs = words.slice().sort((x, y) => y.length - x.length).map(w => {
      let s = wordSource(w, o, groups);
      if (o.wholeWord) {
        const cs = [...w.replace(/\s/g, '')];
        const first = cs[0];
        const last = cs[cs.length - 1];
        const isWord = c => !!c && /[\p{L}\p{N}_]/u.test(c) && !(o.mode === 'wild' && (c === '?' || c === '*'));
        s = `${isWord(first) ? `(?<!${WORD})` : ''}${s}${isWord(last) ? `(?!${WORD})` : ''}`;
      }
      return words.length > 1 ? `(?:${s})` : s;
    });
    source = srcs.join('|');
  }
  if (o.mode === 'regex' && o.wholeWord) source = `(?<!${WORD})(?:${source})(?!${WORD})`;
  let re;
  try {
    re = new RegExp(source, `gu${o.matchCase ? '' : 'i'}`);
  } catch (err) {
    return { error: `정규식이 올바르지 않습니다: ${String(err.message || err).replace(/^Invalid regular expression: (\/.*\/[a-z]*: )?/, '')}`, find: () => [], expand: r => r };
  }
  const find = text => {
    const out = [];
    // a control is searched as a line break so that `.` and a class do not run over it; matches that touch one are dropped
    const hay = text.includes(CTRL) ? text.replaceAll(CTRL, '\n') : text;
    re.lastIndex = 0;
    for (let m = re.exec(hay); m; m = re.exec(hay)) {
      if (m[0].length === 0) { re.lastIndex++; continue; }
      const a = m.index;
      const b = a + m[0].length;
      if (hay !== text && text.slice(a, b).includes(CTRL)) continue;
      out.push({ a, b, text: m[0], groups: m.slice(1) });
    }
    return out;
  };
  const expand = (repl, m) => (groups
    ? repl.replace(/\$(\$|&|\d{1,2})/g, (all, t) => (t === '$' ? '$' : t === '&' ? m.text : (m.groups[Number(t) - 1] ?? '')))
    : repl);
  return { error: null, find, expand };
}

// -- format conditions ----------------------------------------------------------------------------------------------------

const same = (x, y) => String(x || '').toUpperCase() === String(y || '').toUpperCase();

// `cond`: {bold, italic, underline, strike: true|false|null, color: '#RRGGBB'|null, face: name|'', size: pt|null,
// shade: 'any'|'none'|'#RRGGBB'|null}. null / '' = do not care.
export function hasCharCondition(c) {
  return !!c && ['bold', 'italic', 'underline', 'strike', 'color', 'face', 'size', 'shade'].some(k => c[k] !== null && c[k] !== undefined && c[k] !== '');
}

export function charShapeMatches(cond, sh) {
  if (!sh) return false;
  const flag = (want, have) => want === null || want === undefined || !!want === !!have;
  if (!flag(cond.bold, sh.bold) || !flag(cond.italic, sh.italic)) return false;
  if (!flag(cond.underline, sh.underline && sh.underline !== 'NONE')) return false;
  if (!flag(cond.strike, sh.strike && sh.strike !== 'NONE')) return false;
  if (cond.color && !same(cond.color, sh.color)) return false;
  if (cond.face && !(sh.faces || []).slice(0, 2).some(f => f === cond.face)) return false;
  if (cond.size !== null && cond.size !== undefined && cond.size !== '' && Math.abs(sh.size - Math.round(Number(cond.size) * 100)) > 1) return false;
  if (cond.shade === 'any' && !sh.shade) return false;
  if (cond.shade === 'none' && sh.shade) return false;
  if (cond.shade && cond.shade !== 'any' && cond.shade !== 'none' && !same(cond.shade, sh.shade)) return false;
  return true;
}

export const hasParaCondition = c => !!c && (!!c.align || !!c.style);

export function paraMatches(cond, p, ctx) {
  if (!cond) return true;
  if (cond.align && (ctx.ps(p.ps)?.align || 'JUSTIFY') !== cond.align) return false;
  if (cond.style && ctx.styleName(p.st) !== cond.style) return false;
  return true;
}

// The shape changes a replacement applies: {bold: true, color: '#FF0000', face: 'X' → faces, size: pt, shade, underline: true}.
export function shapeChanges(spec) {
  const out = {};
  if (!spec) return out;
  if (spec.bold !== null && spec.bold !== undefined) out.bold = !!spec.bold;
  if (spec.italic !== null && spec.italic !== undefined) out.italic = !!spec.italic;
  if (spec.underline !== null && spec.underline !== undefined) out.underline = spec.underline ? 'BOTTOM' : 'NONE';
  if (spec.strike !== null && spec.strike !== undefined) out.strike = !!spec.strike;
  if (spec.color) out.color = spec.color.toUpperCase();
  if (spec.face) out.faces = Array(7).fill(spec.face);
  if (spec.size !== null && spec.size !== undefined && spec.size !== '') out.size = Math.round(Number(spec.size) * 100);
  if (spec.shade === 'none') out.shade = null;
  else if (spec.shade && spec.shade !== 'any') out.shade = spec.shade.toUpperCase();
  return out;
}

// -- searching a document ----------------------------------------------------------------------------------------------

const flatCache = new WeakMap();
export function flat(p) {
  let s = flatCache.get(p);
  if (s === undefined) {
    s = '';
    for (const it of p.items) s += 't' in it ? it.t : CTRL;
    flatCache.set(p, s);
  }
  return s;
}

// [{a, b, ok}] per text item of a paragraph: does its character shape meet the condition.
function formatSpans(p, cond, ctx) {
  const spans = [];
  let pos = 0;
  for (const it of p.items) {
    const n = M.itemLen(it);
    if ('t' in it && n) spans.push({ a: pos, b: pos + n, ok: charShapeMatches(cond, ctx.cs(it.cs)) });
    pos += n;
  }
  return spans;
}

function rangeOk(spans, a, b) {
  let pos = a;
  for (const s of spans) {
    if (s.b <= a) continue;
    if (s.a >= b) break;
    if (s.a > pos || !s.ok) return false;
    pos = s.b;
  }
  return pos >= b;
}

// Maximal runs of text whose shape meets the condition (neighbouring items of the same result join).
function formatRuns(spans, text) {
  const out = [];
  for (const s of spans) {
    if (!s.ok) continue;
    const last = out[out.length - 1];
    if (last && last.b === s.a) last.b = s.b;
    else out.push({ a: s.a, b: s.b });
  }
  return out.map(r => ({ ...r, text: text.slice(r.a, r.b), groups: [] }));
}

// spec: {query, ...compileQuery options, fmt (char condition), para ({align, style})}; ctx: {cs(id), ps(id), styleName(id)}.
export function findInDoc(doc, spec, ctx) {
  const fmt = hasCharCondition(spec.fmt) ? spec.fmt : null;
  const para = hasParaCondition(spec.para) ? spec.para : null;
  const q = compileQuery(spec.query || '', spec);
  if (q.error) return { error: q.error, matches: [] };
  if (q.empty && !fmt && !para) return { error: null, matches: [] };
  const matches = [];
  for (const { id, paragraphs } of M.indexOf(doc).lists.values()) {
    paragraphs.forEach((p, pi) => {
      if (para && !paraMatches(para, p, ctx)) return;
      const text = flat(p);
      if (q.empty && !fmt) {
        // only a paragraph condition: the paragraph itself
        if (text.length) matches.push({ list: id, para: pi, a: 0, b: text.length, text, groups: [] });
        return;
      }
      const spans = fmt ? formatSpans(p, fmt, ctx) : null;
      let found;
      if (q.empty) found = formatRuns(spans, text);
      else {
        found = q.find(text);
        if (spans) found = found.filter(m => rangeOk(spans, m.a, m.b));
      }
      for (const m of found) matches.push({ list: id, para: pi, ...m });
    });
  }
  return { error: null, matches };
}

// -- 조판 부호 찾기 ------------------------------------------------------------------------------------------------------

const field = (it, type) => it.kind === 'fieldBegin' && it.fieldType === type;
const isNote = it => it.kind === 'footnote' || it.kind === 'endnote';

// [id, label, test(item) for a control | paragraph test]
export const CONTROL_KINDS = [
  ['table', '표', it => it.kind === 'table'],
  ['picture', '그림', it => it.kind === 'picture'],
  ['shape', '도형·글상자', it => it.kind === 'shape'],
  ['equation', '수식', it => it.kind === 'equation'],
  ['chart', '차트·OLE', it => it.kind === 'ole'],
  ['footnote', '각주', it => it.kind === 'footnote'],
  ['endnote', '미주', it => it.kind === 'endnote'],
  ['note', '각주·미주', isNote],
  ['field', '필드', it => it.kind === 'fieldBegin' && it.fieldType !== 'HYPERLINK' && it.fieldType !== 'MEMO'],
  ['bookmark', '책갈피', it => it.kind === 'bookmark'],
  ['hyperlink', '하이퍼링크', it => field(it, 'HYPERLINK')],
  ['memo', '메모', it => field(it, 'MEMO')],
  ['comment', '숨은 설명', it => it.kind === 'comment'],
  ['form', '양식 개체', it => it.kind === 'form'],
  ['header', '머리말', it => it.kind === 'header'],
  ['footer', '꼬리말', it => it.kind === 'footer'],
  ['pageNum', '쪽 번호', it => it.kind === 'pageNum' || it.kind === 'newNum'],
  ['dutmal', '덧말·글자 겹침', it => it.kind === 'dutmal' || it.kind === 'compose'],
  ['indexMark', '찾아보기 표시', it => it.kind === 'indexMark'],
  ['autoNum', '자동 번호', it => it.kind === 'autoNum'],
  ['columns', '다단 설정', it => it.kind === 'cold'],
  ['pagebreak', '쪽 나누기', null, p => !!p.pageBreak],
  ['columnbreak', '단 나누기', null, p => !!p.columnBreak],
  ['section', '구역 나누기', null, (p, pi, listId) => pi === 0 && /^s[1-9]\d*$/.test(listId)],
];

export function findControls(doc, kind) {
  const def = CONTROL_KINDS.find(k => k[0] === kind);
  if (!def) return [];
  const [, , test, paraTest] = def;
  const out = [];
  for (const { id, paragraphs } of M.indexOf(doc).lists.values()) {
    paragraphs.forEach((p, pi) => {
      if (paraTest) {
        if (paraTest(p, pi, id)) out.push({ list: id, para: pi, a: 0, b: Math.min(1, M.paraLen(p)), text: '', groups: [] });
        return;
      }
      let pos = 0;
      for (const it of p.items) {
        const n = M.itemLen(it);
        if (!('t' in it) && test(it)) out.push({ list: id, para: pi, a: pos, b: pos + n, text: '', groups: [], c: it.c ?? it.tmp });
        pos += n;
      }
    });
  }
  return out;
}

// Where a list is: 본문, 표, 글상자, 머리말 ... (for the list of results).
export function placeOf(doc, listId) {
  const idx = M.indexOf(doc);
  const l = idx.lists.get(listId);
  if (!l) return '';
  if (l.master) return '바탕쪽';
  if (!l.parent) return '본문';
  const it = M.paragraphsOf(doc, l.parent.list)[l.parent.para].items[l.parent.item];
  const k = it?.kind;
  if (k === 'table') return '표';
  if (k === 'shape') return '글상자';
  if (k === 'header') return '머리말';
  if (k === 'footer') return '꼬리말';
  if (k === 'footnote') return '각주';
  if (k === 'endnote') return '미주';
  if (k === 'fieldBegin' && it.fieldType === 'MEMO') return '메모';
  if (k === 'comment') return '숨은 설명';
  return '개체 안';
}
