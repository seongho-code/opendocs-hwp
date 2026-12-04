// Parser and layout of the 한글 equation script language (수식), drawing to SVG.
//
// Grammar sources: Hancom's public document "한글 문서 파일 형식 - 수식 (revision 1.3)" (cdn.hancom.com/link/docs/
// 한글문서파일형식_수식_revision1.3.pdf): a term is separated from the next by blanks (the editor reads `~` and "`" as
// visible blanks, `{}` groups, `"` quotes, `#` ends a row, `&` aligns columns), Latin letters are italic unless `rm` is
// in effect, basic function names are upright, the command list (over, atop, sqrt, root..of, sum/prod/int/oint/lim
// with from..to or _ ^, left..right, the matrix family with col/lcol/rcol, the pile family, cases, eqalign, ladder,
// sladder, longdiv, lsub, lsup, accents, rel/buildrel, color, bigg, not, small, choose/binom) and the symbol tables
// (Greek, operators, arrows, other). The tables in that document are pictures, so the glyph of a name is [추정] where
// it is not obvious. What the document leaves open (sizes, gaps, how far an unbraced script argument reaches, the
// how a column of `col` is written; [관찰] the viewer has no overbrace/underbrace and no perp: they are plain italic words) follows EQN conventions and the two equations
// 한글 saved in the sample files; those parts are tagged [추정].
//
// Nothing here touches the DOM: text widths come from a fixed Times table (`setMeasure` replaces it), so the parser and
// the layout run in node as well and the box saved in a file does not depend on the installed fonts.
//
// layoutEquation(script, {size, color}) -> {w, a, d, error, svg(x, baseline)}  (HWPUNIT; a above the baseline, d below)
// A script never throws: a script that cannot be laid out gives a box that says so (`error` is set).

import { width100, fontStack } from './fonts.js';

const FACE = 'Times New Roman';
export const EQ_FONT = fontStack(FACE);

let measureFn = null;
export function setMeasure(fn) { measureFn = fn; }

// Advance widths (1/1000 em) of the Times faces. A fixed table makes the box we measure (and save) the same on every
// machine whatever fonts are installed. [추정] 한글 draws with HYhwpEQ, a Times-like face; the two equations 한글 saved
// in the samples come out within a few percent with these widths.
const W_ROMAN = {
  ' ': 250, '!': 333, '"': 408, '#': 500, '$': 500, '%': 833, '&': 778, "'": 180, '(': 333, ')': 333, '*': 500, '+': 564,
  ',': 250, '-': 333, '.': 250, '/': 278, ':': 278, ';': 278, '<': 564, '=': 564, '>': 564, '?': 444, '@': 921, '[': 333,
  '\\': 278, ']': 333, '^': 469, '_': 500, '`': 333, '{': 480, '|': 200, '}': 480, '~': 541,
  A: 722, B: 667, C: 667, D: 722, E: 611, F: 556, G: 722, H: 722, I: 333, J: 389, K: 722, L: 611, M: 889, N: 722, O: 722,
  P: 556, Q: 722, R: 667, S: 556, T: 611, U: 722, V: 722, W: 944, X: 722, Y: 722, Z: 611,
  a: 444, b: 500, c: 444, d: 500, e: 444, f: 333, g: 500, h: 500, i: 278, j: 278, k: 500, l: 278, m: 778, n: 500, o: 500,
  p: 500, q: 500, r: 333, s: 389, t: 278, u: 500, v: 500, w: 722, x: 500, y: 500, z: 444,
};
const W_ITALIC = {
  A: 611, B: 611, C: 667, D: 722, E: 611, F: 611, G: 722, H: 722, I: 333, J: 444, K: 667, L: 556, M: 833, N: 667, O: 722,
  P: 611, Q: 722, R: 611, S: 500, T: 556, U: 722, V: 611, W: 833, X: 611, Y: 556, Z: 556,
  a: 500, b: 500, c: 444, d: 500, e: 444, f: 278, g: 500, h: 500, i: 278, j: 278, k: 444, l: 278, m: 722, n: 500, o: 500,
  p: 500, q: 500, r: 389, s: 389, t: 278, u: 500, v: 444, w: 667, x: 444, y: 444, z: 389,
};
const W_SYMBOL = { '−': 564, '×': 564, '÷': 564, '±': 564, '∓': 564, '≤': 549, '≥': 549, '≠': 549, '≈': 549, '≡': 549,
  '∞': 713, '→': 1000, '←': 1000, '↔': 1000, '⇒': 1000, '⇐': 1000, '⇔': 1000, '∂': 494, '∇': 713, '′': 247, '⋅': 250,
  '∘': 500, '•': 350, '∈': 713, '∉': 713, '⊂': 713, '⊃': 713, '⊆': 713, '⊇': 713, '∀': 713, '∃': 549, '∅': 823, '∧': 603,
  '∨': 603, '¬': 713, '∠': 768, '…': 1000, '⋯': 1000, '⋮': 500, '⋱': 1000, '°': 400, '∪': 768, '∩': 768 };

// Width of `s` at font size 100.
function measure100(s, italic, bold) {
  if (measureFn) return measureFn(s, italic, bold);
  let w = 0;
  for (const ch of s) {
    let cw = (italic && W_ITALIC[ch]) || W_ROMAN[ch] || W_SYMBOL[ch];
    if (cw) cw /= 10;
    else {
      const code = ch.codePointAt(0);
      if (code >= 0x391 && code <= 0x3a9) cw = 70;
      else if (code >= 0x3b1 && code <= 0x3ff) cw = 52;
      else if (code >= 0x1100) cw = 100;
      else {
        try { cw = width100(FACE, bold, italic, ch); } catch (err) { cw = NaN; }
        if (!Number.isFinite(cw) || cw <= 0) cw = 55;
      }
    }
    w += bold ? cw * 1.05 : cw;
  }
  return w;
}

// ----------------------------------------------------------------- tables --

