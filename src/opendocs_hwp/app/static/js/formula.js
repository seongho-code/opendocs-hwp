// 계산식 (table formulas, 한글's %fmu field): the formula language, its evaluation and the number format of the
// result. Pure functions (no DOM, no document model), so they are checked from node (tests/formula_check.mjs).
//
// A formula is written like 한글's: `=SUM(A1:A3)`, `=B2*C2`, `=AVG(ABOVE)`, `=SUM(LEFT)`. Cells are named by
// column letters and row number (A1 is the top left cell of the table); a range is `A1:B3`; the words LEFT, RIGHT,
// ABOVE and BELOW stand for the cells to that side of the cell the formula is in. Functions are case-insensitive.
// The command string of the field is `<formula>` or `<formula>;<number format>`, see parseCommand / buildCommand
// ([추정]: only the field's existence is known from the public format description).
//
// The environment `env` the evaluator reads cells from:
//   rows, cols     size of the table
//   row, col       grid position of the cell that holds the formula (its top left corner when merged)
//   rowSpan, colSpan
//   number(r, c)   the number in cell (r, c), or null when the cell holds none; throws FormulaError
//   key(r, c)      (optional) identity of the cell at (r, c), so a merged cell is counted once in a range

export class FormulaError extends Error {}

const fail = msg => { throw new FormulaError(msg); };

// ------------------------------------------------------------------ cells --

export function colName(i) {
  let s = '';
  for (let n = i + 1; n > 0; n = Math.floor((n - 1) / 26)) s = String.fromCharCode(65 + ((n - 1) % 26)) + s;
  return s;
}

export function parseRef(text) {
  const m = /^([A-Za-z]{1,3})(\d{1,5})$/.exec(text);
  if (!m) return null;
  let col = 0;
  for (const ch of m[1].toUpperCase()) col = col * 26 + ch.charCodeAt(0) - 64;
  const row = Number(m[2]);
  return row >= 1 ? { row: row - 1, col: col - 1 } : null;
}

export const refName = (r, c) => `${colName(c)}${r + 1}`;

// ------------------------------------------------------------------ lexer --

const SIDES = new Set(['LEFT', 'RIGHT', 'ABOVE', 'BELOW']);

function tokenize(src) {
  const out = [];
  let i = 0;
  while (i < src.length) {
    const ch = src[i];
    if (/\s/.test(ch)) { i++; continue; }
    let m;
    if ((m = /^(\d+\.?\d*|\.\d+)(e[+-]?\d+)?/i.exec(src.slice(i)))) {
      out.push({ t: 'num', v: Number(m[0]) });
      i += m[0].length;
    } else if ((m = /^[A-Za-z_][A-Za-z_0-9]*/.exec(src.slice(i)))) {
      out.push({ t: 'name', v: m[0] });
      i += m[0].length;
    } else if ((m = /^(<=|>=|<>|!=|==)/.exec(src.slice(i)))) {
      out.push({ t: 'op', v: m[0] === '==' ? '=' : m[0] === '!=' ? '<>' : m[0] });
      i += 2;
    } else if ('+-*/^()<>=:,;%'.includes(ch)) {
      out.push({ t: 'op', v: ch === ';' ? ',' : ch });
      i++;
    } else {
      fail(`수식에 쓸 수 없는 글자: ${ch}`);
    }
  }
  return out;
}

// ----------------------------------------------------------------- parser --
// Nodes: {k:'num', v} {k:'ref', row, col} {k:'range', a, b} {k:'side', side} {k:'neg', x} {k:'bin', op, a, b}
//        {k:'call', name, args} {k:'pct', x}

const MAX_LENGTH = 1000; // characters of a formula; longer ones are refused (a very long one would overflow the stack)
const MAX_DEPTH = 40; // nested parentheses / function calls

