// Table features of round 3 as pure functions on a table item (see tables.js): 표 마당 (style presets), 표 자동 채우기
// (fill series), 표 뒤집기 / 행·열 바꾸기, 자릿점(천 단위 쉼표) and 소수점 자리 맞춤, and the data of 표로 차트 만들기.
// Nothing here touches the DOM, so tests run it with node (tests/table3_check.mjs, tests/table3_apply.mjs).
//
// Everything produces ordinary cells (borderFill ids, paragraphs, positions): the file formats have no table style
// object, so a preset is plain formatting that the dialog writes into the cells (see docs/editor-notes.md).
//
// `host` is what the editor offers for definitions that only grow: {doc, borderFillWith(baseId, change),
// derive(shapeTable, baseId, changes)}.

import * as T from './tables.js';
import { cellText, parseNumber, withText } from './tables2.js';

export { cellText };

// ============================================================== 표 마당 ==

const L = (type, width, color = '#000000') => ({ type, width, color });
const ACCENT = 'accent'; // a line colour that is the accent colour of the dialog
const NONE = { type: 'NONE' };

export const ROLES = [
  ['header', '제목 줄'], ['firstCol', '첫째 칸'], ['lastRow', '마지막 줄'], ['lastCol', '마지막 칸'],
  ['bandRows', '줄무늬 줄'], ['bandCols', '줄무늬 칸'],
];

// A preset: lines {outer | top bottom left right, innerH, innerV, headSep (under the header row), footSep (above the
// last row), firstSep (right of the first column), lastSep (left of the last column)}, fills {header, firstCol, lastRow,
// lastCol, bandRows, bandCols}: a colour '#rrggbb' or {tint: 0..1} (the accent colour mixed with white), and which of the
// options start on (`on`). The designs are our own.
export const PRESETS = [
  { id: 'grid', name: '바둑판', desc: '모든 선이 가는 실선인 기본 모양',
    lines: { outer: L('SOLID', 0.12), innerH: L('SOLID', 0.12), innerV: L('SOLID', 0.12) }, fills: {}, bold: [], on: [] },
  { id: 'head-shade', name: '제목 줄 음영', desc: '바깥 선은 굵게, 제목 줄에 회색 음영과 굵은 글자',
    lines: { outer: L('SOLID', 0.4), innerH: L('SOLID', 0.12), innerV: L('SOLID', 0.12), headSep: L('SOLID', 0.4) },
    fills: { header: '#e7e6e6' }, bold: ['header'], on: ['header'] },
  { id: 'zebra', name: '줄무늬 줄', desc: '안쪽 선 없이 한 줄씩 건너 음영',
    lines: { outer: L('SOLID', 0.4), innerH: NONE, innerV: NONE, headSep: L('SOLID', 0.25) },
    fills: { header: '#d9d9d9', bandRows: '#f2f2f2', lastRow: '#d9d9d9' }, bold: ['header'], on: ['header', 'bandRows'] },
  { id: 'first-col', name: '첫째 칸 강조', desc: '첫째 칸에 음영과 굵은 글자, 그 오른쪽에 굵은 선',
    lines: { outer: L('SOLID', 0.25), innerH: L('SOLID', 0.12), innerV: L('SOLID', 0.12), firstSep: L('SOLID', 0.5) },
    fills: { firstCol: '#ededed', header: '#ededed' }, bold: ['firstCol', 'header'], on: ['firstCol', 'header'] },
  { id: 'accent', name: '강조색 제목', desc: '고른 강조색의 선과 음영, 줄무늬',
    lines: { outer: L('SOLID', 0.5, ACCENT), innerH: L('SOLID', 0.12, ACCENT), innerV: L('SOLID', 0.12, ACCENT), headSep: L('SOLID', 0.5, ACCENT) },
    fills: { header: { tint: 0.4 }, bandRows: { tint: 0.1 }, firstCol: { tint: 0.2 }, lastRow: { tint: 0.25 } },
    bold: ['header'], on: ['header', 'bandRows'], accent: true },
  { id: 'double-outer', name: '바깥 이중선', desc: '표 바깥을 이중선으로, 안쪽은 가는 실선',
    lines: { outer: L('DOUBLE_SLIM', 0.5), innerH: L('SOLID', 0.12), innerV: L('SOLID', 0.12), headSep: L('SOLID', 0.4) },
    fills: {}, bold: ['header'], on: ['header'] },
  { id: 'no-vlines', name: '세로선 없음', desc: '가로선만 그리고 세로 안쪽 선과 양옆 선은 없앰',
    lines: { top: L('SOLID', 0.5), bottom: L('SOLID', 0.5), left: NONE, right: NONE, innerH: L('SOLID', 0.12), innerV: NONE, headSep: L('SOLID', 0.4) },
    fills: { header: '#f2f2f2' }, bold: ['header'], on: ['header'] },
  { id: 'three-rules', name: '세 줄 표', desc: '위, 제목 줄 아래, 아래에만 선을 그린 논문 모양',
    lines: { top: L('SOLID', 0.5), bottom: L('SOLID', 0.5), left: NONE, right: NONE, innerH: NONE, innerV: NONE,
      headSep: L('SOLID', 0.25), footSep: L('SOLID', 0.25) },
    fills: {}, bold: ['header', 'lastRow'], on: ['header'] },
  { id: 'dotted', name: '점선 안쪽', desc: '바깥은 실선, 안쪽은 점선',
    lines: { outer: L('SOLID', 0.4), innerH: L('DASH', 0.12, '#7f7f7f'), innerV: L('DASH', 0.12, '#7f7f7f'), headSep: L('SOLID', 0.4) },
    fills: { header: '#f2f2f2' }, bold: ['header'], on: ['header'] },
  { id: 'band-cols', name: '줄무늬 칸', desc: '세로로 한 칸씩 건너 강조색 음영',
    lines: { outer: L('SOLID', 0.4, ACCENT), innerH: NONE, innerV: NONE, headSep: L('SOLID', 0.25, ACCENT) },
    fills: { header: { tint: 0.4 }, bandCols: { tint: 0.12 }, firstCol: { tint: 0.25 } }, bold: ['header'],
    on: ['header', 'bandCols'], accent: true },
  { id: 'total', name: '합계 줄', desc: '마지막 줄 위에 이중선, 마지막 줄을 굵게',
    lines: { outer: L('SOLID', 0.25), innerH: L('SOLID', 0.12), innerV: L('SOLID', 0.12), headSep: L('SOLID', 0.4), footSep: L('DOUBLE_SLIM', 0.5) },
    fills: { header: '#d9d9d9', lastRow: '#f2f2f2' }, bold: ['header', 'lastRow'], on: ['header', 'lastRow'] },
  { id: 'shade-only', name: '음영만', desc: '선은 없애고 음영으로만 나눔',
    lines: { outer: NONE, innerH: NONE, innerV: NONE },
    fills: { header: '#d9d9d9', bandRows: '#f2f2f2', firstCol: '#e7e6e6' }, bold: ['header'], on: ['header', 'bandRows'] },
];

