// Fonts: language of a character, CSS font stacks, and cached glyph widths.
//
// HWP gives every character shape one face per language (한글, 영문, 한자,
// 일어, 외국어, 기호, 사용자). Widths are measured with a canvas at 100px and
// scaled, in HWPUNIT (1/7200 inch; a 10pt font is 1000 units).

export const LANG = { hangul: 0, latin: 1, hanja: 2, japanese: 3, other: 4, symbol: 5, user: 6 };

export function langOf(code) {
  if ((code >= 0xac00 && code <= 0xd7a3) || (code >= 0x1100 && code <= 0x11ff) ||
      (code >= 0x3130 && code <= 0x318f) || (code >= 0xa960 && code <= 0xa97f) ||
      (code >= 0xd7b0 && code <= 0xd7ff)) return 0;
  if (code < 0x0250 || (code >= 0x1e00 && code <= 0x1eff)) return 1;
  if ((code >= 0x4e00 && code <= 0x9fff) || (code >= 0x3400 && code <= 0x4dbf) ||
      (code >= 0xf900 && code <= 0xfaff) || code >= 0x20000) return 2;
  if ((code >= 0x3040 && code <= 0x30ff) || (code >= 0x31f0 && code <= 0x31ff)) return 3;
  if (code >= 0xe000 && code <= 0xf8ff) return 6;
  if ((code >= 0x2000 && code <= 0x2bff) || (code >= 0x3000 && code <= 0x303f) ||
      (code >= 0x3200 && code <= 0x33ff) || (code >= 0xff00 && code <= 0xffef) ||
      (code >= 0x2e80 && code <= 0x2fdf)) return 5;
  return 4;
}

export function isCJK(code) {
  const l = langOf(code);
  return l === 0 || l === 2 || l === 3 || (code >= 0x3000 && code <= 0x303f) || (code >= 0xff00 && code <= 0xffef);
}

// Names under which common Hancom/Windows fonts are installed elsewhere.
const ALIASES = {
  '함초롬바탕': ['HCR Batang', 'HCRBatang'], '함초롬돋움': ['HCR Dotum', 'HCRDotum'],
  '한컴바탕': ['HANBatang', 'Haansoft Batang'], '한컴돋움': ['HANDotum', 'Haansoft Dotum'],
  '맑은 고딕': ['Malgun Gothic'], '바탕': ['Batang'], '바탕체': ['BatangChe'], '돋움': ['Dotum'],
  '돋움체': ['DotumChe'], '굴림': ['Gulim'], '굴림체': ['GulimChe'], '궁서': ['Gungsuh'], '궁서체': ['GungsuhChe'],
  '나눔고딕': ['NanumGothic'], '나눔명조': ['NanumMyeongjo', 'Nanum Myeongjo'], '나눔바른고딕': ['NanumBarunGothic'],
  '휴먼명조': ['HYMyeongJo'], '신명조': ['HYSinMyeongJo-Medium'], '견명조': ['HYGyeonMyeongJo'],
};
const SERIF = /바탕|명조|궁서|batang|myeong|mincho|serif|times|georgia|garamond|song|신명|견명|book/i;
const SERIF_FALLBACK = ['AppleMyungjo', 'Nanum Myeongjo', 'NanumMyeongjo', 'Noto Serif KR', 'Noto Serif CJK KR',
  'Batang', 'serif'];
const SANS_FALLBACK = ['Apple SD Gothic Neo', 'NanumBarunGothic', 'Noto Sans KR', 'Noto Sans CJK KR',
  'Malgun Gothic', 'sans-serif'];

// Private-use characters U+F020–U+F0FF are symbol-font codes (Wingdings, Symbol) that documents carry from Word or
// old fonts. 한글 draws them as the symbol; without those fonts the browser draws a box, so the common ones are shown
// as their Unicode equivalent (display only: the text keeps the original code). [관찰] U+F0FE drawn as ☑ by 한글.
// [추정] the rest of the table is the usual Wingdings reading, plus F0B7 = the Symbol font's bullet.
const SYMBOL_CODES = {
  0x6c: 0x25cf, 0x6e: 0x25a0, 0x6f: 0x25a1, 0x70: 0x25fb, 0x71: 0x2751, 0x72: 0x2752, 0x75: 0x25c6, 0x76: 0x2756,
  0x77: 0x2b25, 0x78: 0x2327, 0xa1: 0x25cb, 0xa7: 0x25aa, 0xa8: 0x25fb, 0xb7: 0x2022, 0xd8: 0x27a2, 0xe8: 0x2794,
  0xf0: 0x21e8, 0xfb: 0x2717, 0xfc: 0x2713, 0xfd: 0x2612, 0xfe: 0x2611,
};
export function shownChar(ch) {
  const code = ch.charCodeAt(0);
  if (code < 0xf020 || code > 0xf0ff || ch.length !== 1) return ch;
  const to = SYMBOL_CODES[code - 0xf000];
  return to ? String.fromCharCode(to) : ch;
}
export const shownText = text => (/[\uf020-\uf0ff]/.test(text) ? [...text].map(shownChar).join('') : text);

