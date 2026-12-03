// Layout and drawing of 덧말 (ruby text) and 글자 겹치기 (compose characters). Both are inline objects whose content is in
// the item (`it.dutmal`, `it.compose`, see app/textobj.py), measured here with the character shape of the item.
//
// Layout returns an object like the other inline objects ({kind, w, h, item}) plus `base` ({a, d}: the heights above
// and below the baseline, so a ruby above the text makes the line taller) and `tx` (what the drawing needs).
// How 한글 sizes the inner characters of a 글자 겹치기 and how wide it draws a 덧말 is not documented: the numbers
// here are this editor's own [추정].

export const FRAME_LABELS = [
  ['CHAR', '글자 겹치기 (테두리 없음)'], ['SHAPE_CIRCLE', '원'], ['SHAPE_REVERSAL_CIRCLE', '반전 원'],
  ['SHAPE_RECTANGLE', '사각형'], ['SHAPE_REVERSAL_RECTANGLE', '반전 사각형'], ['SHAPE_TRIANGLE', '삼각형'],
  ['SHAPE_REVERSAL_TIRANGLE', '반전 삼각형'], ['SHAPE_RHOMBUS', '마름모'], ['SHAPE_REVERSAL_RHOMBUS', '반전 마름모'],
];
export const POS_LABELS = [['TOP', '위'], ['BOTTOM', '아래'], ['CENTER', '가운데']];
export const ALIGN_LABELS = [['CENTER', '가운데'], ['LEFT', '왼쪽'], ['RIGHT', '오른쪽'], ['JUSTIFY', '양쪽'],
  ['DISTRIBUTE', '배분'], ['DISTRIBUTE_SPACE', '나눔 (공백에만 배분)']];
export const DEFAULT_RATIO = 50; // percent; the file may store 0 for "the default"

export const hasTextObj = it => !!it && ((it.kind === 'dutmal' && !!it.dutmal) || (it.kind === 'compose' && !!it.compose));
export const isReversal = frame => frame.includes('REVERSAL');
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

// The size of the characters inside a frame, as a fraction of the text size (the stored step -3 gives 0.7).
export const innerScale = c => clamp(1 + (c.size ?? -3) / 10, 0.4, 1.3);

export function dutmalLayout(it, env, textWidth) {
  const d = it.dutmal;
  const shape = env.cs(it.cs);
  const S = shape.size;
  const rs = S * (d.ratio || DEFAULT_RATIO) / 100;
  const mainW = textWidth(d.main, shape);
  const rubyW = textWidth(d.sub, { ...shape, size: rs });
  const rubyH = rs * 1.05;
  const a = S * 0.85 + (d.pos === 'TOP' ? rubyH : 0);
  const dd = S * 0.15 + (d.pos === 'BOTTOM' ? rubyH : 0);
  const w = Math.max(mainW, rubyW, 1);
  return { kind: 'dutmal', w, h: a + dd, item: it, base: { a, d: dd }, tx: { S, rs, mainW, rubyW, a } };
}

export function composeLayout(it, env, textWidth) {
  const c = it.compose;
  const shape = env.cs(it.cs);
  const S = shape.size;
  const framed = c.frame !== 'CHAR';
  const inner = S * (framed ? innerScale(c) : 1);
  const chars = [...c.text];
  const widths = chars.map(ch => textWidth(ch, { ...shape, size: inner }));
  const total = widths.reduce((n, v) => n + v, 0);
  const text = c.spread ? total : Math.max(...widths, 0);
  const D = S * 1.15;
  const w = framed ? Math.max(D, text + S * 0.25) : Math.max(text, 1);
  const a = framed ? S * 0.95 : S * 0.85;
  const dd = framed ? D - S * 0.95 : S * 0.15;
  return { kind: 'compose', w, h: a + dd, item: it, base: { a, d: dd }, tx: { S, inner, chars, widths, total, framed, D, a } };
}

