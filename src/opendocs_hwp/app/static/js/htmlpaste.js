// HTML from the system clipboard -> paragraphs of styled runs (and tables), which editconv.js turns into model
// chunks. Only what the model has is kept: bold, italic, underline, strike-through, superscript / subscript, size
// (pt), text colour, highlight colour, font name, paragraph alignment, line breaks, list bullets / numbers (as text)
// and tables (rows x columns of text). The HTML is never put into the page: DOMParser makes an inert document.
//
// Result: {blocks: [Block], styled: boolean}
//   Block = {type: 'para', runs: [{t, st}], align: 'LEFT'|'CENTER'|'RIGHT'|'JUSTIFY'|null}
//         | {type: 'table', rows: [[{runs}]], cols}
//   st    = {bold, italic, underline, strike, sup, sub, size (pt), color '#rrggbb', shade, face}, only explicit keys.

const SKIP = new Set(['SCRIPT', 'STYLE', 'HEAD', 'META', 'LINK', 'TITLE', 'TEMPLATE', 'NOSCRIPT', 'OBJECT', 'IFRAME', 'SVG', 'CANVAS']);
const BLOCK = new Set(['P', 'DIV', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'LI', 'BLOCKQUOTE', 'PRE', 'SECTION', 'ARTICLE', 'HEADER',
  'FOOTER', 'ADDRESS', 'FIGURE', 'FIGCAPTION', 'DL', 'DT', 'DD', 'HR', 'UL', 'OL', 'FORM', 'MAIN', 'NAV', 'ASIDE']);
const HEADING_SCALE = { H1: 2, H2: 1.5, H3: 1.17, H4: 1, H5: 0.83, H6: 0.67 };
const FONT_TAG_SIZES = [0, 10, 13, 16, 18, 24, 32, 48]; // <font size=1..7> in px
const KEYWORD_PX = { 'xx-small': 9, 'x-small': 10, small: 13, medium: 16, large: 18, 'x-large': 24, 'xx-large': 32 };

let colorCtx = null;
export function cssColor(v) {
  if (!v) return null;
  v = v.trim().toLowerCase();
  if (!v || v === 'inherit' || v === 'transparent' || v === 'initial' || v === 'currentcolor' || v === 'unset') return null;
  let m = /^#([0-9a-f]{6})$/.exec(v);
  if (m) return `#${m[1]}`;
  m = /^#([0-9a-f])([0-9a-f])([0-9a-f])$/.exec(v);
  if (m) return `#${m[1]}${m[1]}${m[2]}${m[2]}${m[3]}${m[3]}`;
  m = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:[\s,/]+([\d.]+%?))?\s*\)$/.exec(v);
  if (m) {
    if (m[4] !== undefined && parseFloat(m[4]) === 0) return null;
    return `#${[m[1], m[2], m[3]].map(x => Math.min(255, Number(x)).toString(16).padStart(2, '0')).join('')}`;
  }
  try {
    colorCtx = colorCtx || document.createElement('canvas').getContext('2d');
    colorCtx.fillStyle = '#010203';
    colorCtx.fillStyle = v;
    const got = colorCtx.fillStyle;
    if (got === '#010203' && v !== '#010203') return null; // not a colour
    return /^#[0-9a-f]{6}$/i.test(got) ? got.toLowerCase() : cssColor(got);
  } catch (err) {
    return null;
  }
}

// font-size -> pt (or null). `parent` is the size of the surrounding text in pt.
export function cssSizePt(v, parent) {
  if (!v) return null;
  v = v.trim().toLowerCase();
  if (v in KEYWORD_PX) return KEYWORD_PX[v] * 0.75;
  if (v === 'smaller') return parent * 0.83;
  if (v === 'larger') return parent * 1.2;
  const m = /^([\d.]+)(px|pt|em|rem|%|pc|mm|cm|in)?$/.exec(v);
  if (!m) return null;
  const n = parseFloat(m[1]);
  if (!(n > 0)) return null;
  switch (m[2] || 'px') {
    case 'pt': return n;
    case 'px': return n * 0.75;
    case 'em': case 'rem': return n * parent;
    case '%': return n * parent / 100;
    case 'pc': return n * 12;
    case 'mm': return n * 72 / 25.4;
    case 'cm': return n * 72 / 2.54;
    case 'in': return n * 72;
    default: return null;
  }
}

