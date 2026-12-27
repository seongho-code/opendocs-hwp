// Drawing round 3, the drawing part: shape shadows, arcs, smooth curves, connect lines and text art (글맵시) as
// SVG, used by render.js. Geometry comes in the shape's own coordinates and goes through `T` (own -> page).
// The shadow kinds, the arc parametrisation, the curve smoothing and the text art presets are approximations of
// what 한글 draws ([추정], see docs/editor-notes.md).

import { matMul } from './layout.js';
import { endsSvg, trimEnds } from './lineends.js';

const r1 = v => Math.round(v * 10) / 10;
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = s => String(s).replace(/[&<>"']/g, c => ESC[c]);

export const SHADOW_KINDS = [
  ['NONE', '없음'],
  ['PARELLEL_RIGHTBOTTOM', '오른쪽 아래'], ['PARELLEL_RIGHTTOP', '오른쪽 위'],
  ['PARELLEL_LEFTBOTTOM', '왼쪽 아래'], ['PARELLEL_LEFTTOP', '왼쪽 위'],
  ['SHEAR_RIGHTBOTTOM', '비스듬히 오른쪽 아래'], ['SHEAR_RIGHTTOP', '비스듬히 오른쪽 위'],
  ['SHEAR_LEFTBOTTOM', '비스듬히 왼쪽 아래'], ['SHEAR_LEFTTOP', '비스듬히 왼쪽 위'],
];

// How a shadow is drawn: the shape again, moved by the offsets (direction by the kind), in the shadow colour.
export function shadowOverride(sh) {
  const t = sh.type || 'NONE';
  const sx = t.endsWith('LEFTTOP') || t.endsWith('LEFTBOTTOM') ? -1 : 1;
  const sy = t.endsWith('LEFTTOP') || t.endsWith('RIGHTTOP') ? -1 : 1;
  return { dx: sx * Math.abs(sh.offsetX || 0), dy: sy * Math.abs(sh.offsetY || 0), color: sh.color || '#B2B2B2',
    opacity: 1 - Math.min(Math.max(sh.alpha || 0, 0), 100) / 100 };
}

// Points of an arc (a quarter of the ellipse through the two axis end points, from the first to the second axis):
// c + r1 cos t + r2 sin t for t in [0, pi/2], in own coordinates.
export function arcPoints(sh, steps = 20) {
  const [cx, cy, ax, ay, bx, by] = sh.arc;
  const out = [];
  for (let k = 0; k <= steps; k++) {
    const t = (k / steps) * Math.PI / 2;
    out.push([cx + (ax - cx) * Math.cos(t) + (bx - cx) * Math.sin(t), cy + (ay - cy) * Math.cos(t) + (by - cy) * Math.sin(t)]);
  }
  return out;
}

// SVG path data of an arc shape: NORMAL is open, PIE goes through the centre, CHORD closes with the chord.
export function arcPath(sh, T) {
  const pts = arcPoints(sh).map(([x, y]) => T(x, y));
  let d = `M${pts.map(p => `${r1(p[0])} ${r1(p[1])}`).join('L')}`;
  const type = sh.arcType || 'NORMAL';
  if (type === 'PIE') {
    const c = T(sh.arc[0], sh.arc[1]);
    d += `L${r1(c[0])} ${r1(c[1])}Z`;
  } else if (type === 'CHORD') d += 'Z';
  return { d, closed: type !== 'NORMAL' };
}

// Path data through points: segment k (points k -> k+1) is smooth (Catmull-Rom as a cubic) when segs[k] is 1, else straight.
export function curvePath(pts, segs, closed = false) {
  if (!pts.length) return '';
  const p = k => pts[Math.min(Math.max(k, 0), pts.length - 1)];
  let d = `M${r1(pts[0][0])} ${r1(pts[0][1])}`;
  for (let k = 0; k + 1 < pts.length; k++) {
    const a = pts[k];
    const b = pts[k + 1];
    if (segs && segs[k] === 0) {
      d += `L${r1(b[0])} ${r1(b[1])}`;
      continue;
    }
    const p0 = p(k - 1);
    const p3 = p(k + 2);
    const c1 = [a[0] + (b[0] - p0[0]) / 6, a[1] + (b[1] - p0[1]) / 6];
    const c2 = [b[0] - (p3[0] - a[0]) / 6, b[1] - (p3[1] - a[1]) / 6];
    d += `C${r1(c1[0])} ${r1(c1[1])} ${r1(c2[0])} ${r1(c2[1])} ${r1(b[0])} ${r1(b[1])}`;
  }
  return closed ? `${d}Z` : d;
}

const HORIZONTAL = idx => idx === 1 || idx === 3; // connection points: 0 top, 1 left, 2 bottom, 3 right

// A connect line from A to B (page coordinates): SVG for the line (straight, elbow or curved) and the heads of its ends.
export function connectorSvg(sh, A, B, T, stroke, color, width) {
  const kind = sh.connType || 'STRAIGHT_NOARROW';
  const [dx, dy] = [B[0] - A[0], B[1] - A[1]];
  const horiz = sh.start ? HORIZONTAL(sh.start.idx) : Math.abs(dx) >= Math.abs(dy);
  const horizEnd = sh.end ? HORIZONTAL(sh.end.idx) : horiz;
  let route = [A, B];
  let d = null;
  if (kind.startsWith('STROKE')) {
    if (sh.ctrl?.length) route = [A, ...sh.ctrl.map(c => T(c[0], c[1])), B];
    else if (horiz && horizEnd) route = [A, [(A[0] + B[0]) / 2, A[1]], [(A[0] + B[0]) / 2, B[1]], B];
    else if (!horiz && !horizEnd) route = [A, [A[0], (A[1] + B[1]) / 2], [B[0], (A[1] + B[1]) / 2], B];
    else route = horiz ? [A, [B[0], A[1]], B] : [A, [A[0], B[1]], B];
  } else if (kind.startsWith('ARC')) {
    // quarter ellipses, as 한글 draws them [관찰: 한글 뷰어]: two that meet upright in the middle, or one round the corner
    // when the ends leave in different directions [추정]
    const K = 0.5523;
    const quarter = (p, q, flat) => (flat
      ? `C${r1(p[0] + K * (q[0] - p[0]))} ${r1(p[1])} ${r1(q[0])} ${r1(q[1] - K * (q[1] - p[1]))} ${r1(q[0])} ${r1(q[1])}`
      : `C${r1(p[0])} ${r1(p[1] + K * (q[1] - p[1]))} ${r1(q[0] - K * (q[0] - p[0]))} ${r1(q[1])} ${r1(q[0])} ${r1(q[1])}`);
    const [mx, my] = [(A[0] + B[0]) / 2, (A[1] + B[1]) / 2];
    d = `M${r1(A[0])} ${r1(A[1])}`;
    if (horiz === horizEnd) {
      d += quarter(A, [mx, my], horiz) + quarter([mx, my], B, !horiz);
      route = horiz ? [A, [mx, A[1]], [mx, B[1]], B] : [A, [A[0], my], [B[0], my], B];
    } else {
      d += quarter(A, B, horiz);
      route = horiz ? [A, [B[0], A[1]], B] : [A, [A[0], B[1]], B];
    }
  }
  const drawn = trimEnds(route, sh.line, width);
  const s = d ? `<path d="${d}" fill="none" ${stroke}/>` : `<polyline points="${drawn.map(p => `${r1(p[0])},${r1(p[1])}`).join(' ')}" fill="none" ${stroke}/>`;
  return s + endsSvg(route, sh.line, width, color);
}

// Text art: the text fitted into the shape's box (own coordinates) by the preset. `m` is own -> page (with the
// page offset in e/f) and `ta` the text art model.
export function textArtSvg(sh, m, ctx, fill, strokeAttr) {
  const ta = sh.textart;
  if (!ta?.text) return '';
  const [w0, h0] = sh.orig || [1, 1];
  const preset = ta.textShape || 'PLAIN';
  const family = `font-family:'${esc(ta.fontName || '함초롬돋움')}',sans-serif;`;
  const weight = `${ta.fontStyle === 'BOLD' || ta.fontStyle === 'BOLD_ITALIC' ? 'font-weight:bold;' : ''}${ta.fontStyle === 'ITALIC' || ta.fontStyle === 'BOLD_ITALIC' ? 'font-style:italic;' : ''}`;
  const anchor = { LEFT: 'start', CENTER: 'middle', RIGHT: 'end', FULL: 'start' }[ta.align] || 'middle';
  const lines = ta.text.split('\n');
  let inner = '';
  let t = m;
  if (preset === 'ARCH_UP' || preset === 'ARCH_DOWN' || preset === 'WAVE') {
    const id = `${ctx.prefix}ta${ctx.n++}`;
    const y = preset === 'ARCH_UP' ? h0 * 0.95 : h0 * 0.05;
    const path = preset === 'ARCH_UP' ? `M0 ${r1(y)}A${r1(w0 / 2)} ${r1(h0 * 0.9)} 0 0 1 ${r1(w0)} ${r1(y)}`
      : preset === 'ARCH_DOWN' ? `M0 ${r1(y)}A${r1(w0 / 2)} ${r1(h0 * 0.9)} 0 0 0 ${r1(w0)} ${r1(y)}`
        : `M0 ${r1(h0 / 2)}C${r1(w0 / 4)} 0 ${r1(w0 / 4)} 0 ${r1(w0 / 2)} ${r1(h0 / 2)}S${r1(3 * w0 / 4)} ${r1(h0)} ${r1(w0)} ${r1(h0 / 2)}`;
    ctx.defs += `<path id="${id}" d="${path}"/>`;
    const size = h0 * (preset === 'WAVE' ? 0.45 : 0.42);
    inner = `<text style="${family}${weight}font-size:${r1(size)}px" ${fill} ${strokeAttr}><textPath href="#${id}" startOffset="${preset === 'WAVE' ? '0' : '50%'}" text-anchor="${preset === 'WAVE' ? 'start' : 'middle'}">${esc(lines.join(' '))}</textPath></text>`;
  } else {
    // PLAIN and the slanted presets: the corners (top left, top right, bottom right, bottom left) map the box
    const p = ta.pts && ta.pts.length === 4 ? ta.pts : [[0, 0], [w0, 0], [w0, h0], [0, h0]];
    const n = [(p[1][0] - p[0][0]) / (w0 || 1), (p[3][0] - p[0][0]) / (h0 || 1), p[0][0], (p[1][1] - p[0][1]) / (w0 || 1), (p[3][1] - p[0][1]) / (h0 || 1), p[0][1]];
    t = matMul(m, n);
    const lh = h0 / lines.length;
    const x = anchor === 'middle' ? w0 / 2 : anchor === 'end' ? w0 : 0;
    inner = lines.map((line, k) => `<text x="${r1(x)}" y="${r1(lh * k + lh * 0.82)}" text-anchor="${anchor}" textLength="${r1(w0)}" lengthAdjust="spacingAndGlyphs" style="${family}${weight}font-size:${r1(lh * 0.88)}px" ${fill} ${strokeAttr}>${esc(line)}</text>`).join('');
  }
  return `<g transform="matrix(${t[0]} ${t[3]} ${t[1]} ${t[4]} ${r1(t[2])} ${r1(t[5])})">${inner}</g>`;
}
