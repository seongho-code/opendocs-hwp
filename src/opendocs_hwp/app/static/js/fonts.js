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
  'HY견고딕': ['HYGothic-Extra'], 'HY헤드라인M': ['HYHeadLine-Medium', 'HYHeadLine M'], 'HY그래픽M': ['HYGraphic-Medium'],
  'HY중고딕': ['HYGothic-Medium'], 'HY신명조': ['HYSinMyeongJo-Medium'], 'HY견명조': ['HYGyeonMyeongJo'],
};

// Substitutes for fonts that are rarely installed (HY, 휴먼, 한양, 양재, 문체부 ...): the first pattern that matches
// the face name gives the family list to try after the face itself and the CSS weight that makes the substitute look
// about as heavy as the original. [추정] The weights are chosen by eye against the preview pictures 한글 stores:
// the HY 견고딕/헤드라인/그래픽 and 양재 display fonts are drawn very heavy, 한양중고딕 medium. HY중고딕/휴먼고딕 regular and
// 굴림/돋움 light: in 44 public forms compared with their preview pictures, medium HY중고딕 left about 30% more ink than 한글
// and regular 굴림체 about 45% more (맑은 고딕 forms: 0-20%); regular / light bring them to about 20-25%.
// The weight is used only when the face itself is not installed (an installed font is drawn as it is).
const SANS_HEAVY = ['Apple SD Gothic Neo', 'Noto Sans KR', 'Noto Sans CJK KR', 'NanumBarunGothic', 'Malgun Gothic'];
const PROFILES = [
  [/견고딕|헤드라인|그래픽|gothic-?extra|headline|graphic|튼튼|블럭|블록|제목\s*돋|제목돋/i, { names: SANS_HEAVY, weight: 800, sans: true }],
  [/^HY\s*중고딕|gothic-?medium|휴먼\s*고딕|human-?gothic/i, { names: SANS_HEAVY, weight: 400, sans: true }],
  [/중고딕|휴먼\s*굵은|양재|한양.*고딕|문체부.*(돋|고딕)/i, { names: SANS_HEAVY, weight: 500, sans: true }],
  [/^(굴림|돋움)체?$|^(gulim|dotum)(che)?$/i, { names: SANS_HEAVY, weight: 300, sans: true }],
  [/견명조|gyeonmyeong|제목\s*바탕|제목바탕/i, { names: ['Nanum Myeongjo', 'NanumMyeongjo', 'AppleMyungjo', 'Noto Serif KR'], weight: 700 }],
  [/휴먼\s*(명조|옛체|엽서)|신명조|한양.*명조|sinmyeong|myeongjo|문체부.*(바탕|궁체)/i, { names: ['AppleMyungjo', 'Nanum Myeongjo', 'NanumMyeongjo', 'Noto Serif KR'], weight: null }],
  // [관찰] bold 함초롬돋움 headings drawn with the substitute's Bold left 40-50% more ink than 한글's preview;
  // medium (500) brings them to 1.1-1.2, like the body text of the same forms
  [/함초롬\s*돋움|hcr\s*dotum/i, { names: [], weight: null, bold: 500, sans: true }],
  [/맑은\s*고딕|malgun/i, { names: ['Malgun Gothic', 'Apple SD Gothic Neo', 'Noto Sans KR', 'NanumBarunGothic'], weight: null, sans: true }],
  [/나눔\s*고딕|나눔\s*바른|나눔\s*스퀘어|nanum.*(gothic|square)/i, { names: ['NanumGothic', 'Nanum Gothic', 'NanumBarunGothic', 'Apple SD Gothic Neo'], weight: null, sans: true }],
  [/noto\s*sans|source\s*han\s*sans|본고딕|산돌|pretendard/i, { names: ['Noto Sans KR', 'Noto Sans CJK KR', 'Source Han Sans K', 'Apple SD Gothic Neo'], weight: null, sans: true }],
  [/noto\s*serif|source\s*han\s*serif|본명조/i, { names: ['Noto Serif KR', 'Noto Serif CJK KR', 'Source Han Serif K', 'AppleMyungjo'], weight: null }],
];
function profileOf(face) {
  if (!face) return null;
  for (const [re, p] of PROFILES) if (re.test(face)) return p;
  return null;
}

