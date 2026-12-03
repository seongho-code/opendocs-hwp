// 그리기마당 data: the gallery of ready-made shapes and line-art, every one drawn here from the editor's own shape kinds
// (polygon, curve, ellipse, rectangle with a corner radius, line, arc, groups). No file of 한글 and no icon set is used:
// the coordinates below are this project's own geometry.
//
// An item is a list of `parts` drawn in a design box of `w` x `h` units (default 100 x 100); `buildShape(item, width)`
// turns the parts into a shape model of the editor (see docs/editor-notes.md "그리기마당"): one part becomes that shape,
// several parts become a `container` (a group) whose children carry their own box and a translation matrix.
// This file has no DOM or editor imports so that the tests can run it under node.

export const CATEGORIES = [['basic', '기본 도형'], ['flow', '순서도'], ['math', '수학 기호'], ['block', '블록 화살표'], ['clip', '클립아트']];

const FILL = '#BDD7EE';
const LINE = '#2F5597';
const DARK = '#404040';
const WHITE = '#FFFFFF';
const YELLOW = '#FFD966';
const RED = '#E06666';
const GREEN = '#93C47D';
const GREY = '#D9D9D9';

// ------------------------------------------------------------------ parts --

const style = (o = {}) => ({ f: 'f' in o ? o.f : FILL, l: 'l' in o ? o.l : LINE, lw: o.lw || 33 });
export const P = (pts, o) => ({ t: 'poly', pts, ...style(o) });
export const E = (cx, cy, rx, ry, o) => ({ t: 'ell', cx, cy, rx, ry, ...style(o) });
export const R = (x, y, w, h, r = 0, o) => ({ t: 'rect', x, y, w, h, r, ...style(o) });
export const L = (x1, y1, x2, y2, o) => ({ t: 'line', pts: [[x1, y1], [x2, y2]], ...style({ f: null, ...o }) });
// an open curve through `pts`; `smooth` true: every segment is a curve, else straight segments
export const C = (pts, smooth, o) => ({ t: 'curve', pts, segs: pts.slice(1).map(() => (smooth ? 1 : 0)), ...style({ f: null, ...o }) });
// a quarter of an ellipse: `type` NORMAL | PIE | CHORD, the centre at corner `corner` (0 top left, 1 top right, 2 bottom right, 3 bottom left)
export const A = (x, y, w, h, type, corner = 0, o) => ({ t: 'arc', x, y, w, h, type, corner, ...style({ f: type === 'NORMAL' ? null : FILL, ...o }) });

const rad = d => (d * Math.PI) / 180;
const circ = (cx, cy, rx, ry, a0, a1, n = 24) => Array.from({ length: n + 1 }, (_, i) => {
  const a = rad(a0 + ((a1 - a0) * i) / n);
  return [cx + rx * Math.cos(a), cy + ry * Math.sin(a)];
});
const reg = (n, rot = -90, cx = 50, cy = 50, r = 50) => Array.from({ length: n }, (_, i) => [cx + r * Math.cos(rad(rot + (360 * i) / n)), cy + r * Math.sin(rad(rot + (360 * i) / n))]);
const star = (n, inner, rot = -90, r = 50) => Array.from({ length: 2 * n }, (_, i) => {
  const rr = i % 2 ? r * inner : r;
  const a = rad(rot + (180 * i) / n);
  return [50 + rr * Math.cos(a), 50 + rr * Math.sin(a)];
});
const mapPts = (pts, f) => pts.map(([x, y]) => f(x, y));
const flipX = pts => mapPts(pts, (x, y) => [100 - x, y]);
const turnLeft = pts => mapPts(pts, (x, y) => [y, 100 - x]); // 90 degrees counter-clockwise in the 100 x 100 box
const turnDown = pts => mapPts(pts, (x, y) => [100 - y, x]);
const turn45 = pts => mapPts(pts, (x, y) => {
  const dx = x - 50;
  const dy = y - 50;
  const c = Math.SQRT1_2;
  return [50 + (dx - dy) * c, 50 + (dx + dy) * c];
});
// the boundary of a union of discs [cx, cy, r], walked by angle round (ox, oy)
function unionOf(discs, ox, oy) {
  const pts = [];
  discs.forEach(([cx, cy, r], k) => {
    for (let i = 0; i < 90; i++) {
      const a = rad((360 * i) / 90);
      const x = cx + r * Math.cos(a);
      const y = cy + r * Math.sin(a);
      if (discs.every(([ax, ay, ar], j) => j === k || Math.hypot(x - ax, y - ay) > ar + 0.01)) pts.push([x, y]);
    }
  });
  return pts.sort((p, q) => Math.atan2(p[1] - oy, p[0] - ox) - Math.atan2(q[1] - oy, q[0] - ox));
}
// an arrow head with its tip at (x, y) pointing along `ang` (radians)
const head = (x, y, ang, s = 16) => P([[x, y], [x - s * Math.cos(ang) + s * 0.5 * Math.sin(ang), y - s * Math.sin(ang) - s * 0.5 * Math.cos(ang)],
  [x - s * Math.cos(ang) - s * 0.5 * Math.sin(ang), y - s * Math.sin(ang) + s * 0.5 * Math.cos(ang)]], { f: LINE });
