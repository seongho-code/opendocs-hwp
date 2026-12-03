// Run by tests/test_editor_table3.py with node: the pure functions of js/tables3.js on small tables.
import * as X from '../src/opendocs_hwp/app/static/js/tables3.js';
import * as T from '../src/opendocs_hwp/app/static/js/tables.js';

const out = {};
const series = (seeds, n, lists = []) => { const f = X.makeSeries(seeds, lists); return Array.from({ length: n }, (_, i) => f(i + seeds.length)); };
out.num = series(['1', '2'], 3);
out.num10 = series(['10', '20'], 3);
out.dec = series(['1.5', '2.0'], 3);
out.single = series(['5'], 3);
out.neg = series(['-2', '-4'], 2);
out.comma = series(['1,000', '2,000'], 2);
out.text = series(['1번'], 3);
out.jang = series(['제1장', '제2장'], 3);
out.pad = series(['001'], 3);
out.days = series(['월'], 8);
out.daysLong = series(['토요일'], 3);
out.months = series(['11월'], 4);
out.quarters = series(['3분기'], 4);
out.ganji = series(['임'], 3);
out.gana = series(['하'], 2);
out.circled = series(['①', '②'], 3);
out.upper = series(['A', 'B'], 3);
out.lower = series(['x'], 3);
out.roman = series(['I', 'II'], 3);
out.romanLower = series(['iii', 'iv'], 2);
out.date = series(['2026-01-01'], 3);
out.dateEnd = series(['2026.1.31'], 3);
out.dateMonthEnd = series(['2026-01-31', '2026-02-28'], 3);
out.dateMonth = series(['2026-01-15', '2026-02-15'], 3);
out.dateWeek = series(['2026-01-01', '2026-01-08'], 3);
out.dateKo = series(['2026년 12월 30일'], 3);
out.dateYear = series(['2026-12-31'], 2);
out.plainText = series(['합계'], 3);
out.cycle = series(['가', '합계'], 4, []);
out.user = series(['소', '중'], 4, [['소', '중', '대']]);
out.nan = series(['abc', '12x'], 3);
out.leap = series(['2028-02-28'], 2);
out.quarterWrap = series(['Q3'], 2);

// numbers in cells
const R = (text, o) => X.reformatNumber(text, o);
out.fmt = [R('1234567', { commas: 'add' }), R('-1234.5', { commas: 'add' }), R('1,234,567', { commas: 'remove' }), R('1,234', { commas: 'add' }),
  R('₩1234567원', { commas: 'add' }), R('(1234)', { commas: 'add' }), R('12', { commas: 'add' }), R('abc', { commas: 'add' }), R('007', { commas: 'add' }),
  R('1,2', { commas: 'add' }), R('1234.5', { decimals: 2 }), R('1234.567', { decimals: 1 }), R('0.005', { decimals: 2 }), R('2.5', { decimals: 0 }),
  R('1234.5', { commas: 'add', decimals: 2 }), R('-0.001', { decimals: 2 }), R('12%', { decimals: 1 }), R('3.14159', { decimals: 3 }), R('9.999', { decimals: 2 }),
  R('1,000', { commas: 'add' })];

// plans on a table
const cell = (row, col, text, extra = {}) => ({ tmp: `c${row}${col}`, row, col, rowSpan: 1, colSpan: 1, width: 1000, height: 300, margin: null, borderFill: 1, vAlign: 'CENTER', header: false,
  paragraphs: [{ ps: 0, st: 0, ecs: 0, items: text ? [{ t: text, cs: 0 }] : [], tmp: `p${row}${col}` }], ...extra });
const table = (rows, cols, texts) => {
  const lists = [];
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) lists.push(cell(r, c, texts[r]?.[c] ?? ''));
  return { kind: 'table', rows, cols, width: 1000 * cols, height: 300 * rows, lists, borderFill: 1 };
};
const grid = t => { const g = Array.from({ length: t.rows }, () => Array(t.cols).fill('')); for (const c of T.cellList(t)) g[c.row][c.col] = X.cellText(c); return g; };
{
  const t = table(4, 3, [['1', '월', ''], ['2', '', ''], ['', '', ''], ['', '', '']]);
  const p = X.fillPlan(t, { r0: 0, c0: 0, r1: 3, c1: 2 }, {});
  out.fillDown = grid(X.writeCells(t, p.writes));
  const t2 = table(3, 4, [['a1', 'a2', '', ''], ['', '', '', ''], ['3', '', '', '']]);
  const p2 = X.fillPlan(t2, { r0: 0, c0: 0, r1: 2, c1: 3 }, { direction: 'right' });
  out.fillRight = grid(X.writeCells(t2, p2.writes));
  const p3 = X.fillPlan(t2, { r0: 0, c0: 0, r1: 0, c1: 3 }, {});
  out.fillAuto = [p3.direction, grid(X.writeCells(t2, p3.writes))[0]];
  const t4 = table(4, 1, [['1'], ['2'], ['x'], ['']]);
  out.fillEmpty = grid(X.writeCells(t4, X.fillPlan(t4, { r0: 0, c0: 0, r1: 3, c1: 0 }, { mode: 'empty' }).writes)).map(r => r[0]);
  out.fillAll = grid(X.writeCells(t4, X.fillPlan(t4, { r0: 0, c0: 0, r1: 3, c1: 0 }, { mode: 'all' }).writes)).map(r => r[0]);
  out.fillNoSeed = X.fillPlan(table(3, 1, [[''], [''], ['']]), { r0: 0, c0: 0, r1: 2, c1: 0 }, {}).error;
  out.fillOne = X.fillPlan(table(3, 1, [['1'], [''], ['']]), { r0: 0, c0: 0, r1: 0, c1: 0 }, {}).error;
}
// chart data
{
  const t = table(3, 3, [['', 'A', 'B'], ['x', '1', '2.5'], ['y', '3', '']]);
  out.chart = X.chartData(t, null);
  out.chartRow = X.chartData(t, null, { byRow: true });
  out.chartBad = X.chartData(table(2, 2, [['', 'A'], ['x', 'abc']]), null).error;
  out.chartSmall = X.chartData(table(1, 3, [['a', 'b', 'c']]), null).error;
  out.chartEmpty = X.chartData(table(2, 2, [['', 'A'], ['x', '']]), null).error;
}
// user lists
out.lists = [X.parseUserLists('소, 중, 대\n봄 여름 가을 겨울\n'), X.parseUserLists('a'), X.parseUserLists('a,a,b')].map(r => (r.error ? '!' : r.lists));
// style resolve
{
  const p = X.PRESETS.find(x => x.id === 'zebra');
  const st = X.resolveStyle(p, { header: true, bandRows: true }, 5, 3);
  out.zebra = [0, 1, 2, 3, 4].map(r => st.cell(r, 0).fill);
  out.presets = X.PRESETS.map(x => x.id);
  out.tint = X.tintOf('#000000', 0.5);
}
console.log(JSON.stringify(out));