// Whether a family is installed: a text drawn with it differs from the generic family it would fall back to.
const installedCache = new Map();
export function isInstalled(name) {
  let r = installedCache.get(name);
  if (r !== undefined) return r;
  r = false;
  try {
    const c = context();
    const T = '가힣AWi한gM';
    const w = f => { c.font = `100px ${f}`; return c.measureText(T).width; };
    const q = `"${name.replace(/["\\]/g, '')}"`;
    r = (w(`${q}, monospace`) !== w('monospace') || w(`${q}, serif`) !== w('serif')) && !drawsBoxes(name);
  } catch {
    r = false;
  }
  installedCache.set(name, r);
  return r;
}

// The CSS font-weight to draw `face` with: bold stays 'bold' (or heavier when the substitute for a heavy face is
// asked), a substituted heavy face gets its profile weight; null = the browser default.
const weightCache = new Map();
export function fontWeight(face, bold) {
  const key = `${bold ? 1 : 0}|${face}`;
  let w = weightCache.get(key);
  if (w !== undefined) return w;
  const p = profileOf(face);
  const missing = p && ![face, ...(ALIASES[face] || [])].some(n => isInstalled(n));
  const own = missing && p.weight ? p.weight : null;
  w = bold ? (own && own > 700 ? own : missing && p.bold ? p.bold : 'bold') : own;
  weightCache.set(key, w);
  return w;
}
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

// 환경 설정 > 글꼴 > 대체 글꼴: {missing face: face to draw it with}. The substitute is tried when the face itself is not
// installed (an installed face is always drawn as it is), before the built-in look-alikes. Display only: the
// document keeps the name of the face.
let substitutions = {};
export function setSubstitutions(map) {
  substitutions = map && typeof map === 'object' ? { ...map } : {};
  stackCache.clear();
  clearFontCache();
  weightCache.clear();
  boldCache.clear();
}
export const substituteOf = face => substitutions[face] || null;