// a rounded rectangle outline as points (corner radius r), going clockwise from the top left; `gapAfter` inserts points
// into the bottom edge (a speech balloon's tail) after the bottom right corner
function roundRectPts(x, y, w, h, r, tail = []) {
  return [...circ(x + r, y + r, r, r, 180, 270, 6), ...circ(x + w - r, y + r, r, r, 270, 360, 6), ...circ(x + w - r, y + h - r, r, r, 0, 90, 6),
    ...tail, ...circ(x + r, y + h - r, r, r, 90, 180, 6)];
}
const heartPts = () => {
  const raw = Array.from({ length: 60 }, (_, i) => {
    const t = (2 * Math.PI * i) / 60;
    return [16 * Math.sin(t) ** 3, -(13 * Math.cos(t) - 5 * Math.cos(2 * t) - 2 * Math.cos(3 * t) - Math.cos(4 * t))];
  });
  const xs = raw.map(p => p[0]);
  const ys = raw.map(p => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  return raw.map(([x, y]) => [((x - x0) / (x1 - x0)) * 100, ((y - y0) / (y1 - y0)) * 92]);
};
const wave = (x0, x1, y, amp, periods, n = 24) => Array.from({ length: n + 1 }, (_, i) => {
  const x = x0 + ((x1 - x0) * i) / n;
  return [x, y + amp * Math.sin((2 * Math.PI * periods * i) / n)];
});

// ------------------------------------------------------------------ items --

export const ITEMS = [];
function def(cat, id, name, parts, o = {}) {
  ITEMS.push({ cat, id, name, parts, w: o.w || 100, h: o.h || 100, text: !!o.text });
}

// -- 기본 도형: arrows --
const ARROW_Y = 50;
def('basic', 'line-arrow', '가는 화살표', [L(4, ARROW_Y, 84, ARROW_Y, { l: LINE, lw: 66 }), head(98, ARROW_Y, 0, 22)], { h: 100 });
def('basic', 'line-arrow2', '양쪽 가는 화살표', [L(16, ARROW_Y, 84, ARROW_Y, { lw: 66 }), head(98, ARROW_Y, 0, 22), head(2, ARROW_Y, Math.PI, 22)]);
def('basic', 'line-bent', '꺾인 가는 화살표', [C([[8, 94], [8, 30], [74, 30]], false, { lw: 66 }), head(98, 30, 0, 22)]);
def('basic', 'line-curve', '곡선 화살표', [C([[4, 92], [22, 46], [50, 26], [80, 36]], true, { lw: 66 }), head(98, 50, rad(50), 22)]);
def('basic', 'line-uturn', '되돌아가는 화살표', [C([[10, 96], [10, 40], [16, 24], [40, 14], [64, 24], [70, 40], [70, 62]], true, { lw: 66 }), head(70, 92, rad(90), 22)]);
def('basic', 'line-circle', '원형 화살표', [C(circ(50, 52, 38, 38, -60, 210, 14), true, { lw: 66 }), head(14, 62, rad(100), 22)]);
// -- stars and bursts --
for (const n of [4, 5, 6, 8, 10, 12, 16, 24]) def('basic', `star${n}`, `${n}점 별`, [P(star(n, n <= 5 ? (n === 4 ? 0.38 : 0.382) : n <= 8 ? 0.5 : 0.72, -90), { f: YELLOW, l: '#BF9000' })]);
def('basic', 'burst1', '폭발 1', [P(Array.from({ length: 20 }, (_, i) => {
  const rr = [50, 29, 47, 24, 50, 31, 45, 26, 50, 30][i % 10] * (i % 2 ? 1 : 1);
  const a = rad(-90 + 18 * i);
  return [50 + rr * Math.cos(a), 50 + rr * Math.sin(a)];
}), { f: RED, l: '#990000' })]);
def('basic', 'burst2', '폭발 2', [P(Array.from({ length: 28 }, (_, i) => {
  const rr = i % 2 ? 27 + ((i * 7) % 5) * 2 : 50 - ((i * 3) % 4) * 3;
  const a = rad(-90 + (360 * i) / 28);
  return [50 + rr * Math.cos(a), 50 + rr * Math.sin(a)];
}), { f: '#F6B26B', l: '#B45F06' })]);
// -- banners and ribbons --
def('basic', 'ribbon', '리본', [
  P([[0, 28], [30, 28], [30, 88], [0, 88], [11, 58]], { f: '#9FC5E8' }), P([[100, 28], [70, 28], [70, 88], [100, 88], [89, 58]], { f: '#9FC5E8' }),
  P([[18, 8], [82, 8], [82, 72], [18, 72]], { f: FILL }), P([[18, 72], [30, 88], [30, 72]], { f: '#6D9EEB' }), P([[82, 72], [70, 88], [70, 72]], { f: '#6D9EEB' }),
], { h: 100 });
def('basic', 'banner-wave', '물결 현수막', [P([...wave(0, 100, 18, 9, 1), ...wave(100, 0, 78, -9, 1)], { f: '#FFE599', l: '#BF9000' })]);
def('basic', 'scroll-h', '가로 두루마리', [R(10, 12, 80, 76, 0, { f: '#FFF2CC', l: '#BF9000' }), R(0, 4, 14, 92, 50, { f: '#F6B26B', l: '#B45F06' }), R(86, 4, 14, 92, 50, { f: '#F6B26B', l: '#B45F06' })]);
def('basic', 'scroll-v', '세로 두루마리', [R(12, 10, 76, 80, 0, { f: '#FFF2CC', l: '#BF9000' }), R(4, 0, 92, 14, 50, { f: '#F6B26B', l: '#B45F06' }), R(4, 86, 92, 14, 50, { f: '#F6B26B', l: '#B45F06' })]);
// -- callouts --
def('basic', 'callout-rect', '사각 말풍선', [P([[0, 0], [100, 0], [100, 66], [48, 66], [22, 100], [28, 66], [0, 66]])]);
def('basic', 'callout-round', '둥근 사각 말풍선', [P(roundRectPts(0, 0, 100, 66, 14, [[48, 66], [22, 100], [28, 66]]))]);
const ovalBase = circ(50, 38, 50, 38, 112, 438, 40);
def('basic', 'callout-oval', '타원 말풍선', [P([...ovalBase, [18, 100]])]);
const cloudDiscs = [[27, 60, 19], [43, 40, 21], [66, 42, 19], [79, 60, 15], [58, 66, 19], [38, 72, 15]];
def('basic', 'callout-cloud', '구름 말풍선', [P(unionOf(cloudDiscs, 52, 56), { f: WHITE }), E(14, 90, 7, 6, { f: WHITE }), E(5, 98, 4, 2.5, { f: WHITE })]);
def('basic', 'callout-line', '선 말풍선', [R(0, 0, 100, 66, 0, { f: '#FFF2CC', l: '#BF9000' }), L(24, 66, 8, 100, { l: '#BF9000', lw: 66 })]);
// -- brackets --
def('basic', 'bracket-l', '왼쪽 대괄호', [C([[70, 0], [24, 0], [24, 100], [70, 100]], false, { lw: 66 })], { w: 60 });
def('basic', 'bracket-r', '오른쪽 대괄호', [C([[30, 0], [76, 0], [76, 100], [30, 100]], false, { lw: 66 })], { w: 60 });
def('basic', 'bracket-both', '양쪽 대괄호', [C([[20, 0], [0, 0], [0, 100], [20, 100]], false, { lw: 66 }), C([[80, 0], [100, 0], [100, 100], [80, 100]], false, { lw: 66 })]);
def('basic', 'brace-l', '왼쪽 중괄호', [C([[70, 0], [46, 12], [46, 40], [20, 50], [46, 60], [46, 88], [70, 100]], true, { lw: 66 })], { w: 60 });
def('basic', 'brace-r', '오른쪽 중괄호', [C([[30, 0], [54, 12], [54, 40], [80, 50], [54, 60], [54, 88], [30, 100]], true, { lw: 66 })], { w: 60 });
def('basic', 'paren-l', '왼쪽 소괄호', [C([[70, 0], [30, 24], [22, 50], [30, 76], [70, 100]], true, { lw: 66 })], { w: 60 });
def('basic', 'paren-r', '오른쪽 소괄호', [C([[30, 0], [70, 24], [78, 50], [70, 76], [30, 100]], true, { lw: 66 })], { w: 60 });
// -- others --
def('basic', 'heart', '하트', [P(heartPts(), { f: RED, l: '#990000' })], { h: 92 });
def('basic', 'cross', '십자', [P([[34, 0], [66, 0], [66, 34], [100, 34], [100, 66], [66, 66], [66, 100], [34, 100], [34, 66], [0, 66], [0, 34], [34, 34]])]);
def('basic', 'triangle', '삼각형', [P([[50, 0], [100, 100], [0, 100]])]);
def('basic', 'triangle-right', '직각 삼각형', [P([[0, 0], [100, 100], [0, 100]])]);
def('basic', 'diamond', '마름모', [P([[50, 0], [100, 50], [50, 100], [0, 50]])]);
def('basic', 'pentagon', '오각형', [P(reg(5))]);
def('basic', 'hexagon', '육각형', [P(reg(6, 0))]);
def('basic', 'heptagon', '칠각형', [P(reg(7))]);
def('basic', 'octagon', '팔각형', [P(reg(8, -67.5))]);
def('basic', 'decagon', '십각형', [P(reg(10))]);
def('basic', 'dodecagon', '십이각형', [P(reg(12, -75))]);
def('basic', 'trapezoid', '사다리꼴', [P([[20, 0], [80, 0], [100, 100], [0, 100]])]);
def('basic', 'parallelogram', '평행사변형', [P([[25, 0], [100, 0], [75, 100], [0, 100]])]);
def('basic', 'rect', '사각형', [R(0, 0, 100, 70, 0)], { h: 70, text: true });
def('basic', 'rect-round', '둥근 사각형', [R(0, 0, 100, 70, 20)], { h: 70, text: true });
def('basic', 'rect-snip1', '한쪽 모서리 잘린 사각형', [P([[0, 0], [70, 0], [100, 30], [100, 70], [0, 70]])], { h: 70 });
def('basic', 'rect-snip2', '대각선 모서리 잘린 사각형', [P([[0, 0], [76, 0], [100, 24], [100, 70], [24, 70], [0, 46]])], { h: 70 });
def('basic', 'rect-snipTop', '위쪽 모서리 잘린 사각형', [P([[24, 0], [76, 0], [100, 24], [100, 70], [0, 70], [0, 24]])], { h: 70 });
def('basic', 'rect-round1', '한쪽 모서리 둥근 사각형', [P([[0, 0], ...circ(70, 30, 30, 30, -90, 0, 8), [100, 70], [0, 70]])], { h: 70 });
def('basic', 'rect-round2', '대각선 모서리 둥근 사각형', [P([...circ(30, 30, 30, 30, 180, 270, 8), [100, 0], [100, 40], ...circ(70, 40, 30, 30, 0, 90, 8), [0, 70]])], { h: 70 });
def('basic', 'folded', '접힌 모서리 사각형', [P([[0, 0], [100, 0], [100, 70], [72, 100], [0, 100]]), P([[72, 100], [72, 70], [100, 70]], { f: '#6D9EEB' })]);
def('basic', 'frame', '액자', [R(0, 0, 100, 76, 0), R(14, 14, 72, 48, 0, { f: WHITE })], { h: 76 });
def('basic', 'moon', '달', [P([...circ(50, 50, 50, 50, 270, 90, 20), ...circ(170, 50, 130, 130, 157.4, 202.6, 12)], { f: YELLOW, l: '#BF9000' })]);
def('basic', 'sun', '해', [...Array.from({ length: 8 }, (_, i) => {
  const a = -90 + 45 * i;
  const at = (r, d) => [50 + r * Math.cos(rad(a + d)), 50 + r * Math.sin(rad(a + d))];
  return P([at(30, -9), at(49, 0), at(30, 9)], { f: '#F1C232', l: '#BF9000' });
}), E(50, 50, 25, 25, { f: YELLOW, l: '#BF9000' })]);
def('basic', 'cloud', '구름', [P(unionOf(cloudDiscs, 52, 56), { f: WHITE })], { h: 100 });
def('basic', 'bolt', '번개', [P([[36, 0], [78, 0], [56, 36], [88, 36], [24, 100], [42, 52], [12, 52]], { f: '#F1C232', l: '#BF9000' })]);
def('basic', 'smiley', '웃는 얼굴', [E(50, 50, 50, 50, { f: YELLOW, l: '#BF9000' }), E(33, 38, 6, 8, { f: DARK, l: DARK }), E(67, 38, 6, 8, { f: DARK, l: DARK }),
  C(circ(50, 52, 28, 24, 20, 160, 8), true, { l: DARK, lw: 66 })]);
def('basic', 'no', '금지 기호', [E(50, 50, 50, 50, { f: RED, l: '#990000' }), E(50, 50, 36, 36, { f: WHITE, l: '#990000' }),
  P(turn45([[14, 42], [86, 42], [86, 58], [14, 58]]).map(([x, y]) => [x, y]), { f: RED, l: '#990000' })]);
def('basic', 'donut', '도넛', [E(50, 50, 50, 50), E(50, 50, 24, 24, { f: WHITE })]);
def('basic', 'cube', '육면체', [P([[0, 26], [72, 26], [72, 100], [0, 100]], { f: FILL }), P([[0, 26], [26, 0], [98, 0], [72, 26]], { f: '#DEEAF6' }), P([[72, 26], [98, 0], [98, 74], [72, 100]], { f: '#9FC5E8' })]);
def('basic', 'can', '원통', [P([[0, 14], [0, 86], ...circ(50, 86, 50, 14, 180, 0, 16), [100, 14]]), E(50, 14, 50, 14, { f: '#DEEAF6' })]);
def('basic', 'teardrop', '눈물방울', [P([[96, 4], ...circ(50, 56, 44, 44, -90, -360, 28)], { f: '#9FC5E8' })]);
def('basic', 'pie', '부채꼴', [A(0, 0, 100, 100, 'PIE', 0)]);
def('basic', 'chord', '활', [A(0, 0, 100, 100, 'CHORD', 0)]);
def('basic', 'arc', '호', [A(0, 0, 100, 100, 'NORMAL', 0, { lw: 66 })]);
def('basic', 'block-arc', '블록 호', [P([...circ(50, 50, 50, 50, 180, 360, 20), ...circ(50, 50, 26, 26, 360, 180, 14)])], { h: 50 });

// -- 순서도 --
def('flow', 'process', '처리', [R(0, 0, 100, 70, 0)], { h: 70, text: true });
def('flow', 'alt-process', '대체 처리', [R(0, 0, 100, 70, 20)], { h: 70, text: true });
def('flow', 'decision', '판단', [P([[50, 0], [100, 35], [50, 70], [0, 35]])], { h: 70 });
def('flow', 'data', '데이터', [P([[18, 0], [100, 0], [82, 70], [0, 70]])], { h: 70 });
def('flow', 'predefined', '미리 정의된 처리', [R(0, 0, 100, 70, 0), L(12, 0, 12, 70), L(88, 0, 88, 70)], { h: 70 });
def('flow', 'internal', '내부 저장소', [R(0, 0, 100, 70, 0), L(14, 0, 14, 70), L(0, 14, 100, 14)], { h: 70 });
def('flow', 'document', '문서', [P([[0, 0], [100, 0], ...wave(100, 0, 58, -8, 1, 20)])], { h: 70 });
def('flow', 'multidoc', '여러 문서', [P([[10, 0], [100, 0], [100, 50], [90, 50], [90, 8], [10, 8]], { f: GREY }),
  P([[5, 7], [95, 7], [95, 53], [85, 53], [85, 14], [5, 14]], { f: '#E7EEF7' }),
  P([[0, 14], [85, 14], ...wave(85, 0, 56, -7, 1, 16)])], { h: 70 });
def('flow', 'terminator', '터미네이터', [R(0, 0, 100, 60, 50)], { h: 60, text: true });
def('flow', 'preparation', '준비', [P([[18, 0], [82, 0], [100, 35], [82, 70], [18, 70], [0, 35]])], { h: 70 });
def('flow', 'manual-input', '수동 입력', [P([[0, 16], [100, 0], [100, 70], [0, 70]])], { h: 70 });
def('flow', 'manual-op', '수동 연산', [P([[0, 0], [100, 0], [80, 70], [20, 70]])], { h: 70 });
def('flow', 'connector', '연결자', [E(50, 50, 50, 50)]);
def('flow', 'offpage', '페이지 연결자', [P([[0, 0], [100, 0], [100, 50], [50, 70], [0, 50]])], { h: 70 });
def('flow', 'card', '카드', [P([[22, 0], [100, 0], [100, 70], [0, 70], [0, 22]])], { h: 70 });
def('flow', 'punched-tape', '천공 테이프', [P([...wave(0, 100, 10, 8, 1, 20), ...wave(100, 0, 60, -8, 1, 20)])], { h: 70 });
def('flow', 'summing', '합 접합', [E(50, 50, 50, 50), L(15, 15, 85, 85), L(85, 15, 15, 85)]);
def('flow', 'or', '논리합', [E(50, 50, 50, 50), L(50, 0, 50, 100), L(0, 50, 100, 50)]);
def('flow', 'collate', '대조', [P([[0, 0], [100, 0], [0, 70], [100, 70]])], { h: 70 });
def('flow', 'sort', '정렬', [P([[50, 0], [100, 35], [50, 70], [0, 35]]), L(0, 35, 100, 35)], { h: 70 });
def('flow', 'extract', '추출', [P([[50, 0], [100, 70], [0, 70]])], { h: 70 });
def('flow', 'merge', '병합', [P([[0, 0], [100, 0], [50, 70]])], { h: 70 });
const bow = (x, dx, y0, y1, n = 8) => Array.from({ length: n + 1 }, (_, i) => [x + dx * Math.sin((Math.PI * i) / n), y0 + ((y1 - y0) * i) / n]);
def('flow', 'stored-data', '저장된 데이터', [P([[14, 0], [100, 0], ...bow(100, -14, 0, 70), [14, 70], ...bow(14, -14, 70, 0)])], { h: 70 });
def('flow', 'delay', '지연', [P([[0, 0], [60, 0], ...circ(60, 35, 40, 35, -90, 90, 14).slice(1, -1), [60, 70], [0, 70]])], { h: 70 });
def('flow', 'sequential', '순차 접근 저장소', [E(46, 50, 46, 46), L(46, 96, 100, 96)]);
def('flow', 'disk', '자기 디스크', [P([[0, 14], [0, 56], ...circ(50, 56, 50, 14, 180, 0, 16), [100, 14]]), E(50, 14, 50, 14, { f: '#DEEAF6' })], { h: 70 });
def('flow', 'direct', '직접 접근 저장소', [P([[14, 0], [86, 0], ...circ(86, 50, 14, 50, -90, 90, 16), [14, 100]]), E(14, 50, 14, 50, { f: '#DEEAF6' })]);
def('flow', 'display', '표시', [P([[0, 35], [18, 0], [78, 0], ...circ(78, 35, 22, 35, -90, 90, 12).slice(1, -1), [78, 70], [18, 70]])], { h: 70 });

// -- 수학 기호 --
const MATH = { f: LINE, l: LINE };
const PLUS = [[38, 8], [62, 8], [62, 38], [92, 38], [92, 62], [62, 62], [62, 92], [38, 92], [38, 62], [8, 62], [8, 38], [38, 38]];
def('math', 'plus', '더하기', [P(PLUS, MATH)]);
def('math', 'minus', '빼기', [R(8, 38, 84, 24, 0, MATH)]);
def('math', 'times', '곱하기', [P(turn45(PLUS), MATH)]);
def('math', 'divide', '나누기', [R(8, 38, 84, 24, 0, MATH), E(50, 16, 11, 11, MATH), E(50, 84, 11, 11, MATH)]);
def('math', 'equal', '등호', [R(8, 22, 84, 20, 0, MATH), R(8, 58, 84, 20, 0, MATH)]);
def('math', 'notequal', '같지 않음', [R(8, 22, 84, 18, 0, MATH), R(8, 60, 84, 18, 0, MATH), P([[56, 0], [72, 8], [44, 100], [28, 92]], { f: LINE, l: WHITE, lw: 100 })]);
def('math', 'plusminus', '더하기 빼기', [P(mapPts(PLUS, (x, y) => [20 + x * 0.6, y * 0.6]), MATH), R(8, 74, 84, 18, 0, MATH)]);
def('math', 'less', '작다', [P([[88, 6], [88, 30], [38, 50], [88, 70], [88, 94], [8, 56], [8, 44]], MATH)]);
def('math', 'greater', '크다', [P(flipX([[88, 6], [88, 30], [38, 50], [88, 70], [88, 94], [8, 56], [8, 44]]), MATH)]);
def('math', 'approx', '거의 같음', [C(wave(6, 94, 34, 9, 1.5, 12), true, { l: LINE, lw: 200 }), C(wave(6, 94, 66, 9, 1.5, 12), true, { l: LINE, lw: 200 })]);

// -- 블록 화살표 --
const BA = [[0, 32], [58, 32], [58, 8], [100, 50], [58, 92], [58, 68], [0, 68]];
const LR = [[0, 50], [24, 14], [24, 34], [76, 34], [76, 14], [100, 50], [76, 86], [76, 66], [24, 66], [24, 86]];
def('block', 'right', '오른쪽 화살표', [P(BA)]);
def('block', 'left', '왼쪽 화살표', [P(flipX(BA))]);
def('block', 'up', '위쪽 화살표', [P(turnLeft(BA))]);
def('block', 'down', '아래쪽 화살표', [P(turnDown(BA))]);
def('block', 'leftright', '좌우 화살표', [P(LR)]);
def('block', 'updown', '상하 화살표', [P(turnLeft(LR))]);
def('block', 'quad', '십자 화살표', [P([[50, 0], [68, 18], [56, 18], [56, 44], [82, 44], [82, 32], [100, 50], [82, 68], [82, 56], [56, 56], [56, 82], [68, 82], [50, 100], [32, 82], [44, 82], [44, 56], [18, 56], [18, 68], [0, 50], [18, 32], [18, 44], [44, 44], [44, 18], [32, 18]])]);
def('block', 'bent', '꺾인 화살표', [P([[0, 100], [0, 35], [62, 35], [62, 12], [100, 48], [62, 84], [62, 60], [25, 60], [25, 100]])]);
def('block', 'uturn', '유턴 화살표', [P([[0, 100], [0, 40], ...circ(39, 40, 39, 39, 180, 360, 12).slice(1, -1), [78, 40], [78, 52], [95, 52], [67, 86], [39, 52], [56, 52], [56, 40], ...circ(39, 40, 17, 17, 360, 180, 10).slice(1, -1), [22, 40], [22, 100]])]);
def('block', 'notched', '톱니 모양 화살표', [P([[0, 32], [58, 32], [58, 8], [100, 50], [58, 92], [58, 68], [0, 68], [14, 50]])]);
def('block', 'homeplate', '오각형 화살표', [P([[0, 18], [68, 18], [100, 50], [68, 82], [0, 82]])]);
def('block', 'chevron', '갈매기형 수장', [P([[0, 18], [68, 18], [100, 50], [68, 82], [0, 82], [32, 50]])]);
def('block', 'striped', '줄무늬 화살표', [R(0, 32, 8, 36, 0), R(14, 32, 8, 36, 0), P([[28, 32], [62, 32], [62, 8], [100, 50], [62, 92], [62, 68], [28, 68]])]);
def('block', 'callout-right', '오른쪽 화살표 설명선', [R(0, 12, 56, 76, 0), P([[56, 32], [74, 32], [74, 8], [100, 50], [74, 92], [74, 68], [56, 68]])]);
def('block', 'callout-down', '아래쪽 화살표 설명선', [R(12, 0, 76, 56, 0), P([[32, 56], [32, 74], [8, 74], [50, 100], [92, 74], [68, 74], [68, 56]])]);
def('block', 'circular', '원형 화살표', [P([...circ(50, 50, 42, 42, 180, 360, 18), [100, 50], [82, 80], [64, 50], ...circ(50, 50, 22, 22, 360, 180, 12)])], { h: 80 });


// -- 클립아트 (simple line art) --
def('clip', 'check', '확인 표시', [P([[4, 56], [20, 40], [38, 58], [80, 8], [96, 24], [38, 92]], { f: GREEN, l: '#38761D', lw: 66 })]);
def('clip', 'warning', '경고 표지', [P([[50, 4], [98, 92], [2, 92]], { f: YELLOW, l: '#7F6000', lw: 66 }), R(44, 34, 12, 32, 0, { f: DARK, l: DARK }), E(50, 77, 6.5, 6.5, { f: DARK, l: DARK })]);
def('clip', 'phone', '휴대 전화', [R(26, 0, 48, 100, 14, { f: DARK, l: DARK }), R(32, 12, 36, 62, 0, { f: '#CFE2F3', l: '#CFE2F3' }), E(50, 87, 5.5, 5.5, { f: GREY, l: GREY })], { w: 100 });
def('clip', 'mail', '편지', [R(0, 14, 100, 72, 6, { f: WHITE, l: DARK, lw: 66 }), C([[2, 18], [50, 56], [98, 18]], false, { l: DARK, lw: 66 })], { h: 100 });
def('clip', 'home', '집', [R(70, 10, 12, 26, 0, { f: '#B45F06', l: '#7F3F00' }), P([[50, 2], [100, 46], [0, 46]], { f: RED, l: '#990000', lw: 66 }), R(12, 46, 76, 52, 0, { f: '#FFF2CC', l: '#7F6000', lw: 66 }), R(41, 64, 18, 34, 0, { f: '#B45F06', l: '#7F3F00' }), R(66, 58, 14, 14, 0, { f: '#CFE2F3', l: '#7F6000' })]);
def('clip', 'person', '사람', [E(50, 24, 18, 18, { f: '#F9CB9C', l: '#B45F06', lw: 66 }), P(circ(50, 100, 42, 52, 180, 360, 18), { f: LINE, l: '#1F3864', lw: 66 })]);
def('clip', 'bulb', '전구', [E(50, 42, 30, 31, { f: '#FFF2CC', l: '#BF9000', lw: 66 }), P([[38, 66], [62, 66], [60, 80], [40, 80]], { f: '#FFF2CC', l: '#BF9000', lw: 66 }), R(38, 80, 24, 7, 50, { f: GREY, l: DARK }), R(43, 89, 14, 7, 50, { f: DARK, l: DARK }),
  L(50, 0, 50, 7, { l: '#BF9000', lw: 66 }), L(14, 14, 20, 20, { l: '#BF9000', lw: 66 }), L(86, 14, 80, 20, { l: '#BF9000', lw: 66 }), L(2, 44, 9, 44, { l: '#BF9000', lw: 66 }), L(98, 44, 91, 44, { l: '#BF9000', lw: 66 })]);
def('clip', 'calendar', '달력', [R(4, 12, 92, 86, 6, { f: WHITE, l: DARK, lw: 66 }), R(4, 12, 92, 22, 6, { f: RED, l: DARK, lw: 66 }), R(24, 2, 9, 18, 50, { f: DARK, l: DARK }), R(67, 2, 9, 18, 50, { f: DARK, l: DARK }),
  ...[0, 1, 2].flatMap(j => [0, 1, 2].map(i => R(14 + i * 27, 44 + j * 17, 19, 10, 0, { f: '#CFE2F3', l: '#6D9EEB' })))]);
def('clip', 'clock', '시계', [E(50, 50, 48, 48, { f: WHITE, l: DARK, lw: 100 }), L(50, 50, 50, 20, { l: DARK, lw: 100 }), L(50, 50, 72, 60, { l: DARK, lw: 100 }), E(50, 50, 3.5, 3.5, { f: DARK, l: DARK }),
  L(50, 6, 50, 12, { l: DARK, lw: 66 }), L(94, 50, 88, 50, { l: DARK, lw: 66 }), L(50, 94, 50, 88, { l: DARK, lw: 66 }), L(6, 50, 12, 50, { l: DARK, lw: 66 })]);
def('clip', 'pin', '위치 표시', [P([...circ(50, 38, 34, 34, 150, 390, 24), [50, 100]], { f: RED, l: '#990000', lw: 66 }), E(50, 38, 12, 12, { f: WHITE, l: '#990000' })]);

// ----------------------------------------------------------- build models --

const r = v => Math.round(v);

// the bounding box [x0, y0, x1, y1] of a part in design units
export function partBox(p) {
  if (p.t === 'ell') return [p.cx - p.rx, p.cy - p.ry, p.cx + p.rx, p.cy + p.ry];
  if (p.t === 'rect') return [p.x, p.y, p.x + p.w, p.y + p.h];
  if (p.t === 'arc') return [p.x, p.y, p.x + p.w, p.y + p.h];
  const xs = p.pts.map(q => q[0]);
  const ys = p.pts.map(q => q[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

// A part as a shape model in its own box of (bw x bh), `k` HWPUNIT per design unit, its top left at (x0, y0).
function partShape(p, k, x0, y0, bw, bh) {
  const sh = { type: { poly: 'polygon', ell: 'ellipse', rect: 'rect', line: 'line', curve: 'curve', arc: 'arc' }[p.t], orig: [bw, bh], m: [1, 0, 0, 0, 1, 0] };
  if (p.l) sh.line = { color: p.l, width: p.lw, style: 'SOLID' };
  if (p.f) sh.fill = { color: p.f };
  const rel = pts => pts.map(([x, y]) => [Math.min(Math.max(r((x - x0) * k), 0), bw), Math.min(Math.max(r((y - y0) * k), 0), bh)]);
  if (p.t === 'poly') Object.assign(sh, { points: rel(p.pts), closed: true, honorMatrix: true });
  else if (p.t === 'rect') Object.assign(sh, { box: [0, 0, bw, bh], radius: p.r });
  else if (p.t === 'ell') sh.ellipse = [r(bw / 2), r(bh / 2), r(bw / 2), r(bh / 2)];
  else if (p.t === 'line') sh.points = rel(p.pts);
  else if (p.t === 'curve') Object.assign(sh, { points: rel(p.pts), segs: p.segs.slice() });
  else {
    const fx = v => (p.corner === 1 || p.corner === 2 ? bw - v : v);
    const fy = v => (p.corner === 2 || p.corner === 3 ? bh - v : v);
    Object.assign(sh, { arcType: p.type, arc: [fx(0), fy(0), fx(0), fy(bh), fx(bw), fy(0)] });
  }
  return sh;
}

// The shape of an item at `width` HWPUNIT wide (its design box scaled): {shape, width, height, text}. The size is that of
// the drawn parts (their bounding box), not of the design box.
export function buildShape(item, width) {
  const k = width / item.w;
  const boxes = item.parts.map(partBox);
  const gx = Math.min(...boxes.map(b => b[0]));
  const gy = Math.min(...boxes.map(b => b[1]));
  const W = Math.max(r((Math.max(...boxes.map(b => b[2])) - gx) * k), 1);
  const H = Math.max(r((Math.max(...boxes.map(b => b[3])) - gy) * k), 1);
  const sized = (b, min) => [Math.max(r((b[2] - b[0]) * k), min), Math.max(r((b[3] - b[1]) * k), min)];
  if (item.parts.length === 1) {
    const [bw, bh] = sized(boxes[0], 1);
    return { shape: partShape(item.parts[0], k, boxes[0][0], boxes[0][1], bw, bh), width: bw, height: bh, text: item.text && item.parts[0].t === 'rect' };
  }
  const children = item.parts.map((p, i) => {
    const b = boxes[i];
    const [bw, bh] = sized(b, p.t === 'line' ? 0 : 1);
    const sh = partShape(p, k, b[0], b[1], bw, bh);
    sh.m = [1, 0, r((b[0] - gx) * k), 0, 1, r((b[1] - gy) * k)];
    return sh;
  });
  return { shape: { type: 'container', orig: [W, H], m: [1, 0, 0, 0, 1, 0], children }, width: W, height: H, text: false };
}

export const itemsOf = cat => ITEMS.filter(i => i.cat === cat);

// ---------------------------------------------------------- user gallery --

const KINDS = new Set(['rect', 'ellipse', 'line', 'polygon', 'arc', 'curve', 'container']);
const MAX_USER_SHAPES = 60;
const MAX_CHILDREN = 200;
const isInt = v => Number.isInteger(v);
const colorOk = c => typeof c === 'string' && /^#[0-9a-fA-F]{6}$/.test(c);
const ptsOk = (pts, n0, bw, bh) => Array.isArray(pts) && pts.length >= n0 && pts.length <= 1000
  && pts.every(p => Array.isArray(p) && p.length === 2 && isInt(p[0]) && isInt(p[1]) && p[0] >= 0 && p[1] >= 0 && p[0] <= bw && p[1] <= bh);

// Check one shape model of a user gallery entry. Returns an error text or null. Only drawing shapes without text.
export function checkUserShape(sh, depth = 0) {
  if (!sh || typeof sh !== 'object' || Array.isArray(sh)) return '도형 모양이 아닙니다.';
  if (!KINDS.has(sh.type)) return `도형 종류 ${String(sh.type).slice(0, 20)}은(는) 저장하지 않습니다.`;
  if (depth > 4) return '묶음이 너무 깊습니다.';
  const [bw, bh] = Array.isArray(sh.orig) ? sh.orig : [];
  if (!isInt(bw) || !isInt(bh) || bw < 0 || bh < 0 || bw > 0xFFFFFF || bh > 0xFFFFFF || (!bw && !bh)) return '도형 크기가 올바르지 않습니다.';
  if (!Array.isArray(sh.m) || sh.m.length !== 6 || !sh.m.every(v => typeof v === 'number' && Number.isFinite(v) && Math.abs(v) < 1e9)) return '도형 행렬이 올바르지 않습니다.';
  if (sh.text || sh.src) return '글이 든 도형은 저장하지 않습니다.';
  if (sh.line !== undefined && !(sh.line && colorOk(sh.line.color) && isInt(sh.line.width) && sh.line.width >= 0 && sh.line.width < 100000
    && ['SOLID', 'DASH', 'DOT', 'DASH_DOT', 'DASH_DOT_DOT', 'LONG_DASH', 'CIRCLE'].includes(sh.line.style))) return '선 모양이 올바르지 않습니다.';
  if (sh.fill !== undefined && !(sh.fill && colorOk(sh.fill.color))) return '채우기가 올바르지 않습니다.';
  if (sh.type === 'polygon' && !ptsOk(sh.points, 3, bw, bh)) return '다각형의 점이 올바르지 않습니다.';
  if (sh.type === 'line' && !ptsOk(sh.points, 2, bw, bh)) return '선의 점이 올바르지 않습니다.';
  if (sh.type === 'curve') {
    if (!ptsOk(sh.points, 2, bw, bh) || !Array.isArray(sh.segs) || sh.segs.length !== sh.points.length - 1 || !sh.segs.every(s => s === 0 || s === 1)) return '곡선이 올바르지 않습니다.';
  }
  if (sh.type === 'rect' && !(isInt(sh.radius) && sh.radius >= 0 && sh.radius <= 50 && Array.isArray(sh.box) && sh.box.length === 4 && sh.box.every(isInt))) return '사각형이 올바르지 않습니다.';
  if (sh.type === 'ellipse' && !(Array.isArray(sh.ellipse) && sh.ellipse.length === 4 && sh.ellipse.every(v => typeof v === 'number' && Number.isFinite(v)))) return '타원이 올바르지 않습니다.';
  if (sh.type === 'arc') {
    if (!['NORMAL', 'PIE', 'CHORD'].includes(sh.arcType) || !Array.isArray(sh.arc) || sh.arc.length !== 6 || !sh.arc.every(isInt)) return '호가 올바르지 않습니다.';
    if ((sh.arc[2] === sh.arc[0] && sh.arc[3] === sh.arc[1]) || (sh.arc[4] === sh.arc[0] && sh.arc[5] === sh.arc[1])) return '호의 축에 길이가 없습니다.';
  }
  if (sh.type === 'container') {
    if (!Array.isArray(sh.children) || !sh.children.length || sh.children.length > MAX_CHILDREN) return '묶음의 개체 수가 올바르지 않습니다.';
    for (const c of sh.children) {
      const msg = checkUserShape(c, depth + 1);
      if (msg) return msg;
    }
  }
  return null;
}

// A validated entry {id, name, width, height, shape} of the user gallery, or an error text.
export function checkUserEntry(e) {
  if (!e || typeof e !== 'object') return '항목이 아닙니다.';
  if (typeof e.id !== 'string' || !/^[0-9a-z]{4,24}$/.test(e.id)) return '항목 번호가 올바르지 않습니다.';
  if (typeof e.name !== 'string' || !e.name.trim() || e.name.length > 40) return '이름이 올바르지 않습니다.';
  if (!isInt(e.width) || !isInt(e.height) || e.width < 1 || e.height < 0 || e.width > 0xFFFFFF || e.height > 0xFFFFFF) return '크기가 올바르지 않습니다.';
  return checkUserShape(e.shape);
}

// The user gallery from its stored text: valid entries only (the rest are dropped), never throws.
export function parseUserGallery(text) {
  let data;
  try { data = JSON.parse(text); } catch (err) { return []; }
  if (!Array.isArray(data)) return [];
  const seen = new Set();
  const out = [];
  for (const e of data.slice(0, MAX_USER_SHAPES)) {
    if (checkUserEntry(e) || seen.has(e.id)) continue;
    seen.add(e.id);
    out.push({ id: e.id, name: e.name.trim(), width: e.width, height: e.height, shape: e.shape });
  }
  return out;
}

export const USER_LIMIT = MAX_USER_SHAPES;

// a copy of a shape model without object ids (what is stored: a new id is given when it is inserted)
export function stripIds(sh) {
  const { oid, ...rest } = sh; // eslint-disable-line no-unused-vars
  if (rest.children) rest.children = rest.children.map(stripIds);
  return rest;
}