// Greek lower case (the name in lower case), the variant forms, and the upper case ("Alpha", [추정] also "ALPHA").
const GREEK = {
  alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', zeta: 'ζ', eta: 'η', theta: 'θ', iota: 'ι', kappa: 'κ',
  lambda: 'λ', mu: 'μ', nu: 'ν', xi: 'ξ', omicron: 'ο', pi: 'π', rho: 'ρ', sigma: 'σ', tau: 'τ', upsilon: 'υ',
  phi: 'φ', chi: 'χ', psi: 'ψ', omega: 'ω', vartheta: 'ϑ', varpi: 'ϖ', varsigma: 'ς', varupsilon: 'ϒ', varphi: 'ϕ',
  varepsilon: 'ϵ', varrho: 'ϱ', varkappa: 'ϰ',
};
const GREEK_UPPER = {
  alpha: 'Α', beta: 'Β', gamma: 'Γ', delta: 'Δ', epsilon: 'Ε', zeta: 'Ζ', eta: 'Η', theta: 'Θ', iota: 'Ι', kappa: 'Κ',
  lambda: 'Λ', mu: 'Μ', nu: 'Ν', xi: 'Ξ', omicron: 'Ο', pi: 'Π', rho: 'Ρ', sigma: 'Σ', tau: 'Τ', upsilon: 'Υ',
  phi: 'Φ', chi: 'Χ', psi: 'Ψ', omega: 'Ω',
};
// symbol -> [glyph, kind] with kind 'bin' (operator), 'rel' (relation) or '' (ordinary)
const SYMBOLS = {
  times: ['×', 'bin'], div: ['÷', 'bin'], divide: ['÷', 'bin'], cdot: ['⋅', 'bin'], circ: ['∘', 'bin'], bullet: ['•', 'bin'],
  ast: ['∗', 'bin'], star: ['⋆', 'bin'], bigcirc: ['○', 'bin'], pm: ['±', 'bin'], plusminus: ['±', 'bin'],
  mp: ['∓', 'bin'], minusplus: ['∓', 'bin'], oplus: ['⊕', 'bin'], ominus: ['⊖', 'bin'], otimes: ['⊗', 'bin'],
  odot: ['⊙', 'bin'], oslash: ['⊘', 'bin'], cap: ['∩', 'bin'], cup: ['∪', 'bin'], sqcap: ['⊓', 'bin'], sqcup: ['⊔', 'bin'],
  vee: ['∨', 'bin'], wedge: ['∧', 'bin'], uplus: ['⊎', 'bin'], dsum: ['∔', 'bin'], xor: ['⊻', 'bin'], diamond: ['⋄', 'bin'],
  deg: ['°', ''], iso: ['≅', 'rel'], identical: ['≡', 'rel'],
  subset: ['⊂', 'rel'], supset: ['⊃', 'rel'], subseteq: ['⊆', 'rel'], supseteq: ['⊇', 'rel'], in: ['∈', 'rel'],
  owns: ['∋', 'rel'], notin: ['∉', 'rel'], sqsubset: ['⊏', 'rel'], sqsupset: ['⊐', 'rel'], sqsubseteq: ['⊑', 'rel'],
  sqsupseteq: ['⊒', 'rel'], leq: ['≤', 'rel'], le: ['≤', 'rel'], geq: ['≥', 'rel'], ge: ['≥', 'rel'], neq: ['≠', 'rel'],
  ne: ['≠', 'rel'], approx: ['≈', 'rel'], equiv: ['≡', 'rel'], sim: ['∼', 'rel'], simeq: ['≃', 'rel'], cong: ['≅', 'rel'],
  asymp: ['≍', 'rel'], doteq: ['≐', 'rel'], propto: ['∝', 'rel'], prop: ['∝', 'rel'], prec: ['≺', 'rel'], succ: ['≻', 'rel'],
  ll: ['≪', 'rel'], gg: ['≫', 'rel'], lll: ['⋘', 'rel'], ggg: ['⋙', 'rel'], vdash: ['⊢', 'rel'], dashv: ['⊣', 'rel'],
  models: ['⊧', 'rel'], parallel: ['∥', 'rel'], mid: ['∣', 'rel'], image: ['≒', 'rel'], reimage: ['≓', 'rel'],
  hleft: ['⊣', 'rel'],
  inf: ['∞', ''], infty: ['∞', ''], partial: ['∂', ''], nabla: ['∇', ''], forall: ['∀', ''], exist: ['∃', ''], exists: ['∃', ''],
  emptyset: ['∅', ''], therefore: ['∴', ''], because: ['∵', ''], prime: ['′', ''], lnot: ['¬', ''], angle: ['∠', ''],
  triangle: ['△', ''], dangle: ['∠', ''], degree: ['°', ''], aleph: ['ℵ', ''], hbar: ['ℏ', ''], imath: ['ı', ''],
  jmath: ['ȷ', ''], ohm: ['Ω', ''], ell: ['ℓ', ''], liter: ['ℓ', ''], wp: ['℘', ''], imag: ['ℑ', ''], angstrom: ['Å', ''],
  dagger: ['†', ''], ddagger: ['‡', ''], cdots: ['⋯', ''], ldots: ['…', ''], dots: ['…', ''], vdots: ['⋮', ''],
  ddots: ['⋱', ''], hbox: ['', ''], lslant: ['⟋', ''], rslant: ['⟍', ''], att: ['@', ''], hund: ['‰', ''], thou: ['‱', ''],
  well: ['#', ''], base: ['⏊', ''], benzene: ['⌬', ''],
  larrow: ['←', 'rel'], rarrow: ['→', 'rel'], uparrow: ['↑', 'rel'], downarrow: ['↓', 'rel'], lrarrow: ['↔', 'rel'],
  udarrow: ['↕', 'rel'], nwarrow: ['↖', 'rel'], nearrow: ['↗', 'rel'], swarrow: ['↙', 'rel'], searrow: ['↘', 'rel'],
  mapsto: ['↦', 'rel'], hookleft: ['↩', 'rel'], hookright: ['↪', 'rel'],
  vert: ['|', ''], centigrade: ['℃', ''], fahrenheit: ['℉', ''], bot: ['⊥', ''], top: ['⊤', ''],
  angle2: ['∠', ''], msangle: ['∡', ''], sangle: ['∢', ''], rtangle: ['⊾', ''], laplace: ['ℒ', ''],
};
// the upper-case form of these names is a different symbol (← and ⇐): [추정] the all-capitals spelling of the doc's table
const EXACT = {
  LARROW: ['⇐', 'rel'], RARROW: ['⇒', 'rel'], UPARROW: ['⇑', 'rel'], DOWNARROW: ['⇓', 'rel'], LRARROW: ['⇔', 'rel'],
  UDARROW: ['⇕', 'rel'], Vert: ['‖', ''], VERT: ['‖', ''],
};
// Functions that stay upright (doc 1.1.3) ...
const FUNCTIONS = new Set(['sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'cosec', 'arcsin', 'arccos', 'arctan', 'arccot', 'sinh',
  'cosh', 'tanh', 'coth', 'asin', 'acos', 'atan', 'log', 'ln', 'lg', 'exp', 'det', 'gcd', 'lcm', 'mod', 'max', 'min',
  'dim', 'ker', 'deg', 'hom', 'arg', 'Pr', 'Exp', 'Lim', 'lim', 'arcsinh', 'arccosh', 'arctanh', 'sech', 'csch']);
// ... and those that take their subscript below the name in display style (TeX convention) [추정]
const LIMIT_FUNCTIONS = new Set(['lim', 'Lim', 'max', 'min', 'det', 'gcd', 'Pr']);
const RESERVED = new Set(['if', 'for', 'and']);
const FUNCTION_PREFIXES = [...FUNCTIONS].filter(f => f.length >= 2 && f !== 'Lim' && f !== 'Exp' && f !== 'lim' && f !== 'deg')
  .sort((x, y) => y.length - x.length);
const BIGOPS = {
  sum: 'sum', prod: 'prod', coprod: 'coprod', union: 'union', inter: 'inter', int: 'int', oint: 'oint', dint: 'iint',
  tint: 'iiint', iint: 'iint', iiint: 'iiint', odint: 'oiint', otint: 'oiiint', bigsqcup: 'sqcup', bigoplus: 'oplus',
  bigotimes: 'otimes', bigodot: 'odot', bigvee: 'vee', bigwedge: 'wedge',
};
const ACCENTS = ['hat', 'check', 'tilde', 'acute', 'grave', 'dot', 'ddot', 'bar', 'vec', 'dyad', 'arch', 'under',
  'overline', 'underline'];
const INFIX = new Set(['over', 'atop', 'choose']);
// words that start something: they end an unbraced script argument
const COMMANDS = new Set(['over', 'atop', 'choose', 'binom', 'sqrt', 'root', 'of', 'left', 'right', 'matrix', 'pmatrix',
  'bmatrix', 'dmatrix', 'vmatrix', 'pile', 'lpile', 'rpile', 'cases', 'eqalign', 'rel', 'buildrel', 'from', 'to', 'sub',
  'sup', 'lsub', 'lsup', 'rm', 'it', 'bold', 'color', 'bigg', 'not', 'small', 'col', 'lcol', 'rcol', 'ladder',
  'sladder', 'longdiv', 'scale', ...Object.keys(BIGOPS), ...ACCENTS]);
const DELIMS = { '(': '(', ')': ')', '[': '[', ']': ']', '|': '|', '<': '<', '>': '>', '/': '/', '\\': '\\',
  lline: '|', rline: '|', ldline: '‖', rdline: '‖', lceil: '⌈', rceil: '⌉', lfloor: '⌊', rfloor: '⌋', langle: '<',
  rangle: '>', vert: '|', Vert: '‖', lbrace: '{', rbrace: '}', none: '', '.': '' };
const MULTI = ['<->', '->', '<-', '<=', '>=', '!=', '==', '<<', '>>', '+-', '-+'];
const MULTI_GLYPH = { '<->': ['↔', 'rel'], '->': ['→', 'rel'], '<-': ['←', 'rel'], '<=': ['≤', 'rel'], '>=': ['≥', 'rel'],
  '!=': ['≠', 'rel'], '==': ['≡', 'rel'], '<<': ['≪', 'rel'], '>>': ['≫', 'rel'], '+-': ['±', 'bin'], '-+': ['∓', 'bin'] };
// size (em) of the delimiter after bigg. [스펙] the equation grammar has BIGG only; [관찰] the viewer draws `big` as plain text, so
// it is not a keyword here either (and the palette never writes it).
const BIG_SIZE = { bigg: 2.0 };

// What the editor knows, by name (the palette and the tests use these).
export const KNOWN = {
  greekLower: Object.keys(GREEK), greekUpper: Object.keys(GREEK_UPPER), symbols: Object.keys(SYMBOLS),
  exact: Object.keys(EXACT), functions: [...FUNCTIONS], bigops: Object.keys(BIGOPS), accents: ACCENTS.slice(),
  commands: [...COMMANDS], delims: Object.keys(DELIMS),
};

// ----------------------------------------------------------------- lexer ---

function tokenize(src) {
  const toks = [];
  let i = 0;
  let sp = false;
  const n = src.length;
  while (i < n) {
    const c = src[i];
    if (c === ' ' || c === '\t' || c === '\n' || c === '\r') { sp = true; i++; continue; }
    const at = i;
    let tok;
    if (c === '"') {
      let j = i + 1;
      while (j < n && src[j] !== '"') j++;
      tok = { t: 'str', s: src.slice(i + 1, j), open: j >= n };
      i = Math.min(j + 1, n);
    } else if (/[A-Za-z]/.test(c)) {
      let j = i;
      while (j < n && /[A-Za-z]/.test(src[j])) j++;
      tok = { t: 'word', s: src.slice(i, j) };
      i = j;
    } else if (/[0-9]/.test(c)) {
      let j = i;
      while (j < n && /[0-9]/.test(src[j])) j++;
      if (src[j] === '.' && /[0-9]/.test(src[j + 1] || '')) { j++; while (j < n && /[0-9]/.test(src[j])) j++; }
      tok = { t: 'num', s: src.slice(i, j) };
      i = j;
    } else if ('{}^_~`#&'.includes(c)) {
      tok = { t: 'op', s: c };
      i++;
    } else {
      const m = MULTI.find(x => src.startsWith(x, i));
      if (m) { tok = { t: 'sym', s: m }; i += m.length; }
      else if (c.codePointAt(0) > 0x7f) {
        let j = i;
        while (j < n && src.codePointAt(j) > 0x7f) j += src.codePointAt(j) > 0xffff ? 2 : 1;
        tok = { t: 'text', s: src.slice(i, j) };
        i = j;
      } else { tok = { t: 'sym', s: c }; i++; }
    }
    tok.sp = sp;
    tok.at = at;
    sp = false;
    toks.push(tok);
  }
  return toks;
}