function parse(src) {
  if (src.length > MAX_LENGTH) fail('수식이 너무 깁니다.');
  const toks = tokenize(src);
  let at = 0;
  let depth = 0;
  const peek = () => toks[at];
  const isOp = v => peek() && peek().t === 'op' && peek().v === v;
  const eat = v => { if (!isOp(v)) fail(`수식 오류: ${v} 가 필요합니다.`); at++; };

  const primary = () => {
    const tok = peek();
    if (!tok) fail('수식이 끝났습니다. 식이 더 필요합니다.');
    if (tok.t === 'num') { at++; return { k: 'num', v: tok.v }; }
    if (isOp('(')) { at++; const e = expr(); eat(')'); return e; }
    if (tok.t === 'name') {
      at++;
      const name = tok.v;
      if (isOp('(')) {
        at++;
        const args = [];
        if (!isOp(')')) {
          args.push(expr());
          while (isOp(',')) { at++; args.push(expr()); }
        }
        eat(')');
        return { k: 'call', name: name.toUpperCase(), args };
      }
      if (SIDES.has(name.toUpperCase())) return { k: 'side', side: name.toUpperCase() };
      const a = parseRef(name);
      if (!a) fail(`알 수 없는 이름: ${name}`);
      if (isOp(':')) {
        at++;
        const t2 = peek();
        const b = t2 && t2.t === 'name' ? parseRef(t2.v) : null;
        if (!b) fail('범위의 끝 셀이 올바르지 않습니다.');
        at++;
        return { k: 'range', a, b };
      }
      return { k: 'ref', ...a };
    }
    return fail(`수식 오류: ${tok.v}`);
  };
  const unary = () => {
    if (isOp('-')) { at++; return { k: 'neg', x: unary() }; }
    if (isOp('+')) { at++; return unary(); }
    return postfix();
  };
  const postfix = () => {
    let e = primary();
    while (isOp('%')) { at++; e = { k: 'pct', x: e }; }
    return e;
  };
  const power = () => {
    const base = unary();
    if (isOp('^')) { at++; return { k: 'bin', op: '^', a: base, b: power() }; }
    return base;
  };
  const mul = () => {
    let e = power();
    while (isOp('*') || isOp('/')) { const op = peek().v; at++; e = { k: 'bin', op, a: e, b: power() }; }
    return e;
  };
  const add = () => {
    let e = mul();
    while (isOp('+') || isOp('-')) { const op = peek().v; at++; e = { k: 'bin', op, a: e, b: mul() }; }
    return e;
  };
  function expr() {
    if (++depth > MAX_DEPTH) fail('수식의 괄호가 너무 깊습니다.');
    const e = add();
    const t = peek();
    let out = e;
    if (t && t.t === 'op' && ['<', '>', '<=', '>=', '=', '<>'].includes(t.v)) { at++; out = { k: 'bin', op: t.v, a: e, b: add() }; }
    depth--;
    return out;
  }
  const tree = expr();
  if (at < toks.length) fail(`수식 오류: ${toks[at].v ?? ''} 를 해석할 수 없습니다.`);
  return tree;
}

// -------------------------------------------------------------- evaluation --

const round = (x, n, how) => {
  const k = 10 ** Math.max(0, Math.min(n, 15));
  const v = x * k;
  const r = how === 'up' ? (v < 0 ? Math.floor(v) : Math.ceil(v)) : how === 'down' ? Math.trunc(v)
    : Math.sign(v) * Math.round(Math.abs(v) + 1e-9 * Math.abs(v)); // half away from zero
  return r / k;
};

const FUNCS = {
  SUM: v => v.reduce((a, b) => a + b, 0),
  AVG: v => (v.length ? v.reduce((a, b) => a + b, 0) / v.length : fail('평균을 낼 숫자가 없습니다.')),
  PRODUCT: v => v.reduce((a, b) => a * b, 1),
  MIN: v => (v.length ? Math.min(...v) : fail('숫자가 없습니다.')),
  MAX: v => (v.length ? Math.max(...v) : fail('숫자가 없습니다.')),
  COUNT: v => v.length,
};
const ALIASES = { AVERAGE: 'AVG', MEAN: 'AVG', PROD: 'PRODUCT', MULT: 'PRODUCT' };

const SCALAR = {
  ABS: Math.abs, INT: Math.floor, TRUNC: Math.trunc, SQRT: x => (x < 0 ? fail('음수의 제곱근') : Math.sqrt(x)),
  EXP: Math.exp, LN: x => (x <= 0 ? fail('0 이하의 로그') : Math.log(x)), LOG: x => (x <= 0 ? fail('0 이하의 로그') : Math.log10(x)),
  SIGN: Math.sign, CEILING: Math.ceil, FLOOR: Math.floor,
};

