// Run by tests/test_fuzz_endpoints.py with node: random formulas (deep nesting, huge numbers, odd characters, cyclic
// cell references) through the formula language of js/formula.js. Prints {"problems": [...], "runs": n} as the last line.
// Usage: node formula_fuzz.mjs <seed> <count>
import * as F from '../src/opendocs_hwp/app/static/js/formula.js';

let state = Number(process.argv[2] || 1) >>> 0 || 1;
const rand = () => { state = (Math.imul(state, 1664525) + 1013904223) >>> 0; return state / 2 ** 32; };
const pick = a => a[Math.floor(rand() * a.length)];
const int = (lo, hi) => lo + Math.floor(rand() * (hi - lo + 1));
const count = Number(process.argv[3] || 300);

const NUMS = ['0', '1', '2', '3.5', '.5', '1e308', '1e309', '9'.repeat(400), '1e-400', '0.000001', '123456789012345678901234567890', '1e2', '1E+5', '2e', '1..2', '0x10'];
const FN = ['SUM', 'AVG', 'AVERAGE', 'PRODUCT', 'MIN', 'MAX', 'COUNT', 'ABS', 'INT', 'TRUNC', 'ROUND', 'ROUNDUP', 'ROUNDDOWN', 'SQRT', 'MOD', 'POW', 'POWER',
  'EXP', 'LN', 'LOG', 'SIGN', 'IF', 'AND', 'OR', 'NOT', 'PI', 'NOPE', 'sum', 'Sum'];
const REFS = ['A1', 'B2', 'C3', 'D4', 'Z99', 'AA1', 'A0', 'A1:B2', 'B2:A1', 'A1:A', 'ABOVE', 'LEFT', 'RIGHT', 'BELOW', 'above', 'A1:Z999', 'XFD1048576', 'A99999999999999999999'];
const OPS = ['+', '-', '*', '/', '^', '<', '>', '<=', '>=', '=', '<>', '==', '!=', '%', ',', ';', ':', '(', ')', '$', '#', '"', "'", '\\', '😀', '\u0000', '한', '\n', '\t', ' '];

function atom(depth) {
  const r = rand();
  if (depth > 5 || r < 0.3) return pick(NUMS);
  if (r < 0.5) return pick(REFS.filter(x => !x.includes(':') && !['ABOVE', 'LEFT', 'RIGHT', 'BELOW', 'above'].includes(x)));
  if (r < 0.75) {
    const n = int(0, 4);
    const args = [];
    for (let i = 0; i < n; i++) args.push(rand() < 0.4 ? pick(REFS) : expr(depth + 1));
    return `${pick(FN)}(${args.join(pick([',', ';', ', ']))})`;
  }
  if (r < 0.85) return `(${expr(depth + 1)})`;
  if (r < 0.92) return `-${atom(depth + 1)}`;
  return `${atom(depth + 1)}%`;
}
function expr(depth = 0) {
  let s = atom(depth);
  for (let i = int(0, 3); i > 0; i--) s += pick(['+', '-', '*', '/', '^', '<', '>=', '=', '<>']) + atom(depth + 1);
  return s;
}
function noise() {
  let s = '';
  for (let i = int(1, 12); i > 0; i--) s += rand() < 0.5 ? pick(OPS) : pick(NUMS.concat(FN, REFS));
  return s;
}
function deep() {
  const n = pick([100, 1000, 5000, 20000, 100000, 1000000]);
  switch (int(0, 6)) {
    case 0: return '='.concat('('.repeat(n), '1', ')'.repeat(n));
    case 1: return '='.concat('-'.repeat(n), '1');
    case 2: return '='.concat('SUM('.repeat(n), '1', ')'.repeat(n));
    case 3: return '='.concat('2^'.repeat(n), '2');
    case 4: return '='.concat(Array(n).fill('1').join('+'));
    case 5: return '='.concat('1', '%'.repeat(n));
    default: return '='.concat('IF(1,'.repeat(n), '1', ',1)'.repeat(n));
  }
}

