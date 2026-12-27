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
// the HY 견고딕/헤드라인/그래픽 and 양재 display fonts are drawn very heavy. HY중고딕/휴먼고딕/한양중고딕 regular and
// 굴림/돋움 light: in 44 public forms compared with their preview pictures, medium HY중고딕 left about 30% more ink than 한글
// and regular 굴림체 about 45% more (맑은 고딕 forms: 0-20%); regular / light bring them to about 20-25%. [관찰] Medium
// 한양중고딕 lines looked visibly heavier than the preview's (a form set in it left 25% more ink).
// The weight is used only when the face itself is not installed (an installed font is drawn as it is).
const SANS_HEAVY = ['Apple SD Gothic Neo', 'Noto Sans KR', 'Noto Sans CJK KR', 'NanumBarunGothic', 'Malgun Gothic'];
const PROFILES = [
  [/견고딕|헤드라인|그래픽|gothic-?extra|headline|graphic|튼튼|블럭|블록|제목\s*돋|제목돋/i, { names: SANS_HEAVY, weight: 800, sans: true }],
  [/^HY\s*중고딕|gothic-?medium|휴먼\s*고딕|human-?gothic|^한양\s*중고딕$/i, { names: SANS_HEAVY, weight: 400, sans: true }],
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
// Hancom's fonts the server found on this computer (app/localfonts.py, GET /api/localfonts): 함초롬바탕/함초롬돋움 and
// 한컴돋움, which the Mac 한글 viewer and Hancom Office keep inside the application where the browser cannot see them.
// Each file becomes a web font of a family of its own ('odh-local-…'), loaded when a document names the face
// (`loadLocalFaces`, or on the first drawing that asks for it); once loaded, the face counts as installed and is drawn
// and measured with its own glyphs (`isInstalled`, `fontStack`) instead of a look-alike and a width table.
const localFonts = new Map(); // a face name documents use -> {family, faces: [FontFace], loaded, loading}
let onLocalLoaded = null;
export function registerLocalFonts(list, urlOf) {
  if (typeof FontFace === 'undefined' || typeof document === 'undefined' || !document.fonts) return;
  for (const f of list || []) {
    let entry = f.names.map(n => localFonts.get(n)).find(Boolean);
    if (!entry) entry = { family: `odh-local-${f.family}`, faces: [], rules: [], loaded: false, loading: null };
    const face = new FontFace(entry.family, `url("${urlOf(f.id)}")`, { weight: String(f.weight), style: f.style || 'normal' });
    entry.rules.push(`@font-face { font-family: "${entry.family}"; src: url("${urlOf(f.id)}"); font-weight: ${f.weight}; font-style: ${f.style || 'normal'}; }`);
    document.fonts.add(face);
    entry.faces.push(face);
    for (const n of f.names) localFonts.set(n, entry);
  }
}
// Called after a local font arrived that a drawing asked for: the widths change, the pages are laid out again.
export function onLocalFontsLoaded(fn) {
  onLocalLoaded = fn;
}
function loadEntry(entry) {
  if (!entry.loading) {
    entry.loading = Promise.all(entry.faces.map(f => f.load().then(() => true, () => false))).then(ok => {
      entry.loaded = ok.some(Boolean);
      stackCache.clear();
      boldCache.clear();
      clearFontCache();
      return entry.loaded;
    });
  }
  return entry.loading;
}
// Loads the local fonts of `faces` (names a document uses); resolves to true when one was newly loaded.
export async function loadLocalFaces(faces) {
  const todo = new Set();
  for (const n of faces) {
    const e = localFonts.get(n);
    if (e && !e.loaded) todo.add(e);
  }
  if (!todo.size) return false;
  const done = await Promise.all([...todo].map(loadEntry));
  return done.some(Boolean);
}
function localFamily(face) {
  const e = face && localFonts.get(face);
  if (!e) return null;
  if (e.loaded) return e.family;
  if (!e.loading) loadEntry(e).then(ok => ok && onLocalLoaded?.());
  return null;
}

export function isInstalled(name) {
  if (localFonts.size && localFamily(name)) return true;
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
// a gothic face named after a serif family (신명 태고딕, 신명 견고딕) is sans
const SANS_NAME = /고딕|돋움|굴림|gothic|dotum|gulim|sans/i;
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
// [관찰] In a KS face 한글 draws U+2024 (one dot leader, which forms use between words as in 가․나) as the KS middle
// dot: centred in a full em (fonts.js ksWidth), where the look-alikes put a narrow dot on the baseline.
const DOT_LEADER = '\u2024';
export function shownChar(ch, face) {
  if (ch === DOT_LEADER && face && ksKind(face)) return '\u00b7';
  const code = ch.charCodeAt(0);
  if (code < 0xf020 || code > 0xf0ff || ch.length !== 1) return ch;
  const to = SYMBOL_CODES[code - 0xf000];
  return to ? String.fromCharCode(to) : ch;
}
export const shownText = text => (/[\uf020-\uf0ff]/.test(text) ? [...text].map(shownChar).join('') : text);

const stackCache = new Map();

// Faces that draw part of a missing face ahead of its Korean look-alikes (fontStack), each limited by a unicodeRange so
// the other characters fall through. Registered when the module loads; the app waits for document.fonts.ready before
// the first layout.
// 'odh-mono-*': the Latin of the fixed-pitch KS faces (굴림체 and the like), monospaced.
// [관찰] The serif look-alike AppleMyungjo draws ASCII punctuation wide and the bullet, quotes and middle dot a full em,
// where 함초롬바탕 and the other proportional serif faces have narrow ones: lines of a 함초롬바탕 form came out 4-8% wider
// than 한글's preview wherever they held brackets, periods or a • bullet (fitted over 64 lines: 0.2 em per such
// character). 'odh-punct-serif' takes those characters from a proportional Latin serif before AppleMyungjo.
const ASCII_PUNCT = 'U+0021-002F, U+003A-0040, U+005B-0060, U+007B-007E';
const PART_FACES = [
  ['odh-mono-sans', 'local("Menlo"), local("Monaco"), local("Courier New"), local("DejaVu Sans Mono"), local("Consolas")', 'U+0021-007E'],
  ['odh-mono-serif', 'local("Courier New"), local("Courier"), local("Nimbus Mono PS"), local("Menlo")', 'U+0021-007E'],
  ['odh-punct-serif', 'local("Times New Roman"), local("Times"), local("Liberation Serif"), local("Nimbus Roman")',
    `${ASCII_PUNCT}, U+00B7, U+2018-201F, U+2022, U+2026`],
];
try {
  if (typeof FontFace !== 'undefined' && typeof document !== 'undefined' && document.fonts) {
    for (const [name, src, range] of PART_FACES) {
      const f = new FontFace(name, src, { unicodeRange: range });
      document.fonts.add(f);
      f.load().catch(() => {});
    }
  }
} catch {
  // no font loading API: the look-alikes draw the Latin too
}

// The fonts this module added to the page as CSS, for a page of its own that shows the drawing (the PDF's print page):
// Hancom's local fonts that are in use and the partial faces above.
export function fontFaceCss() {
  const rules = PART_FACES.map(([name, src, range]) => `@font-face { font-family: "${name}"; src: ${src}; unicode-range: ${range}; }`);
  for (const entry of new Set(localFonts.values())) if (entry.loaded) rules.push(...entry.rules);
  return rules.join('\n');
}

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
  const local = localFonts.size ? localFamily(face) : null;
  if (local) names.push(local);
  if (face) names.push(...[face, ...(ALIASES[face] || [])].filter(n => !drawsBoxes(n)));
  const sub = face && substitutions[face];
  if (sub && ![face, ...(ALIASES[face] || [])].some(n => isInstalled(n))) names.push(...[sub, ...(ALIASES[sub] || [])].filter(n => isInstalled(n) && !drawsBoxes(n)));
  // a missing fixed-pitch KS face: its Latin from a monospaced font (narrowed to half an em, see glyphScale), before
  // the look-alikes that would draw it proportional; hangul falls through to them
  if (face && ksKind(face) === 2) names.push(/바탕|궁서|batang|gungsuh/i.test(face) ? 'odh-mono-serif' : 'odh-mono-sans');
  const p = profileOf(face);
  if (p) names.push(...p.names.filter(n => !drawsBoxes(n)));
  const fallback = p ? (p.sans ? SANS_FALLBACK : SERIF_FALLBACK) : SERIF.test(face || '') && !SANS_NAME.test(face || '') ? SERIF_FALLBACK : SANS_FALLBACK;
  // a missing proportional serif face: narrow punctuation before the look-alikes (see odh-punct-serif)
  if (fallback === SERIF_FALLBACK && face && !ksKind(face) && ![face, ...(ALIASES[face] || [])].some(n => isInstalled(n))) {
    names.splice(face ? [face, ...(ALIASES[face] || [])].filter(n => !drawsBoxes(n)).length : 0, 0, 'odh-punct-serif');
  }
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
// factor (`glyphScale`). For the fixed-pitch KS faces (굴림체 ...) the Latin letters, drawn with a monospaced font, are
// narrowed to half an em the same way. 1 for an installed face and for other scripts.
const scaleCache = new Map();
export function glyphScale(face, lang) {
  if (lang !== 0 && lang !== 2 && !(lang === 1 && ksKind(face) === 2)) return 1;
  const key = `${lang}|${face}`;
  let k = scaleCache.get(key);
  if (k !== undefined) return k;
  k = 1;
  try {
    if (face && ![face, ...(ALIASES[face] || [])].some(n => isInstalled(n))) {
      if (lang === 1) {
        const m = width100(face, false, false, '0') / 100;
        if (m > 0.3) k = Math.min(1, 0.5 / m);
      } else {
        const m = width100(face, false, false, lang === 0 ? '가' : '中') / 100;
        if (m > 0.5 && m < 0.97) k = Math.min(1.12, 0.98 / m);
      }
    }
  } catch {
    k = 1;
  }
  scaleCache.set(key, k);
  return k;
}

// [관찰] The KS X 1001 era Korean fonts (굴림, 돋움, 바탕, 궁서, HY…, 휴먼…, 한양…, 양재…, 신명…) draw every hangul syllable,
// hanja and KS X 1001 symbol (middle dot, quotes, ※, ○, units, circled numbers ...) in a full em and the space in half an
// em; the 체 faces (굴림체, 돋움체, 바탕체, 궁서체) are fixed pitch and give every ASCII character half an em. 한글 lays them
// out so: in a form set in 굴림체, a quoted word (‘가나다’) takes a full em for each quote (the glyph against the word,
// a gap on the other side) and a date like "1234.5.6" is eight half-em cells; in HY견고딕/휴먼고딕, "가·나·다" shows a
// wide gap around each dot.
// The substitutes (Apple SD Gothic Neo ...) are proportional. `ksWidth` gives such a character's advance in em when
// `face` is one of these fonts and is not installed (an installed font has its own widths), and likewise for 맑은 고딕's
// hangul and every character of 함초롬바탕/함초롬돋움 that their tables know (below), null otherwise; the glyph
// is drawn centred in its cell, an opening quote or bracket against its right side and a closing one against its left
// (`ksAlign`).
const KS_FACE = /^(HY|휴먼|한양|양재|신명)|^(신명조|중고딕|견명조|견고딕|태명조|중명조|그래픽|헤드라인)$|^(굴림|돋움|바탕|궁서)체?$|^(gulim|dotum|batang|gungsuh)(che)?$/i;
const KS_MONO = /^(굴림|돋움|바탕|궁서)체$|^(gulim|dotum|batang|gungsuh)che$/i;
let ksSet = null;
function ksSymbols() {
  if (ksSet) return ksSet;
  ksSet = new Set(['·', '‥', '…', '°', '±', '×', '÷', '§', '¶']);
  try {
    // rows 1-12 of KS X 1001: symbols, full-width ASCII, compatibility jamo, Roman numerals, Greek, box drawing,
    // units, circled and parenthesised letters and numbers, kana, Cyrillic
    const dec = new TextDecoder('euc-kr');
    for (let hi = 0xa1; hi <= 0xac; hi++) {
      for (let lo = 0xa1; lo <= 0xfe; lo++) {
        const ch = dec.decode(new Uint8Array([hi, lo]));
        if (ch.length === 1 && ch !== '\ufffd' && ch !== '\u00ad') ksSet.add(ch);
      }
    }
  } catch {
    // no EUC-KR decoder: the short list above
  }
  return ksSet;
}
const ksCache = new Map();
// 0: not a KS face (or installed), 1: a proportional KS face, 2: a fixed-pitch one
export function ksKind(face) {
  let ks = ksCache.get(face);
  if (ks === undefined) {
    const f = (face || '').trim();
    ks = f && KS_FACE.test(f) && ![face, ...(ALIASES[face] || [])].some(n => isInstalled(n)) ? (KS_MONO.test(f) ? 2 : 1) : 0;
    ksCache.set(face, ks);
  }
  return ks;
}
// [관찰] 맑은 고딕's syllables are a full em too (fitted over 390 lines of 32 forms: 0.032 em wider than the 0.969 em the
// stretched look-alike reaches); it is laid out in em cells like the KS faces, with its own proportional symbols.
const HANGUL_CELL = /^(맑은\s*고딕|malgun\s*gothic)$/i;
const cellCache = new Map();
function hangulCell(face) {
  let r = cellCache.get(face);
  if (r === undefined) {
    r = !!face && HANGUL_CELL.test(face.trim()) && ![face, ...(ALIASES[face] || [])].some(n => isInstalled(n));
    cellCache.set(face, r);
  }
  return r;
}
// [관찰] 함초롬바탕 and 함초롬돋움, the faces 한글 gives a new document, with the advance widths of the fonts themselves
// (HCR Batang and HCR Dotum, which the Mac 한글 viewer installs): every hangul syllable and jamo 0.97 em, hanja 1 em, the
// KS X 1001 symbols and the arrow, math, enclosed, box, shape and CJK punctuation blocks 0.97 em unless listed, ASCII as
// listed from U+0020 (all in 1/1000 em). Bold has the same widths. A missing 함초롬 face is laid out with them, its
// glyphs drawn from the look-alike inside each advance like a KS face's, so that lines break and fill as in 한글.
const HCR_WIDTHS = {
  batang: { ascii: '300 320 320 610 610 830 724 320 320 320 550 550 320 550 320 550 550 550 550 550 550 550 550 550 550 550 320 320 550 550 550 550 830 706 605 685 719 627 617 683 734 305 315 660 605 839 734 732 603 705 660 627 664 731 706 910 705 705 626 320 550 320 550 550 320 569 597 552 597 536 356 562 635 287 288 582 287 907 635 588 597 579 478 496 356 635 563 720 542 543 486 320 320 320 550',
    other: {157: "˙", 257: "˛", 264: "˚", 286: "¦", 289: "․‧", 291: "°‚‛", 296: "´", 320: "¡²³·¹‘’⁴₁₂₃₄", 335: "‖′‵", 369: "‣", 374: "¨", 377: "˘", 396: "‹›", 399: "•", 411: "„‟", 435: "˝", 438: "‡", 440: "«»", 474: "″‶", 480: "“”", 485: "〿", 498: "§", 500: "〈〉《》「」『』【】〔〕〖〗〘〙〚〛", 525: "‸", 528: "‐‑", 550: "¿", 558: "†", 561: "¢", 564: "¬", 568: "£", 575: "¯", 579: "‗", 606: "¶", 608: "‴‷", 610: "¤", 612: "¸", 617: "×", 625: "‒–", 640: "‥", 656: "€", 678: "÷", 707: "¥", 770: "※", 798: "±", 800: "©®", 875: "—―", 956: "‱", 960: "…", 988: "‰", 1012: "☜☞" } },
  dotum: { ascii: '300 333 339 686 626 853 761 260 313 313 498 548 258 466 270 374 550 550 550 550 550 550 550 550 550 550 312 312 600 534 600 570 865 654 664 633 701 625 609 645 694 317 515 664 584 826 728 676 660 681 683 617 573 702 594 897 607 581 584 338 373 329 562 532 373 563 581 513 578 567 336 563 594 271 268 559 258 919 595 582 552 552 427 513 349 595 469 760 483 466 479 372 342 372 546',
    other: {134: "˙", 203: "˛", 226: "˚", 237: "‐", 240: "´", 288: "‘’‚‛․‧", 294: "·", 300: "‑", 304: "′‵", 306: "°", 320: "²³¹⁴₁₂₃₄", 333: "¡", 338: "˘", 348: "–", 368: "‖", 373: "¸", 398: "‒", 408: "˝", 419: "‗", 448: "‡‹›", 451: "“„", 453: "”", 464: "¦", 478: "¯", 485: "〿", 486: "§", 488: "‟″‶", 494: "‸", 500: "〈〉《》「」『』【】〔〕〖〗〘〙〚〛", 514: "¢¨", 518: "†", 522: "—", 531: "¬", 535: "«", 536: "»", 543: "¶", 544: "‥‷", 550: "‴", 555: "¥", 556: "£", 570: "¤¿", 586: "•", 587: "×", 590: "‣", 626: "€", 670: "÷", 672: "―", 690: "※", 702: "…", 782: "±", 858: "©®", 892: "‰", 956: "‱", 1012: "☜☞" } }
};
const HCR_FACE = /^(함초롬\s*(바탕|돋움)|hcr\s*(batang|dotum))$/i;
const hcrCache = new Map();
function hcrTable(face) {
  let t = hcrCache.get(face);
  if (t === undefined) {
    t = null;
    if (face && HCR_FACE.test(face.trim()) && ![face, ...(ALIASES[face] || [])].some(n => isInstalled(n))) {
      const src = HCR_WIDTHS[/바탕|batang/i.test(face) ? 'batang' : 'dotum'];
      const other = new Map();
      for (const [w, chars] of Object.entries(src.other)) for (const ch of chars) other.set(ch, w / 1000);
      t = { ascii: src.ascii.split(' ').map(v => v / 1000), other };
    }
    hcrCache.set(face, t);
  }
  return t;
}
function hcrWidth(t, ch) {
  const code = ch.codePointAt(0);
  if (code >= 0x20 && code <= 0x7e) return t.ascii[code - 0x20];
  const w = t.other.get(ch);
  if (w !== undefined) return w;
  if ((code >= 0xac00 && code <= 0xd7a3) || (code >= 0x3131 && code <= 0x318e)) return 0.97;
  if ((code >= 0x3400 && code <= 0x4dbf) || (code >= 0x4e00 && code <= 0x9fff) || (code >= 0xf900 && code <= 0xfaff)) return 1;
  if (ksSymbols().has(ch) || (code >= 0x2190 && code < 0x2300) || (code >= 0x2460 && code < 0x2700) || (code >= 0x3000 && code < 0x3040)) return 0.97;
  return null;
}
export function ksWidth(face, ch) {
  const kind = ksKind(face);
  if (kind && ch === DOT_LEADER) ch = '\u00b7';
  if (!kind) {
    const t = hcrTable(face);
    if (t) return ch === ' ' ? null : hcrWidth(t, ch);
    if (ch !== ' ' && hangulCell(face)) {
      const lang = langOf(ch.codePointAt(0));
      if (lang === 0 || lang === 2) return 1;
    }
    return null;
  }
  if (ch === ' ') return 0.5;
  const code = ch.codePointAt(0);
  const lang = langOf(code);
  if (lang === 0 || lang === 2) return 1;
  if (code >= 0x21 && code <= 0x7e) return kind === 2 ? 0.5 : null;
  return ksSymbols().has(ch) ? 1 : null;
}
const OPENING = new Set(['‘', '“', '〈', '《', '「', '『', '【', '〔', '（', '［', '｛']);
const CLOSING = new Set(['’', '”', '〉', '》', '」', '』', '】', '〕', '）', '］', '｝', '，', '．', '、', '。']);
// where a narrow glyph sits in its full cell: -1 left, 0 centre, 1 right
export const ksAlign = ch => (OPENING.has(ch) ? 1 : CLOSING.has(ch) ? -1 : 0);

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
  cellCache.clear();
  hcrCache.clear();
  scaleCache.clear();
  widthCache.clear();
  lastTable = null;
  weightCache.clear();
  installedCache.clear();
}
