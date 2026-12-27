// Character effects of the 글자 모양 확장 tab, drawn as SVG: outline, shadow, emboss/engrave, underline and strikeout
// shapes, emphasis marks and tab leaders. `render.js` calls these for each run of characters that share a shape.
//
// [추정] The look of the effects is read from the names in the format (outline types, shadow offsets in % of the font
// size, line shapes of table 25); 한글's own drawing was not compared pixel by pixel.

import { uprightText } from './render.js';

const r1 = v => Math.round(v * 10) / 10;
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = s => String(s).replace(/[&<>"']/g, c => ESC[c]);

// stroke-dasharray of a dashed line shape for a line of thickness t
function dashArray(shape, t) {
  switch (shape) {
    // [관찰] 한글 HWPX: DASH = 가는 점, DOT = 짧은 파선 (HWP 2 = 파선 = DOT, 3 = 점선 = DASH).
    case 'DOT': return `${r1(t * 4)} ${r1(t * 2)}`;
    case 'LONG_DASH': return `${r1(t * 8)} ${r1(t * 3)}`;
    case 'DASH': return `${r1(t)} ${r1(t * 1.5)}`;
    case 'CIRCLE': return `${r1(t * 0.1)} ${r1(t * 3.2)}`;
    case 'DASH_DOT': return `${r1(t * 4)} ${r1(t * 1.5)} ${r1(t)} ${r1(t * 1.5)}`;
    case 'DASH_DOT_DOT': return `${r1(t * 4)} ${r1(t * 1.5)} ${r1(t)} ${r1(t * 1.5)} ${r1(t)} ${r1(t * 1.5)}`;
    default: return '';
  }
}

function waveLine(x1, x2, y, t, color) {
  const amp = t * 1.2;
  const half = Math.max(t * 2.5, 20);
  let d = `M${r1(x1)} ${r1(y)}`;
  let up = true;
  for (let x = x1; x < x2; x += half) {
    const nx = Math.min(x + half, x2);
    d += ` L${r1(nx)} ${r1(y + (up ? -amp : amp))}`;
    up = !up;
  }
  return `<path d="${d}" fill="none" stroke="${color}" stroke-width="${r1(t * 0.8)}" stroke-linejoin="round"/>`;
}

// A horizontal line of one of the border/line shapes (HWP table 25) from x1 to x2 at y, thickness t.
export function lineShape(shape, x1, x2, y, t, color) {
  if (x2 <= x1) return '';
  const one = (yy, w) => {
    const dash = dashArray(shape, w);
    const round = shape === 'CIRCLE' ? ' stroke-linecap="round"' : '';
    return `<line x1="${r1(x1)}" y1="${r1(yy)}" x2="${r1(x2)}" y2="${r1(yy)}" stroke="${color}" stroke-width="${r1(shape === 'CIRCLE' ? w * 1.4 : w)}"${dash ? ` stroke-dasharray="${dash}"` : ''}${round}/>`;
  };
  switch (shape) {
    case 'DOUBLE_SLIM': return one(y - t, t * 0.7) + one(y + t, t * 0.7);
    case 'SLIM_THICK': return one(y - t * 0.9, t * 0.5) + one(y + t * 0.7, t * 1.4);
    case 'THICK_SLIM': return one(y - t * 0.7, t * 1.4) + one(y + t * 0.9, t * 0.5);
    case 'SLIM_THICK_SLIM': return one(y - t * 1.6, t * 0.5) + one(y, t * 1.3) + one(y + t * 1.6, t * 0.5);
    case 'WAVE': return waveLine(x1, x2, y, t, color);
    case 'DOUBLEWAVE': return waveLine(x1, x2, y - t * 1.4, t, color) + waveLine(x1, x2, y + t * 1.4, t, color);
    case 'THICK_3D': case 'THICK_3D_REVERS': return one(y, t * 2);
    default: return one(y, t);
  }
}

// Leader of a tab: the gap [x1, x2] filled with the line shape at the text baseline.
export function tabLeader(shape, x1, x2, baseline, size, color) {
  if (!shape || shape === 'NONE' || x2 - x1 < 20) return '';
  const t = Math.max(size * 0.035, 12);
  // dotted leaders sit on the baseline like periods, solid ones just under it
  const y = shape === 'SOLID' ? baseline + size * 0.02 : baseline - t;
  return lineShape(shape === 'DASH' ? 'CIRCLE' : shape, x1 + size * 0.1, x2 - size * 0.1, y, shape === 'DASH' ? t * 1.6 : t, color);
}

const OUTLINE_DASH = { DOT: '1 2', DASH: '4 2', DASH_DOT: '4 1.5 1 1.5', DASH_DOT_DOT: '4 1.5 1 1.5 1 1.5' };

// The effects of one run. `o`: {shape, lang, size, text, xs, boxes, y, baseline, ratio, style, fill (attribute text of
// the plain fill), x1, x2}. Returns the SVG of the text (with outline/shadow/emboss copies), underline, strikeout
// and emphasis marks.
export function renderRun(o) {
  const { shape, size, text, xs, y, baseline, ratio, style, x1, x2 } = o;
  // (dx, dy: offsets of the copies of the shadow and relief effects)
  const at = o.upright // 세로쓰기: the characters that stand in the turned line, one by one
    ? (dx, dy, attrs) => o.upright.map((ch, k) => uprightText(ch, xs[k], y, size, ratio, `style="${style}" ${attrs}`, dx, dy)).join('')
    : (dx, dy, attrs) => `<text x="${xs.map(v => r1((v + dx) / ratio)).join(' ')}" y="${r1(y + dy)}"${ratio !== 1 ? ` transform="scale(${ratio} 1)"` : ''} style="${style}" ${attrs}>${esc(text)}</text>`;
  let s = '';
  if (text.trim()) {
    if (shape.shadow && shape.shadow !== 'NONE') {
      const dx = size * (shape.shadowX ?? 10) / 100;
      const dy = size * (shape.shadowY ?? 10) / 100;
      const color = shape.shadowColor || '#b2b2b2';
      if (shape.shadow === 'CONTINUOUS') for (const t of [1, 0.75, 0.5, 0.25]) s += at(dx * t, dy * t, `fill="${color}"`);
      else s += at(dx, dy, `fill="${color}"`);
    }
    const d = size / 28;
    if (shape.emboss) s += at(d, d, 'fill="#8c8c8c"') + at(-d * 0.6, -d * 0.6, 'fill="#ffffff"');
    if (shape.engrave) s += at(-d, -d, 'fill="#8c8c8c"') + at(d * 0.6, d * 0.6, 'fill="#ffffff"');
    if (shape.outline && shape.outline !== 'NONE') {
      const w = shape.outline === 'THICK' ? size / 16 : size / 28;
      const dash = OUTLINE_DASH[shape.outline];
      s += at(0, 0, `fill="#fff" stroke="${shape.color}" stroke-width="${r1(w)}"${dash ? ` stroke-dasharray="${dash.split(' ').map(v => r1(v * w)).join(' ')}"` : ''}`);
    } else {
      s += at(0, 0, o.fill);
    }
  }
  const thick = Math.max(shape.size * 0.05, 15);
  if (shape.underline && shape.underline !== 'NONE') {
    const uy = shape.underline === 'TOP' ? baseline - shape.size * 0.85 : shape.underline === 'CENTER' ? baseline - shape.size * 0.3 : baseline + shape.size * 0.1;
    s += lineShape(shape.underlineShape || 'SOLID', x1, x2, uy + thick / 2, thick, shape.underlineColor || shape.color);
  }
  if (shape.strike) {
    s += lineShape(shape.strikeShape || 'SOLID', x1, x2, baseline - shape.size * 0.3 + thick / 2, thick, shape.strikeColor || shape.color);
  }
  if (shape.symMark && shape.symMark !== 'NONE') s += marks(o);
  return s;
}

// 강조점: one mark above each visible character of the run.
function marks(o) {
  const { shape, size, boxes, y } = o;
  const m = shape.symMark;
  const color = shape.color;
  const r = size * 0.07;
  let s = '';
  for (const b of boxes) {
    if (b.type !== 'ch' || b.ch === ' ' || b.ch === ' ' || b.w <= 0) continue;
    const cx = o.ox + b.x + b.w / 2;
    const top = y - size * 0.92;
    switch (m) {
      case 'DOT_ABOVE': s += `<circle cx="${r1(cx)}" cy="${r1(top - r * 1.4)}" r="${r1(r)}" fill="${color}"/>`; break;
      case 'RING_ABOVE': s += `<circle cx="${r1(cx)}" cy="${r1(top - r * 1.6)}" r="${r1(r * 1.2)}" fill="none" stroke="${color}" stroke-width="${r1(r * 0.4)}"/>`; break;
      case 'CARON': s += `<polyline points="${r1(cx - r * 1.6)},${r1(top - r * 3)} ${r1(cx)},${r1(top - r * 1.2)} ${r1(cx + r * 1.6)},${r1(top - r * 3)}" fill="none" stroke="${color}" stroke-width="${r1(r * 0.5)}"/>`; break;
      case 'TILDE': s += `<path d="M${r1(cx - r * 1.8)} ${r1(top - r * 1.8)} q${r1(r * 0.9)} ${r1(-r * 1.6)} ${r1(r * 1.8)} 0 t${r1(r * 1.8)} 0" fill="none" stroke="${color}" stroke-width="${r1(r * 0.5)}"/>`; break;
      case 'SIDE': s += `<circle cx="${r1(cx + b.w * 0.55)}" cy="${r1(y - size * 0.3)}" r="${r1(r * 0.9)}" fill="${color}"/>`; break;
      case 'COLON':
        s += `<circle cx="${r1(cx)}" cy="${r1(top - r * 3.2)}" r="${r1(r * 0.8)}" fill="${color}"/><circle cx="${r1(cx)}" cy="${r1(top - r * 1.1)}" r="${r1(r * 0.8)}" fill="${color}"/>`;
        break;
      default: break;
    }
  }
  return s;
}

// Vertical shift of a run for the paragraph's 세로 정렬: runs smaller than the line's tallest text align to the top
// of its em box, the middle or the bottom instead of the shared baseline. `line.text` is the tallest font size.
export function vAlignShift(vAlign, lineText, size) {
  const d = (lineText || size) - size;
  if (d <= 0 || !vAlign || vAlign === 'BASELINE') return 0;
  if (vAlign === 'TOP') return -0.85 * d;
  if (vAlign === 'CENTER') return -0.35 * d;
  return 0.15 * d; // BOTTOM
}