// Problems a user should see while typing: unbalanced braces, left/right, an open quote. [{at, len, msg}]
export function checkScript(src) {
  const out = [];
  const toks = tokenize(String(src ?? ''));
  const stack = [];
  let lefts = [];
  for (const t of toks) {
    if (t.t === 'str' && t.open) out.push({ at: t.at, len: 1, msg: '따옴표가 닫히지 않았습니다.' });
    if (t.t === 'op' && t.s === '{') stack.push(t);
    else if (t.t === 'op' && t.s === '}') {
      if (stack.length) stack.pop();
      else out.push({ at: t.at, len: 1, msg: '짝이 없는 }입니다.' });
    } else if (t.t === 'word') {
      const w = t.s.toLowerCase();
      if (w === 'left') lefts.push(t);
      else if (w === 'right') {
        if (lefts.length) lefts.pop();
        else out.push({ at: t.at, len: t.s.length, msg: 'right 앞에 left가 없습니다.' });
      }
    }
  }
  for (const t of stack) out.push({ at: t.at, len: 1, msg: '짝이 없는 {입니다.' });
  for (const t of lefts) out.push({ at: t.at, len: t.s.length, msg: 'left에 맞는 right가 없습니다.' });
  return out.sort((x, y) => x.at - y.at);
}

// ---------------------------------------------------------------- parser ---

class Parser {
  constructor(src) {
    this.toks = tokenize(src);
    this.pos = 0;
    this.style = { rm: false, bold: false };
    this.depth = 0;
  }

  peek() { return this.toks[this.pos]; }
  next() { return this.toks[this.pos++]; }
  isOp(tok, s) { return tok && tok.t === 'op' && tok.s === s; }
  word(tok) { return tok && tok.t === 'word' ? tok.s.toLowerCase() : null; }

  // nodes until a closing brace / stop word / (cell mode) row or column separator; the stopper is not consumed
  seq(opts = {}) {
    const nodes = [];
    for (;;) {
      const tok = this.peek();
      if (!tok || this.isOp(tok, '}')) break;
      const w = this.word(tok);
      if (opts.stop && w && opts.stop.includes(w)) break;
      if (opts.cell && (this.isOp(tok, '&') || this.isOp(tok, '#'))) break;
      if (w && INFIX.has(w)) {
        this.next();
        const at = Math.max(0, this.termStart(nodes));
        const numer = nodes.splice(at);
        const denom = this.run(opts);
        nodes.push({ t: 'frac', kind: w, num: { t: 'seq', kids: numer }, den: denom, sp: tok.sp });
        continue;
      }
      const before = this.pos;
      const node = this.term();
      if (node) nodes.push(node);
      if (this.pos === before) this.pos++; // never stall
    }
    return nodes;
  }

  // index in `nodes` where the term that ends the list starts (a term begins at a node preceded by a blank)
  termStart(nodes) {
    let i = nodes.length - 1;
    while (i > 0 && !nodes[i].sp) i--;
    return i;
  }

  // a run of terms without blanks between them (the operand of over/atop/choose)
  run(opts = {}) {
    const kids = [];
    for (let first = true; ; first = false) {
      const tok = this.peek();
      if (!tok || this.isOp(tok, '}') || (!first && tok.sp)) break;
      const w = this.word(tok);
      if (!first && w && (INFIX.has(w) || (opts.stop && opts.stop.includes(w)))) break;
      if (first && w && opts.stop && opts.stop.includes(w)) break;
      if (opts.cell && (this.isOp(tok, '&') || this.isOp(tok, '#'))) break;
      const before = this.pos;
      const node = this.term();
      if (node) kids.push(node);
      if (this.pos === before) this.pos++;
    }
    return { t: 'seq', kids };
  }

  group() {
    this.next(); // {
    const saved = { ...this.style };
    this.depth++;
    if (this.depth > 400) throw new Error('수식이 너무 깊게 중첩되어 있습니다.');
    const kids = this.seq();
    this.depth--;
    this.style = saved;
    if (this.isOp(this.peek(), '}')) this.next();
    return { t: 'seq', kids, group: true };
  }

  // an atom with its scripts
  term() {
    const sp = !!this.peek()?.sp;
    let atom = this.atom();
    if (!atom) return null;
    atom.sp = sp;
    for (;;) {
      const tok = this.peek();
      const w = this.word(tok);
      // prime marks: f' f'' (a superscript of ′) [추정: 한글 draws them like ^{prime}]
      if (tok && tok.t === 'sym' && tok.s === "'" && !tok.sp) {
        let n = 0;
        while (this.peek() && this.peek().t === 'sym' && this.peek().s === "'" && !this.peek().sp) { this.next(); n++; }
        const primes = { t: 'seq', kids: [{ t: 'text', s: '′'.repeat(n), rm: true, prime: true }] };
        atom = { t: 'script', base: atom, sup: primes, sub: null, sp, primes: n };
        continue;
      }
      if (w === 'lsub' || w === 'lsup') {
        this.next();
        const arg = this.scriptArg();
        atom = atom.t === 'lscript' ? atom : { t: 'lscript', base: atom, lsub: null, lsup: null, sp };
        if (w === 'lsub') atom.lsub = arg; else atom.lsup = arg;
        continue;
      }
      const isSup = this.isOp(tok, '^') || w === 'sup';
      const isSub = this.isOp(tok, '_') || w === 'sub';
      const isFrom = w === 'from';
      const isTo = w === 'to' && atom.t === 'bigop';
      if (!(isSup || isSub || (atom.t === 'bigop' && (isFrom || isTo)))) break;
      this.next();
      const arg = this.scriptArg();
      if (atom.t === 'bigop') {
        if (isSup || isTo) atom.sup = arg;
        else atom.sub = arg;
      } else if (atom.t === 'brace' && !atom.label) {
        atom.label = arg;
      } else if (atom.t === 'script' && atom.primes && isSup && atom.sup.kids.length <= 1) {
        atom.sup = { t: 'seq', kids: [...atom.sup.kids, ...arg.kids] };
        atom.primes = 0;
      } else if (atom.t === 'script' && ((isSup && !atom.sup) || (isSub && !atom.sub))) {
        if (isSup) atom.sup = arg;
        else atom.sub = arg;
      } else {
        atom = { t: 'script', base: atom, sup: isSup ? arg : null, sub: isSub ? arg : null, sp };
      }
    }
    return atom;
  }

  // the operand of ^ _ from to: a braced group, or the blank-free run of plain tokens that follows
  scriptArg() {
    const tok = this.peek();
    if (!tok) return { t: 'seq', kids: [] };
    if (this.isOp(tok, '{')) return this.group();
    const kids = [];
    const first = this.atom();
    if (first) kids.push(first);
    for (;;) {
      const t = this.peek();
      if (!t || t.sp || (t.t === 'op' && '{}^_~`#&'.includes(t.s)) || t.t === 'str') break;
      if (t.t === 'sym' && t.s === "'") break;
      const w = this.word(t);
      if (w && (COMMANDS.has(w) || INFIX.has(w) || w === 'lsub' || w === 'lsup')) break;
      const a = this.atom();
      if (!a) break;
      kids.push(a);
    }
    return { t: 'seq', kids };
  }

  textNode(s, extra = {}) {
    return { t: 'text', s, rm: this.style.rm, bold: this.style.bold, ...extra };
  }

  symbolNode(entry) {
    return this.textNode(entry[0], { rm: true, kind: entry[1] });
  }

  atom() {
    const tok = this.next();
    if (!tok) return null;
    switch (tok.t) {
      case 'str': return this.textNode(tok.s, { quoted: true });  // [관찰] the viewer draws quoted Latin text in italics like any word
      case 'num': return this.textNode(tok.s, { rm: true });
      case 'text': return this.textNode(tok.s, { rm: true });
      case 'sym': return this.sym(tok);
      case 'op':
        if (tok.s === '{') { this.pos--; return this.group(); }
        if (tok.s === '~') return { t: 'space', em: 0.4 };
        if (tok.s === '`') return { t: 'space', em: 0.1 };
        if (tok.s === '#') return { t: 'newline' };
        if (tok.s === '&') return { t: 'space', em: 0 };
        if (tok.s === '}') { this.pos--; return null; }
        if (tok.s === '^' || tok.s === '_') { // a script without a base (after a blank or "`")
          this.pos--;
          return { t: 'space', em: 0 };
        }
        return this.textNode(tok.s);
      default: return this.wordNode(tok);
    }
  }

  sym(tok) {
    const m = MULTI_GLYPH[tok.s];
    if (m) return this.symbolNode(m);
    const c = tok.s;
    if ('+-'.includes(c)) return this.textNode(c === '-' ? '−' : c, { rm: true, kind: 'bin' });
    if ('=<>'.includes(c)) return this.textNode(c, { rm: true, kind: 'rel' });
    return this.textNode(c, { rm: true });
  }

