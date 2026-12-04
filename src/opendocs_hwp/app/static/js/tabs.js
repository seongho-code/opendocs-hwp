// Tab stops in the layout (the editor's side of 탭 설정): where a tab character ends, and what fills the gap.
//
// A paragraph shape's `tabDef` names an entry of `doc.tabDefs`: {id, autoLeft, autoRight, tabs: [{pos, type, leader}]}.
// Positions are HWPUNIT from the paragraph's left margin [추정: the same origin the default tab stops use here, which
// matches 한글's stored lines of the samples; no sample has a custom stop with a stored line to check against].
// Stops beyond the last custom one fall back to the section's default tab interval (`env.tabStop`) [추정].
//
//   type    LEFT: the text after the tab starts at the stop; RIGHT: it ends there; CENTER: it is centred on it;
//           DECIMAL: the first "." (or the end) of the text is at the stop.
//   leader  a border line type (NONE, SOLID, DOT, DASH, ...) drawn over the gap.
//   autoLeft   내어쓰기용 자동 탭: on the first line of a hanging paragraph (indent < 0) a tab stops where the later
//              lines start (left margin + |indent|).
//   autoRight  문단 오른쪽 끝 자동 탭: a tab with no custom stop left stops at the right margin, text right-aligned.

export const TAB_TYPES = [['LEFT', '왼쪽'], ['RIGHT', '오른쪽'], ['CENTER', '가운데'], ['DECIMAL', '소수점']];
export const LEADERS = [['NONE', '없음'], ['SOLID', '실선'], ['DOT', '파선'], ['DASH', '점선'], ['DASH_DOT', '일점쇄선'],
  ['DASH_DOT_DOT', '이점쇄선'], ['LONG_DASH', '긴 파선'], ['CIRCLE', '원형 점선'], ['DOUBLE_SLIM', '이중선']];

const EMPTY = { autoLeft: false, autoRight: false, tabs: [] };

export function tabDefOf(env, ps) {
  const defs = env.doc.tabDefs;
  const d = defs && ps && defs[ps.tabDef];
  return d && !d.gap ? d : EMPTY;
}

// Width of the text after tab atom `j` up to the next tab or line break (for right/centre/decimal stops);
// `dec`: the width up to the first "." in it.
function followWidth(atoms, j) {
  let w = 0;
  let dec = null;
  for (let k = j + 1; k < atoms.length; k++) {
    const a = atoms[k];
    if (a.type === 'tab' || a.type === 'br') break;
    if (dec === null && a.type === 'ch' && a.ch === '.') dec = w;
    w += a.w;
  }
  return { w, dec: dec === null ? w : dec };
}

// The width of tab atom `j` when it starts at `x` of a line whose text starts at `x0` (both from the column's left edge),
// the line's right edge being `edge` (same origin). {w, leader, custom}.
export function tabWidth(atoms, j, x, x0, ps, env, edge, first) {
  const def = tabDefOf(env, ps);
  const sec = env.tabStop || 8000;
  const at = x0 + x; // where the tab character starts
  const rel = at - ps.left; // from the paragraph's left margin
  // a hanging paragraph (indent < 0) starts its later lines at left + |indent|: that is where the auto tab stops
  const hanging = def.autoLeft && first && ps.indent < 0 && rel < -ps.indent - 0.5;
  const stops = def.tabs;
  let stop = hanging ? { pos: -ps.indent, type: 'LEFT', leader: 'NONE' } : stops.find(s => s.pos > rel + 0.5);
  if (!stop && def.autoRight) {
    const to = edge - ps.left;
    if (to > rel + 0.5) stop = { pos: to, type: 'RIGHT', leader: 'NONE' };
  }
  if (!stop) {
    let w = (Math.floor(rel / sec) + 1) * sec - rel;
    if (w < sec / 8) w += sec;
    return { w, leader: 'NONE', custom: false };
  }
  const target = ps.left + stop.pos; // from the column's left edge
  let w = target - at;
  if (stop.type !== 'LEFT') {
    const f = followWidth(atoms, j);
    w -= stop.type === 'RIGHT' ? f.w : stop.type === 'CENTER' ? f.w / 2 : f.dec;
  }
  return { w: Math.max(w, 0), leader: stop.leader || 'NONE', custom: true };
}