export const DEFAULT_ACCENT = '#2f5597';

export function presetOptions(preset, accent = DEFAULT_ACCENT) {
  const o = { text: true, accent };
  for (const [k] of ROLES) o[k] = preset.on.includes(k);
  return o;
}

const hex = n => Math.round(Math.max(0, Math.min(255, n))).toString(16).padStart(2, '0');

// The accent colour mixed with white: tint 1 is the colour itself.
export function tintOf(accent, tint) {
  const m = /^#([0-9a-f]{6})$/i.exec(accent) || /^#([0-9a-f]{6})$/i.exec(DEFAULT_ACCENT);
  const v = parseInt(m[1], 16);
  const ch = [(v >> 16) & 255, (v >> 8) & 255, v & 255].map(c => 255 - (255 - c) * tint);
  return `#${ch.map(hex).join('')}`;
}

// How a preset with `opts` ({header, firstCol, lastRow, lastCol, bandRows, bandCols, accent}) looks on a table of
// rows x cols grid cells: {cell(r, c) -> {fill, bold}, hEdge(k) -> line (k = 0..rows: the border above row k),
// vEdge(k) -> line (k = 0..cols)}. A line is {type, width, color} or {type: 'NONE'}.
export function resolveStyle(preset, opts, rows, cols) {
  const accent = opts.accent || DEFAULT_ACCENT;
  const ln = preset.lines;
  const line = spec => {
    if (!spec || spec.type === 'NONE') return { type: 'NONE' };
    return { type: spec.type, width: spec.width, color: spec.color === ACCENT ? accent : spec.color };
  };
  const pick = (...specs) => line(specs.find(s => s !== undefined));
  const top = pick(ln.top, ln.outer);
  const bottom = pick(ln.bottom, ln.outer);
  const left = pick(ln.left, ln.outer);
  const right = pick(ln.right, ln.outer);
  const colour = f => (typeof f === 'string' ? f : f ? tintOf(accent, f.tint) : null);
  const on = k => !!opts[k];
  const hdr = on('header');
  const lastRow = on('lastRow') && rows > 1;
  return {
    hEdge(k) {
      if (k <= 0) return top;
      if (k >= rows) return bottom;
      if (hdr && k === 1) return pick(ln.headSep, ln.innerH);
      if (lastRow && k === rows - 1) return pick(ln.footSep, ln.innerH);
      return pick(ln.innerH);
    },
    vEdge(k) {
      if (k <= 0) return left;
      if (k >= cols) return right;
      if (on('firstCol') && k === 1) return pick(ln.firstSep, ln.innerV);
      if (on('lastCol') && k === cols - 1) return pick(ln.lastSep, ln.innerV);
      return pick(ln.innerV);
    },
    cell(r, c) {
      const isHead = hdr && r === 0;
      const isFoot = lastRow && r === rows - 1 && !isHead;
      const isFirst = on('firstCol') && c === 0;
      const isLast = on('lastCol') && c === cols - 1 && cols > 1;
      let fill = null;
      if (isHead) fill = colour(preset.fills.header);
      else if (isFoot) fill = colour(preset.fills.lastRow);
      else if (isFirst) fill = colour(preset.fills.firstCol);
      else if (isLast) fill = colour(preset.fills.lastCol ?? preset.fills.firstCol);
      else if (on('bandRows') && (r - (hdr ? 1 : 0)) % 2 === 1) fill = colour(preset.fills.bandRows);
      else if (on('bandCols') && (c - (on('firstCol') ? 1 : 0)) % 2 === 1) fill = colour(preset.fills.bandCols);
      const bold = (isHead && preset.bold.includes('header')) || (isFoot && preset.bold.includes('lastRow'))
        || (isFirst && preset.bold.includes('firstCol')) || (isLast && preset.bold.includes('lastCol'));
      return { fill, bold: !!bold };
    },
  };
}