  wordNode(tok) {
    const raw = tok.s;
    const w = raw.toLowerCase();
    // [추정] 한글 reads the command words without regard to case (SUM = sum), except lim/Lim, the capital Greek
    // names (Alpha) and the arrows (larrow ← / LARROW ⇐), which the doc lists apart
    if (EXACT[raw]) return this.symbolNode(EXACT[raw]);
    if (FUNCTIONS.has(raw) && !BIGOPS[w]) {
      if (LIMIT_FUNCTIONS.has(raw)) return { t: 'bigop', sym: 'lim', text: raw, sub: null, sup: null, limits: true };
      return this.textNode(raw, { rm: true, kind: 'fn' });
    }
    if (raw === 'LIM') return { t: 'bigop', sym: 'lim', text: 'lim', sub: null, sup: null, limits: true };
    if (w === 'rm') { this.style.rm = true; return null; }
    if (w === 'it') { this.style.rm = false; this.style.bold = false; return null; }
    if (w === 'bold') { this.style.bold = true; this.style.rm = true; return null; }
    if (BIGOPS[w]) return { t: 'bigop', sym: BIGOPS[w], sub: null, sup: null, limits: !w.includes('int') };
    if (w.startsWith('small') && BIGOPS[w.slice(5)]) { // SMALLUNION: the set sign without limits
      return { t: 'bigop', sym: BIGOPS[w.slice(5)], sub: null, sup: null, limits: false, small: true };
    }
    if (w === 'small') {
      const nx = this.word(this.peek());
      if (nx && BIGOPS[nx]) {
        this.next();
        return { t: 'bigop', sym: BIGOPS[nx], sub: null, sup: null, limits: false, small: true };
      }
      return null;
    }
    if (w === 'sqrt') return { t: 'sqrt', body: this.operand(), index: null };
    if (w === 'root') {
      const index = this.operand();
      if (this.word(this.peek()) === 'of') this.next();
      return { t: 'sqrt', body: this.operand(), index };
    }
    if (w === 'left') return this.leftRight();
    if (w === 'matrix' || w === 'pmatrix' || w === 'bmatrix' || w === 'dmatrix' || w === 'vmatrix') {
      return this.table(w === 'matrix' ? '' : w === 'pmatrix' ? '(' : w === 'bmatrix' ? '[' : '|', 'center');
    }
    if (w === 'pile') return this.table('', 'center', true);
    if (w === 'lpile') return this.table('', 'left', true);
    if (w === 'rpile') return this.table('', 'right', true);
    if (w === 'cases') return this.table('{', 'left', true, true);
    if (w === 'eqalign') return this.table('', 'align', false);
    if (w === 'ladder' || w === 'sladder') return this.table('', 'right', false);
    if (w === 'longdiv') return this.table('', 'left', true);
    if (w === 'binom') return { t: 'binom', top: this.operand(), bottom: this.operand() };
    if (w === 'bigg') return this.big(w);
    if (w === 'not') return { t: 'not', body: this.operand() };
    if (w === 'color') return this.color();
    if (w === 'rel' || w === 'buildrel') {
      const arrow = this.operand();
      const over = this.operand();
      const under = w === 'rel' ? this.operand() : null;
      return { t: 'rel', arrow, over, under };
    }
    if (ACCENTS.includes(w)) return { t: 'accent', kind: w, body: this.operand() };
    if (w === 'scale') { this.operand(); return null; }
    if (w === 'col' || w === 'lcol' || w === 'rcol') return null;
    if (w === 'of' || w === 'right') return null;
    if (RESERVED.has(raw)) return this.textNode(raw, { rm: true });
    if (GREEK_UPPER[w] && (raw === raw.toUpperCase() || (raw[0] === raw[0].toUpperCase() && raw.slice(1) === raw.slice(1).toLowerCase()))) {
      return this.textNode(GREEK_UPPER[w], { rm: true });
    }
    if (GREEK[w]) return this.textNode(GREEK[w], { rm: this.style.rm });
    if (SYMBOLS[w]) return this.symbolNode(SYMBOLS[w]);
    // a function name at the start of the word (sinx -> sin x)
    if (raw.length > 3) {
      const f = FUNCTION_PREFIXES.find(p => raw.startsWith(p) && raw.length > p.length);
      if (f) {
        this.toks[--this.pos] = { ...tok, s: raw.slice(f.length), sp: false };
        return this.textNode(f, { rm: true, kind: 'fn' });
      }
    }
    return this.textNode(raw);
  }

  // BIGG (/ ...): a delimiter drawn that much larger; any other operand is just set larger
  big(w) {
    const tok = this.peek();
    if (tok && !this.isOp(tok, '{') && !this.isOp(tok, '}')) {
      const d = tok.t === 'word' ? (DELIMS[tok.s] ?? DELIMS[tok.s.toLowerCase()]) : (tok.t === 'sym' || tok.t === 'op') ? (DELIMS[tok.s] ?? undefined) : undefined;
      // [관찰] the viewer enlarges `bigg /` (the documented example) but draws `bigg (` and `bigg )` at the normal size [추정: other
      // delimiters too], so only the slash gets the big size
      if (d !== undefined && d !== '') { this.next(); return { t: 'bigdelim', ch: d, k: d === '/' ? BIG_SIZE[w] : 1 }; }
    }
    return { t: 'big', k: 1.8, body: this.operand() };
  }

  // one term: braced group, or an atom with scripts
  operand() {
    const tok = this.peek();
    if (!tok || this.isOp(tok, '}')) return { t: 'seq', kids: [] };
    if (this.isOp(tok, '{')) return this.group();
    const node = this.term();
    return node || { t: 'seq', kids: [] };
  }

  leftRight() {
    const open = this.delim();
    const saved = { ...this.style };
    const kids = this.seq({ stop: ['right'] });
    this.style = saved;
    let close = '';
    if (this.word(this.peek()) === 'right') {
      this.next();
      close = this.delim(true);
    }
    return { t: 'lr', open, close, body: { t: 'seq', kids } };
  }

  // is there another unmatched `}` after the one at this.pos (so that this one can be a bracket, as in `right }`)
  closerIsBracket() {
    if (this.depth === 0) return true;
    let bal = 0;
    for (let i = this.pos + 1; i < this.toks.length; i++) {
      const t = this.toks[i];
      if (t.t !== 'op') continue;
      if (t.s === '{') bal++;
      else if (t.s === '}') { if (bal === 0) return true; bal--; }
    }
    return false;
  }

  delim(closing = false) {
    const tok = this.peek();
    if (!tok) return '';
    if (tok.t === 'word') {
      const d = DELIMS[tok.s] ?? DELIMS[tok.s.toLowerCase()];
      if (d !== undefined) { this.next(); return d; }
      return '';
    }
    if (tok.t === 'sym' || tok.t === 'op') {
      if (tok.s === '{') { this.next(); return '{'; }
      if (tok.s === '}') {
        if (closing && this.closerIsBracket()) { this.next(); return '}'; }
        return '';
      }
      if ('^_~`#&'.includes(tok.s)) return '';
      this.next();
      return DELIMS[tok.s] ?? tok.s;
    }
    return '';
  }

  color() {
    let rgb = [0, 0, 0];
    if (this.isOp(this.peek(), '{')) {
      this.next();
      const nums = [];
      while (this.peek() && !this.isOp(this.peek(), '}')) {
        const t = this.next();
        if (t.t === 'num') nums.push(Math.min(255, parseInt(t.s, 10)));
      }
      if (this.isOp(this.peek(), '}')) this.next();
      if (nums.length >= 3) rgb = nums.slice(0, 3);
    }
    return { t: 'color', rgb, body: this.operand() };
  }

  // { cell & cell # cell & cell ... }, or { col {a # b} lcol {c # d} } (cell by column) [추정: spelling of the column form]
  table(kind, align, single = false, cases = false) {
    if (!this.isOp(this.peek(), '{')) return { t: 'seq', kids: [] };
    this.next();
    const saved = { ...this.style };
    this.depth++;
    if (this.depth > 400) throw new Error('수식이 너무 깊게 중첩되어 있습니다.');
    const close = kind === '(' ? ')' : kind === '[' ? ']' : kind === '|' ? '|' : '';
    const colWord = t => { const w = this.word(t); return w === 'col' || w === 'lcol' || w === 'rcol' ? w : null; };
    if (colWord(this.peek()) && !single) {
      const cols = [];
      const colAlign = [];
      while (colWord(this.peek())) {
        const w = this.next().s.toLowerCase();
        colAlign.push(w === 'lcol' ? 'left' : w === 'rcol' ? 'right' : 'center');
        const cells = [];
        if (this.isOp(this.peek(), '{')) {
          this.next();
          for (;;) {
            cells.push({ t: 'seq', kids: this.seq({ cell: true }) });
            if (this.isOp(this.peek(), '#') || this.isOp(this.peek(), '&')) { this.next(); continue; }
            break;
          }
          if (this.isOp(this.peek(), '}')) this.next();
        }
        cols.push(cells);
        if (this.isOp(this.peek(), '&') || this.isOp(this.peek(), '#')) this.next();
      }
      if (this.isOp(this.peek(), '}')) this.next();
      this.depth--;
      this.style = saved;
      const nrows = Math.max(1, ...cols.map(c => c.length));
      const rows = [];
      for (let r = 0; r < nrows; r++) rows.push(cols.map(c => c[r] || { t: 'seq', kids: [] }));
      return { t: 'table', open: kind, close, align: 'center', colAlign, rows, single: false, cases };
    }
    const rows = [[]];
    for (;;) {
      const kids = this.seq({ cell: true });
      rows[rows.length - 1].push({ t: 'seq', kids });
      const tok = this.peek();
      if (this.isOp(tok, '&')) { this.next(); continue; }
      if (this.isOp(tok, '#')) { this.next(); rows.push([]); continue; }
      break;
    }
    this.depth--;
    this.style = saved;
    if (this.isOp(this.peek(), '}')) this.next();
    if (rows.length > 1 && rows[rows.length - 1].length === 1 && !rows[rows.length - 1][0].kids.length) rows.pop();
    return { t: 'table', open: kind, close, align, rows, single, cases };
  }
}

export function parseEquation(script) {
  const p = new Parser(String(script ?? ''));
  const kids = [];
  while (p.peek()) {
    const part = p.seq();
    kids.push(...part);
    if (p.peek()) p.next(); // a stray closing brace
  }
  return { t: 'seq', kids };
}

// ---------------------------------------------------------------- layout ---

