// Line ends (화살표): `shape.line.head` at the start of an open line and `line.tail` at its end, each
// {style, size, filled} (app/lineends.py). 한글 draws them from the line, not from the connector type [관찰: 한글 뷰어];
// the proportions drawn here are [추정].

const r1 = v => Math.round(v * 10) / 10;

export const END_SIZES = ['SMALL', 'MEDIUM', 'LARGE'].flatMap(a => ['SMALL', 'MEDIUM', 'LARGE'].map(b => `${a}_${b}`));
const KO = { SMALL: '작게', MEDIUM: '보통', LARGE: '크게' };
export const END_SIZE_LABELS = END_SIZES.map(s => [s, `길이 ${KO[s.split('_')[0]]} · 폭 ${KO[s.split('_')[1]]}`]);
const FACTOR = { SMALL: 2, MEDIUM: 3, LARGE: 5 };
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
  const base = Math.max(width, 100);
  const [a, b] = (end.size || 'MEDIUM_MEDIUM').split('_');
  return [base * FACTOR[a], base * FACTOR[b]];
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
  const paint = end.filled !== false ? `fill="${color}" stroke="none"` : `fill="#ffffff" stroke="${color}" stroke-width="${sw}"`;
  const poly = points => `<polygon class="lineend" points="${points.join(' ')}" ${paint}/>`;
  switch (end.style) {
    case 'SPEAR':
      return `<polyline class="lineend" points="${at(len, wid / 2)} ${at(0, 0)} ${at(len, -wid / 2)}" fill="none" stroke="${color}" stroke-width="${sw}"/>`;
    case 'CONCAVE_ARROW': return poly([at(0, 0), at(len, wid / 2), at(len * 0.65, 0), at(len, -wid / 2)]);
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
    const cut = len * (end.filled === false ? 1 : 0.6);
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