// SVG of a laid out 덧말 / 글자 겹치기 at e.x, e.y (the top left of its box). `h` = {esc, r1, fontStyle, textFill}.
export function renderTextObj(e, env, h) {
  const it = e.item;
  const shape = env.cs(it.cs);
  const { esc, r1, fontStyle, textFill } = h;
  const tx = e.tx;
  if (it.kind === 'dutmal') {
    const d = it.dutmal;
    const part = (text, size, natural, baseline, cls) => {
      let x = e.x + e.w / 2;
      let anchor = 'middle';
      let extra = '';
      if (d.align === 'LEFT') { x = e.x; anchor = 'start'; }
      else if (d.align === 'RIGHT') { x = e.x + e.w; anchor = 'end'; }
      else if (['JUSTIFY', 'DISTRIBUTE', 'DISTRIBUTE_SPACE'].includes(d.align) && natural < e.w - 1 && [...text].length > 1) {
        x = e.x;
        anchor = 'start';
        extra = ` textLength="${r1(e.w)}" lengthAdjust="spacing"`;
      }
      return `<text class="${cls}" x="${r1(x)}" y="${r1(baseline)}" text-anchor="${anchor}"${extra} ` +
        `style="${fontStyle(shape, 1, size)}" ${textFill(shape, 1, size)}>${esc(text)}</text>`;
    };
    const top = e.y;
    const mainBase = top + tx.a;
    let rubyBase;
    if (d.pos === 'TOP') rubyBase = top + tx.rs * 0.88;
    else if (d.pos === 'BOTTOM') rubyBase = mainBase + tx.S * 0.15 + tx.rs * 0.9;
    else rubyBase = mainBase - tx.S * 0.35 + tx.rs * 0.35;
    return `<g class="dutmal">${part(d.main, tx.S, tx.mainW, mainBase, 'main')}${part(d.sub, tx.rs, tx.rubyW, rubyBase, 'ruby')}</g>`;
  }
  const c = it.compose;
  const rev = isReversal(c.frame);
  const color = shape.color || '#000';
  const cx = e.x + e.w / 2;
  const cy = e.y + (tx.framed ? tx.D / 2 : tx.a - tx.S * 0.32);
  let frame = '';
  if (tx.framed) {
    const style = rev ? `fill="${color}"` : `fill="none" stroke="${color}" stroke-width="${r1(tx.S / 24)}"`;
    const rx = e.w / 2 - tx.S / 48;
    const ry = tx.D / 2 - tx.S / 48;
    const kind = c.frame.replace('SHAPE_', '').replace('REVERSAL_', '');
    if (kind === 'CIRCLE') frame = `<ellipse class="frame" cx="${r1(cx)}" cy="${r1(cy)}" rx="${r1(rx)}" ry="${r1(ry)}" ${style}/>`;
    else if (kind === 'RECTANGLE') frame = `<rect class="frame" x="${r1(cx - rx)}" y="${r1(cy - ry)}" width="${r1(2 * rx)}" height="${r1(2 * ry)}" ${style}/>`;
    else if (kind === 'TRIANGLE' || kind === 'TIRANGLE') {
      frame = `<polygon class="frame" points="${r1(cx)},${r1(cy - ry)} ${r1(cx + rx)},${r1(cy + ry)} ${r1(cx - rx)},${r1(cy + ry)}" ${style}/>`;
    } else frame = `<polygon class="frame" points="${r1(cx)},${r1(cy - ry)} ${r1(cx + rx)},${r1(cy)} ${r1(cx)},${r1(cy + ry)} ${r1(cx - rx)},${r1(cy)}" ${style}/>`;
  }
  const fill = rev ? 'fill="#fff"' : textFill(shape, 1, tx.inner);
  const lower = tx.framed && c.frame.includes('TRI') ? tx.inner * 0.15 : 0; // the text sits low in a triangle
  const base = cy + tx.inner * 0.34 + lower;
  let out = '';
  if (c.spread) {
    let x = cx - tx.total / 2;
    tx.chars.forEach((ch, i) => {
      out += `<text x="${r1(x)}" y="${r1(base)}" text-anchor="start" style="${fontStyle(shape, 1, tx.inner)}" ${fill}>${esc(ch)}</text>`;
      x += tx.widths[i];
    });
  } else {
    for (const ch of tx.chars) {
      out += `<text x="${r1(cx)}" y="${r1(base)}" text-anchor="middle" style="${fontStyle(shape, 1, tx.inner)}" ${fill}>${esc(ch)}</text>`;
    }
  }
  return `<g class="compose">${frame}${out}</g>`;
}