// `t` with the preset written into its cells: border fills (new ones are appended to doc.borderFills) and, when
// opts.text, the bold of the characters (new char shapes are appended to doc.charShapes). Cells keep everything else.
export function applyPreset(t, preset, opts, host) {
  const st = resolveStyle(preset, opts, t.rows, t.cols);
  const memo = new Map();
  const bolded = (cs, bold) => {
    const key = `${cs}/${bold}`;
    if (!memo.has(key)) memo.set(key, host.derive(host.doc.charShapes, cs, { bold }));
    return memo.get(key);
  };
  const lists = t.lists.map(c => {
    if (c.caption) return c;
    const { fill, bold } = st.cell(c.row, c.col);
    const sides = {
      top: st.hEdge(c.row), bottom: st.hEdge(c.row + c.rowSpan),
      left: st.vEdge(c.col), right: st.vEdge(c.col + c.colSpan),
    };
    const borderFill = host.borderFillWith(c.borderFill, { sides, fill });
    let paragraphs = c.paragraphs;
    if (opts.text) {
      paragraphs = c.paragraphs.map(p => {
        const items = p.items.map(it => ('t' in it ? (bolded(it.cs, bold) === it.cs ? it : { ...it, cs: bolded(it.cs, bold) }) : it));
        const ecs = bolded(p.ecs, bold);
        return ecs === p.ecs && items.every((it, i) => it === p.items[i]) ? p : { ...p, items, ecs };
      });
      if (paragraphs.every((p, i) => p === c.paragraphs[i])) paragraphs = c.paragraphs;
    }
    return borderFill === c.borderFill && paragraphs === c.paragraphs ? c : { ...c, borderFill, paragraphs };
  });
  return { ...t, lists };
}

// ============================================================ 자동 채우기 ==

