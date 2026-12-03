// Picture adjustments (밝기, 대비, 효과, 투명도) and picture effects (그림자, 반사, 네온, 부드러운 가장자리) as SVG, and
// the picture fill of backgrounds (쪽 배경 그림, 워터마크). The numbers are the model's (app/picfx.py): HWPUNIT for the
// radii and distances, degrees for directions, fractions of 1 for `alpha`-like fields of the effects. `alpha` of
// the picture itself is a percentage. The look is an approximation of 한글's [추정], the values are kept exactly.

export const EFFECT_NAMES = [['REAL_PIC', '원래 그림'], ['GRAY_SCALE', '회색조'], ['BLACK_WHITE', '흑백'], ['PATTERN8x8', '8x8 패턴']];
export const WATERMARK = { bright: 70, contrast: -70 }; // the 워터마크 효과 preset [추정]
export const FX_KINDS = ['shadow', 'glow', 'softEdge', 'reflection'];

const r2 = v => Math.round(v * 100) / 100;
const num = v => (Number.isFinite(v) ? v : 0);

export function isWatermark(a) {
  return (a?.effect || 'REAL_PIC') === 'REAL_PIC' && a?.bright === WATERMARK.bright && a?.contrast === WATERMARK.contrast;
}

// New defaults of the effects, as 한글 starts them (미리 정한 값, the first preset of each).
export const FX_DEFAULTS = {
  shadow: () => ({ style: 'OUTSIDE', alpha: 0.5, radius: 600, direction: 45, distance: 600, align: 'CENTER', skew: [0, 0], scale: [1, 1], rot: 0,
    color: { rgb: [0, 0, 0], mods: [] } }),
  glow: () => ({ alpha: 0.5, radius: 500, color: { rgb: [233, 174, 43], mods: [] } }),
  softEdge: () => ({ radius: 300 }),
  reflection: () => ({ align: 'BOTTOM_LEFT', radius: 50, direction: 90, distance: 0, skew: [0, 0], scale: [1, -1], rot: 0,
    alphaStart: 0.5, alphaEnd: 0.997, posStart: 0, posEnd: 0.35, fade: 90 }),
};

const hex = rgb => `#${(rgb || [0, 0, 0]).map(v => Math.max(0, Math.min(255, v | 0)).toString(16).padStart(2, '0')).join('')}`;

// The id of a colour filter for {bright, contrast, effect}, or null when they leave the picture as it is.
export function adjustFilter(a, ctx) {
  const bright = a?.bright || 0;
  const contrast = a?.contrast || 0;
  const effect = a?.effect || 'REAL_PIC';
  if (!bright && !contrast && effect === 'REAL_PIC') return null;
  const id = `${ctx.prefix}adj${ctx.n++}`;
  let f = '';
  if (effect !== 'REAL_PIC') f += '<feColorMatrix type="saturate" values="0"/>';
  if (bright || contrast) {
    const k = contrast >= 0 ? 1 + contrast / 50 : 1 + contrast / 100;
    const b = r2(0.5 - 0.5 * k + bright / 200);
    const t = `type="linear" slope="${r2(k)}" intercept="${b}"`;
    f += `<feComponentTransfer><feFuncR ${t}/><feFuncG ${t}/><feFuncB ${t}/></feComponentTransfer>`;
  }
  if (effect === 'BLACK_WHITE' || effect === 'PATTERN8x8') {
    const t = effect === 'BLACK_WHITE' ? 'type="discrete" tableValues="0 1"' : 'type="discrete" tableValues="0 0.33 0.66 1"';
    f += `<feComponentTransfer><feFuncR ${t}/><feFuncG ${t}/><feFuncB ${t}/></feComponentTransfer>`;
  }
  ctx.defs += `<filter id="${id}" x="0" y="0" width="1" height="1" color-interpolation-filters="sRGB" data-adjust="${effect}:${bright}:${contrast}">${f}</filter>`;
  return id;
}

