// 글자 바꾸기 (서식 > 글자 바꾸기): pure text conversions, one string in, one string out.
//
// - upper / lower / title: Latin letters only (a character whose case change would change its length, such as the
//   German sharp s, is kept as it is, so offsets and the character shapes of the runs stay valid).
// - toFull / toHalf: full-width <-> half-width forms where Unicode defines the mapping: ASCII (U+0021..U+007E <->
//   U+FF01..U+FF5E), the space (U+0020 <-> U+3000), the currency/sign forms (U+FFE0..U+FFE6), half-width katakana and
//   punctuation (U+FF61..U+FF9F, with the voiced marks combined as in NFKC) and half-width Hangul letters
//   (U+FFA0..U+FFDC <-> the compatibility jamo U+3131..U+3164).
// 한글 <-> 한자 needs a dictionary and is not done.

const CASED = /\p{Script=Latin}/u;

function mapSameLength(s, fn) {
  let out = '';
  for (const ch of s) {
    const r = fn(ch);
    out += r.length === ch.length ? r : ch;
  }
  return out;
}

export const upper = s => mapSameLength(s, ch => (CASED.test(ch) ? ch.toUpperCase() : ch));
export const lower = s => mapSameLength(s, ch => (CASED.test(ch) ? ch.toLowerCase() : ch));

// 첫 글자만 대문자: the first letter of every word is upper case, the rest lower case. A word is a run of Latin letters
// (an apostrophe inside it does not start a new word, a hyphen does).
export function title(s) {
  let out = '';
  let inWord = false;
  const chars = [...s];
  for (let i = 0; i < chars.length; i++) {
    const ch = chars[i];
    if (CASED.test(ch)) {
      const r = inWord ? lower(ch) : upper(ch);
      out += r;
      inWord = true;
    } else {
      const joiner = inWord && (ch === "'" || ch === '’') && i + 1 < chars.length && CASED.test(chars[i + 1]);
      if (!joiner) inWord = false;
      out += ch;
    }
  }
  return out;
}

// ---------------------------------------------------------------- width --

const SIGNS_HALF = '¢£¬¯¦¥₩'; // ¢ £ ¬ ¯ ¦ ¥ ₩
const SIGNS_FULL = '￠￡￢￣￤￥￦';

// Half-width katakana and punctuation (U+FF61..U+FF9F) -> full-width: NFKC gives the letter and combines a base with the
// following voiced / semi-voiced mark.
const HALF_KANA = /[\uFF61-\uFF9F]+/g;

// Half-width Hangul letters -> compatibility jamo, from the Unicode <narrow> mappings (NFKC would go on to the conjoining
// jamo U+1100.., which is not what the text had).
const HANGUL_RANGES = [[0xFFA1, 0xFFBE, 0x3131], [0xFFC2, 0xFFC7, 0x314F], [0xFFCA, 0xFFCF, 0x3155], [0xFFD2, 0xFFD7, 0x315B], [0xFFDA, 0xFFDC, 0x3161]];
const HANGUL_FULL = new Map([[0xFFA0, 0x3164]]);
for (const [from, to, base] of HANGUL_RANGES) for (let c = from; c <= to; c++) HANGUL_FULL.set(c, base + c - from);

// full-width -> half-width table for the letters of the half-width blocks
const TO_HALF = new Map();
for (let c = 0xFF61; c <= 0xFF9F; c++) {
  const ch = String.fromCharCode(c);
  const full = ch.normalize('NFKC');
  if (full !== ch && full.length === 1) TO_HALF.set(full, ch);
}
for (const [half, full] of HANGUL_FULL) TO_HALF.set(String.fromCharCode(full), String.fromCharCode(half));

export function toFull(s) {
  let out = '';
  for (const ch of s) {
    const c = ch.codePointAt(0);
    if (c === 0x20) out += '　';
    else if (c >= 0x21 && c <= 0x7E) out += String.fromCodePoint(c + 0xFEE0);
    else if (SIGNS_HALF.includes(ch)) out += SIGNS_FULL[SIGNS_HALF.indexOf(ch)];
    else if (HANGUL_FULL.has(c)) out += String.fromCharCode(HANGUL_FULL.get(c));
    else out += ch;
  }
  return out.replace(HALF_KANA, run => run.normalize('NFKC'));
}

export function toHalf(s) {
  let out = '';
  for (const ch of s) {
    const c = ch.codePointAt(0);
    if (c === 0x3000) out += ' ';
    else if (c >= 0xFF01 && c <= 0xFF5E) out += String.fromCodePoint(c - 0xFEE0);
    else if (SIGNS_FULL.includes(ch)) out += SIGNS_HALF[SIGNS_FULL.indexOf(ch)];
    else if (TO_HALF.has(ch)) out += TO_HALF.get(ch);
    else {
      // a full-width katakana with a voiced mark (ガ) is the half-width base and the mark (ｶﾞ)
      const d = ch.normalize('NFD');
      if (d.length === 2 && (d[1] === '゙' || d[1] === '゚') && TO_HALF.has(d[0])) {
        out += TO_HALF.get(d[0]) + (d[1] === '゙' ? 'ﾞ' : 'ﾟ');
      } else out += ch;
    }
  }
  return out;
}

export const CONVERSIONS = {
  upper: ['대문자로', upper],
  lower: ['소문자로', lower],
  title: ['단어의 첫 글자만 대문자로', title],
  full: ['전각으로', toFull],
  half: ['반각으로', toHalf],
};
