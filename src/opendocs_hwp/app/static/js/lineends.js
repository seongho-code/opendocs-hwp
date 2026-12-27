// Line ends (화살표): `shape.line.head` at the start of an open line and `line.tail` at its end, each
// {style, size, filled} (app/lineends.py). 한글 draws them from the line, not from the connector type; the
// proportions are measured from what it draws [관찰: 한글 뷰어, lines of 0.04 to 2 mm].

const r1 = v => Math.round(v * 10) / 10;

export const END_SIZES = ['SMALL', 'MEDIUM', 'LARGE'].flatMap(a => ['SMALL', 'MEDIUM', 'LARGE'].map(b => `${a}_${b}`));
const KO = { SMALL: '작게', MEDIUM: '보통', LARGE: '크게' };
export const END_SIZE_LABELS = END_SIZES.map(s => [s, `길이 ${KO[s.split('_')[0]]} · 폭 ${KO[s.split('_')[1]]}`]);
// Length and width of a head in line widths (a line thinner than 300 HWPUNIT counts as 300): the outline's middle; the
// outline itself is drawn as thick as the line, with round corners, so a head is one line width bigger all round.
const FACTOR = { SMALL: 2, MEDIUM: 4, LARGE: 6 };
const CENTRED = { SMALL: 2, MEDIUM: 10 / 3, LARGE: 6 }; // diamond, circle and box, which sit on the end of the line
const NOTCH = 0.625; // of the length: how far behind the tip the concave arrow is cut
const NAMES = [['ARROW', '화살', '▷', '▶'], ['SPEAR', '선 화살', '＞', null], ['CONCAVE_ARROW', '오목한 화살', '≻', '➤'],
  ['EMPTY_DIAMOND', '마름모', '◇', '◆'], ['EMPTY_CIRCLE', '원', '○', '●'], ['EMPTY_BOX', '사각', '□', '■']];

// Options of the shape lists: value "STYLE:filled", the glyph is a small preview.
export const END_OPTIONS = [['NORMAL:1', '없음'], ...NAMES.flatMap(([v, name, hollow, solid]) =>
  (solid ? [[`${v}:1`, `${solid} ${name}`], [`${v}:0`, `${hollow} 빈 ${name}`]] : [[`${v}:1`, `${hollow} ${name}`]]))];

export const endValue = end => (end ? `${end.style}:${end.style === 'SPEAR' || end.filled !== false ? 1 : 0}` : 'NORMAL:1');

export function endFrom(value, size) {
  const [style, filled] = value.split(':');
  return style === 'NORMAL' ? null : { style, size, filled: filled === '1' };
}

// `line` with the ends `head` / `tail` (null: none).
export function withEnds(line, head, tail) {
  const out = { ...line };
  delete out.head;
  delete out.tail;
  if (head) out.head = head;
  if (tail) out.tail = tail;
  return out;
}

const PLAIN = { style: 'ARROW', size: 'MEDIUM_MEDIUM', filled: true };

// The line of a connector of the type `kind`: ONEWAY has a head at the end, BOTH at both, NOARROW none.
export function endsForType(line, kind) {
  if (!line) return line;
  if (kind.endsWith('BOTH')) return withEnds(line, line.head || { ...PLAIN }, line.tail || { ...PLAIN });
  if (kind.endsWith('ONEWAY')) return withEnds(line, null, line.tail || { ...PLAIN });
  return withEnds(line, null, null);
}

// The connector type that goes with the heads of `line`.
export function typeForEnds(kind, line) {
  const form = kind.slice(0, kind.indexOf('_'));
  return `${form}_${line?.head && line?.tail ? 'BOTH' : line?.head || line?.tail ? 'ONEWAY' : 'NOARROW'}`;
}

function extent(end, width) {
  const base = Math.max(width, 300);
  const factor = end.style.startsWith('EMPTY_') ? CENTRED : FACTOR;
  const [a, b] = (end.size || 'MEDIUM_MEDIUM').split('_');
  return [base * factor[a], base * factor[b]];
}