// The picture `body` (markup of the picture's image in the box [x, y, w, h]) with the adjustments and effects of the
// picture item `it`; `body` itself when it has none.
export function decoratePicture(body, it, [x, y, w, h], ctx) {
  const fx = it?.fx || {};
  const adj = adjustFilter(it, ctx);
  const opacity = it?.alpha ? Math.max(0, 1 - it.alpha / 100) : 1;
  const soft = fx.softEdge && fx.softEdge.radius > 0 ? fx.softEdge : null;
  let inner = body;
  if (adj || opacity < 1 || soft) {
    let attrs = '';
    if (adj) attrs += ` filter="url(#${adj})"`;
    if (opacity < 1) attrs += ` opacity="${r2(opacity)}"`;
    if (soft) {
      const id = `${ctx.prefix}soft${ctx.n++}`;
      const r = Math.min(num(soft.radius), Math.min(w, h) / 2 - 1);
      const bl = `${id}b`;
      ctx.defs += `<filter id="${bl}" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="${r2(r / 2)}"/></filter>` +
        `<mask id="${id}" maskUnits="userSpaceOnUse" x="${r2(x - r)}" y="${r2(y - r)}" width="${r2(w + 2 * r)}" height="${r2(h + 2 * r)}" data-soft="${soft.radius}">` +
        `<rect x="${r2(x + r)}" y="${r2(y + r)}" width="${r2(Math.max(w - 2 * r, 1))}" height="${r2(Math.max(h - 2 * r, 1))}" fill="#fff" filter="url(#${bl})"/></mask>`;
      attrs += ` mask="url(#${id})"`;
    }
    inner = `<g class="picfx"${attrs}>${body}</g>`;
  }
  const sh = fx.shadow;
  const gl = fx.glow;
  let out = inner;
  if (sh || gl) {
    const id = `${ctx.prefix}fx${ctx.n++}`;
    let f = '';
    const layers = [];
    if (sh) {
      const rad = (num(sh.direction) * Math.PI) / 180;
      const dx = r2(Math.cos(rad) * num(sh.distance));
      const dy = r2(Math.sin(rad) * num(sh.distance));
      const [sx, sy] = sh.scale || [1, 1];
      f += `<feGaussianBlur in="SourceAlpha" stdDeviation="${r2(num(sh.radius) / 2)}" result="sb"/>` +
        `<feOffset in="sb" dx="${dx}" dy="${dy}" result="so"/>` +
        `<feFlood flood-color="${hex(sh.color?.rgb)}" flood-opacity="${r2(1 - num(sh.alpha))}" result="sc"/>` +
        '<feComposite in="sc" in2="so" operator="in" result="shadow"/>';
      layers.push('shadow');
      void sx; void sy;
    }
    if (gl) {
      f += `<feGaussianBlur in="SourceAlpha" stdDeviation="${r2(num(gl.radius) / 2)}" result="gb"/>` +
        '<feComponentTransfer in="gb" result="gb2"><feFuncA type="linear" slope="2.5"/></feComponentTransfer>' +
        `<feFlood flood-color="${hex(gl.color?.rgb)}" flood-opacity="${r2(1 - num(gl.alpha))}" result="gc"/>` +
        '<feComposite in="gc" in2="gb2" operator="in" result="glow"/>';
      layers.push('glow');
    }
    f += `<feMerge>${layers.map(n => `<feMergeNode in="${n}"/>`).join('')}<feMergeNode in="SourceGraphic"/></feMerge>`;
    const pad = Math.max(num(sh?.radius) + num(sh?.distance), num(gl?.radius)) * 2 + 200;
    ctx.defs += `<filter id="${id}" filterUnits="userSpaceOnUse" x="${r2(x - pad)}" y="${r2(y - pad)}" width="${r2(w + 2 * pad)}" height="${r2(h + 2 * pad)}" color-interpolation-filters="sRGB" data-fx="${[sh && 'shadow', gl && 'glow'].filter(Boolean).join(',')}">${f}</filter>`;
    out = `<g class="picfx-fx" filter="url(#${id})">${inner}</g>`;
  }
  const rf = fx.reflection;
  if (rf) {
    // the picture mirrored under its lower edge, fading out (alpha = transparency, as 한글 stores it)
    const id = `${ctx.prefix}refl${ctx.n++}`;
    const o0 = r2(1 - num(rf.alphaStart));
    const o1 = r2(1 - num(rf.alphaEnd));
    const gid = `${id}g`;
    ctx.defs += `<linearGradient id="${gid}" gradientUnits="userSpaceOnUse" x1="0" y1="${r2(y + h)}" x2="0" y2="${r2(y)}">` +
      `<stop offset="${r2(num(rf.posStart))}" stop-color="#fff" stop-opacity="${o0}"/><stop offset="${r2(Math.max(num(rf.posEnd), num(rf.posStart) + 0.001))}" stop-color="#fff" stop-opacity="${o1}"/>` +
      `<stop offset="1" stop-color="#fff" stop-opacity="${o1}"/></linearGradient>` +
      `<mask id="${id}" maskUnits="userSpaceOnUse" x="${r2(x)}" y="${r2(y)}" width="${r2(w)}" height="${r2(h)}" data-reflection="1"><rect x="${r2(x)}" y="${r2(y)}" width="${r2(w)}" height="${r2(h)}" fill="url(#${gid})"/></mask>`;
    const gap = num(rf.distance);
    out = `<g class="picfx-refl" transform="translate(0 ${r2(2 * (y + h) + gap)}) scale(1 -1)" mask="url(#${id})">${inner}</g>${out}`;
  }
  return out === body ? body : `<g class="picfx-all">${out}</g>`;
}