function inlineStyle(el) {
  const out = {};
  const css = el.getAttribute('style');
  if (!css) return out;
  for (const part of css.split(';')) {
    const i = part.indexOf(':');
    if (i > 0) out[part.slice(0, i).trim().toLowerCase()] = part.slice(i + 1).trim();
  }
  return out;
}

// The explicit style an element adds on top of its parent's (`parent.size` is always a number).
function styleOf(el, parent) {
  const st = {};
  const tag = el.tagName;
  const css = inlineStyle(el);
  if (tag === 'B' || tag === 'STRONG' || /^h[1-6]$/i.test(tag) || tag === 'TH') st.bold = true;
  if (tag === 'I' || tag === 'EM' || tag === 'CITE' || tag === 'DFN' || tag === 'VAR') st.italic = true;
  if (tag === 'U' || tag === 'INS') st.underline = true;
  if (tag === 'S' || tag === 'STRIKE' || tag === 'DEL') st.strike = true;
  if (tag === 'SUP') st.sup = true;
  if (tag === 'SUB') st.sub = true;
  if (tag === 'FONT') {
    const c = cssColor(el.getAttribute('color'));
    if (c) st.color = c;
    const n = parseInt(el.getAttribute('size') || '', 10);
    if (n >= 1 && n <= 7) st.size = FONT_TAG_SIZES[n] * 0.75;
    const face = (el.getAttribute('face') || '').split(',')[0].replace(/["']/g, '').trim();
    if (face) st.face = face;
  }
  if (tag in HEADING_SCALE) st.size = Math.round(parent.size * HEADING_SCALE[tag] * 2) / 2;
  const w = css['font-weight'];
  if (w) {
    if (/^(bold|bolder)$/.test(w) || Number(w) >= 600) st.bold = true;
    else if (w === 'normal' || Number(w) < 600) st.bold = false;
  }
  const fs = css['font-style'];
  if (fs) st.italic = /italic|oblique/.test(fs);
  const deco = css['text-decoration-line'] || css['text-decoration'];
  if (deco) {
    if (/underline/.test(deco)) st.underline = true;
    if (/line-through/.test(deco)) st.strike = true;
    if (/^none/.test(deco.trim())) { st.underline = false; st.strike = false; }
  }
  const va = css['vertical-align'];
  if (va === 'super') st.sup = true;
  else if (va === 'sub') st.sub = true;
  const size = cssSizePt(css['font-size'], parent.size);
  if (size) st.size = Math.round(size * 2) / 2;
  const color = cssColor(css.color);
  if (color) st.color = color;
  const shade = cssColor(css['background-color'] || css.background);
  if (shade) st.shade = shade;
  const face = (css['font-family'] || '').split(',')[0].replace(/["']/g, '').trim();
  if (face && !/^(inherit|initial|unset|serif|sans-serif|monospace|cursive|fantasy|system-ui)$/i.test(face)) st.face = face;
  return st;
}

const merge = (a, b) => ({ ...a, ...b });

function alignOf(el) {
  const v = (inlineStyle(el)['text-align'] || el.getAttribute('align') || '').toLowerCase();
  return { left: 'LEFT', center: 'CENTER', right: 'RIGHT', justify: 'JUSTIFY' }[v] || null;
}

export function parseHtml(html, { baseSize = 10 } = {}) {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const blocks = [];
  let styled = false;
  let cur = null; // the open paragraph
  const open = align => {
    if (!cur) {
      cur = { type: 'para', runs: [], align: align ?? null };
      blocks.push(cur);
    } else if (align && !cur.align) cur.align = align;
    return cur;
  };
  const close = () => {
    if (cur && !cur.runs.length) {
      const i = blocks.indexOf(cur);
      if (i >= 0) blocks.splice(i, 1);
    }
    cur = null;
  };
  const push = (text, st, keepSpace) => {
    if (!text) return;
    const p = open();
    if (!keepSpace) text = text.replace(/[ \t\r\n\f]+/g, ' ');
    // no leading space at the start of a paragraph or after a line break, no double spaces across runs
    const last = p.runs[p.runs.length - 1];
    const before = last ? last.t[last.t.length - 1] : '\n';
    if (!keepSpace && text[0] === ' ' && (before === ' ' || before === '\n' || before === undefined)) text = text.slice(1);
    if (!text) return;
    if (Object.keys(st).some(k => k !== 'size') || st.size !== baseSize) styled = true;
    p.runs.push({ t: text, st: { ...st } });
  };
  const trimEnd = p => {
    while (p && p.runs.length) {
      const last = p.runs[p.runs.length - 1];
      const t = last.t.replace(/[ \t]+$/, '');
      if (t === last.t) break;
      if (t) { last.t = t; break; }
      p.runs.pop();
    }
  };

  const listCounters = [];
  const walk = (node, st, inPre) => {
    for (const child of node.childNodes) {
      if (child.nodeType === 3) {
        const text = child.nodeValue.replace(/ /g, ' ');
        push(inPre ? text.replace(/\r\n?/g, '\n') : text, st, inPre);
        continue;
      }
      if (child.nodeType !== 1 || SKIP.has(child.tagName.toUpperCase())) continue;
      const el = child;
      const tag = el.tagName.toUpperCase();
      if (tag === 'BR') { open(); push('\n', st, true); continue; }
      if (tag === 'TABLE') {
        close();
        const t = readTable(el, st);
        if (t) blocks.push(t);
        close();
        continue;
      }
      const own = merge(st, styleOf(el, st));
      if (own.size === undefined) own.size = st.size;
      if (tag === 'UL' || tag === 'OL') {
        close();
        listCounters.push(tag === 'OL' ? (parseInt(el.getAttribute('start') || '1', 10) || 1) : 0);
        walk(el, own, inPre);
        listCounters.pop();
        close();
        continue;
      }
      if (BLOCK.has(tag)) {
        if (tag === 'HR') { close(); continue; }
        trimEnd(cur);
        close();
        const p = open(alignOf(el));
        if (tag === 'LI') {
          const depth = Math.max(listCounters.length - 1, 0);
          const n = listCounters[listCounters.length - 1];
          const mark = n ? `${n}. ` : '• ';
          if (n) listCounters[listCounters.length - 1] += 1;
          p.runs.push({ t: ' '.repeat(depth * 2) + mark, st: { ...own } });
        }
        walk(el, own, inPre || tag === 'PRE');
        trimEnd(cur);
        close();
        continue;
      }
      walk(el, own, inPre);
    }
  };

  // A table: rows of cells; each cell is its text (paragraphs joined by line breaks).
  const readTable = (table, st) => {
    const rows = [];
    let cols = 0;
    const rowEls = [...table.querySelectorAll('tr')].filter(tr => tr.closest('table') === table);
    for (const tr of rowEls) {
      const cells = [];
      for (const td of tr.children) {
        const tag = td.tagName.toUpperCase();
        if (tag !== 'TD' && tag !== 'TH') continue;
        const saved = blocks.length;
        const savedCur = cur;
        cur = null;
        const own = merge(st, styleOf(td, st));
        if (own.size === undefined) own.size = st.size;
        walk(td, own, false);
        const inner = blocks.splice(saved);
        cur = savedCur;
        const runs = [];
        for (const b of inner) {
          if (b.type === 'para') {
            if (runs.length && b.runs.length) runs.push({ t: '\n', st: {} });
            runs.push(...b.runs);
          } else for (const r of b.rows) for (const c of r) { if (runs.length) runs.push({ t: ' ', st: {} }); runs.push(...c.runs); }
        }
        while (runs.length && /^[ \n]*$/.test(runs[runs.length - 1].t)) runs.pop();
        cells.push({ runs });
        const span = Math.max(1, Math.min(parseInt(td.getAttribute('colspan') || '1', 10) || 1, 50));
        for (let k = 1; k < span; k++) cells.push({ runs: [] });
      }
      if (cells.length) {
        rows.push(cells);
        cols = Math.max(cols, cells.length);
      }
    }
    if (!rows.length) return null;
    for (const r of rows) while (r.length < cols) r.push({ runs: [] });
    styled = true;
    return { type: 'table', rows, cols };
  };

  walk(doc.body, { size: baseSize }, false);
  for (const b of blocks) if (b.type === 'para') {
    const last = b.runs[b.runs.length - 1];
    if (last) last.t = last.t.replace(/[ \t]+$/, '');
    b.runs = b.runs.filter(r => r.t);
  }
  // a trailing empty paragraph (from the closing block tag) is not text
  while (blocks.length && blocks[blocks.length - 1].type === 'para' && !blocks[blocks.length - 1].runs.length) blocks.pop();
  return { blocks, styled };
}