const problems = [];
const record = (what, text, err) => problems.push(`${what}: ${String(text).slice(0, 80)}${String(text).length > 80 ? `... (${String(text).length} chars)` : ''} -> ${err}`);
let runs = 0;

function env(rows, cols, grid) {
  const memo = new Map();
  const IN = Symbol('in progress');
  const value = (r, c) => {
    const k = `${r},${c}`;
    if (memo.has(k)) {
      const v = memo.get(k);
      if (v === IN) throw new F.FormulaError('순환 참조');
      if (v instanceof F.FormulaError) throw v;
      return v;
    }
    const src = grid[r][c];
    if (!src.startsWith('=')) { const n = F.parseCellNumber(src); memo.set(k, n); return n; }
    memo.set(k, IN);
    try {
      const v = F.evaluate(src, e(r, c));
      memo.set(k, v);
      return v;
    } catch (x) {
      if (x instanceof F.FormulaError) memo.set(k, x);
      else memo.delete(k);
      throw x;
    }
  };
  const e = (r, c) => ({ rows, cols, row: r, col: c, number: (rr, cc) => value(rr, cc) });
  return { e, value };
}

function one(text, e0) {
  runs++;
  const t0 = Date.now();
  try {
    const bad = F.checkSyntax(text);
    if (bad !== null && typeof bad !== 'string') record('checkSyntax', text, 'not a string');
    F.parseCommand(text);
    F.parseCommand(F.buildCommand(text, { comma: rand() < 0.5, decimals: pick([null, 0, 2, 8]) }));
    let refs = null;
    try { refs = F.referencedRefs(text); } catch (x) { if (!(x instanceof F.FormulaError)) throw x; }
    if (refs && !Array.isArray(refs)) record('referencedRefs', text, 'not a list');
    const shown = F.resultText(text, e0);
    if (typeof shown.text !== 'string' || typeof shown.error !== 'boolean') record('resultText', text, 'bad shape');
    if (!shown.error && /NaN|Infinity/.test(shown.text)) record('resultText', text, `shows ${shown.text}`);
    try { const v = F.evaluate(text, e0); if (!Number.isFinite(v)) record('evaluate', text, `returned ${v}`); } catch (x) { if (!(x instanceof F.FormulaError)) throw x; }
  } catch (x) {
    record('exception', text, `${x && x.constructor ? x.constructor.name : typeof x}: ${x && x.message}`);
  }
  const ms = Date.now() - t0;
  if (ms > 3000) record('slow', text, `${ms} ms`);
}

const plain = env(4, 4, [['1', '2', '3', '4'], ['5', '(6)', '1,234.5', ''], ['x', '-3', '.5', '7'], ['', '', '', '']]);
for (let i = 0; i < count; i++) {
  const r = rand();
  const text = r < 0.45 ? `=${expr()}` : r < 0.65 ? `=${noise()}` : r < 0.8 ? deep() : r < 0.9 ? `${expr()};#,##0.00` : `=${expr()}`;
  one(text, plain.e(int(0, 3), int(0, 3)));
}
// cyclic and chained cells: every cell is a formula over other cells, including itself
const cells = ['A1', 'B2', 'C3', 'D4', 'A1:D4', 'ABOVE', 'LEFT', 'BELOW', 'RIGHT'];
for (let i = 0; i < Math.max(20, count / 10); i++) {
  const n = int(2, 5);
  const grid = Array.from({ length: n }, () => Array.from({ length: n }, () => (rand() < 0.7
    ? `=${pick(['SUM', 'AVG', 'MAX', 'PRODUCT', 'COUNT'])}(${pick(cells)})${pick(['', '+1', '*2', '/0', '^2'])}` : String(int(0, 9)))));
  const g = env(n, n, grid);
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) one(grid[r][c], g.e(r, c));
}
console.log(JSON.stringify({ runs, problems: problems.slice(0, 30), total: problems.length }));