// ---------------------------------------------------------------- picture fills --

const PX = 75; // HWPUNIT per image pixel at 96 dpi

const PLACE = { // mode → [horizontal, vertical] anchor of a picture drawn at its own size
  CENTER: ['c', 'c'], CENTER_TOP: ['c', 't'], CENTER_BOTTOM: ['c', 'b'], LEFT_CENTER: ['l', 'c'], LEFT_TOP: ['l', 't'],
  LEFT_BOTTOM: ['l', 'b'], RIGHT_CENTER: ['r', 'c'], RIGHT_TOP: ['r', 't'], RIGHT_BOTTOM: ['r', 'b'],
};

// A picture fill {src, mode, bright, contrast, effect, dim} of the box x, y, w, h.
export function fillImage(img, x, y, w, h, ctx, esc, r1) {
  const href = esc(ctx.binUrl(img.src));
  const adj = adjustFilter(img, ctx);
  const f = adj ? ` filter="url(#${adj})"` : '';
  const dim = img.dim && img.dim[0] > 0 && img.dim[1] > 0 ? [img.dim[0] * PX, img.dim[1] * PX] : null;
  const mode = img.mode || 'TOTAL';
  if (mode === 'TOTAL' || !dim) {
    const ar = mode === 'TOTAL' ? 'none' : 'xMidYMid meet';
    return `<image href="${href}" class="fillimg" data-mode="${mode}" x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(h)}" preserveAspectRatio="${ar}"${f}/>`;
  }
  if (mode === 'ZOOM') {
    const k = Math.max(w / dim[0], h / dim[1]);
    const id = `${ctx.prefix}fz${ctx.n++}`;
    ctx.defs += `<clipPath id="${id}"><rect x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(h)}"/></clipPath>`;
    return `<g clip-path="url(#${id})"><image href="${href}" class="fillimg" data-mode="ZOOM" x="${r1(x + (w - dim[0] * k) / 2)}" y="${r1(y + (h - dim[1] * k) / 2)}" width="${r1(dim[0] * k)}" height="${r1(dim[1] * k)}" preserveAspectRatio="none"${f}/></g>`;
  }
  if (PLACE[mode]) {
    const [ax, ay] = PLACE[mode];
    const px = ax === 'l' ? x : ax === 'r' ? x + w - dim[0] : x + (w - dim[0]) / 2;
    const py = ay === 't' ? y : ay === 'b' ? y + h - dim[1] : y + (h - dim[1]) / 2;
    const id = `${ctx.prefix}fp${ctx.n++}`;
    ctx.defs += `<clipPath id="${id}"><rect x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(h)}"/></clipPath>`;
    return `<g clip-path="url(#${id})"><image href="${href}" class="fillimg" data-mode="${mode}" x="${r1(px)}" y="${r1(py)}" width="${r1(dim[0])}" height="${r1(dim[1])}" preserveAspectRatio="none"${f}/></g>`;
  }
  // tiles: the whole box (TILE), a strip along the top/bottom (TILE_HORZ_*) or the left/right edge (TILE_VERT_*)
  let [rx, ry, rw, rh] = [x, y, w, h];
  if (mode === 'TILE_HORZ_TOP') rh = Math.min(dim[1], h);
  else if (mode === 'TILE_HORZ_BOTTOM') { rh = Math.min(dim[1], h); ry = y + h - rh; }
  else if (mode === 'TILE_VERT_LEFT') rw = Math.min(dim[0], w);
  else if (mode === 'TILE_VERT_RIGHT') { rw = Math.min(dim[0], w); rx = x + w - rw; }
  const id = `${ctx.prefix}ft${ctx.n++}`;
  ctx.defs += `<pattern id="${id}" patternUnits="userSpaceOnUse" x="${r1(rx)}" y="${r1(ry)}" width="${r1(dim[0])}" height="${r1(dim[1])}">` +
    `<image href="${href}" x="0" y="0" width="${r1(dim[0])}" height="${r1(dim[1])}" preserveAspectRatio="none"${f}/></pattern>`;
  return `<rect class="fillimg" data-mode="${mode}" x="${r1(rx)}" y="${r1(ry)}" width="${r1(rw)}" height="${r1(rh)}" fill="url(#${id})"/>`;
}