function listOf(node, env, row, col, cache) {
  const take = (r0, r1, c0, c1) => {
    if (r0 < 0 || c0 < 0 || r1 >= env.rows || c1 >= env.cols) fail('표 밖의 셀을 가리킵니다.');
    const seen = new Set();
    const out = [];
    for (let r = r0; r <= r1; r++) {
      for (let c = c0; c <= c1; c++) {
        const key = env.key ? env.key(r, c) : r * 100000 + c;
        if (seen.has(key)) continue;
        seen.add(key);
        const n = env.number(r, c);
        if (n !== null && n !== undefined) out.push(n);
      }
    }
    return out;
  };
  if (node.k === 'range') {
    const [r0, r1] = [Math.min(node.a.row, node.b.row), Math.max(node.a.row, node.b.row)];
    const [c0, c1] = [Math.min(node.a.col, node.b.col), Math.max(node.a.col, node.b.col)];
    return take(r0, r1, c0, c1);
  }
  const rs = env.rowSpan || 1;
  const cs = env.colSpan || 1;
  switch (node.side) {
    case 'ABOVE': return take(0, row - 1, col, col + cs - 1);
    case 'BELOW': return take(row + rs, env.rows - 1, col, col + cs - 1);
    case 'LEFT': return take(row, row + rs - 1, 0, col - 1);
    default: return take(row, row + rs - 1, col + cs, env.cols - 1);
  }
}

function evalNode(n, env) {
  switch (n.k) {
    case 'num': return n.v;
    case 'ref': {
      if (n.row >= env.rows || n.col >= env.cols) fail('표 밖의 셀을 가리킵니다.');
      return env.number(n.row, n.col) ?? 0;
    }
    case 'range': case 'side': return fail('범위는 SUM 같은 함수 안에서만 쓸 수 있습니다.');
    case 'neg': return -evalNode(n.x, env);
    case 'pct': return evalNode(n.x, env) / 100;
    case 'bin': {
      const a = evalNode(n.a, env);
      const b = evalNode(n.b, env);
      switch (n.op) {
        case '+': return a + b;
        case '-': return a - b;
        case '*': return a * b;
        case '/': return b === 0 ? fail('0으로 나눔') : a / b;
        case '^': return a ** b;
        case '<': return a < b ? 1 : 0;
        case '>': return a > b ? 1 : 0;
        case '<=': return a <= b ? 1 : 0;
        case '>=': return a >= b ? 1 : 0;
        case '=': return a === b ? 1 : 0;
        default: return a !== b ? 1 : 0;
      }
    }
    default: return call(n, env);
  }
}

function call(n, env) {
  const name = ALIASES[n.name] || n.name;
  const row = env.row || 0;
  const col = env.col || 0;
  const values = () => {
    const out = [];
    for (const a of n.args) {
      if (a.k === 'range' || a.k === 'side') out.push(...listOf(a, env, row, col));
      else out.push(evalNode(a, env));
    }
    return out;
  };
  if (FUNCS[name]) {
    if (!n.args.length) fail(`${name}에 인수가 없습니다.`);
    return FUNCS[name](values());
  }
  const args = () => n.args.map(a => evalNode(a, env));
  const need = (lo, hi) => { if (n.args.length < lo || n.args.length > hi) fail(`${name}의 인수 개수가 맞지 않습니다.`); };
  if (SCALAR[name]) { need(1, 1); return SCALAR[name](...args()); }
  switch (name) {
    case 'ROUND': { need(1, 2); const [x, d = 0] = args(); return round(x, d, 'half'); }
    case 'ROUNDUP': { need(1, 2); const [x, d = 0] = args(); return round(x, d, 'up'); }
    case 'ROUNDDOWN': { need(1, 2); const [x, d = 0] = args(); return round(x, d, 'down'); }
    case 'MOD': { need(2, 2); const [x, y] = args(); return y === 0 ? fail('0으로 나눔') : x - y * Math.floor(x / y); }
    case 'POWER': case 'POW': { need(2, 2); const [x, y] = args(); return x ** y; }
    case 'PI': need(0, 0); return Math.PI;
    case 'IF': {
      need(3, 3);
      return evalNode(n.args[0], env) !== 0 ? evalNode(n.args[1], env) : evalNode(n.args[2], env);
    }
    case 'AND': return args().every(v => v !== 0) ? 1 : 0;
    case 'OR': return args().some(v => v !== 0) ? 1 : 0;
    case 'NOT': { need(1, 1); return args()[0] === 0 ? 1 : 0; }
    default: return fail(`알 수 없는 함수: ${n.name}`);
  }
}