const chars = s => [...s];
export const BUILTIN_LISTS = [
  { name: '요일', items: chars('월화수목금토일') },
  { name: '요일(긴 이름)', items: ['월요일', '화요일', '수요일', '목요일', '금요일', '토요일', '일요일'] },
  { name: '요일(영어)', items: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'] },
  { name: '달(영어)', items: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'] },
  { name: '천간', items: chars('갑을병정무기경신임계') },
  { name: '지지', items: chars('자축인묘진사오미신유술해') },
  { name: '가나다', items: chars('가나다라마바사아자차카타파하') },
  { name: '자음', items: chars('ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ') },
  { name: '동그라미 숫자', items: chars('①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳') },
  { name: '괄호 숫자', items: chars('⑴⑵⑶⑷⑸⑹⑺⑻⑼⑽⑾⑿⒀⒁⒂⒃⒄⒅⒆⒇') },
  { name: '동그라미 가나다', items: chars('㉮㉯㉰㉱㉲㉳㉴㉵㉶㉷㉸㉹㉺㉻') },
  { name: '동그라미 자음', items: chars('㉠㉡㉢㉣㉤㉥㉦㉧㉨㉩㉪㉫㉬㉭') },
  { name: '영문 대문자', items: chars('ABCDEFGHIJKLMNOPQRSTUVWXYZ') },
  { name: '영문 소문자', items: chars('abcdefghijklmnopqrstuvwxyz') },
];

const ROMAN = [[1000, 'M'], [900, 'CM'], [500, 'D'], [400, 'CD'], [100, 'C'], [90, 'XC'], [50, 'L'], [40, 'XL'], [10, 'X'], [9, 'IX'], [5, 'V'], [4, 'IV'], [1, 'I']];
export const toRoman = n => {
  let s = '';
  for (const [v, r] of ROMAN) while (n >= v) { s += r; n -= v; }
  return s;
};
const ROMAN_VALUE = { I: 1, V: 5, X: 10, L: 50, C: 100, D: 500, M: 1000 };
export function fromRoman(text) {
  if (!/^[IVXLCDM]+$/.test(text)) return null;
  let n = 0;
  for (let i = 0; i < text.length; i++) {
    const v = ROMAN_VALUE[text[i]];
    n += (ROMAN_VALUE[text[i + 1]] || 0) > v ? -v : v;
  }
  return n >= 1 && n <= 3999 && toRoman(n) === text ? n : null;
}

const decimalsOf = s => (s.includes('.') ? s.split('.')[1].length : 0);
const addCommas = s => s.replace(/\B(?=(\d{3})+(?!\d))/g, ',');

// "1,234.50" -> {v, decimals, commas}; null when the text is no plain number.
function plainNumber(text) {
  const m = /^([+-]?)(\d[\d,]*)(\.\d+)?$/.exec(text);
  if (!m) return null;
  if (m[2].includes(',') && !/^\d{1,3}(,\d{3})+$/.test(m[2])) return null;
  if (!m[2].includes(',') && m[2].length > 1 && m[2][0] === '0' && !m[3]) return null; // "007" is a code, not a number
  const v = Number(`${m[1]}${m[2].replace(/,/g, '')}${m[3] || ''}`);
  return Number.isFinite(v) ? { v, decimals: decimalsOf(m[3] || ''), commas: m[2].includes(',') } : null;
}

const fixNum = (v, decimals, commas) => {
  let s = (Math.round(v * 10 ** decimals) / 10 ** decimals).toFixed(decimals);
  if (/^-0(\.0*)?$/.test(s)) s = s.slice(1);
  if (commas) {
    const neg = s.startsWith('-');
    const [i, f] = (neg ? s.slice(1) : s).split('.');
    s = `${neg ? '-' : ''}${addCommas(i)}${f !== undefined ? `.${f}` : ''}`;
  }
  return s;
};

// "2026-01-31", "2026.1.31", "2026. 1. 31.", "2026년 1월 31일": {y, m, d, a, b, tail, pad} (a and b are the texts
// between the three numbers, kept as they were) or null.
export function parseDate(text) {
  const m = /^(\d{4})(\D{1,3}?)(\d{1,2})(\D{1,3}?)(\d{1,2})(\D*)$/.exec(text);
  if (!m) return null;
  const [y, mo, d] = [Number(m[1]), Number(m[3]), Number(m[5])];
  if (y < 1000 || mo < 1 || mo > 12 || d < 1 || d > daysIn(y, mo)) return null;
  return { y, m: mo, d, a: m[2], b: m[4], tail: m[6], pad: (m[3].length === 2 && m[5].length === 2 && !/[년월일]/.test(m[2] + m[4] + m[6])) || m[3][0] === '0' || m[5][0] === '0' };
}
const daysIn = (y, m) => new Date(Date.UTC(y, m, 0)).getUTCDate();
const dayNumber = ({ y, m, d }) => Math.round(Date.UTC(y, m - 1, d) / 86400000);
const isMonthEnd = x => x.d === daysIn(x.y, x.m);

function formatDate(proto, y, m, d) {
  const p = n => (proto.pad ? String(n).padStart(2, '0') : String(n));
  return `${String(y).padStart(4, '0')}${proto.a}${p(m)}${proto.b}${p(d)}${proto.tail}`;
}

// The value at position `i` of the series that starts with `seeds` (texts): a function i -> text or null.
// Order of recognition: numbers, dates, the lists (the user's first), roman numerals, a number inside text, then the
// seeds repeated.
export function makeSeries(seeds, userLists = []) {
  const n = seeds.length;
  const repeat = i => seeds[i % n];
  if (seeds.some(s => s.includes('\n'))) return repeat;

  const nums = seeds.map(plainNumber);
  if (nums.every(Boolean)) {
    const step = n >= 2 ? nums[1].v - nums[0].v : 1;
    const decimals = Math.max(...nums.map(x => x.decimals), decimalsOf(String(Math.round(step * 1e9) / 1e9)));
    const commas = nums.some(x => x.commas);
    return i => fixNum(nums[0].v + step * i, decimals, commas);
  }

  const dates = seeds.map(parseDate);
  if (dates.every(Boolean) && dates.every(d => d.a === dates[0].a && d.b === dates[0].b && d.tail === dates[0].tail)) {
    const d0 = dates[0];
    if (n >= 2) {
      const d1 = dates[1];
      const months = (d1.y - d0.y) * 12 + d1.m - d0.m;
      const bothEnd = isMonthEnd(d0) && isMonthEnd(d1);
      if (months !== 0 && (bothEnd || d0.d === d1.d)) {
        return i => {
          const idx = d0.y * 12 + d0.m - 1 + months * i;
          const y = Math.floor(idx / 12);
          const m = (idx % 12 + 12) % 12 + 1;
          const last = daysIn(y, m);
          return formatDate(d0, y, m, bothEnd ? last : Math.min(d0.d, last));
        };
      }
      const days = dayNumber(d1) - dayNumber(d0);
      return i => {
        const dt = new Date((dayNumber(d0) + days * i) * 86400000);
        return formatDate(d0, dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate());
      };
    }
    return i => {
      const dt = new Date((dayNumber(d0) + i) * 86400000);
      return formatDate(d0, dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate());
    };
  }

  for (const list of [...userLists.map(items => ({ items })), ...BUILTIN_LISTS]) {
    const at = seeds.map(s => list.items.indexOf(s));
    if (at.some(k => k < 0)) continue;
    const len = list.items.length;
    const step = n >= 2 ? ((at[1] - at[0]) % len + len) % len : 1;
    return i => list.items[((at[0] + step * i) % len + len) % len];
  }

  const roman = seeds.map(s => fromRoman(s.toUpperCase()));
  const lower = seeds.every(s => s === s.toLowerCase());
  if (roman.every(r => r !== null) && seeds.every(s => s === s.toUpperCase() || lower) && !seeds.some(s => /\d/.test(s))) {
    const step = n >= 2 ? roman[1] - roman[0] : 1;
    return i => {
      const v = roman[0] + step * i;
      if (v < 1 || v > 3999) return null;
      return lower ? toRoman(v).toLowerCase() : toRoman(v);
    };
  }

  const parts = seeds.map(s => /^(.*?)(\d+)(\D*)$/s.exec(s));
  if (parts.every(Boolean) && parts.every(p => p[1] === parts[0][1] && p[3] === parts[0][3])) {
    const [, prefix, , suffix] = parts[0];
    const vals = parts.map(p => Number(p[2]));
    const step = n >= 2 ? vals[1] - vals[0] : 1;
    const width = parts.some(p => p[2].length > 1 && p[2][0] === '0') ? Math.max(...parts.map(p => p[2].length)) : 0;
    const cycle = prefix === '' && suffix === '월' ? 12 : prefix === '' && (suffix === '분기' || suffix === '사분기') ? 4 : 0;
    if (!cycle || vals.every(v => v >= 1 && v <= cycle)) {
      return i => {
        let v = vals[0] + step * i;
        if (cycle) v = ((v - 1) % cycle + cycle) % cycle + 1;
        if (v < 0) return null;
        return `${prefix}${String(v).padStart(width, '0')}${suffix}`;
      };
    }
  }
  return repeat;
}

// What to write where. `rect` is the block ({r0, c0, r1, c1}). direction 'down' (each column is a series that starts
// at the top of the block), 'right' (each row starts at the left) or 'auto' (down when the block is at least as tall as
// wide, in a one-row block right). mode 'empty': only empty cells beyond the first ones are filled; 'all': every cell
// beyond the first ones. -> {writes: [{cell, text}], direction} or {error}
export function fillPlan(t, rect, { direction = 'auto', mode = 'empty', lists = [] } = {}) {
  const r = T.expandRect(t, rect);
  const rows = r.r1 - r.r0 + 1;
  const cols = r.c1 - r.c0 + 1;
  if (rows * cols < 2) return { error: '채울 셀을 블록으로 지정하세요.' };
  const dir = direction === 'auto' ? (rows === 1 ? 'right' : cols === 1 ? 'down' : rows >= cols ? 'down' : 'right') : direction;
  const g = T.gridOf(t);
  const writes = [];
  const used = new Set();
  const lineCells = k => {
    const out = [];
    if (dir === 'down') for (let y = r.r0; y <= r.r1; y++) out.push(g.owner[y][r.c0 + k]);
    else for (let q = r.c0; q <= r.c1; q++) out.push(g.owner[r.r0 + k][q]);
    return out.filter((c, i, a) => c !== a[i - 1]);
  };
  const text = c => cellText(c).trim();
  let seen = false;
  for (let k = 0; k < (dir === 'down' ? cols : rows); k++) {
    const cells = lineCells(k);
    const seeds = [];
    while (seeds.length < 2 && seeds.length < cells.length && text(cells[seeds.length]) !== '') seeds.push(text(cells[seeds.length]));
    if (!seeds.length) continue;
    seen = true;
    const at = makeSeries(seeds, lists);
    for (let i = seeds.length; i < cells.length; i++) {
      const c = cells[i];
      if (used.has(c) || (mode === 'empty' && text(c) !== '')) continue;
      const v = at(i);
      if (v === null || v === undefined) continue;
      used.add(c);
      if (v !== text(c)) writes.push({ cell: c, text: v });
    }
    for (const c of cells.slice(0, seeds.length)) used.add(c);
  }
  if (!seen) return { error: `블록의 ${dir === 'down' ? '첫째 줄' : '첫째 칸'}에 처음 값을 넣으세요.` };
  if (!writes.length) return { error: '채울 셀이 없습니다.' };
  return { writes, direction: dir };
}

export function writeCells(t, writes) {
  const by = new Map(writes.map(w => [w.cell, w.text]));
  return { ...t, lists: t.lists.map(l => (by.has(l) ? withText(l, by.get(l)) : l)) };
}

export const LIST_LIMITS = { lists: 50, items: 200, text: 100 };

// The user lists from the text of the dialog: one list per line, the items cut at commas (or, with no comma, at
// spaces). -> {lists: [[...]]} or {error}
export function parseUserLists(text) {
  const lists = [];
  for (const raw of String(text).split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const items = (line.includes(',') ? line.split(',') : line.split(/\s+/)).map(s => s.trim()).filter(Boolean);
    if (new Set(items).size !== items.length) return { error: `목록에 같은 항목이 두 번 있습니다: ${line.slice(0, 30)}` };
    if (items.length < 2) return { error: `목록에는 항목이 둘 이상 있어야 합니다: ${line.slice(0, 30)}` };
    if (items.length > LIST_LIMITS.items || items.some(s => s.length > LIST_LIMITS.text)) return { error: '목록이 너무 깁니다.' };
    lists.push(items);
  }
  if (lists.length > LIST_LIMITS.lists) return { error: `목록은 ${LIST_LIMITS.lists}개까지 둘 수 있습니다.` };
  return { lists };
}

// ================================================== 뒤집기, 행/열 바꾸기 ==

const MAX_COLS = 256;

function swapSides(host, id, pairs) {
  const b = host.doc.borderFills[id];
  if (!b) return id;
  const sides = {};
  for (const [x, y] of pairs) {
    sides[x] = { ...b.sides[y] };
    sides[y] = { ...b.sides[x] };
  }
  return host.borderFillWith(id, { sides });
}
const SIDE_PAIRS = { h: [['left', 'right']], v: [['top', 'bottom']], t: [['left', 'top'], ['right', 'bottom']] };
const swapMargin = (m, kind) => {
  if (!m) return m;
  if (kind === 'h') return [m[1], m[0], m[2], m[3]];
  if (kind === 'v') return [m[0], m[1], m[3], m[2]];
  return [m[2], m[3], m[0], m[1]];
};

// The borders of the cell's zones (셀 영역) are mirrored with the table, like the cell's own.
const swapZones = (host, c, kind) => (c.zones ? { zones: c.zones.map(([n, bf]) => [n, swapSides(host, bf, SIDE_PAIRS[kind])]) } : {});

const wholeOf = (t, r) => r.r0 === 0 && r.c0 === 0 && r.r1 === t.rows - 1 && r.c1 === t.cols - 1;

// The table turned over: kind 'h' (left <-> right), 'v' (top <-> bottom) or 't' (rows <-> columns). A block that is
// not the whole table swaps contents and cell formatting between mirrored cells and needs a mirror-symmetric set of
// merged cells (and, for 't', a square block). -> {table} or {error}
export function turnTable(t, kind, rect, host) {
  const r = rect ? T.expandRect(t, rect) : { r0: 0, c0: 0, r1: t.rows - 1, c1: t.cols - 1 };
  const g = T.gridOf(t);
  if (wholeOf(t, r)) {
    if (kind === 't') {
      if (t.rows > MAX_COLS) return { error: `줄이 ${MAX_COLS}개를 넘는 표는 줄과 칸을 바꿀 수 없습니다.` };
      const cells = g.cells.map(c => ({
        ...c, row: c.col, col: c.row, rowSpan: c.colSpan, colSpan: c.rowSpan, header: false,
        borderFill: swapSides(host, c.borderFill, SIDE_PAIRS.t), margin: swapMargin(c.margin, 't'), ...swapZones(host, c, 't'),
      }));
      const width = Math.max(t.width, t.rows);
      const each = Math.floor(width / t.rows);
      const colW = Array.from({ length: t.rows }, (_, i) => (i === t.rows - 1 ? width - each * (t.rows - 1) : each));
      const avg = Math.max(Math.round(g.rowH.reduce((a, b) => a + b, 0) / t.rows), T.MIN_HEIGHT);
      return { geometry: true, table: T.finish(t, cells, colW, Array.from({ length: t.cols }, () => avg)) };
    }
    const horizontal = kind === 'h';
    const cells = g.cells.map(c => ({
      ...c, ...(horizontal ? { col: t.cols - c.col - c.colSpan } : { row: t.rows - c.row - c.rowSpan, header: false }),
      borderFill: swapSides(host, c.borderFill, SIDE_PAIRS[kind]), margin: swapMargin(c.margin, kind), ...swapZones(host, c, kind),
    }));
    return { geometry: true, table: T.finish(t, cells, horizontal ? g.colW.slice().reverse() : g.colW, horizontal ? g.rowH : g.rowH.slice().reverse()) };
  }
  if (kind === 't' && r.r1 - r.r0 !== r.c1 - r.c0) {
    return { error: '행/열 바꾸기는 표 전체이거나, 줄 수와 칸 수가 같은 블록에서만 쓸 수 있습니다.' };
  }
  const inside = T.cellsIn(t, r);
  const slotAt = (row, col, rs, cs) => inside.find(c => c.row === row && c.col === col && c.rowSpan === rs && c.colSpan === cs);
  const mirror = c => {
    if (kind === 'h') return slotAt(c.row, r.c0 + r.c1 - (c.col + c.colSpan - 1), c.rowSpan, c.colSpan);
    if (kind === 'v') return slotAt(r.r0 + r.r1 - (c.row + c.rowSpan - 1), c.col, c.rowSpan, c.colSpan);
    return slotAt(r.r0 + c.col - r.c0, r.c0 + c.row - r.r0, c.colSpan, c.rowSpan);
  };
  const from = new Map();
  for (const c of inside) {
    const m = mirror(c);
    if (!m) return { error: '블록 안에 합친 셀의 모양이 뒤집은 뒤와 맞지 않는 곳이 있어 뒤집을 수 없습니다. 표 전체를 뒤집거나, 합친 셀이 대칭이 되도록 블록을 지정하세요.' };
    from.set(c, m);
  }
  const lists = t.lists.map(c => {
    const src = from.get(c);
    if (!src) return c;
    return { ...c, paragraphs: src.paragraphs, vAlign: src.vAlign, margin: swapMargin(src.margin, kind), protect: src.protect, oneLine: src.oneLine,
      borderFill: swapSides(host, src.borderFill, SIDE_PAIRS[kind]) };
  });
  return { geometry: false, table: { ...t, lists } };
}

// ============================================== 자릿점 넣기/빼기, 소수점 ==

const NUM_TEXT = /^(\s*)(\(?)([₩$€£¥￦]?)([+-]?)(\d[\d,]*)(\.\d*)?(\)?)((?:\s?(?:천원|만원|억원|원|%|달러|명|개|건|점|배|억|만|천))?)(\s*)$/;

// The text of a number cell reformatted: commas 'add' | 'remove' | null (keep), decimals an integer or null (keep).
// null when the text is not a number or nothing changes.
export function reformatNumber(text, { commas = null, decimals = null } = {}) {
  const m = NUM_TEXT.exec(text);
  if (!m) return null;
  const [, lead, open, cur, sign, intRaw, fracRaw, close, unit, trail] = m;
  if (!open !== !close) return null;
  if (intRaw.includes(',') && !/^\d{1,3}(,\d{3})+$/.test(intRaw)) return null;
  const intDigits = intRaw.replace(/,/g, '');
  if (intDigits.length > 30) return null;
  if (intDigits.length > 1 && intDigits[0] === '0' && !intRaw.includes(',')) return null; // codes like 007
  let frac = fracRaw ? fracRaw.slice(1) : '';
  let whole = intDigits;
  if (decimals !== null && frac.length !== decimals) {
    if (frac.length < decimals) frac = frac.padEnd(decimals, '0');
    else {
      const scale = 10n ** BigInt(frac.length - decimals);
      const all = BigInt(whole + frac);
      let q = all / scale;
      if ((all % scale) * 2n >= scale) q += 1n;
      const s = q.toString().padStart(decimals + 1, '0');
      whole = s.slice(0, s.length - decimals);
      frac = s.slice(s.length - decimals);
    }
  }
  const useCommas = commas === 'add' ? true : commas === 'remove' ? false : intRaw.includes(',');
  const dot = decimals === null ? (fracRaw === undefined ? '' : `.${frac}`) : decimals === 0 ? '' : `.${frac}`;
  const zero = /^0*$/.test(whole + frac);
  const out = `${lead}${open}${cur}${zero ? '' : sign}${useCommas ? addCommas(whole) : whole}${dot}${close}${unit}${trail}`;
  return out === text ? null : out;
}

// The number cells of the block (or the cells of `cells`) reformatted. -> {writes, skipped, numbers}
export function numberFormatPlan(cells, opts) {
  const writes = [];
  let numbers = 0;
  let skipped = 0;
  for (const c of cells) {
    const text = cellText(c);
    if (NUM_TEXT.test(text)) numbers += 1;
    const out = reformatNumber(text, opts);
    if (out === null) continue;
    const runs = c.paragraphs[0].items.filter(i => 't' in i);
    if (c.paragraphs.length !== 1 || runs.length !== 1 || c.paragraphs[0].items.length !== 1) { skipped += 1; continue; }
    writes.push({ cell: c, text: out });
  }
  return { writes, numbers, skipped };
}

// ================================================================= 차트 ==

const clean = (s, limit) => [...String(s)].filter(ch => ch.charCodeAt(0) >= 32 || ch === '\t').join('').replace(/\s+/g, ' ').trim().slice(0, limit);

// A number of a chart's data as written in a cell: "1,234.5", "(7)", "₩1,000", "-$3", "45%", "12원"; else null. (A
// percentage is the number that is written.)
export function parseChartNumber(text) {
  const t = String(text).trim();
  const plain = parseNumber(t);
  if (plain !== null) return plain;
  const m = NUM_TEXT.exec(t.replace(/^([+-])([₩$€£¥￦])/, '$2$1'));
  if (!m) return null;
  const [, , open, , sign, intRaw, fracRaw, close] = m;
  if (!open !== !close || (intRaw.includes(',') && !/^\d{1,3}(,\d{3})+$/.test(intRaw))) return null;
  const v = Number(`${sign}${intRaw.replace(/,/g, '')}${fracRaw || ''}`);
  return Number.isFinite(v) ? (open ? -v : v) : null;
}

// The data of a chart made from the table (or the block): the first row and the first column are labels.
// opts.byRow: the rows are the series. -> {categories, series: [{name, values, color: null}]} or {error}
export function chartData(t, rect, { byRow = false } = {}) {
  const single = rect && rect.r0 === rect.r1 && rect.c0 === rect.c1;
  const r = rect && !single ? T.expandRect(t, rect) : { r0: 0, c0: 0, r1: t.rows - 1, c1: t.cols - 1 };
  const rows = r.r1 - r.r0 + 1;
  const cols = r.c1 - r.c0 + 1;
  if (rows < 2 || cols < 2) return { error: '차트를 만들려면 제목이 되는 첫 줄·첫 칸 말고도 데이터가 있는 줄과 칸이 하나 이상 있어야 합니다.' };
  const g = T.gridOf(t);
  const at = (y, q) => g.owner[r.r0 + y][r.c0 + q];
  for (let y = 0; y < rows; y++) for (let q = 0; q < cols; q++) if (at(y, q).rowSpan > 1 || at(y, q).colSpan > 1) {
    return { error: '합쳐진 셀이 있어 차트를 만들 수 없습니다.' };
  }
  const label = (y, q) => clean(cellText(at(y, q)), 100);
  const grid = [];
  let any = false;
  for (let y = 1; y < rows; y++) {
    const line = [];
    for (let q = 1; q < cols; q++) {
      const text = cellText(at(y, q)).trim();
      if (text === '') { line.push(null); continue; }
      const v = parseChartNumber(text);
      if (v === null || Math.abs(v) >= 1e15) {
        return { error: `숫자가 아닌 값이 있어 차트를 만들 수 없습니다: "${clean(text, 20)}" (${r.r0 + y + 1}째 줄, ${r.c0 + q + 1}째 칸)` };
      }
      any = true;
      line.push(v);
    }
    grid.push(line);
  }
  if (!any) return { error: '데이터 영역에 숫자가 없어 차트를 만들 수 없습니다.' };
  const rowLabels = Array.from({ length: rows - 1 }, (_, y) => label(y + 1, 0));
  const colLabels = Array.from({ length: cols - 1 }, (_, q) => label(0, q + 1));
  let categories;
  let series;
  if (byRow) {
    categories = colLabels.map((s, i) => s || `항목 ${i + 1}`);
    series = grid.map((line, y) => ({ name: rowLabels[y] || `계열 ${y + 1}`, values: line, color: null }));
  } else {
    categories = rowLabels.map((s, i) => s || `항목 ${i + 1}`);
    series = colLabels.map((s, q) => ({ name: s || `계열 ${q + 1}`, values: grid.map(line => line[q]), color: null }));
  }
  if (categories.length > 500 || series.length > 50) return { error: '차트에는 항목 500개, 계열 50개까지 넣을 수 있습니다.' };
  return { categories, series, range: r };
}