// Layout constants. [추정] unless said otherwise; ASC/DESC and the script shifts are fitted so that the box of the
// 한글-saved `(a+b) ^{2} =a ^{2} +2ab+b ^{2}` (10 pt: 1.163 em high, base line at 89 %) comes out the same.
export const PARAMS = {
  axis: 0.27, // height of the fraction line above the baseline (em)
  rule: 0.05, // line thickness (em)
  asc: 0.8, desc: 0.13, // a text box
  scriptK: 0.62, // script size / base size
  supMin: 0.54, supRaise: 0.3, subMin: 0.2,
  fracK: 1.0, // [관찰] viewer 3x zoom: a/b and a+b/a-b are drawn at the size of the x in [x] (a+b is 97 px wide at 3x, 2.2 em at 44 px/em); was 0.55 [추정]
  fracGap: 0.12, fracPad: 0.12,
  rowGap: 0.3, colGap: 0.35, casesGap: 0.8, alignGap: 0.15, // [관찰] viewer 3x: pmatrix/bmatrix/dmatrix columns 1 2 3 are 35 px apart with 20 px digits (gap about 0.35 em); cases columns x^2 | x>=0 are 32 px apart (0.8 em); was colGap 0.9 [추정]
  
  relPad: 0.28, binPad: 0.22, opW: 0.78, // [관찰] viewer 9x zoom: = and + are 0.78 em wide (CM-like) with about 0.28/0.22 em on each side (x >= 0: gaps 0.5/0.46 em with the side bearings); 한글's saved box of (a+b)^2=a^2+2ab+b^2 (10105) matches the same widths summed (about 10200); the editor's Times glyph is narrower, so it is stretched to opW; was relPad .37 binPad .3 with the narrow glyph [추정]
  fnPad: 0.14,
  limGap: 0.1, limK: 0.7, // limits above/below a large operator
  cornerH: 0.5, // [관찰] viewer 3x: ⌈ ⌉ marks beside a one-line body are about 0.5 em tall, top only (⌊ ⌋ the same at the bottom [추정])
  sumW: 0.9, sumH: 1.5, // ∑ ∏ box (em)
};
const P = PARAMS;
const r1 = v => Math.round(v * 10) / 10;
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };
const esc = s => String(s).replace(/[&<>"]/g, c => ESC[c]);

const empty = () => ({ w: 0, a: 0, d: 0, draw: () => '' });

function hbox(boxes) {
  if (boxes.length === 1) return boxes[0];
  let w = 0;
  let a = 0;
  let d = 0;
  for (const b of boxes) { w += b.w; a = Math.max(a, b.a); d = Math.max(d, b.d); }
  return { w, a, d, draw: (x, y, col) => {
    let s = '';
    let cx = x;
    for (const b of boxes) { s += b.draw(cx, y, col); cx += b.w; }
    return s;
  } };
}

// vertical stack of boxes (each with its own x offset inside width w); `ys` are baselines relative to the result's baseline
function place(parts, w, a, d) {
  return { w, a, d, draw: (x, y, col) => parts.map(p => p.box.draw(x + p.x, y + p.y, col)).join('') };
}

function textBox(s, size, { italic = false, bold = false } = {}) {
  const w = measure100(s, italic, bold) * size / 100;
  return { w, a: P.asc * size, d: P.desc * size, draw: (x, y, col) => s.trim() === '' ? '' :
    `<text x="${r1(x)}" y="${r1(y)}" font-size="${r1(size)}" fill="${col}"${italic ? ' font-style="italic"' : ''}${bold ? ' font-weight="bold"' : ''} xml:space="preserve">${esc(s)}</text>` };
}

function stroke(path, size, col, width = P.rule, fill = 'none') {
  return `<path d="${path}" fill="${fill}" stroke="${col}" stroke-width="${r1(width * size)}" stroke-linejoin="miter" stroke-linecap="butt"/>`;
}

function line(x1, y1, x2, y2, size, col, width = P.rule) {
  return `<line x1="${r1(x1)}" y1="${r1(y1)}" x2="${r1(x2)}" y2="${r1(y2)}" stroke="${col}" stroke-width="${r1(width * size)}"/>`;
}

function spaceBox(w) { return { w, a: 0, d: 0, draw: () => '' }; }

// -- big operators and delimiters drawn as paths --

function opGlyph(sym, size) {
  // returns {w, a, d, draw} for a large operator; height is centred on the fraction axis
  const k = { sum: [P.sumW, P.sumH], prod: [P.sumW, P.sumH], coprod: [P.sumW, P.sumH], union: [0.95, 1.1], inter: [0.95, 1.1],
    int: [0.62, 1.9], oint: [0.8, 1.9], iint: [1.1, 1.9], iiint: [1.6, 1.9], oiint: [1.3, 1.9], oiiint: [1.8, 1.9] }[sym];
  if (!k) {
    const t = textBox(({ sqcup: '⊔', oplus: '⊕', otimes: '⊗', odot: '⊙', vee: '⋁', wedge: '⋀' })[sym] || '?', size * 1.4);
    return t;
  }
  const w = k[0] * size;
  const h = k[1] * size;
  const a = P.axis * size + h / 2;
  const d = h / 2 - P.axis * size;
  return { w, a, d, draw: (x, y, col) => {
    const top = y - a;
    const X = u => x + u * w;
    const Y = v => top + v * h;
    const sw = sym.endsWith('nt') || sym.includes('int') ? 0.06 : 0.07;
    const sgn = (ox = 0, ww = w) => {
      const sx = u => x + ox + u * ww;
      return `<path d="M${r1(sx(0.78))} ${r1(Y(0.06))} Q${r1(sx(0.6))} ${r1(Y(-0.02))} ${r1(sx(0.52))} ${r1(Y(0.16))} L${r1(sx(0.34))} ${r1(Y(0.84))} Q${r1(sx(0.26))} ${r1(Y(1.02))} ${r1(sx(0.08))} ${r1(Y(0.94))}" fill="none" stroke="${col}" stroke-width="${r1(sw * size)}" stroke-linecap="round"/>`;
    };
    switch (sym) {
      case 'sum':
        return stroke(`M${r1(X(0.88))} ${r1(Y(0.1))} V${r1(Y(0))} H${r1(X(0.08))} L${r1(X(0.52))} ${r1(Y(0.5))} L${r1(X(0.08))} ${r1(Y(1))} H${r1(X(0.92))} V${r1(Y(0.9))}`, size, col, sw);
      case 'prod': case 'coprod': {
        const f = sym === 'prod';
        return stroke(`M${r1(X(0.04))} ${r1(Y(f ? 0 : 1))} H${r1(X(0.96))} M${r1(X(0.2))} ${r1(Y(0))} V${r1(Y(1))} M${r1(X(0.8))} ${r1(Y(0))} V${r1(Y(1))}`, size, col, sw);
      }
      case 'union': return stroke(`M${r1(X(0.1))} ${r1(Y(0))} V${r1(Y(0.6))} A${r1(w * 0.4)} ${r1(h * 0.4)} 0 0 0 ${r1(X(0.9))} ${r1(Y(0.6))} V${r1(Y(0))}`, size, col, sw);
      case 'inter': return stroke(`M${r1(X(0.1))} ${r1(Y(1))} V${r1(Y(0.4))} A${r1(w * 0.4)} ${r1(h * 0.4)} 0 0 1 ${r1(X(0.9))} ${r1(Y(0.4))} V${r1(Y(1))}`, size, col, sw);
      case 'int': return sgn();
      case 'oint': return sgn(0, w) + `<ellipse cx="${r1(X(0.43))}" cy="${r1(Y(0.5))}" rx="${r1(w * 0.28)}" ry="${r1(h * 0.1)}" fill="none" stroke="${col}" stroke-width="${r1(0.04 * size)}"/>`;
      case 'iint': return sgn(0, w * 0.6) + sgn(w * 0.4, w * 0.6);
      case 'iiint': return sgn(0, w * 0.5) + sgn(w * 0.25, w * 0.5) + sgn(w * 0.5, w * 0.5);
      case 'oiint': return sgn(0, w * 0.6) + sgn(w * 0.4, w * 0.6) + `<ellipse cx="${r1(X(0.5))}" cy="${r1(Y(0.5))}" rx="${r1(w * 0.36)}" ry="${r1(h * 0.1)}" fill="none" stroke="${col}" stroke-width="${r1(0.04 * size)}"/>`;
      default: return sgn(0, w * 0.5) + sgn(w * 0.25, w * 0.5) + sgn(w * 0.5, w * 0.5) + `<ellipse cx="${r1(X(0.5))}" cy="${r1(Y(0.5))}" rx="${r1(w * 0.42)}" ry="${r1(h * 0.1)}" fill="none" stroke="${col}" stroke-width="${r1(0.04 * size)}"/>`;
    }
  } };
}

const DELIM_W = { '(': 0.33, ')': 0.33, '[': 0.3, ']': 0.3, '{': 0.4, '}': 0.4, '|': 0.18, '‖': 0.3, '<': 0.34, '>': 0.34,
  '⌈': 0.3, '⌉': 0.3, '⌊': 0.3, '⌋': 0.3, '/': 0.4, '\\': 0.4 };

// A delimiter stretched over a (above the baseline) and d (below). Up to one text line the font's own glyph is used;
// taller ones are drawn as paths (fonts have no large forms of them).
function delimiter(ch, size, a, d) {
  if (!ch) return spaceBox(0);
  const h = a + d;
  const sz = size;
  const w = (DELIM_W[ch] ?? 0.33) * sz;
  if (h <= 1.1 * size && !'⌈⌉⌊⌋'.includes(ch)) {
    const t = textBox(ch === '<' ? '〈' : ch === '>' ? '〉' : ch, size);
    return { ...t, w, a, d };
  }
  return { w, a, d, drawn: true, draw: (x, y, col) => {
    const top = y - a;
    const bot = y + d;
    const X = u => r1(x + u * w);
    const sw = 0.055 * sz;
    const cy = (top + bot) / 2;
    // [관찰] viewer 3x: lceil/rceil beside a one-line body are small corner marks (about 0.5 em tall) at the top only, not a full-height stem
    const small = h <= 1.1 * size;
    const cTop = top;
    const cBot = small ? top + P.cornerH * size : bot;
    const fTop = small ? bot - P.cornerH * size : top;
    const P_ = (path) => `<path d="${path}" fill="none" stroke="${col}" stroke-width="${r1(sw)}" stroke-linecap="butt"/>`;
    switch (ch) {
      case '(': return P_(`M${X(0.8)} ${r1(top)} Q${X(0.1)} ${r1(cy)} ${X(0.8)} ${r1(bot)}`);
      case ')': return P_(`M${X(0.2)} ${r1(top)} Q${X(0.9)} ${r1(cy)} ${X(0.2)} ${r1(bot)}`);
      case '[': return P_(`M${X(0.85)} ${r1(top)} H${X(0.2)} V${r1(bot)} H${X(0.85)}`);
      case ']': return P_(`M${X(0.15)} ${r1(top)} H${X(0.8)} V${r1(bot)} H${X(0.15)}`);
      case '{': return P_(`M${X(0.9)} ${r1(top)} Q${X(0.5)} ${r1(top)} ${X(0.5)} ${r1(top + h * 0.15)} V${r1(cy - h * 0.07)} Q${X(0.5)} ${r1(cy)} ${X(0.1)} ${r1(cy)} Q${X(0.5)} ${r1(cy)} ${X(0.5)} ${r1(cy + h * 0.07)} V${r1(bot - h * 0.15)} Q${X(0.5)} ${r1(bot)} ${X(0.9)} ${r1(bot)}`);
      case '}': return P_(`M${X(0.1)} ${r1(top)} Q${X(0.5)} ${r1(top)} ${X(0.5)} ${r1(top + h * 0.15)} V${r1(cy - h * 0.07)} Q${X(0.5)} ${r1(cy)} ${X(0.9)} ${r1(cy)} Q${X(0.5)} ${r1(cy)} ${X(0.5)} ${r1(cy + h * 0.07)} V${r1(bot - h * 0.15)} Q${X(0.5)} ${r1(bot)} ${X(0.1)} ${r1(bot)}`);
      case '|': return P_(`M${X(0.5)} ${r1(top)} V${r1(bot)}`);
      case '‖': return P_(`M${X(0.3)} ${r1(top)} V${r1(bot)} M${X(0.7)} ${r1(top)} V${r1(bot)}`);
      case '<': return P_(`M${X(0.85)} ${r1(top)} L${X(0.15)} ${r1(cy)} L${X(0.85)} ${r1(bot)}`);
      case '>': return P_(`M${X(0.15)} ${r1(top)} L${X(0.85)} ${r1(cy)} L${X(0.15)} ${r1(bot)}`);
      case '⌈': return P_(`M${X(0.85)} ${r1(cTop)} H${X(0.2)} V${r1(cBot)}`);
      case '⌉': return P_(`M${X(0.15)} ${r1(cTop)} H${X(0.8)} V${r1(cBot)}`);
      case '⌊': return P_(`M${X(0.2)} ${r1(fTop)} V${r1(bot)} H${X(0.85)}`);
      case '⌋': return P_(`M${X(0.8)} ${r1(fTop)} V${r1(bot)} H${X(0.15)}`);
      case '/': return P_(`M${X(0.9)} ${r1(top)} L${X(0.1)} ${r1(bot)}`);
      case '\\': return P_(`M${X(0.1)} ${r1(top)} L${X(0.9)} ${r1(bot)}`);
      default: return textBox(ch, (a + d) * 0.9).draw(x, y, col);
    }
  } };
}

// An accent over a body of width w whose top is at topY. hat/check/tilde/arch grow with a wide body.
function accentArt(kind, w, size, col, x, topY) {
  const cx = x + w / 2;
  const m = size * 0.22;
  const y0 = topY - 0.04 * size;
  const sw = r1(0.045 * size);
  const half = Math.max(m * 0.8, Math.min(w / 2, size * 2) * (w > size * 0.8 ? 0.9 : 0.8));
  const P_ = d => `<path d="${d}" fill="none" stroke="${col}" stroke-width="${sw}" stroke-linejoin="miter"/>`;
  switch (kind) {
    case 'hat': return P_(`M${r1(cx - half)} ${r1(y0)} L${r1(cx)} ${r1(y0 - m)} L${r1(cx + half)} ${r1(y0)}`);
    case 'check': return P_(`M${r1(cx - half)} ${r1(y0 - m)} L${r1(cx)} ${r1(y0)} L${r1(cx + half)} ${r1(y0 - m)}`);
    case 'tilde': return P_(`M${r1(cx - half * 1.2)} ${r1(y0 - m * 0.3)} Q${r1(cx - half * 0.6)} ${r1(y0 - m * 1.2)} ${r1(cx)} ${r1(y0 - m * 0.6)} T${r1(cx + half * 1.2)} ${r1(y0 - m * 0.9)}`);
    case 'acute': return P_(`M${r1(cx - m * 0.2)} ${r1(y0)} L${r1(cx + m * 0.5)} ${r1(y0 - m)}`);
    case 'grave': return P_(`M${r1(cx + m * 0.2)} ${r1(y0)} L${r1(cx - m * 0.5)} ${r1(y0 - m)}`);
    case 'dot': return `<circle cx="${r1(cx)}" cy="${r1(y0 - m * 0.4)}" r="${r1(0.04 * size)}" fill="${col}"/>`;
    case 'ddot': return [-1, 1].map(s => `<circle cx="${r1(cx + s * 0.1 * size)}" cy="${r1(y0 - m * 0.4)}" r="${r1(0.04 * size)}" fill="${col}"/>`).join('');
    case 'bar': case 'overline': return P_(`M${r1(x)} ${r1(y0 - m * 0.4)} H${r1(x + w)}`);
    case 'vec': return P_(`M${r1(x)} ${r1(y0 - m * 0.4)} H${r1(x + w)} M${r1(x + w - m * 0.5)} ${r1(y0 - m * 0.8)} L${r1(x + w)} ${r1(y0 - m * 0.4)} L${r1(x + w - m * 0.5)} ${r1(y0)}`);
    case 'dyad': return P_(`M${r1(x)} ${r1(y0 - m * 0.4)} H${r1(x + w)} M${r1(x + m * 0.5)} ${r1(y0 - m * 0.8)} L${r1(x)} ${r1(y0 - m * 0.4)} L${r1(x + m * 0.5)} ${r1(y0)} M${r1(x + w - m * 0.5)} ${r1(y0 - m * 0.8)} L${r1(x + w)} ${r1(y0 - m * 0.4)} L${r1(x + w - m * 0.5)} ${r1(y0)}`);
    case 'arch': return P_(`M${r1(x)} ${r1(y0)} Q${r1(cx)} ${r1(y0 - m * 1.8)} ${r1(x + w)} ${r1(y0)}`);
    default: return '';
  }
}

// What a script that cannot be drawn shows: a dashed red box with a message (the script itself is never touched).
function errorBox(msg, size) {
  const w = size * 6;
  return { w, a: P.asc * size, d: P.desc * size, error: msg, draw: (x, y, col) =>
    `<rect x="${r1(x)}" y="${r1(y - P.asc * size)}" width="${r1(w)}" height="${r1((P.asc + P.desc) * size)}" fill="none" stroke="#c00" stroke-width="${r1(0.04 * size)}" stroke-dasharray="${r1(0.2 * size)} ${r1(0.12 * size)}"/>` +
    `<text x="${r1(x + 0.15 * size)}" y="${r1(y)}" font-size="${r1(size * 0.6)}" fill="#c00">${esc('수식 오류')}</text>` };
}

export function layoutEquation(script, { size = 1000, color = '#000000' } = {}) {
  let ast = null;
  let box;
  try {
    ast = parseEquation(script);
    box = lay(ast, size, 0);
    if (![box.w, box.a, box.d].every(Number.isFinite)) throw new Error('수식의 크기를 계산할 수 없습니다.');
  } catch (e) {
    box = errorBox(e instanceof RangeError ? '수식이 너무 깊습니다.' : (e && e.message) || '수식 오류', size);
  }
  const col0 = color;
  return {
    w: box.w, a: box.a, d: box.d, ast, error: box.error || null,
    svg: (x, y) => `<g font-family='${EQ_FONT.replace(/'/g, '')}' fill="${col0}">${box.draw(x, y, col0)}</g>`,
  };
}

function scriptSize(size, level) { return Math.max(size * P.scriptK, size * 0.4 * (level > 2 ? 0.8 : 1)); }

function layKids(kids, size, level) {
  const boxes = [];
  const lines = [[]];
  for (const k of kids) {
    if (k.t === 'newline') { lines.push([]); continue; }
    lines[lines.length - 1].push(k);
  }
  if (lines.length > 1) {
    const rows = lines.map(l => layKids(l, size, level));
    return stackBoxes(rows, 'left', size, 0.2);
  }
  let prev = null;
  for (const k of kids) {
    const b = lay(k, size, level, prev);
    if (b.w || b.a || b.d) boxes.push(b);
    prev = k;
  }
  return boxes.length ? hbox(boxes) : empty();
}

function stackBoxes(rows, align, size, gap) {
  const w = Math.max(0, ...rows.map(r => r.w));
  const g = gap * size;
  const parts = [];
  let y = 0;
  rows.forEach((r, i) => {
    if (i === 0) y = r.a; else y += rows[i - 1].d + g + r.a;
    const x = align === 'left' ? 0 : align === 'right' ? w - r.w : (w - r.w) / 2;
    parts.push({ box: r, x, y });
  });
  const last = rows[rows.length - 1];
  const total = (last ? y + last.d : 0);
  // the stack is centred on the fraction axis: its baseline is `a` below the top
  const a = total / 2 + P.axis * size;
  const d = total - a;
  parts.forEach(p => { p.y -= a; });
  return place(parts, w, a, d);
}

function lay(node, size, level, prev = null) {
  switch (node.t) {
    case 'seq': return layKids(node.kids, size, level);
    case 'space': return spaceBox(node.em * size);
    case 'newline': return empty();
    case 'text': return layText(node, size, prev);
    case 'script': return layScript(node, size, level);
    case 'lscript': return layLeftScript(node, size, level);
    case 'frac': return layFrac(node, size, level);
    case 'binom': {
      const inner = layFracParts(lay(node.top, size * P.fracK, level), lay(node.bottom, size * P.fracK, level), size, false);
      return withDelims(inner, '(', ')', size);
    }
    case 'sqrt': return laySqrt(node, size, level);
    case 'bigop': return layBigop(node, size, level);
    case 'lr': {
      const body = lay(node.body, size, level);
      return withDelims(body, node.open, node.close, size);
    }
    case 'bigdelim': {
      const h = node.k * size;
      return delimiter(node.ch, size, h / 2 + P.axis * size, h / 2 - P.axis * size);
    }
    case 'table': return layTable(node, size, level);
    case 'accent': return layAccent(node, size, level);
    case 'brace': return layBrace(node, size, level);
    case 'big': return lay(node.body, size * node.k, level);
    case 'not': {
      const b = lay(node.body, size, level);
      return { ...b, draw: (x, y, col) => b.draw(x, y, col) + line(x + b.w * 0.15, y + b.d * 0.6, x + b.w * 0.85, y - b.a * 0.9, size, col, 0.04) };
    }
    case 'color': {
      const b = lay(node.body, size, level);
      const c = `#${node.rgb.map(v => v.toString(16).padStart(2, '0')).join('')}`;
      return { ...b, draw: (x, y) => b.draw(x, y, c) };
    }
    case 'rel': return layRel(node, size, level);
    default: return empty();
  }
}

function layText(node, size, prev) {
  const s = node.s;
  if (!s) return empty();
  const letters = !node.rm && /^[A-Za-zͰ-Ͽ]+$/.test(s);
  const italic = (letters || (node.quoted && /[A-Za-z]/.test(s) && !node.rm)) && !node.bold;
  let b = textBox(s, size, { italic, bold: node.bold });
  if ((node.kind === 'rel' || node.kind === 'bin') && s.length === 1 && '=+−-<>≥≤≠≈≡±'.includes(s) && b.w > 0) {
    const sx = Math.min(1.45, P.opW * size / b.w);
    const t = b;
    b = { ...t, w: t.w * sx, draw: (x, y, col) => `<g transform="translate(${r1(x)} ${r1(y)}) scale(${r1(sx * 100) / 100} 1)">${t.draw(0, 0, col)}</g>` };
  }
  const pad = node.kind === 'rel' ? P.relPad : node.kind === 'bin' ? P.binPad : 0;
  if (node.quoted) return b;
  if (node.kind === 'fn') return hbox([b, spaceBox(P.fnPad * size)]);
  if (!pad) return b;
  // a binary operator at the start of a term (or after another operator) hugs what follows
  const lead = node.kind === 'rel' || (prev && !(prev.t === 'text' && prev.kind)) ? pad * size : 0;
  return hbox([spaceBox(lead), b, spaceBox(pad * size)]);
}

function layScript(node, size, level) {
  const base = lay(node.base, size, level);
  const ss = scriptSize(size, level);
  const sup = node.sup ? lay(node.sup, node.primes ? size : ss, level + 1) : null;
  const sub = node.sub ? lay(node.sub, ss, level + 1) : null;
  const upShift = node.primes ? 0 : Math.max(P.supMin * size, base.a - P.supRaise * size);
  const downShift = Math.max(P.subMin * size, base.d * 0.9 + 0.05 * size);
  const gap = 0.03 * size;
  let supY = sup ? upShift : 0;
  let subY = sub ? downShift : 0;
  if (sup && sub) {
    const need = (sup.d + sub.a) + 0.1 * size;
    if (supY + subY < need) { subY = need - supY; }
  }
  const w = base.w + gap + Math.max(sup ? sup.w : 0, sub ? sub.w : 0);
  const a = Math.max(base.a, sup ? supY + sup.a : 0);
  const d = Math.max(base.d, sub ? subY + sub.d : 0);
  const parts = [{ box: base, x: 0, y: 0 }];
  if (sup) parts.push({ box: sup, x: base.w + gap, y: -supY });
  if (sub) parts.push({ box: sub, x: base.w + gap, y: subY });
  return place(parts, w, a, d);
}

// x LSUP a LSUB b: the scripts stand to the left of the base
function layLeftScript(node, size, level) {
  const base = lay(node.base, size, level);
  const ss = scriptSize(size, level);
  const sup = node.lsup ? lay(node.lsup, ss, level + 1) : null;
  const sub = node.lsub ? lay(node.lsub, ss, level + 1) : null;
  const upShift = Math.max(P.supMin * size, base.a - P.supRaise * size);
  let subY = sub ? Math.max(P.subMin * size, base.d * 0.9 + 0.05 * size) : 0;
  const supY = sup ? upShift : 0;
  if (sup && sub) subY = Math.max(subY, sup.d + sub.a + 0.1 * size - supY);
  const lw = Math.max(sup ? sup.w : 0, sub ? sub.w : 0);
  const gap = lw ? 0.03 * size : 0;
  const parts = [{ box: base, x: lw + gap, y: 0 }];
  if (sup) parts.push({ box: sup, x: lw - sup.w, y: -supY });
  if (sub) parts.push({ box: sub, x: lw - sub.w, y: subY });
  return place(parts, lw + gap + base.w, Math.max(base.a, sup ? supY + sup.a : 0), Math.max(base.d, sub ? subY + sub.d : 0));
}

function layFracParts(num, den, size, rule = true) {
  const w = Math.max(num.w, den.w) + P.fracPad * size;
  const t = P.rule * size;
  const axis = P.axis * size;
  const gap = P.fracGap * size;
  const numY = -(axis + t / 2 + gap + num.d);
  const denY = -axis + t / 2 + gap + den.a;
  const a = axis + t / 2 + gap + num.d + num.a;
  const d = den.a + den.d + gap + t / 2 - axis;
  const parts = [{ box: num, x: (w - num.w) / 2, y: numY }, { box: den, x: (w - den.w) / 2, y: denY }];
  if (rule) parts.push({ box: { w: 0, a: 0, d: 0, draw: (x, y, col) => line(x, y, x + w, y, size, col) }, x: 0, y: -axis });
  return place(parts, w, a, Math.max(d, 0));
}

function layFrac(node, size, level) {
  const num = lay(node.num, size * P.fracK, level);
  const den = lay(node.den, size * P.fracK, level);
  if (node.kind === 'choose') return withDelims(layFracParts(num, den, size, false), '(', ')', size);
  return layFracParts(num, den, size, node.kind !== 'atop');
}

function laySqrt(node, size, level) {
  const body = lay(node.body, size, level);
  const idx = node.index ? lay(node.index, size * 0.55, level + 1) : null;
  const top = Math.max(body.a, P.asc * size * 0.9) + 0.14 * size;
  const bot = Math.max(body.d, 0.1 * size) + 0.04 * size;
  const h = top + bot;
  const rw = 0.5 * size;
  const lead = idx ? Math.max(0, idx.w - 0.2 * size) : 0;
  const w = lead + rw + body.w + 0.08 * size;
  const parts = [{ box: body, x: lead + rw, y: 0 }];
  if (idx) parts.push({ box: idx, x: 0, y: -top + h * 0.45 });
  parts.push({ box: { w: 0, a: 0, d: 0, draw: (x, y, col) => {
    const x0 = x + lead;
    const yt = y - top;
    const yb = y + bot;
    const p = [[x0, yt + h * 0.58], [x0 + 0.1 * size, yt + h * 0.52], [x0 + 0.24 * size, yb], [x0 + 0.5 * size, yt], [x + w, yt]];
    return `<path d="M${p.map(q => `${r1(q[0])} ${r1(q[1])}`).join(' L')}" fill="none" stroke="${col}" stroke-width="${r1(0.05 * size)}" stroke-linejoin="miter"/>`;
  } }, x: 0, y: 0 });
  return place(parts, w, top, bot);
}

function layBigop(node, size, level) {
  const under = node.limits || node.sym === 'lim';
  const ss = under ? Math.max(size * P.limK * (level > 1 ? 0.8 : 1), size * 0.4) : scriptSize(size, level);
  const sup = node.sup ? lay(node.sup, ss, level + 1) : null;
  const sub = node.sub ? lay(node.sub, ss, level + 1) : null;
  let sym;
  if (node.sym === 'lim') sym = textBox(node.text || 'lim', size);
  else sym = opGlyph(node.sym, node.small ? size * 0.75 : size);
  if (node.sym === 'lim' && !sup && !sub) return hbox([sym, spaceBox(P.fnPad * size)]);
  if (under && (sup || sub)) {
    const w = Math.max(sym.w, sup ? sup.w : 0, sub ? sub.w : 0);
    const gap = P.limGap * size;
    const parts = [{ box: sym, x: (w - sym.w) / 2, y: 0 }];
    let a = sym.a;
    let d = sym.d;
    if (sup) { const y = -(sym.a + gap + sup.d); parts.push({ box: sup, x: (w - sup.w) / 2, y }); a = sym.a + gap + sup.d + sup.a; }
    if (sub) { const y = sym.d + gap + sub.a; parts.push({ box: sub, x: (w - sub.w) / 2, y }); d = sym.d + gap + sub.a + sub.d; }
    return place(parts, w + 0.1 * size, a, d);
  }
  // limits at the side (integrals)
  const gap = 0.03 * size;
  const w = sym.w + gap + Math.max(sup ? sup.w : 0, sub ? sub.w : 0);
  const parts = [{ box: sym, x: 0, y: 0 }];
  let a = sym.a;
  let d = sym.d;
  if (sup) { const y = -(sym.a - sup.a - 0.02 * size); parts.push({ box: sup, x: sym.w + gap + 0.2 * size * (node.sym.includes('int') ? 1 : 0), y }); a = Math.max(a, sym.a + 0.02 * size); }
  if (sub) { const y = sym.d - sub.d + 0.02 * size; parts.push({ box: sub, x: sym.w + gap, y }); }
  return place(parts, w + (node.sym.includes('int') && sup ? 0.2 * size : 0), a, d);
}

function withDelims(body, open, close, size) {
  // stretch over the body, symmetric about the fraction axis
  const axis = P.axis * size;
  const half = Math.max(body.a - axis, body.d + axis, 0.55 * size) + 0.04 * size;
  const a = half + axis;
  const d = half - axis;
  const l = delimiter(open, size, a, d);
  const r = delimiter(close, size, a, d);
  return hbox([l, spaceBox(0.04 * size), body, spaceBox(0.04 * size), r]);
}

function layTable(node, size, level) {
  const rows = node.rows.map(r => r.map(c => lay(c, size, level)));
  const cols = Math.max(1, ...rows.map(r => r.length));
  if (node.single || node.cases) {
    // one column (pile / cases): rows stacked with the chosen alignment
    const cells = rows.map(r => hbox(r.length > 1 ? r.flatMap((c, i) => (i ? [spaceBox(P.casesGap * size), c] : [c])) : r));
    const stack = stackBoxes(cells.length ? cells : [empty()], node.align === 'center' ? 'center' : node.align, size, 0.28);
    return node.open ? withDelims(stack, node.open, node.close, size) : stack;
  }
  const colW = new Array(cols).fill(0);
  rows.forEach(r => r.forEach((c, i) => { colW[i] = Math.max(colW[i], c.w); }));
  // [관찰] a table written with col/lcol/rcol has no gap between the columns in the viewer
  const colGap = node.colAlign?.length ? 0 : node.align === 'align' ? P.alignGap * size : P.colGap * size;
  const rowGap = P.rowGap * size;
  const parts = [];
  let y = 0;
  // a row is at least one text line high
  const rowBoxes = rows.map(r => ({ a: Math.max(P.asc * size, ...r.map(c => c.a)), d: Math.max(P.desc * size, ...r.map(c => c.d)) }));
  rows.forEach((r, ri) => {
    y = ri === 0 ? rowBoxes[0].a : y + rowBoxes[ri - 1].d + rowGap + rowBoxes[ri].a;
    let x = 0;
    r.forEach((c, ci) => {
      const align = node.colAlign?.[ci] || (node.align === 'align' ? (ci % 2 ? 'left' : 'right') : node.align);
      const ox = align === 'left' ? 0 : align === 'right' ? colW[ci] - c.w : (colW[ci] - c.w) / 2;
      parts.push({ box: c, x: x + ox, y });
      x += colW[ci] + colGap;
    });
  });
  const w = colW.reduce((s, v) => s + v, 0) + colGap * (cols - 1);
  const last = rowBoxes[rowBoxes.length - 1] || { d: 0 };
  const total = y + last.d;
  const shift = total / 2 + P.axis * size;
  parts.forEach(p => { p.y -= shift; });
  const table = place(parts, w, total / 2 + P.axis * size, total / 2 - P.axis * size);
  return node.open ? withDelims(table, node.open, node.close, size) : table;
}

function layAccent(node, size, level) {
  const body = lay(node.body, size, level);
  if (node.kind === 'under' || node.kind === 'underline') {
    return { ...body, d: body.d + 0.12 * size, draw: (x, y, col) => body.draw(x, y, col) + line(x, y + body.d + 0.06 * size, x + body.w, y + body.d + 0.06 * size, size, col, 0.045) };
  }
  const lift = 0.2 * size;
  return { ...body, a: body.a + lift, draw: (x, y, col) => body.draw(x, y, col) + accentArt(node.kind, body.w, size, col, x, y - body.a) };
}

// overbrace / underbrace with a label on the open side [추정: the doc lists neither; the label is the ^ or _ argument]
function layBrace(node, size, level) {
  const body = lay(node.body, size, level);
  const label = node.label ? lay(node.label, scriptSize(size, level), level + 1) : null;
  const h = 0.22 * size;
  const gap = 0.06 * size;
  const w = Math.max(body.w, label ? label.w : 0);
  const bx = (w - body.w) / 2;
  const parts = [{ box: body, x: bx, y: 0 }];
  const sgn = node.over ? -1 : 1;
  const edge = node.over ? body.a + gap : body.d + gap;
  const brace = { w: 0, a: 0, d: 0, draw: (x, y, col) => {
    const y0 = y + sgn * edge;
    const y1 = y0 + sgn * h;
    const x0 = x + bx;
    const x1 = x0 + body.w;
    const mid = (x0 + x1) / 2;
    const k = h * 0.5;
    return stroke(`M${r1(x0)} ${r1(y0)} Q${r1(x0)} ${r1(y0 + sgn * k)} ${r1(x0 + k)} ${r1(y0 + sgn * k)} H${r1(mid - k)} Q${r1(mid)} ${r1(y0 + sgn * k)} ${r1(mid)} ${r1(y1)} Q${r1(mid)} ${r1(y0 + sgn * k)} ${r1(mid + k)} ${r1(y0 + sgn * k)} H${r1(x1 - k)} Q${r1(x1)} ${r1(y0 + sgn * k)} ${r1(x1)} ${r1(y0)}`, size, col, 0.04);
  } };
  parts.push({ box: brace, x: 0, y: 0 });
  let a = body.a;
  let d = body.d;
  if (node.over) {
    a = body.a + gap + h;
    if (label) { parts.push({ box: label, x: (w - label.w) / 2, y: -(a + 0.04 * size + label.d) }); a += 0.04 * size + label.d + label.a; }
  } else {
    d = body.d + gap + h;
    if (label) { parts.push({ box: label, x: (w - label.w) / 2, y: d + 0.04 * size + label.a }); d += 0.04 * size + label.a + label.d; }
  }
  return place(parts, w, a, d);
}

function layRel(node, size, level) {
  const arrow = lay(node.arrow, size, level);
  const ss = size * 0.62;
  const over = node.over ? lay(node.over, ss, level + 1) : empty();
  const under = node.under ? lay(node.under, ss, level + 1) : empty();
  const w = Math.max(arrow.w, over.w, under.w) + 0.3 * size;
  const parts = [{ box: arrow, x: (w - arrow.w) / 2, y: 0 }, { box: over, x: (w - over.w) / 2, y: -(arrow.a + over.d + 0.02 * size) },
    { box: under, x: (w - under.w) / 2, y: arrow.d + under.a + 0.02 * size }];
  return place(parts, w, arrow.a + over.a + over.d + 0.02 * size, arrow.d + under.a + under.d + 0.02 * size);
}

// Box of a script for a given base size (HWPUNIT): {width, height, baseLine} for the file (baseLine in percent)
export function measureEquation(script, size = 1000) {
  const b = layoutEquation(script, { size });
  const h = b.a + b.d;
  return { width: Math.max(1, Math.round(b.w)), height: Math.max(1, Math.round(h)),
    baseLine: h > 0 ? Math.max(0, Math.min(100, Math.round(100 * b.a / h))) : 80, error: b.error };
}

// ---- drawing a stored equation into the page ----

const layoutCache = new WeakMap();

export function cachedLayout(eq) {
  let b = layoutCache.get(eq);
  if (!b) {
    b = layoutEquation(eq.script, { size: eq.size || 1000, color: eq.color || '#000000' });
    layoutCache.set(eq, b);
  }
  return b;
}

// An equation entry {x, y, w, h, item} of the laid-out page: the script drawn with its base line at the stored
// percentage of the box (a script that was never measured falls back to its own ascent).
export function renderEquation(e) {
  const eq = e.item.eq;
  const b = cachedLayout(eq);
  const base = eq.baseLine > 0 && e.h > 0 ? e.h * eq.baseLine / 100 : b.a;
  return `<g class="equation"><rect x="${r1(e.x)}" y="${r1(e.y)}" width="${r1(e.w)}" height="${r1(e.h)}" fill="none"/>${b.svg(e.x, e.y + base)}</g>`;
}