export function fontStack(face) {
  let s = stackCache.get(face);
  if (s) return s;
  const names = [];
  if (face) names.push(...[face, ...(ALIASES[face] || [])].filter(n => !drawsBoxes(n)));
  const sub = face && substitutions[face];
  if (sub && ![face, ...(ALIASES[face] || [])].some(n => isInstalled(n))) names.push(...[sub, ...(ALIASES[sub] || [])].filter(n => isInstalled(n) && !drawsBoxes(n)));
  const p = profileOf(face);
  if (p) names.push(...p.names.filter(n => !drawsBoxes(n)));
  const fallback = p ? (p.sans ? SANS_FALLBACK : SERIF_FALLBACK) : SERIF.test(face || '') ? SERIF_FALLBACK : SANS_FALLBACK;
  s = [...[...new Set(names)].map(n => `"${n.replace(/["\\]/g, '')}"`), ...fallback.map(n => (n.includes(' ') ? `"${n}"` : n))].join(', ');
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
let lastFace = null;
let lastBold = false;
let lastItalic = false;
let lastTable = null;

export function width100(face, bold, italic, ch) {
  // (a line of text asks for the same face thousands of times in a row: no key string per character)
  let table = lastTable;
  if (face !== lastFace || bold !== lastBold || italic !== lastItalic || !table) {
    const key = `${bold ? 'b' : ''}${italic ? 'i' : ''}|${face}`;
    table = widthCache.get(key);
    if (!table) {
      table = new Map();
      widthCache.set(key, table);
    }
    lastFace = face; lastBold = bold; lastItalic = italic; lastTable = table;
  }
  let w = table.get(ch);
  if (w === undefined) {
    const c = context();
    const wt = fontWeight(face, bold);
    c.font = `${italic ? 'italic ' : ''}${wt ? wt + ' ' : ''}100px ${fontStack(face)}`;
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

// A Korean face is drawn with a em-wide syllable box in 한글 (and in Batang, Gulim, Malgun, the HY fonts ...).
// [관찰] Apple SD Gothic Neo, the usual substitute on macOS, has syllables only 0.865 em wide: a 16 pt title in 맑은 고딕
// came out 15% narrower than in the preview picture 한글 stores. When `face` is not installed, hangul and hanja
// glyphs are therefore stretched (up to 12%) so that a syllable is about 0.98 em wide; layout and drawing use the same
// factor (`glyphScale`). 1 for an installed face and for other scripts.
const scaleCache = new Map();
export function glyphScale(face, lang) {
  if (lang !== 0 && lang !== 2) return 1;
  const key = `${lang}|${face}`;
  let k = scaleCache.get(key);
  if (k !== undefined) return k;
  k = 1;
  try {
    if (face && ![face, ...(ALIASES[face] || [])].some(n => isInstalled(n))) {
      const m = width100(face, false, false, lang === 0 ? '가' : '中') / 100;
      if (m > 0.5 && m < 0.97) k = Math.min(1.12, 0.98 / m);
    }
  } catch {
    k = 1;
  }
  scaleCache.set(key, k);
  return k;
}

// [관찰] The KS X 1001 era Korean fonts (HY…, 휴먼…, 한양…, 양재…) have an em-wide middle dot and other KS symbols, and a
// half-em space. 한글 draws them so: in a form set in HY견고딕/휴먼고딕, "수집·이용·제공" shows a wide gap around each dot and a
// right-aligned "2026년    월    일" is much wider than with Apple SD Gothic Neo, whose dot and space are narrow.
// `ksWidth` gives such a character's advance in em when `face` is one of these fonts and is not installed (an
// installed font has its own widths), null otherwise. [추정] which symbols besides the middle dot are em wide.
const KS_FACE = /^(HY|휴먼|한양|양재)|^(신명조|중고딕|견명조|견고딕|태명조|중명조|그래픽|헤드라인)$/i;
const KS_WIDE = new Set(['·', '‥', '…', '°', '±', '×', '÷', '§', '¶']);
const ksCache = new Map();
export function ksWidth(face, ch) {
  if (ch !== ' ' && !KS_WIDE.has(ch)) return null;
  let ks = ksCache.get(face);
  if (ks === undefined) {
    ks = !!face && KS_FACE.test(face.trim()) && ![face, ...(ALIASES[face] || [])].some(n => isInstalled(n));
    ksCache.set(face, ks);
  }
  if (!ks) return null;
  return ch === ' ' ? 0.5 : 1;
}

// The width of the ordinary space (and the no-break space) in em, before 장평 and 자간. [관찰] 한글 gives U+0020 half an em
// of the drawn size whatever the face when "글꼴에 어울리는 빈칸" (useFontSpace) is off, which is the usual case: 맑은 고딕
// 20pt with 자간 -14 % has a space advance of 740 = 0.5 em - 0.14 em, while a substitute's own space glyph (0.26 em)
// would give 246. [추정] With useFontSpace on, the face's own space width is used when the face is installed (a missing
// face has no width of its own to follow, so it keeps the half em).
export function spaceEm(face, bold, italic, useFontSpace) {
  if (!useFontSpace || !face || ![face, ...(ALIASES[face] || [])].some(n => isInstalled(n))) return 0.5;
  const w = width100(face, bold, italic, ' ') / 100;
  return w > 0 ? w : 0.5;
}

export function clearFontCache() {
  ksCache.clear();
  scaleCache.clear();
  widthCache.clear();
  lastTable = null;
  weightCache.clear();
  installedCache.clear();
}