// Unit vector pointing from `from` to `tip`.
function direction(tip, from) {
  const len = Math.hypot(tip[0] - from[0], tip[1] - from[1]);
  return len ? [(tip[0] - from[0]) / len, (tip[1] - from[1]) / len] : [1, 0];
}

// The first point of `pts` (walking from an end) that differs from it: what the line comes from there.
const before = pts => pts.find(p => Math.hypot(p[0] - pts[0][0], p[1] - pts[0][1]) > 1e-6) || pts[0];

function head(tip, from, end, width, color) {
  const [ux, uy] = direction(tip, from);
  const [len, wid] = extent(end, width);
  // a point `back` behind the tip and `side` off the line
  const at = (back, side) => `${r1(tip[0] - ux * back - uy * side)},${r1(tip[1] - uy * back + ux * side)}`;
  const sw = r1(Math.max(width, 10));
  const paint = `fill="${end.filled !== false ? color : '#ffffff'}" stroke="${color}" stroke-width="${sw}" stroke-linejoin="round"`;
  const poly = points => `<polygon class="lineend" points="${points.join(' ')}" ${paint}/>`;
  switch (end.style) {
    case 'SPEAR':
      return `<polyline class="lineend" points="${at(len, wid / 2)} ${at(0, 0)} ${at(len, -wid / 2)}" fill="none" stroke="${color}" stroke-width="${sw}" stroke-linejoin="round" stroke-linecap="round"/>`;
    case 'CONCAVE_ARROW': return poly([at(0, 0), at(len, wid / 2), at(len * NOTCH, 0), at(len, -wid / 2)]);
    // the closed shapes sit on the end of the line
    case 'EMPTY_DIAMOND': return poly([at(-len / 2, 0), at(0, wid / 2), at(len / 2, 0), at(0, -wid / 2)]);
    case 'EMPTY_BOX': return poly([at(-len / 2, wid / 2), at(len / 2, wid / 2), at(len / 2, -wid / 2), at(-len / 2, -wid / 2)]);
    case 'EMPTY_CIRCLE': {
      const deg = r1(Math.atan2(uy, ux) * 180 / Math.PI);
      return `<ellipse class="lineend" cx="${r1(tip[0])}" cy="${r1(tip[1])}" rx="${r1(len / 2)}" ry="${r1(wid / 2)}" transform="rotate(${deg} ${r1(tip[0])} ${r1(tip[1])})" ${paint}/>`;
    }
    default: return poly([at(0, 0), at(len, wid / 2), at(len, -wid / 2)]);
  }
}

// The heads of an open line through `pts` (page coordinates), as SVG.
export function endsSvg(pts, line, width, color) {
  if (!line || pts.length < 2) return '';
  const back = [...pts].reverse();
  return (line.head ? head(pts[0], before(pts), line.head, width, color) : '')
    + (line.tail ? head(back[0], before(back), line.tail, width, color) : '');
}

// `pts` with the line stopped short under a triangular head, so that a thick line does not stick out of its tip.
export function trimEnds(pts, line, width) {
  const out = pts.map(p => [...p]);
  const trim = (end, k, next) => {
    if (!end || !(end.style === 'ARROW' || end.style === 'CONCAVE_ARROW')) return;
    const [len] = extent(end, width);
    const cut = len * (end.style === 'ARROW' && end.filled === false ? 1 : NOTCH);
    const [ux, uy] = direction(out[k], out[next]);
    const run = Math.hypot(out[k][0] - out[next][0], out[k][1] - out[next][1]);
    const d = Math.min(cut, run);
    out[k] = [out[k][0] - ux * d, out[k][1] - uy * d];
  };
  if (out.length > 1) {
    trim(line?.head, 0, 1);
    trim(line?.tail, out.length - 1, out.length - 2);
  }
  return out;
}
