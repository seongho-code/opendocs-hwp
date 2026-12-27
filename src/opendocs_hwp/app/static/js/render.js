// Drawing a laid-out page as SVG (HWPUNIT user space). Every glyph gets its
// own x so the browser draws exactly the layout computed in layout.js.

import { fontStack, fontWeight, glyphScale, boldWorks, shownChar, shownText, ksWidth, ksAlign, width100, langOf } from './fonts.js';
import { flatten, formatNumber, MM, matMul, matApply, textWidth } from './layout.js';
import { renderEquation } from './eqlayout.js';
import { renderForm } from './forms.js';
import { visibleBorderFill } from './parabox.js';
import { renderOleEntry } from './chart.js';
import { renderVideoEntry } from './video.js';
import { renderTextObj } from './textobj-draw.js';
import { arcPath, arcPoints, connectorSvg, curvePath, shadowOverride, textArtSvg } from './draw3render.js';
import { endsSvg, trimEnds } from './lineends.js';
import { renderRun, tabLeader, vAlignShift } from './charfx.js';
import { decoratePicture, fillImage } from './picfx.js';
import { hasMarks, paraMarkState, displayFor } from './trackmodel.js';
import { upright, uprightOffset, verticalGlyph, isReplaced, fillsSquare, localEntry, turnMatrix } from './vertical.js';

