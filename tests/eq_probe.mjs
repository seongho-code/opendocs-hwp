// Probe of the equation parser and layout (static/js/eqlayout.js, eqpalette.js) for tests/test_equation_layout_node.py.
// stdin: {"scripts": [...], "sizes": [...]}; stdout: one JSON entry per script with the node types, the text nodes,
// the box (HWPUNIT) and whether the layout reported an error. No DOM is needed.
import { layoutEquation, parseEquation, measureEquation, checkScript, KNOWN, PARAMS } from '../src/opendocs_hwp/app/static/js/eqlayout.js';
import { GROUPS, ALL_ITEMS } from '../src/opendocs_hwp/app/static/js/eqpalette.js';
import { nextBlank } from '../src/opendocs_hwp/app/static/js/equation.js';

const chunks = [];
for await (const c of process.stdin) chunks.push(c);
const req = JSON.parse(Buffer.concat(chunks).toString() || '{}');

function walk(n, out) {
  if (!n || typeof n !== 'object') return;
  if (Array.isArray(n)) { n.forEach(x => walk(x, out)); return; }
  if (n.t) { out.types.push(n.t); if (n.t === 'text') out.texts.push(n.s); if (n.t === 'text' && n.kind) out.kinds.push(`${n.kind}:${n.s}`); }
  for (const k of ['kids', 'num', 'den', 'base', 'sup', 'sub', 'lsup', 'lsub', 'body', 'index', 'top', 'bottom', 'arrow', 'over', 'under', 'label']) {
    if (n[k] && typeof n[k] === 'object') walk(n[k], out);
  }
  if (n.rows) n.rows.forEach(r => r.forEach(c => walk(c, out)));
}

const res = [];
for (const s of req.scripts || []) {
  const out = { types: [], texts: [], kinds: [] };
  let b = null;
  let ast = null;
  let failed = null;
  try { b = layoutEquation(s, { size: req.size || 1000 }); } catch (e) { failed = String(e); }
  try {
    ast = parseEquation(s);
    walk(ast, out);
  } catch (e) { /* too deep to parse: layoutEquation made an error box of it */ }
  res.push({
    s, failed, top: ast ? ast.kids.map(k => k.t) : [], ...out,
    w: b?.w, a: b?.a, d: b?.d, error: b?.error ?? null, svg: b ? b.svg(0, 0).length : 0, italics: b ? (b.svg(0, 0).match(/font-style="italic"/g) || []).length : 0,
    node: ast ? ast.kids.map(k => ({ t: k.t, kind: k.kind, open: k.open, close: k.close, align: k.align, colAlign: k.colAlign, rows: k.rows?.map(r => r.length), cases: k.cases, ch: k.ch, sym: k.sym, small: k.small, over: k.over, primes: k.primes, rm: k.rm, bold: k.bold, rgb: k.rgb, s: k.s })) : [],
    check: checkScript(s),
  });
}
const sizes = (req.sizes || []).map(([s, size]) => ({ s, size, ...measureEquation(s, size) }));
const palette = ALL_ITEMS.map(i => ({ group: i.group, label: i.label, text: i.text }));
const palRes = req.palette ? palette.map(i => {
  const text = i.text.replace('|', '');
  const o = { types: [], texts: [], kinds: [] };
  const ast = parseEquation(text);
  walk(ast, o);
  const b = layoutEquation(text, { size: 1000 });
  return { ...i, top: ast.kids.map(k => k.t), types: o.types, w: b.w, a: b.a, d: b.d, error: b.error, check: checkScript(text) };
}) : [];
console.log(JSON.stringify({
  res, sizes, palette: palRes, groups: GROUPS.map(g => [g[0], g[1], g[2].length]), params: PARAMS, known: KNOWN,
  blank: [nextBlank('a {} b {  } c', 0), nextBlank('a {} b {  } c', 4), nextBlank('x', 0)],
}));