const stackCache = new Map();

// A face that is installed but draws every character as the same box is left out of the stack, so the fallback
// fonts draw the text. [관찰] An old 휴먼명조.ttf (an HY font installed by the user) does this in Chrome on macOS:
// the browser takes the font for every character but cannot map them, and a fallback font is never tried.
const boxFaces = new Map();
export function drawsBoxes(name) {
  let r = boxFaces.get(name);
  if (r !== undefined) return r;
  r = false;
  try {
    const canvas = typeof OffscreenCanvas !== 'undefined' ? new OffscreenCanvas(48, 48)
      : Object.assign(document.createElement('canvas'), { width: 48, height: 48 });
    const c = canvas.getContext('2d', { willReadFrequently: true });
    const shot = ch => {
      c.clearRect(0, 0, 48, 48);
      c.font = `32px "${name.replace(/["\\]/g, '')}"`;
      c.fillText(ch, 4, 36);
      return c.getImageData(0, 0, 48, 48).data;
    };
    const same = (a, b) => {
      let ink = false;
      for (let i = 3; i < a.length; i += 4) {
        if (a[i] !== b[i]) return false;
        if (a[i]) ink = true;
      }
      return ink;
    };
    r = same(shot('가'), shot('나')) && same(shot('A'), shot('B'));
  } catch {
    r = false;
  }
  boxFaces.set(name, r);
  return r;
}

export function fontStack(face) {
  let s = stackCache.get(face);
  if (s) return s;
  const names = [];
  if (face) names.push(...[face, ...(ALIASES[face] || [])].filter(n => !drawsBoxes(n)));
  const fallback = SERIF.test(face || '') ? SERIF_FALLBACK : SANS_FALLBACK;
  s = [...names.map(n => `"${n.replace(/["\\]/g, '')}"`), ...fallback.map(n => (n.includes(' ') ? `"${n}"` : n))].join(', ');
  stackCache.set(face, s);
  return s;
}

let ctx = null;
const widthCache = new Map();

function context() {
  if (!ctx) {
    const canvas = typeof OffscreenCanvas !== 'undefined' ? new OffscreenCanvas(8, 8) : document.createElement('canvas');
    ctx = canvas.getContext('2d');
  }
  return ctx;
}

// Width of `ch` at font size 100 (any unit), for the face/bold/italic combination.
export function width100(face, bold, italic, ch) {
  const key = `${bold ? 'b' : ''}${italic ? 'i' : ''}|${face}`;
  let table = widthCache.get(key);
  if (!table) {
    table = new Map();
    widthCache.set(key, table);
  }
  let w = table.get(ch);
  if (w === undefined) {
    const c = context();
    c.font = `${italic ? 'italic ' : ''}${bold ? 'bold ' : ''}100px ${fontStack(face)}`;
    w = c.measureText(ch).width;
    table.set(ch, w);
  }
  return w;
}

// Whether the browser draws `face` visibly heavier when asked for bold. Many
// Korean system fonts have no bold and Chrome does not synthesize one; the
// renderer then thickens the glyphs with a stroke.
const boldCache = new Map();
export function boldWorks(face) {
  let ok = boldCache.get(face);
  if (ok !== undefined) return ok;
  try {
    const canvas = document.createElement('canvas');
    canvas.width = 160;
    canvas.height = 48;
    const c = canvas.getContext('2d', { willReadFrequently: true });
    const ink = weight => {
      c.clearRect(0, 0, 160, 48);
      c.font = `${weight} 36px ${fontStack(face)}`;
      c.fillStyle = '#000';
      c.fillText('가나A', 4, 38);
      const data = c.getImageData(0, 0, 160, 48).data;
      let sum = 0;
      for (let i = 3; i < data.length; i += 4) sum += data[i];
      return sum;
    };
    const normal = ink('normal');
    ok = normal > 0 && ink('bold') / normal > 1.12;
  } catch (err) {
    ok = true;
  }
  boldCache.set(face, ok);
  return ok;
}

export function clearFontCache() {
  widthCache.clear();
}