const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = s => String(s).replace(/[&<>"']/g, c => ESC[c]);
const r1 = v => Math.round(v * 10) / 10;

const OBJECT_LABEL = { equation: '수식', ole: 'OLE 개체', shape: '그리기 개체', compose: '글자 겹침', dutmal: '덧말', picture: '그림' };

export function fontStyle(shape, lang, size) {
  const face = shape.faces[lang] || shape.faces[0] || '';
  let s = `font-family:${esc(fontStack(face))};font-size:${r1(size)}px`;
  let wt = fontWeight(face, shape.bold);
  // [관찰] the symbols (○, □, ※ ...) of a heavy display face such as HY견고딕 are thin in 한글's previews, where the
  // look-alike drawn at the face's heavy weight made them a small bold ring
  if (lang === 5 && !shape.bold && wt > 400) wt = null;
  if (wt) s += `;font-weight:${wt}`;
  if (shape.italic) s += ';font-style:italic';
  return s;
}

export function textFill(shape, lang = 0, size = shape.size) {
  if (shape.outline && shape.outline !== 'NONE') return `fill="#fff" stroke="${shape.color}" stroke-width="${r1(shape.size / 40)}"`;
  if (shape.bold && !boldWorks(shape.faces[lang] || shape.faces[0] || '')) {
    return `fill="${shape.color}" stroke="${shape.color}" stroke-width="${r1(size / 28)}" stroke-linejoin="round"`;
  }
  return `fill="${shape.color}"`;
}

function dash(type, w) {
  switch (type) {
    case 'DOT': case 'LONG_DASH': return ` stroke-dasharray="${r1(w * 4)} ${r1(w * 2)}"`;
    case 'DASH': case 'CIRCLE': return ` stroke-dasharray="${r1(w)} ${r1(w * 1.5)}"`;
    case 'DASH_DOT': return ` stroke-dasharray="${r1(w * 4)} ${r1(w * 1.5)} ${r1(w)} ${r1(w * 1.5)}"`;
    case 'DASH_DOT_DOT': return ` stroke-dasharray="${r1(w * 4)} ${r1(w * 1.5)} ${r1(w)} ${r1(w * 1.5)} ${r1(w)} ${r1(w * 1.5)}"`;
    default: return '';
  }
}

const HAIRLINE = 57; // 0.2 mm in HWPUNIT

// [관찰] How the viewer splits a multiple line of width w (cell borders of 1, 2, 3 and 5 mm measured on screen): the
// whole band is w wide and centred on the edge, and its parts (line, gap, line ...) from the top / left are
//   이중선 1/4, 1/2, 1/4 · 얇고 굵은 1/4, 1/4, 1/2 · 굵고 얇은 1/2, 1/4, 1/4 · 삼중선 1/6, 1/6, 1/3, 1/6, 1/6.
// (At 1 mm the thin parts come out a pixel or two thinner; the proportions hold from 2 mm up.)
export const MULTI_LINES = {
  DOUBLE_SLIM: [0.25, 0.5, 0.25],
  SLIM_THICK: [0.25, 0.25, 0.5],
  THICK_SLIM: [0.5, 0.25, 0.25],
  SLIM_THICK_SLIM: [1 / 6, 1 / 6, 1 / 3, 1 / 6, 1 / 6],
};

// The lines of a multiple border: [offset of the line's centre from the edge (negative = up / left), thickness].
export function multiLineParts(type, w) {
  const parts = MULTI_LINES[type];
  if (!parts) return null;
  const out = [];
  let at = -w / 2;
  parts.forEach((f, k) => {
    if (k % 2 === 0) out.push([at + f * w / 2, f * w]);
    at += f * w;
  });
  return out;
}

// One screen pixel at 100% (96 dpi) in HWPUNIT, and the narrowest band a thin multiple line gets.
const PX = 75;
const MULTI_MIN = 4 * PX;
// A one-pixel line: the width (and the dash lengths) in screen pixels, and snapped to the pixel grid when it runs
// along an axis, so it is black like 한글's and not a gray line between two pixel rows.
const HAIR_ATTRS = (x1, y1, x2, y2) => ` vector-effect="non-scaling-stroke"${x1 === x2 || y1 === y2 ? ' shape-rendering="crispEdges"' : ''}`;

function border(side, x1, y1, x2, y2) {
  if (!side || side.type === 'NONE') return '';
  const w = Math.max((side.width || 0.12) * MM, 20);
  const color = side.color || '#000000';
  if (MULTI_LINES[side.type]) {
    // offsets go down for a horizontal edge, right for a vertical one, along the normal for a diagonal.
    // [관찰] Every line of the band is at least one device pixel and the lines stay apart: the preview 한글 stores (about
    // 3.4 px/mm) draws a 0.5 mm 이중선 as two black 1 px lines 2 px apart, not as one gray smear. A band thinner than
    // four pixels at 100% is therefore widened to four, and a part thinner than a pixel is drawn one pixel wide.
    const len = Math.hypot(x2 - x1, y2 - y1) || 1;
    const [nx, ny] = y1 === y2 ? [0, 1] : x1 === x2 ? [1, 0] : [-(y2 - y1) / len, (x2 - x1) / len];
    return multiLineParts(side.type, Math.max(w, MULTI_MIN)).map(([off, t]) => {
      const thin = t < PX;
      return `<line x1="${r1(x1 + nx * off)}" y1="${r1(y1 + ny * off)}" x2="${r1(x2 + nx * off)}" y2="${r1(y2 + ny * off)}" stroke="${color}" stroke-width="${thin ? 1 : r1(t)}"${thin ? HAIR_ATTRS(x1, y1, x2, y2) : ''}/>`;
    }).join('');
  }
  // [관찰] 한글 draws a hairline (the usual 0.1 / 0.12 mm cell border) as one solid device pixel at any zoom; a true
  // 0.12 mm line is 0.45 px at 100% and shows as pale gray (the preview image 한글 stores has black 1 px lines).
  // A thin dotted or dashed line too: the preview shows black 1 px dots where the true width would be a gray haze.
  const hair = w < HAIRLINE;
  return `<line x1="${r1(x1)}" y1="${r1(y1)}" x2="${r1(x2)}" y2="${r1(y2)}" stroke="${color}" stroke-width="${hair ? 1 : r1(w)}"${hair ? HAIR_ATTRS(x1, y1, x2, y2) : ''}${dash(side.type, hair ? 1 : w)}/>`;
}

// Paint for a fill {color, gradient, image}: returns a fill attribute value
// (adding a gradient to ctx.defs) or null.
function paint(fill, ctx) {
  if (!fill) return null;
  const g = fill.gradient;
  if (g && g.colors?.length) {
    const id = `${ctx.prefix}g${ctx.n++}`;
    const stops = g.colors.map((c, k) => `<stop offset="${g.colors.length > 1 ? k / (g.colors.length - 1) : 0}" stop-color="${c}"/>`).join('');
    if (g.type === 'RADIAL' || g.type === 'CONICAL' || g.type === 'SQUARE') {
      ctx.defs += `<radialGradient id="${id}" cx="${(g.cx ?? 50) / 100}" cy="${(g.cy ?? 50) / 100}" r="0.75">${stops}</radialGradient>`;
    } else {
      const a = ((g.angle || 0) + 90) * Math.PI / 180;
      const dx = Math.cos(a) / 2;
      const dy = Math.sin(a) / 2;
      ctx.defs += `<linearGradient id="${id}" x1="${r1(0.5 - dx)}" y1="${r1(0.5 - dy)}" x2="${r1(0.5 + dx)}" y2="${r1(0.5 + dy)}">${stops}</linearGradient>`;
    }
    return `url(#${id})`;
  }
  return fill.color || null;
}

// A filled rectangle (cells, page background): colour, gradient or picture.
function fillRect(fill, x, y, w, h, ctx) {
  if (!fill) return '';
  let s = '';
  const p = paint(fill, ctx);
  if (p) s += `<rect x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(h)}" fill="${p}"/>`;
  if (fill.image?.src) s += fillImage(fill.image, x, y, w, h, ctx, esc, r1);
  return s;
}

function renderCell(e, ctx) {
  let s = '';
  const bf = e.bf;
  if (bf) s += fillRect({ color: bf.fill, gradient: bf.gradient, image: bf.image }, e.x, e.y, e.w, e.h, ctx);
  if (!bf) {
    return s + (ctx.view?.transparent ? transparentLine(e) : '');
  }
  const sd = bf.sides || {};
  s += border(sd.top, e.x, e.y, e.x + e.w, e.y);
  s += border(sd.bottom, e.x, e.y + e.h, e.x + e.w, e.y + e.h);
  s += border(sd.left, e.x, e.y, e.x, e.y + e.h);
  s += border(sd.right, e.x + e.w, e.y, e.x + e.w, e.y + e.h);
  if (bf.diag?.slash) s += border(sd.diagonal, e.x, e.y + e.h, e.x + e.w, e.y); // 대각선 /
  if (bf.diag?.backSlash) s += border(sd.diagonal, e.x, e.y, e.x + e.w, e.y + e.h); // 대각선 \
  const none = ['top', 'bottom', 'left', 'right'].every(k => !sd[k] || sd[k].type === 'NONE');
  if (none && ctx.view?.transparent && !e.zoneOnly) s += transparentLine(e); // (a zone adds no 투명 선 of its own)
  return s;
}

// 투명 선: a cell side that has no line is shown thin and dotted on the screen (the page view of 한글 does the same). It
// is drawn only when the caller passes `view.transparent` (the editor does; printing and the page list do not).
function transparentLine(e) {
  return `<rect class="guide" x="${r1(e.x)}" y="${r1(e.y)}" width="${r1(e.w)}" height="${r1(e.h)}" fill="none" stroke="#b4b4b4" stroke-width="8" stroke-dasharray="8 24" pointer-events="none"/>`;
}

// A paragraph border/background box ({x, y, w, h, bf}).
function renderParaBox(e, ctx) {
  const bf = e.bf;
  const sd = bf.sides || {};
  return fillRect({ color: bf.fill, gradient: bf.gradient, image: bf.image }, e.x, e.y, e.w, e.h, ctx) +
    border(sd.top, e.x, e.y, e.x + e.w, e.y) + border(sd.bottom, e.x, e.y + e.h, e.x + e.w, e.y + e.h) +
    border(sd.left, e.x, e.y, e.x, e.y + e.h) + border(sd.right, e.x + e.w, e.y, e.x + e.w, e.y + e.h);
}

// 글자 테두리/배경: one box around each stretch of characters that share a character shape with a border fill.
function renderCharBorders(boxes, ox, baseline, env, ctx) {
  let s = '';
  let k = 0;
  while (k < boxes.length) {
    const b = boxes[k];
    const bf = b.type === 'ch' ? env.bf(env.cs(b.cs).borderFill) : null;
    if (!bf || !visibleBorderFill(bf)) { k += 1; continue; }
    let m = k;
    while (m + 1 < boxes.length && boxes[m + 1].type === 'ch' && boxes[m + 1].cs === b.cs) m += 1;
    const size = env.cs(b.cs).size;
    const x = ox + b.x;
    const w = ox + boxes[m].x + boxes[m].w - x;
    const y = baseline - size * 0.9;
    const h = size * 1.15;
    const sd = bf.sides || {};
    s += fillRect({ color: bf.fill }, x, y, w, h, ctx) + border(sd.top, x, y, x + w, y) + border(sd.bottom, x, y + h, x + w, y + h) +
      border(sd.left, x, y, x, y + h) + border(sd.right, x + w, y, x + w, y + h);
    k = m + 1;
  }
  return s;
}

// An upright character of a vertical line, inside the line's turned group: `x` is where its square starts along the
// line. It is turned back about the middle of the square; 장평 narrows it (`ratio`); dx, dy: offsets on the page.
export function uprightText(ch, x, baseline, size, ratio, attrs, dx = 0, dy = 0) {
  const [ox, oy] = uprightOffset(ch, size);
  const scale = ratio !== 1 ? ` scale(${r1(ratio * 100) / 100} 1)` : '';
  return `<text transform="translate(${r1(x + size / 2 + dy)} ${r1(baseline - size * 0.35 - dx)}) rotate(-90)${scale}" x="${r1(ox / ratio)}" y="${r1(oy)}" text-anchor="middle" ${attrs}>${esc(ch)}</text>`;
}

function renderLine(e, env, page, ctx) {
  const { line, x: ox, y: top } = e;
  const baseline = top + line.ascent;
  let s = '';
  if (line.prefix) {
    const shape = env.cs(line.prefix.cs);
    const px = ox + line.x0 + (line.prefix.dx || 0);
    if (line.prefix.image) {
      // a picture bullet: the image as high as the character, resting on the baseline
      const size = line.prefix.tw;
      s += `<image href="${esc(ctx.binUrl(line.prefix.image))}" x="${r1(px)}" y="${r1(baseline - size * 0.85)}" width="${r1(size)}" height="${r1(size)}" preserveAspectRatio="xMidYMid meet" class="bullet-img"/>`;
    } else if (e.vert && [...line.prefix.text].some(ch => fillsSquare(ch, e.vert.mode))) {
      let at = px;
      for (const ch of shownText(line.prefix.text)) {
        const up = upright(ch, e.vert.mode);
        const lang = langOf(ch.codePointAt(0));
        const attrs = `style="${fontStyle(shape, lang, shape.size)}" ${textFill(shape, lang)}`;
        const glyph = verticalGlyph(ch);
        s += up ? uprightText(glyph, at, baseline, shape.size, 1, attrs) : `<text x="${r1(at)}" y="${r1(baseline)}" ${attrs}>${esc(glyph)}</text>`;
        at += fillsSquare(ch, e.vert.mode) ? shape.size : textWidth(ch, shape);
      }
    } else {
      s += `<text x="${r1(px)}" y="${r1(baseline)}" style="${fontStyle(shape, 0, shape.size)}" ${textFill(shape, 0)}>${esc(shownText(line.prefix.text))}</text>`;
    }
  }
  const boxes = line.boxes;
  s += renderCharBorders(boxes, ox, baseline, env, ctx);
  let k = 0;
  while (k < boxes.length) {
    const b = boxes[k];
    if (b.type === 'label') {
      const shape = env.cs(b.cs);
      let label = b.label;
      if (b.page) label = formatNumber(page?.number || 1, b.item.format);
      const y = b.sup ? baseline - shape.size * 0.35 : baseline;
      s += `<text x="${r1(ox + b.x)}" y="${r1(y)}" style="${fontStyle(shape, 1, b.size)}" ${textFill(shape, 1, b.size)}>${esc(label)}</text>`;
      k += 1;
      continue;
    }
    if (b.type === 'tab' && b.leader && b.leader !== 'NONE') {
      s += tabLeader(b.leader, ox + b.x, ox + b.x + b.w, baseline, b.size, env.cs(b.cs).color);
    }
    if (b.type !== 'ch') {
      k += 1;
      continue;
    }
    // a run: same shape and language
    let m = k;
    const xs = [];
    const runShape = env.cs(b.cs);
    const runFace = runShape.faces[b.lang] || runShape.faces[0] || '';
    const runRatio = (runShape.ratio?.[b.lang] ?? 100) / 100 * glyphScale(runFace, b.lang) * (b.sq || 1);
    let text = '';
    const stands = e.vert ? upright(b.ch, e.vert.mode) : false;
    const glyphs = []; // the characters of a run of upright ones, each drawn in its own square
    while (m < boxes.length && boxes[m].type === 'ch' && boxes[m].cs === b.cs && boxes[m].lang === b.lang && (boxes[m].sq || 1) === (b.sq || 1)
      && (!e.vert || upright(boxes[m].ch, e.vert.mode) === stands)) {
      // a character whose advance is known for a substituted face (fonts.js ksWidth: the KS fonts' cells, 함초롬's own
      // widths): the glyph, drawn at runRatio, sits in the middle of it (an opening quote or bracket against the right
      // side, a closing one against the left), and a wider glyph overhangs it the same way
      const replaced = !!e.vert && isReplaced(boxes[m].ch);
      const ks = boxes[m].ch !== ' ' && !replaced ? ksWidth(runFace, boxes[m].ch) : null;
      let pad = 0;
      if (ks) {
        const cell = ks * b.size * (runShape.ratio?.[b.lang] ?? 100) / 100 * (b.sq || 1);
        const free = cell - width100(runFace, runShape.bold, runShape.italic, shownChar(boxes[m].ch, runFace)) / 100 * b.size * runRatio;
        const side = ksAlign(boxes[m].ch);
        pad = side > 0 ? free : side < 0 ? 0 : free / 2;
      }
      xs.push(ox + boxes[m].x + (stands ? 0 : pad) + (boxes[m].gx || 0));
      const glyph = replaced ? verticalGlyph(boxes[m].ch) : shownChar(boxes[m].ch, runFace);
      if (stands) glyphs.push(glyph);
      text += boxes[m].ch === ' ' || boxes[m].ch === ' ' ? ' ' : boxes[m].ch === '­' ? '' : glyph;
      if (boxes[m].ch === '­') xs.pop();
      m += 1;
    }
    const last = boxes[m - 1];
    const x1 = ox + b.x;
    const x2 = ox + last.x + last.w;
    const shape = env.cs(b.cs);
    const size = b.size;
    let y = baseline;
    if (shape.sup) y -= shape.size * 0.35;
    else if (shape.sub) y += shape.size * 0.15;
    if (shape.shade && shape.shade !== '#FFFFFF') {
      s += `<rect x="${r1(x1)}" y="${r1(baseline - shape.size * 0.85)}" width="${r1(x2 - x1)}" height="${r1(shape.size)}" fill="${shape.shade}"/>`;
    }
    // 글자 위치 (raised/lowered in % of the size) and the paragraph's 세로 정렬
    y -= size * (shape.offset?.[b.lang] ?? 0) / 100;
    y += vAlignShift(e.L?.ps?.vAlign, line.text, size);
    const ratio = (shape.ratio?.[b.lang] ?? 100) / 100 * glyphScale(shape.faces[b.lang] || shape.faces[0] || '', b.lang) * (b.sq || 1);
    const style = fontStyle(shape, b.lang, size);
    s += renderRun({ shape, lang: b.lang, size, text, xs, boxes: boxes.slice(k, m), y, baseline, ratio, style, x1, x2, ox,
      fill: textFill(shape, b.lang, size), upright: stands ? glyphs : null });
    k = m;
  }
  const tracked = line.last ? trackedBreak(e.L.p, env) : null;
  if (ctx.view?.paraMarks || tracked) s += paragraphMarks(e, line, ox, baseline, ctx.view?.paraMarks, tracked);
  if (line.hyphen) {
    const last = [...boxes].reverse().find(b => b.type === 'ch');
    if (last) {
      const shape = env.cs(last.cs);
      s += `<text x="${r1(ox + last.x + last.w)}" y="${r1(baseline)}" style="${fontStyle(shape, last.lang, last.size)}" ${textFill(shape, last.lang, last.size)}>-</text>`;
    }
  }
  return s;
}

// An inserted or deleted paragraph mark in the view that shows changes: {kind: 'i' | 'd', color} or null.
function trackedBreak(p, env) {
  if (env.trackView !== 'all' || !hasMarks(p)) return null;
  const { ins, del } = paraMarkState(p);
  return ins.length || del.length ? displayFor(env.doc, { ins, del }, 'all') : null;
}

// 문단 부호: ↵ at a forced line break and ¶ at the end of a paragraph. Screen only (`view.paraMarks`); they take no room.
// The ¶ of a tracked change is part of the change: it is drawn (struck or underlined) on paper too.
function paragraphMarks(e, line, ox, baseline, all, tracked) {
  let out = '';
  const size = Math.max(line.ascent * 0.8, 300);
  const mark = (x, ch, cls) => `<text class="pmark ${cls}" x="${r1(x)}" y="${r1(baseline)}" font-size="${r1(size)}" fill="#4a78d0" pointer-events="none" style="font-family:${esc(fontStack(''))}">${ch}</text>`;
  const boxes = line.boxes;
  if (all) for (const b of boxes) if (b.type === 'br') out += mark(ox + b.x, '↵', 'br');
  if (line.last) {
    const last = boxes[boxes.length - 1];
    const x = last ? (last.type === 'br' ? last.x + size * 0.9 : last.x + last.w) : (line.x0 ?? 0);
    if (tracked) {
      out += `<text class="pmark para trk" x="${r1(ox + x + size * 0.1)}" y="${r1(baseline)}" font-size="${r1(size)}" fill="${tracked.color}" text-decoration="${tracked.kind === 'd' ? 'line-through' : 'underline'}" pointer-events="none" style="font-family:${esc(fontStack(''))}">¶</text>`;
    } else out += mark(ox + x + size * 0.1, '¶', 'para');
  }
  return out;
}

const STROKE_DASH = { DOT: '6 3', DASH: '1 2', DASH_DOT: '6 2 1 2', DASH_DOT_DOT: '6 2 1 2 1 2', LONG_DASH: '10 4', CIRCLE: '1 2' };

// A drawing object: geometry mapped into the object box by its matrices,
// computed here so that zero-size lines still show. A shape with a shadow is drawn twice (the shadow first).
function renderShape(e, ctx) {
  const out = [];
  const draw = (sh, parent, ov = null) => {
    if (!ov && sh.shadow) draw(sh, parent, shadowOverride(sh.shadow));
    const x = e.x + (ov?.dx || 0);
    const y = e.y + (ov?.dy || 0);
    const sink = ov ? [] : out;
    const m = matMul(parent, sh.m || [1, 0, 0, 0, 1, 0]);
    const T = (px, py) => {
      const [qx, qy] = matApply(m, px, py);
      return [x + qx, y + qy];
    };
    const P = (px, py) => {
      const [qx, qy] = T(px, py);
      return `${r1(qx)},${r1(qy)}`;
    };
    const line = sh.line;
    const lineColor = ov ? ov.color : line?.color;
    const sw = line ? Math.max(line.width || 0, 10) : 10;
    // a hairline outline is one device pixel and its dashes are pixel sized, as for borders (see `border`)
    const hairShape = line && sw < HAIRLINE;
    // (with non-scaling-stroke the dash lengths are screen pixels too)
    const dashUnit = hairShape ? 1 : Math.max(line?.width || 0, 20);
    const stroke = line
      ? `stroke="${lineColor}" stroke-width="${hairShape ? 1 : r1(sw)}"${hairShape ? ' vector-effect="non-scaling-stroke"' : ''}${STROKE_DASH[line.style] ? ` stroke-dasharray="${STROKE_DASH[line.style].split(' ').map(v => r1(v * dashUnit)).join(' ')}"` : ''}`
      : 'stroke="none"';
    const fill = ov ? (sh.fill ? ov.color : 'none') : (paint(sh.fill, ctx) || 'none');
    const axis = Math.abs(m[1]) < 1e-9 && Math.abs(m[3]) < 1e-9;
    const [w0, h0] = sh.orig || [e.w, e.h];
    switch (sh.type) {
      case 'rect': {
        const b = sh.box || [0, 0, w0, h0];
        if (axis) {
          const [ax, ay] = matApply(m, b[0], b[1]);
          const [bx, by] = matApply(m, b[2], b[3]);
          const rx = Math.min(Math.abs(bx - ax), Math.abs(by - ay)) * (sh.radius || 0) / 200;
          if (!ov && sh.fill?.image?.src) sink.push(fillRect({ image: sh.fill.image }, x + Math.min(ax, bx), y + Math.min(ay, by), Math.abs(bx - ax), Math.abs(by - ay), ctx));
          sink.push(`<rect x="${r1(x + Math.min(ax, bx))}" y="${r1(y + Math.min(ay, by))}" width="${r1(Math.abs(bx - ax))}" height="${r1(Math.abs(by - ay))}"${rx ? ` rx="${r1(rx)}"` : ''} fill="${fill}" ${stroke}/>`);
        } else {
          sink.push(`<polygon points="${[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]].map(([px, py]) => P(px, py)).join(' ')}" fill="${fill}" ${stroke}/>`);
        }
        break;
      }
      case 'arc': {
        if (sh.arc) {
          const { d } = arcPath(sh, T);
          sink.push(`<path d="${d}" fill="${(sh.arcType || 'NORMAL') === 'NORMAL' ? 'none' : fill}" ${stroke}/>`);
          if (line && (sh.arcType || 'NORMAL') === 'NORMAL') sink.push(endsSvg(arcPoints(sh).map(([px, py]) => T(px, py)), line, sw, lineColor));
          break;
        }
      }
      // falls through: an arc without its axis points is drawn as the whole ellipse
      case 'ellipse': {
        const [cx, cy, rx, ry] = sh.ellipse || [w0 / 2, h0 / 2, w0 / 2, h0 / 2];
        if (axis) {
          const [qx, qy] = matApply(m, cx, cy);
          sink.push(`<ellipse cx="${r1(x + qx)}" cy="${r1(y + qy)}" rx="${r1(Math.abs(rx * m[0]))}" ry="${r1(Math.abs(ry * m[4]))}" fill="${fill}" ${stroke}/>`);
        } else {
          const pts = [];
          for (let k = 0; k < 48; k++) {
            const t = (k / 48) * 2 * Math.PI;
            pts.push(P(cx + rx * Math.cos(t), cy + ry * Math.sin(t)));
          }
          sink.push(`<polygon points="${pts.join(' ')}" fill="${fill}" ${stroke}/>`);
        }
        break;
      }
      case 'curve': {
        const pts = (sh.points || []).map(([px, py]) => T(px, py));
        if (pts.length < 2) break;
        sink.push(`<path d="${curvePath(pts, sh.segs)}" fill="none" ${stroke}/>`);
        if (line) sink.push(endsSvg(pts, line, sw, lineColor));
        break;
      }
      case 'connectLine': {
        const [p0, p1] = sh.points || [[0, 0], [w0, h0]];
        sink.push(connectorSvg(sh, T(p0[0], p0[1]), T(p1[0], p1[1]), T, stroke, lineColor || '#000000', sw));
        break;
      }
      case 'textart': {
        const color = ov ? ov.color : (sh.fill?.color || '#000000');
        sink.push(textArtSvg(sh, matMul([1, 0, x, 0, 1, y], m), ctx, `fill="${color}"`, stroke));
        break;
      }
      case 'line': case 'polygon': {
        const at = (sh.points || [[0, 0], [w0, h0]]).map(([px, py]) => T(px, py));
        const path = list => list.map(([qx, qy]) => `${r1(qx)},${r1(qy)}`).join(' ');
        if (sh.closed) sink.push(`<polygon points="${path(at)}" fill="${fill}" ${stroke}/>`);
        else sink.push(`<polyline points="${path(trimEnds(at, line, sw))}" fill="none" ${stroke}/>`);
        if (line && !sh.closed) sink.push(endsSvg(at, line, sw, lineColor));
        break;
      }
      case 'container':
        for (const ch of sh.children || []) draw(ch, m, ov);
        break;
      case 'pic': {
        if (!sh.src || ov) break;
        // drawn in its own coordinates through its matrix (a turned or flipped one too), cropped like a picture
        const c = sh.crop;
        const dim = sh.imgDim;
        const href = esc(ctx.binUrl(sh.src));
        let image = `<image href="${href}" x="0" y="0" width="${w0}" height="${h0}" preserveAspectRatio="none"/>`;
        if (c && dim && c[2] > c[0] && c[3] > c[1] && (c[0] > 0 || c[1] > 0 || c[2] < dim[0] || c[3] < dim[1])) {
          const id = `${ctx.prefix}crop${ctx.n++}`;
          const kx = w0 / (c[2] - c[0]);
          const ky = h0 / (c[3] - c[1]);
          ctx.defs += `<clipPath id="${id}"><rect x="0" y="0" width="${w0}" height="${h0}"/></clipPath>`;
          image = `<g clip-path="url(#${id})"><image href="${href}" x="${r1(-c[0] * kx)}" y="${r1(-c[1] * ky)}" width="${r1(dim[0] * kx)}" height="${r1(dim[1] * ky)}" preserveAspectRatio="none"/></g>`;
        }
        sink.push(`<g transform="translate(${r1(x)} ${r1(y)}) matrix(${m[0]} ${m[3]} ${m[1]} ${m[4]} ${m[2]} ${m[5]})">${image}</g>`);
        break;
      }
      default: {
        if (ov) break;
        const [ax, ay] = matApply(m, 0, 0);
        const [bx, by] = matApply(m, w0, h0);
        sink.push(`<rect x="${r1(x + Math.min(ax, bx))}" y="${r1(y + Math.min(ay, by))}" width="${r1(Math.abs(bx - ax))}" height="${r1(Math.abs(by - ay))}" fill="none" stroke="#9a9a9a" stroke-width="12" stroke-dasharray="60 40"/>`);
      }
    }
    if (ov && sink.length && sh.type !== 'container') out.push(`<g opacity="${r1(ov.opacity * 100) / 100}">${sink.join('')}</g>`);
    else if (ov) out.push(...sink);
  };
  // a text box grown to fit its text (js/layout.js shapeLayout) is stretched downwards as a whole, a turned or round
  // one too [관찰: 한글 뷰어]
  if (e.item?.shape) draw(e.item.shape, [1, 0, 0, 0, e.grow || 1, 0]);
  return out.join('');
}

// A picture: cropped to item.crop (a rectangle of the original image, item.imgDim) and, when turned or flipped,
// drawn in its own coordinates (item.orig) through the matrix item.m into the bounding box.
function renderPicture(e, binUrl, ctx) {
  const it = e.item;
  const src = it?.src;
  const turned = (it?.angle || it?.flipH || it?.flipV) && it.m && it.orig && it.orig[0] && it.orig[1];
  const [x, y, w, h] = turned ? [0, 0, it.orig[0], it.orig[1]] : [e.x, e.y, e.w, e.h];
  let s;
  if (!src) {
    s = `<rect x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(h)}" fill="#f4f4f4" stroke="#999" stroke-width="10"/>`;
  } else {
    const dim = it.imgDim;
    const c = it.crop;
    const cropped = dim && c && c.length === 4 && (c[0] > 0 || c[1] > 0 || c[2] < dim[0] || c[3] < dim[1]) && c[2] > c[0] && c[3] > c[1];
    const href = esc(binUrl(src));
    if (cropped) {
      // the cropped part of the image stretched over the box (a clip path: nested <svg> would take the page CSS)
      const id = `${ctx.prefix}crop${ctx.n++}`;
      const kx = w / (c[2] - c[0]);
      const ky = h / (c[3] - c[1]);
      ctx.defs += `<clipPath id="${id}"><rect x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(h)}"/></clipPath>`;
      s = `<g clip-path="url(#${id})"><image href="${href}" x="${r1(x - c[0] * kx)}" y="${r1(y - c[1] * ky)}" width="${r1(dim[0] * kx)}" height="${r1(dim[1] * ky)}" preserveAspectRatio="none"/></g>`;
    } else {
      s = `<image href="${href}" x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(h)}" preserveAspectRatio="none"/>`;
    }
    s = decoratePicture(s, it, [x, y, w, h], ctx);
  }
  if (!turned) return s;
  const m = it.m;
  return `<g transform="translate(${r1(e.x)} ${r1(e.y)}) matrix(${m[0]} ${m[3]} ${m[1]} ${m[4]} ${m[2]} ${m[5]})">${s}</g>`;
}

function renderPageBorder(e, ctx) {
  const bf = e.bf;
  let s = fillRect({ color: bf.fill, gradient: bf.gradient, image: bf.image }, e.fill.x, e.fill.y, e.fill.w, e.fill.h, ctx);
  const b = e.border;
  const sd = bf.sides || {};
  s += border(sd.top, b.x, b.y, b.x + b.w, b.y);
  s += border(sd.bottom, b.x, b.y + b.h, b.x + b.w, b.y + b.h);
  s += border(sd.left, b.x, b.y, b.x, b.y + b.h);
  s += border(sd.right, b.x + b.w, b.y, b.x + b.w, b.y + b.h);
  return s;
}

export function renderPage(page, env, { binUrl, skip = null, view = null }) {
  const ctx = { defs: '', n: 0, prefix: `p${page.index}_`, binUrl, view };
  let s = `<rect class="paper" x="0" y="0" width="${page.width}" height="${page.height}" fill="#fff"/>`;
  let dimmed = false;
  for (const e of flatten(page, env)) {
    if (skip && skip(e)) continue;
    switch (e.k) {
      case 'dimStart': s += '<g class="dim" opacity="0.35">'; dimmed = true; break;
      case 'pageBorder': s += renderPageBorder(e, ctx); break;
      case 'cell': s += renderCell(e, ctx); break;
      case 'zone': s += renderCell({ ...e, zoneOnly: true }, ctx); break;
      case 'shape': s += renderShape(e, ctx); break;
      case 'pbox': s += e.vert ? `<g transform="${turnMatrix(e.vert)}">${renderParaBox(e, ctx)}</g>` : renderParaBox(e, ctx); break;
      case 'line': s += e.vert ? `<g class="vline" transform="${turnMatrix(e.vert)}">${renderLine(localEntry(e), env, page, ctx)}</g>` : renderLine(e, env, page, ctx); break;
      case 'picture': s += (e.item?.kind === 'ole' && (renderVideoEntry(e, ctx) || renderOleEntry(e, ctx))) || renderPicture(e, binUrl, ctx); break;
      case 'object': {
        if (e.item?.kind === 'form' && e.item.form) {
          s += renderForm(e, env);
          break;
        }
        if (e.item?.kind === 'equation' && e.item.eq) {
          s += renderEquation(e);
          break;
        }
        if (e.tx && (e.item?.kind === 'dutmal' || e.item?.kind === 'compose')) {
          s += renderTextObj(e, env, { esc, r1, fontStyle, textFill });
          break;
        }
        const label = OBJECT_LABEL[e.item?.kind] || '개체';
        s += `<g class="object"><rect x="${r1(e.x)}" y="${r1(e.y)}" width="${r1(e.w)}" height="${r1(e.h)}" fill="#fafafa" stroke="#9a9a9a" stroke-width="12" stroke-dasharray="60 40"/>` +
          `<text x="${r1(e.x + e.w / 2)}" y="${r1(e.y + e.h / 2 + 300)}" text-anchor="middle" style="font-family:${esc(fontStack(''))};font-size:900px" fill="#888">${label}</text></g>`;
        break;
      }
      case 'trk': // an object inside a tracked change (문서 비교): a frame in the colour of the change, dashed for a deletion
        s += `<rect class="trk" x="${r1(e.x)}" y="${r1(e.y)}" width="${r1(e.w)}" height="${r1(e.h)}" fill="none" stroke="${e.color}" stroke-width="22"${e.kind === 'd' ? ' stroke-dasharray="120 70"' : ''} pointer-events="none"/>`;
        break;
      case 'text': {
        // (the page number) [관찰] 한글 leaves 0.5 em for each space of "- 1 -" (a preview's dash-digit gaps are
        // 0.5-0.66 em with the dashes' side bearings), so a space is a 0.5 em move instead of the substitute's glyph
        const shape = env.cs(e.cs);
        const em = shape.size * 0.5;
        const body = e.text.split(' ').map((part, k) => k ? `<tspan dx="${r1(em)}">${esc(part)}</tspan>` : esc(part)).join('');
        const text = `<text x="${r1(e.x)}" y="${r1(e.y)}" text-anchor="${e.anchor}" style="${fontStyle(shape, 1, shape.size)}" ${textFill(shape, 1)}>${body}</text>`;
        s += e.vert ? `<g transform="${turnMatrix(e.vert)}">${text}</g>` : text; // (세로쓰기: line numbers, a turned page number)
        break;
      }
      case 'colsep': case 'rule': {
        const line = e.k === 'colsep' ? e.xs.map(x => border(e.line, x, e.y0, x, e.y1)).join('')
          : e.line ? border(e.line, e.x, e.y, e.x + e.w, e.y)
            : `<line x1="${r1(e.x)}" y1="${r1(e.y)}" x2="${r1(e.x + e.w)}" y2="${r1(e.y)}" stroke="#000" stroke-width="34"/>`;
        s += e.vert ? `<g transform="${turnMatrix(e.vert)}">${line}</g>` : line; // a page of 세로쓰기
        break;
      }
      default: break;
    }
  }
  if (dimmed) s += '</g>';
  return ctx.defs ? `<defs>${ctx.defs}</defs>${s}` : s;
}

// Corner marks of the text area (like 한글's 쪽 윤곽 guides).
export function renderGuides(page) {
  const b = page.g.body;
  const L = 600;
  const corner = (x, y, dx, dy) => `<path d="M${r1(x + dx * L)} ${r1(y)}H${r1(x)}V${r1(y + dy * L)}" fill="none" stroke="#b8b8b8" stroke-width="10"/>`;
  return corner(b.x, b.y, -1, -1) + corner(b.x + b.w, b.y, 1, -1) + corner(b.x, b.y + b.h, -1, 1) + corner(b.x + b.w, b.y + b.h, 1, 1);
}
