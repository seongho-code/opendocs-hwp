// Paragraph borders and backgrounds (문단 테두리/배경) in the display list of a page.
//
// A paragraph shape's `borderFill` (with `borderOffset` [left, right, top, bottom] and `borderConnect`) draws a
// box around the lines of the paragraph that are on the page: from the left margin to the right margin
// (widened by the offsets), from the top of its first line to the bottom of its last. A paragraph that
// continues on the next page gets a box on each page. With `borderConnect`, neighbouring paragraphs that
// share the same border settings are drawn as one box. [추정] 한글's exact spacing rule for the box is not
// confirmed: spacing before/after a paragraph stays outside of the box.

// A border fill that draws something (lines on a side or a background).
const visibleCache = new WeakMap(); // (called for every line of every page that is flattened)

export function visibleBorderFill(bf) {
  if (!bf) return false;
  let v = visibleCache.get(bf);
  if (v === undefined) {
    v = !!(bf.fill || bf.gradient || bf.image) ||
      ['left', 'right', 'top', 'bottom'].some(k => bf.sides?.[k] && bf.sides[k].type !== 'NONE');
    visibleCache.set(bf, v);
  }
  return v;
}

const same = (a, b) => a === b || (a.length === b.length && a.every((v, i) => v === b[i]));

// `out`: the page's display list. Returns it with {k:'pbox', x, y, w, h, bf} entries inserted before the
// first text line of each boxed paragraph (so cell backgrounds stay below, text above).
export function addParaBoxes(out, env) {
  let any = false;
  for (const e of out) {
    if (e.k === 'line' && visibleBorderFill(env.bf(e.L.ps?.borderFill))) { any = true; break; }
  }
  if (!any) return out;
  const groups = new Map();
  const order = [];
  out.forEach((e, index) => {
    if (e.k !== 'line') return;
    const ps = e.L.ps;
    if (!ps || !visibleBorderFill(env.bf(ps.borderFill))) return;
    // (a vertical line: the box is worked out in the list's logical frame and turned when drawn)
    const at = e.vert || e;
    const key = `${e.list}|${e.pi}|${e.cx0}|${e.cser}`;
    let g = groups.get(key);
    if (!g) {
      g = { key, index, e, at, ps, y0: Infinity, y1: -Infinity, list: e.list, pi: e.pi };
      groups.set(key, g);
      order.push(g);
    }
    g.y0 = Math.min(g.y0, at.y);
    g.y1 = Math.max(g.y1, at.y + (e.line?.height ?? 0));
    g.index = Math.min(g.index, index);
  });
  // connect neighbours (same list, consecutive paragraphs, equal border settings)
  const boxes = [];
  for (const g of order) {
    const prev = boxes[boxes.length - 1];
    const off = g.ps.borderOffset || [0, 0, 0, 0];
    if (prev && g.ps.borderConnect && prev.ps.borderConnect && prev.list === g.list && prev.lastPi + 1 === g.pi
      && prev.ps.borderFill === g.ps.borderFill && same(prev.off, off) && prev.cx0 === g.at.cx0 && prev.x === g.at.x) {
      prev.y1 = g.y1;
      prev.lastPi = g.pi;
      prev.index = Math.min(prev.index, g.index);
      continue;
    }
    boxes.push({ ps: g.ps, list: g.list, lastPi: g.pi, off, cx0: g.at.cx0, x: g.at.x, vert: g.e.vert, width: g.e.L.width, y0: g.y0, y1: g.y1, index: g.index });
  }
  const inserts = boxes.map(b => {
    const [ol, or, ot, ob] = b.off;
    const x0 = b.x + (b.ps.left || 0) - ol;
    const x1 = b.x + b.width - (b.ps.right || 0) + or;
    return {
      index: b.index,
      entry: { k: 'pbox', x: x0, y: b.y0 - ot, w: Math.max(x1 - x0, 0), h: Math.max(b.y1 - b.y0 + ot + ob, 0), bf: env.bf(b.ps.borderFill), vert: b.vert },
    };
  }).sort((a, b) => b.index - a.index);
  const flat = out.slice();
  for (const { index, entry } of inserts) flat.splice(index, 0, entry);
  return flat;
}