// Value of `text` (with or without the leading =) in the environment `env`. Throws FormulaError.
export function evaluate(text, env) {
  const src = String(text).trim().replace(/^=/, '');
  if (!src) fail('수식이 비어 있습니다.');
  const v = evalNode(parse(src), env);
  if (!Number.isFinite(v)) fail('계산할 수 없는 값');
  return v;
}

// Check the syntax only. Returns an error text or null.
export function checkSyntax(text) {
  try {
    const src = String(text).trim().replace(/^=/, '');
    if (!src) return '수식이 비어 있습니다.';
    parse(src);
    return null;
  } catch (e) {
    if (e instanceof FormulaError) return e.message;
    throw e;
  }
}

// The cells (as "A1" names) a formula reads that are written out, for finding what a change touches; the side words are
// not included.
export function referencedRefs(text) {
  const out = [];
  const walk = n => {
    if (!n || typeof n !== 'object') return;
    if (n.k === 'ref') out.push(refName(n.row, n.col));
    else if (n.k === 'range') out.push(refName(n.a.row, n.a.col), refName(n.b.row, n.b.col));
    for (const v of Object.values(n)) if (v && typeof v === 'object') (Array.isArray(v) ? v : [v]).forEach(walk);
  };
  walk(parse(String(text).trim().replace(/^=/, '')));
  return out;
}

// ------------------------------------------------------- number formats --
// A format is {comma: bool, decimals: null | 0..8} (null: as many as needed, at most 6). Its text in the command
// is `G` / `#,##G` (automatic) or `0` `0.00` `#,##0.00` ... (fixed), the way spreadsheets write them.

export const DEFAULT_FORMAT = { comma: false, decimals: null };

export function parseFormat(text) {
  const t = String(text ?? '').trim();
  if (!t) return { ...DEFAULT_FORMAT };
  const m = /\.(0+)/.exec(t);
  return { comma: t.includes(','), decimals: m ? Math.min(m[1].length, 8) : t.includes('G') ? null : 0 };
}

export function formatText(f) {
  const head = f.comma ? '#,##' : '';
  if (f.decimals === null || f.decimals === undefined) return `${head}G`;
  return `${head}0${f.decimals ? `.${'0'.repeat(f.decimals)}` : ''}`;
}

export function formatNumber(v, f = DEFAULT_FORMAT) {
  const fixed = f.decimals !== null && f.decimals !== undefined;
  let text = new Intl.NumberFormat('en-US', {
    useGrouping: !!f.comma, minimumFractionDigits: fixed ? f.decimals : 0, maximumFractionDigits: fixed ? f.decimals : 6,
  }).format(v);
  if (/^-0(\.0*)?$/.test(text)) text = text.slice(1);
  return text;
}

// ---------------------------------------------------------- the command --

export function parseCommand(command) {
  const src = String(command ?? '');
  const at = src.lastIndexOf(';');
  const hasFormat = at > 0 && /^[#,0G.\s]*$/.test(src.slice(at + 1)) && src.slice(at + 1).trim() !== '';
  return {
    formula: (hasFormat ? src.slice(0, at) : src).trim(),
    format: parseFormat(hasFormat ? src.slice(at + 1) : ''),
  };
}

export function buildCommand(formula, format = DEFAULT_FORMAT) {
  const f = `=${String(formula).trim().replace(/^=/, '')}`;
  return `${f};${formatText(format)}`;
}

// The shown text of a formula: the formatted value, or the error as `#message`.
export function resultText(command, env) {
  const { formula, format } = parseCommand(command);
  try {
    return { text: formatNumber(evaluate(formula, env), format), error: false };
  } catch (e) {
    if (e instanceof FormulaError) return { text: `#${e.message.replace(/[.。]$/, '')}`, error: true };
    throw e;
  }
}

// A number written in a cell ("1,234.5", "-3", "(7)"), or null.
export function parseCellNumber(text) {
  let s = String(text).replace(/[\s,]/g, '');
  if (/^\(.*\)$/.test(s)) s = `-${s.slice(1, -1)}`;
  return /^[+-]?(\d+\.?\d*|\.\d+)$/.test(s) ? Number(s) : null;
}
