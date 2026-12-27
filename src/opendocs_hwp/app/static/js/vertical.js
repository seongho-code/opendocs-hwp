// 세로쓰기 (hp:subList textDirection; the 글자 방향 of a cell or a text box).
//
// A vertical list is laid out like a horizontal one whose lines are as long as the box is high, and the result is
// turned a quarter turn clockwise into the box: the first line is at the right, its first character at the top. The
// *logical* frame of such a list has `u` along the line and `v` across the lines; the page point of (u, v) is
// (X - v, Y + u), where (X, Y) is the top right corner of the text area. Glyphs that stand upright (한글, 한자 ...)
// are turned back one by one (render.js); everything else is read with the head to the right. Objects in the text
// are not turned.
//
// mode: 'VERTICAL' (세로 - 영문 눕힘: Latin letters, digits and most ASCII punctuation lie on their side) or
// 'VERTICALALL' (세로 - 영문 세움: they stand upright, one below the other).
// [관찰: 한글 뷰어] the punctuation below (docs/editor-notes.md); [추정] the other characters follow the usual
// typesetting of vertical Korean text (close to Unicode UAX #50).

export const VERTICAL = 'VERTICAL';
export const VERTICAL_ALL = 'VERTICALALL';

export const isVertical = mode => mode === VERTICAL || mode === VERTICAL_ALL;

// What is drawn in place of a character in vertical text (the text itself is not changed): 한글 draws the ASCII full
// stop and comma as the ideographic ones and the curly quotes as corner brackets, all of them a full square long.
const GLYPHS = { '.': '。', ',': '、', '“': '『', '”': '』', '‘': '「', '’': '」' };

export const verticalGlyph = ch => GLYPHS[ch] || ch;
export const isReplaced = ch => Object.hasOwn(GLYPHS, ch);

// Characters that turn with the line: their turned glyph is their vertical form.
const TURNED = new Set('‘’“”‚„‐‑‒–—―‥…〈〉《》「」『』【】〔〕〖〗〘〙［］｛｝｟｠－＿＝～｜ー〰⁓−');
// ... and the ASCII ones that still turn when Latin letters stand upright
const TURNED_ASCII = new Set('()[]{}<>-~:|');

// 、。 stand upright but in the upper right of their square instead of the lower left.
const CORNER = new Set('、。﹐﹑﹒');

// Whether `ch` stands upright in the vertical line.
export function upright(ch, mode) {
  if (ch === '.' || ch === ',') return true; // (drawn as 。、)
  if (ch === '…') return mode === VERTICAL_ALL;
  if (TURNED.has(ch)) return false;
  const c = ch.codePointAt(0);
  if (c <= 0x20 || c === 0xa0 || c === 0xad || (c >= 0x2000 && c <= 0x200f) || c === 0x202f || c === 0x3000) return false; // spaces
  if (c === 0xb7) return true; // 가운뎃점 is the same either way
  if (c < 0x2000) return mode === VERTICAL_ALL && !TURNED_ASCII.has(ch); // Latin, Greek, Cyrillic ...
  if (c >= 0x2190 && c <= 0x21ff) return mode === VERTICAL_ALL; // arrows
  if (c >= 0x2200 && c <= 0x22ff) return false; // mathematical operators turn with the text
  if (c >= 0x2500 && c <= 0x257f) return false; // box drawing
  if (c >= 0xff61 && c <= 0xffdc) return mode === VERTICAL_ALL; // half-width forms
  return true;
}

// Whether `ch` takes a full square along the vertical line, whatever its width is in horizontal text.
export const fillsSquare = (ch, mode) => isReplaced(ch) || upright(ch, mode);

// The place of an upright glyph's baseline origin (middle of the glyph) from the middle of its square, in the page's
// own directions, for a font size `size`.
export function uprightOffset(ch, size) {
  if (CORNER.has(ch)) return [0.55 * size, 0.35 * size - 0.55 * size];
  if (ch === '，' || ch === '．') return [0, 0]; // raised to the middle of the square
  return [0, 0.35 * size];
}

// ---------------------------------------------------------------- geometry --
// A line record of the display list (layout.js) of a vertical list carries `vert` = {X, Y, x, y, cx0, cx1, mode}:
// the turn (see above) and the record's x, y, cx0, cx1 in the logical frame. Its own x, y, cx0, cx1, bh are the
// box of the line on the page.

export const thickOf = line => Math.max(line.height, line.ascent + line.descent);

// The page rectangle of the part [from, to] (measured along the line from the record's x) of a line, `thick` wide
// starting `over` from the line's top (its right side when vertical).
export function lineRect(rec, from, to, thick = rec.line.ascent + rec.line.descent, over = 0) {
  const v = rec.vert;
  if (!v) return { x: rec.x + from, y: rec.y + over, w: to - from, h: thick };
  return { x: v.X - (v.y + over + thick), y: v.Y + v.x + from, w: thick, h: to - from };
}

// How far along the line (from the record's x) the page point (x, y) lies.
export function alongOf(rec, x, y) {
  const v = rec.vert;
  return v ? y - v.Y - v.x : x - rec.x;
}

// The page point (x, y) in the frame the line's boxes are in: [x, y, record] with the record's logical x, y, cx0, cx1.
export function localPoint(rec, x, y) {
  const v = rec.vert;
  return v ? [y - v.Y, v.X - x, v] : [x, y, rec];
}

// The line entry to draw a vertical line with, inside <g transform=turnMatrix(e.vert)>.
export const localEntry = e => ({ ...e, x: e.vert.x, y: e.vert.y, cx0: e.vert.cx0, cx1: e.vert.cx1 });
export const turnMatrix = v => `matrix(0 1 -1 0 ${Math.round(v.X * 10) / 10} ${Math.round(v.Y * 10) / 10})`;
