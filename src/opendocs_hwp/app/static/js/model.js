// The document model (shared with the server, see app/common.py) and pure,
// immutable operations on it. A position is {list, para, off}: a paragraph
// list id ("s0" for the body of section 0, "<control key>:<n>" for list n of
// a control such as a table cell or header), a paragraph index in it, and an
// offset counted in UTF-16 units; a control counts as one.

export const STICKY = new Set(['secd', 'cold', 'header', 'footer', 'pageNum', 'pageHiding', 'newNum']);
export const OBJECT_KINDS = new Set(['table', 'picture', 'equation', 'ole', 'shape', 'compose', 'dutmal', 'form']);
const HIDDEN = new Set(['secd', 'cold', 'header', 'footer', 'pageNum', 'pageHiding', 'newNum', 'pageOddEven',
  'fieldBegin', 'fieldEnd', 'bookmark', 'marker', 'indexMark', 'comment', 'other']);

let tmpCounter = 0;
const tmpPrefix = Math.random().toString(36).slice(2, 7);
export function newTmp() {
  tmpCounter += 1;
  return `${tmpPrefix}${tmpCounter}`;
}

export const isText = it => 't' in it;
export const itemLen = it => ('t' in it ? it.t.length : 1);

// Takes no room in the text: hidden controls and objects that are not "treated as a character".
export function zeroWidth(it) {
  if ('t' in it) return false;
  if (HIDDEN.has(it.kind)) return true;
  return OBJECT_KINDS.has(it.kind) && !it.inline;
}

// Stored line layout (paragraph.lines, read-only from the file) is only valid while the
// paragraph is as loaded: stampLines() records its content, layout compares it.
export function paraSig(p) {
  let s = `${p.ps}|${p.st}|${p.ecs}`;
  for (const it of p.items) s += 't' in it ? `|${it.cs}:${it.t}` : `|#${it.c}`;
  return s;
}

export function stampLines(doc) {
  const list = paragraphs => {
    for (const p of paragraphs) {
      if (p.lines) p.lineSig = paraSig(p);
      for (const it of p.items) if (it.lists) for (const l of it.lists) list(l.paragraphs);
    }
  };
  for (const sec of doc.sections) {
    list(sec.paragraphs);
    for (const mp of sec.masterPages || []) list(mp.paragraphs);
  }
  return doc;
}

const lenCache = new WeakMap();
export function paraLen(p) {
  let n = lenCache.get(p);
  if (n === undefined) {
    n = 0;
    for (const it of p.items) n += itemLen(it);
    lenCache.set(p, n);
  }
  return n;
}

// The item covering [off, off+1): {it, index, start}.
export function itemAt(p, off) {
  let pos = 0;
  for (let i = 0; i < p.items.length; i++) {
    const it = p.items[i];
    const n = itemLen(it);
    if (off < pos + n) return { it, index: i, start: pos };
    pos += n;
  }
  return null;
}

export function offsetOfItem(p, index) {
  let pos = 0;
  for (let i = 0; i < index; i++) pos += itemLen(p.items[i]);
  return pos;
}

export function mergeItems(items) {
  const out = [];
  for (const it of items) {
    if ('t' in it) {
      if (!it.t) continue;
      const last = out[out.length - 1];
      if (last && 't' in last && last.cs === it.cs) {
        out[out.length - 1] = { t: last.t + it.t, cs: it.cs };
        continue;
      }
    }
    out.push(it);
  }
  return out;
}

export function sliceItems(items, a, b) {
  const out = [];
  let pos = 0;
  for (const it of items) {
    const n = itemLen(it);
    const s = pos;
    pos += n;
    if (pos <= a || s >= b) continue;
    if ('t' in it) out.push({ t: it.t.slice(Math.max(a - s, 0), Math.min(b, pos) - s), cs: it.cs });
    else out.push(it);
  }
  return mergeItems(out);
}

// Replace [a, b) with `ins`. Section/column definitions, headers and footers
// inside the range are kept (they do not belong to the text).
export function replaceInPara(p, a, b, ins = []) {
  const len = paraLen(p);
  const kept = sliceItems(p.items, a, b).filter(it => !('t' in it) && STICKY.has(it.kind));
  const items = mergeItems([...sliceItems(p.items, 0, a), ...kept, ...ins, ...sliceItems(p.items, b, len)]);
  return { ...p, items };
}

// Character shape for text typed at `off`: the shape of the character before
// it, or of the first character after it when at the start, or the paragraph
// end shape.
export function shapeAt(p, off) {
  let pos = 0;
  let before = null;
  let after = null;
  for (const it of p.items) {
    if (pos < off) {
      if ('t' in it || !zeroWidth(it)) before = it.cs;
    } else if (after === null && 't' in it) {
      after = it.cs;
    }
    pos += itemLen(it);
  }
  return before ?? after ?? p.ecs ?? 0;
}

// Hyperlinks cut by a paragraph split. A link does not run over a paragraph break (한글 splits it in two): it is
// closed at the end of the first paragraph and a copy of it opens the second. The split moves out of a link when it
// is at the very start or end of one (nothing of the link is cut then). `open` lists the links that are cut,
// innermost first. A click-here field is not touched: it may continue in the next paragraph (see app/marks.py).
export const COMPUTED_FIELDS = new Set(['SUMMERY', 'USER_INFO', 'DATE', 'DOC_DATE', 'PATH', 'FORMULA', 'CROSSREF']);

export function linkSplit(p, off) {
  const spans = fieldSpans(p);
  const links = spans.filter(s => s.begin.fieldType === 'HYPERLINK');
  let o = off;
  // A computed field (js/docfields.js) is not cut either: the break goes after it.
  for (const s of spans) {
    if (!COMPUTED_FIELDS.has(s.begin.fieldType) || o < s.from || o > s.to) continue;
    o = o === s.from ? s.from - 1 : s.to + 1;
  }
  for (let pass = 0; pass <= links.length; pass++) {
    const hit = links.find(s => o === s.to || o === s.from);
    if (!hit) break;
    o = o === hit.to ? hit.to + 1 : hit.from - 1;
  }
  return { off: o, open: links.filter(s => s.from < o && o < s.to).map(s => ({ ...s, end: p.items[s.ei] })) };
}

// Split `p` at `off` into [first, second]. Also says how many items were added at the end of the first paragraph
// (the ends of the cut links) and at the start of the second (their new beginnings), for callers that insert text.
export function splitParaAt(p, off) {
  const { off: o, open } = linkSplit(p, off);
  const len = paraLen(p);
  let head = sliceItems(p.items, 0, o);
  let tail = sliceItems(p.items, o, len);
  const endShape = o > 0 ? shapeAt(p, o) : (tail.find(isText)?.cs ?? p.ecs);
  const reopened = new Map(open.map(s => [s, newTmp()]));
  const closers = open.map(s => { const t = newTmp(); return { tmp: t, c: `~${t}`, cs: s.end.cs, kind: 'fieldEnd', begin: s.begin.tmp ?? s.begin.c }; });
  const openers = [...open].reverse().map(s => { const t = reopened.get(s); return { ...s.begin, tmp: t, c: `~${t}` }; });
  const ends = new Map(open.map(s => { const t = newTmp(); return [s.end, { tmp: t, c: `~${t}`, cs: s.end.cs, kind: 'fieldEnd', begin: reopened.get(s) }]; }));
  head = mergeItems([...head, ...closers]);
  tail = mergeItems([...openers, ...tail.map(it => ends.get(it) ?? it)]);
  const first = { ...p, items: head, ecs: endShape };
  const second = { ps: p.ps, st: p.st, pageBreak: false, columnBreak: false, ecs: p.ecs, items: tail, tmp: newTmp() };
  return { parts: [first, second], closers: closers.length, openers: openers.length };
}

export function splitPara(p, off) {
  return splitParaAt(p, off).parts;
}

export function joinParas(a, b) {
  return { ...a, items: mergeItems([...a.items, ...b.items]), ecs: b.items.length ? b.ecs : a.ecs };
}

export function blankPara(like) {
  return { ps: like.ps, st: like.st, pageBreak: false, columnBreak: false, ecs: like.ecs, items: [], tmp: newTmp() };
}

// Canonical caret offset: after any zero-width controls that follow `off`,
// but not past the end of a field.
export function canonical(p, off) {
  let pos = 0;
  let o = off;
  for (const it of p.items) {
    const n = itemLen(it);
    if (pos + n <= o) {
      pos += n;
      continue;
    }
    if (pos === o && zeroWidth(it) && it.kind !== 'fieldEnd') {
      o += 1;
      pos += 1;
      continue;
    }
    break;
  }
  return o;
}

const isHigh = c => c >= 0xd800 && c < 0xdc00;
const isLow = c => c >= 0xdc00 && c < 0xe000;

// The next caret stop after `off` (one character or visible control), or null.
export function nextOffset(p, off) {
  const len = paraLen(p);
  let o = off;
  while (o < len) {
    const hit = itemAt(p, o);
    if ('t' in hit.it) {
      const k = o - hit.start;
      o += isHigh(hit.it.t.charCodeAt(k)) && k + 1 < hit.it.t.length ? 2 : 1;
      break;
    }
    o += 1;
    if (!zeroWidth(hit.it)) break;
  }
  return o === off ? null : canonical(p, o);
}

// The caret stop before `off`, or null at the start of the paragraph.
export function prevOffset(p, off) {
  let o = off;
  while (o > 0) {
    const hit = itemAt(p, o - 1);
    if ('t' in hit.it) {
      const k = o - 1 - hit.start;
      o -= isLow(hit.it.t.charCodeAt(k)) && k > 0 ? 2 : 1;
      break;
    }
    o -= 1;
    if (!zeroWidth(hit.it)) break;
  }
  if (o === off) return null;
  const c = canonical(p, o);
  return c >= off ? null : c;
}

// Text of [a, b) (controls as U+FFFC, or "" when `skipControls`).
export function textOf(p, a = 0, b = paraLen(p), skipControls = false) {
  let s = '';
  for (const it of sliceItems(p.items, a, b)) {
    if ('t' in it) s += it.t;
    else if (!skipControls && !zeroWidth(it)) s += '￼';
  }
  return s;
}

// -- the document index: where every paragraph list lives --

const indexCache = new WeakMap();

export function indexOf(doc) {
  let idx = indexCache.get(doc);
  if (idx) return idx;
  const lists = new Map();
  const ctrls = new Map();
  const visit = (id, paragraphs, parent, zone, sec) => {
    lists.set(id, { id, paragraphs, parent, zone, sec });
    paragraphs.forEach((p, pi) => {
      p.items.forEach((it, ii) => {
        if ('t' in it) return;
        ctrls.set(it.c, { list: id, para: pi, item: ii, sec });
        (it.lists || []).forEach((l, k) => {
          const z = ['header', 'footer', 'footnote', 'endnote'].includes(it.kind) ? it.kind : zone;
          visit(`${it.c}:${k}`, l.paragraphs, { list: id, para: pi, item: ii, k, ctrl: it.c }, z, sec);
        });
      });
    });
  };
  doc.sections.forEach((s, i) => {
    visit(`s${i}`, s.paragraphs, null, 'body', i);
    // 바탕쪽: the paragraph lists of a section's master pages are lists of their own, `m<section>:<k>`
    (s.masterPages || []).forEach((mp, k) => {
      visit(`m${i}:${k}`, mp.paragraphs, null, 'master', i);
      lists.get(`m${i}:${k}`).master = { sec: i, k };
    });
  });
  idx = { lists, ctrls };
  indexCache.set(doc, idx);
  return idx;
}

export function paragraphsOf(doc, list) {
  const l = indexOf(doc).lists.get(list);
  if (!l) throw new Error(`no list ${list}`);
  return l.paragraphs;
}

export function paraAt(doc, pos) {
  return paragraphsOf(doc, pos.list)[pos.para];
}

// A new document whose list `list` holds `paragraphs` (path copying).
export function withList(doc, list, paragraphs) {
  const idx = indexOf(doc);
  const info = idx.lists.get(list);
  if (!info) throw new Error(`no list ${list}`);
  if (info.master) {
    const sections = doc.sections.slice();
    const sec = sections[info.sec];
    const masterPages = sec.masterPages.slice();
    masterPages[info.master.k] = { ...masterPages[info.master.k], paragraphs };
    sections[info.sec] = { ...sec, masterPages };
    return { ...doc, sections };
  }
  if (!info.parent) {
    const sections = doc.sections.slice();
    sections[info.sec] = { ...sections[info.sec], paragraphs };
    return { ...doc, sections };
  }
  const { list: pl, para, item, k } = info.parent;
  const parentParas = idx.lists.get(pl).paragraphs;
  const p = parentParas[para];
  const it = p.items[item];
  const lists = it.lists.slice();
  lists[k] = { ...lists[k], paragraphs };
  const items = p.items.slice();
  items[item] = { ...it, lists };
  const nparas = parentParas.slice();
  nparas[para] = { ...p, items };
  return withList(doc, pl, nparas);
}

export function withPara(doc, list, para, p) {
  const paras = paragraphsOf(doc, list).slice();
  paras[para] = p;
  return withList(doc, list, paras);
}

// The chain of lists from `list` up to its section body.
export function ancestry(doc, list) {
  const idx = indexOf(doc);
  const out = [];
  let cur = idx.lists.get(list);
  while (cur) {
    out.push(cur);
    cur = cur.parent ? idx.lists.get(cur.parent.list) : null;
  }
  return out;
}

export function comparePos(a, b) {
  return a.para - b.para || a.off - b.off;
}

export function orderedSel(sel) {
  return comparePos(sel.anchor, sel.focus) <= 0 ? [sel.anchor, sel.focus] : [sel.focus, sel.anchor];
}

export function collapsed(sel) {
  return sel.anchor.list === sel.focus.list && comparePos(sel.anchor, sel.focus) === 0;
}

// Delete [a, b) (both in the same list). Returns {doc, pos}.
export function deleteRange(doc, a, b) {
  const paras = paragraphsOf(doc, a.list);
  if (a.para === b.para) {
    const p = replaceInPara(paras[a.para], a.off, b.off);
    return { doc: withPara(doc, a.list, a.para, p), pos: { list: a.list, para: a.para, off: a.off } };
  }
  const first = paras[a.para];
  const last = paras[b.para];
  // keep sticky controls of the paragraphs in between
  const kept = [];
  for (let i = a.para + 1; i < b.para; i++) {
    for (const it of paras[i].items) if (!('t' in it) && STICKY.has(it.kind)) kept.push(it);
  }
  const head = replaceInPara(first, a.off, paraLen(first), kept);
  const tail = replaceInPara(last, 0, b.off);
  const merged = joinParas(head, tail);
  const next = [...paras.slice(0, a.para), merged, ...paras.slice(b.para + 1)];
  return { doc: withList(doc, a.list, next), pos: { list: a.list, para: a.para, off: a.off } };
}

// Insert paragraphs' worth of items at `pos`: `chunks` is a list of item lists;
// more than one chunk splits the paragraph. `shapes` optionally gives the
// {ps, st} of each new paragraph. Returns {doc, pos} (the caret after it).
export function insertChunks(doc, pos, chunks, shapes = null) {
  const paras = paragraphsOf(doc, pos.list);
  const p = paras[pos.para];
  if (chunks.length === 1) {
    const np = replaceInPara(p, pos.off, pos.off, chunks[0]);
    const n = chunks[0].reduce((s, it) => s + itemLen(it), 0);
    return { doc: withPara(doc, pos.list, pos.para, np), pos: { ...pos, off: pos.off + n } };
  }
  const { parts: [head, tail], closers, openers } = splitParaAt(p, pos.off);
  const firstShape = [...chunks[0]].reverse().find(isText)?.cs;
  const at = paraLen(head) - closers; // the first line goes inside the links that were cut, before their ends
  const out = [{ ...replaceInPara(head, at, at, chunks[0]), ...(firstShape !== undefined ? { ecs: firstShape } : {}) }];
  for (let i = 1; i < chunks.length - 1; i++) {
    const shape = shapes?.[i] || { ps: p.ps, st: p.st };
    const cs = chunks[i].find(isText)?.cs ?? p.ecs;
    out.push({ ps: shape.ps, st: shape.st, pageBreak: false, columnBreak: false, ecs: cs,
      items: mergeItems(chunks[i]), tmp: newTmp() });
  }
  const lastChunk = chunks[chunks.length - 1];
  const lastShape = shapes?.[chunks.length - 1];
  const lastPara = { ...replaceInPara(tail, openers, openers, lastChunk), ...(lastShape ? { ps: lastShape.ps, st: lastShape.st } : {}) };
  out.push(lastPara);
  const next = [...paras.slice(0, pos.para), ...out, ...paras.slice(pos.para + 1)];
  const off = openers + lastChunk.reduce((s, it) => s + itemLen(it), 0);
  return { doc: withList(doc, pos.list, next), pos: { list: pos.list, para: pos.para + chunks.length - 1, off } };
}

// Every control key in the document (to tell a cut control from a copied one).
export function controlKeys(doc) {
  return new Set(indexOf(doc).ctrls.keys());
}

// The model as the server expects it: client-only fields dropped, editor ids
// of saved paragraphs replaced by their keys.
export function serialize(doc, keyOfTmp, dirtyFields = null) {
  const para = p => {
    const out = { ps: p.ps, st: p.st, pageBreak: !!p.pageBreak, columnBreak: !!p.columnBreak, ecs: p.ecs,
      items: p.items.map(item) };
    const key = p.key || (p.tmp && keyOfTmp.get(p.tmp));
    if (key) out.key = key;
    else out.tmp = p.tmp || newTmp();
    if (!key && p.copyOf) out.copyOf = p.copyOf; // (a copy: see app/clone.py)
    return out;
  };
  // A list or control made in the editor carries a tmp (and, in memory, a
  // client-only c); once saved the server's key replaces it (see app/common.py).
  const list = l => {
    const out = { ...l, paragraphs: l.paragraphs.map(para) };
    if (l.tmp) {
      const key = l.key || keyOfTmp.get(l.tmp);
      if (key) { out.key = key; delete out.tmp; delete out.copyOf; } else delete out.key;
    }
    return out;
  };
  const item = it => {
    if ('t' in it) return { t: it.t, cs: it.cs };
    if (dirtyFields && it.kind === 'fieldBegin' && it.dirty === false && dirtyFields.has(it.c)) it = { ...it, dirty: true };
    let out = it;
    if (it.from && keyOfTmp.has(it.from)) out = { ...it, from: keyOfTmp.get(it.from) };
    if (it.kind === 'fieldEnd' && it.begin && keyOfTmp.has(it.begin)) out = { ...out, begin: keyOfTmp.get(it.begin) };
    if (it.tmp) {
      out = { ...out };
      const key = keyOfTmp.get(it.tmp);
      if (key) { out.c = key; delete out.tmp; delete out.copyOf; } else delete out.c;
    }
    // grouping (js/draw3.js, app/grouping.py): the objects a group or an ungrouped part is made from
    if (it.sources) out = { ...out, sources: it.sources.map(item) };
    if (it.origin) {
      const group = item(it.origin.group);
      if (group.c) delete group.lists; // a saved group is copied from the document
      out = { ...out, origin: { ...it.origin, group, base: item(it.origin.base) } };
    }
    if (!it.lists) return out;
    return { ...out, lists: it.lists.map(list) };
  };
  // A section made in the editor carries a tmp (and its section definition items a `from`); see app/sections.py.
  const section = s => {
    const out = { ...s, paragraphs: s.paragraphs.map(para) };
    if (s.tmp) {
      const key = s.key || keyOfTmp.get(s.tmp);
      if (key) { out.key = key; delete out.tmp; } else delete out.key;
    }
    return out;
  };
  const withMasters = s => {
    const out = section(s);
    if (s.masterPages) out.masterPages = s.masterPages.map(list);
    return out;
  };
  return { ...doc, sections: doc.sections.map(withMasters) };
}

// -- click-here fields (items of kind "fieldBegin" with fieldType CLICK_HERE carry
//    `dirty` and `guide`; an untouched field's content is its guide text) --

// The fields of one paragraph whose begin and end are both in it: {bi, ei (item indexes),
// from, to (content offsets), begin}. Innermost first.
export function fieldSpans(p) {
  const spans = [];
  const stack = [];
  let pos = 0;
  p.items.forEach((it, i) => {
    if (!('t' in it)) {
      if (it.kind === 'fieldBegin') stack.push({ bi: i, from: pos + 1, begin: it });
      else if (it.kind === 'fieldEnd' && stack.length) {
        const b = stack.pop();
        spans.push({ bi: b.bi, ei: i, from: b.from, to: pos, begin: b.begin });
      }
    }
    pos += itemLen(it);
  });
  return spans;
}

export const isUntouchedField = it => it.kind === 'fieldBegin' && it.fieldType === 'CLICK_HERE' && it.dirty === false;

// The untouched click-here field whose content includes offset `off` (innermost), or null.
export function untouchedFieldAt(p, off) {
  return fieldSpans(p).find(s => isUntouchedField(s.begin) && s.from <= off && off <= s.to) || null;
}

// Mark the untouched fields whose content [a, b] (offsets of a range or caret within one list)
// touches as dirty, in a new document.
export function touchFields(doc, a, b) {
  const paras = paragraphsOf(doc, a.list);
  let next = null;
  for (let pi = a.para; pi <= b.para; pi++) {
    const p = paras[pi];
    const s = pi === a.para ? a.off : 0;
    const e = pi === b.para ? b.off : paraLen(p);
    const hit = fieldSpans(p).filter(f => isUntouchedField(f.begin) &&
      (s === e && a.para === b.para ? f.from <= s && s <= f.to : s < f.to && e > f.from));
    if (!hit.length) continue;
    const items = p.items.slice();
    for (const f of hit) items[f.bi] = { ...f.begin, dirty: true };
    next = next || paras.slice();
    next[pi] = { ...p, items };
  }
  return next ? withList(doc, a.list, next) : doc;
}

// The character shape of an empty field (fieldBegin directly followed by fieldEnd) at `off`:
// the one of its fieldBegin, so text typed into it matches the text around it, not the guide.
export function emptyFieldShape(p, off) {
  let pos = 0;
  for (let i = 1; i < p.items.length; i++) {
    pos += itemLen(p.items[i - 1]);
    if (pos > off) break;
    const a = p.items[i - 1];
    const b = p.items[i];
    if (pos === off && !('t' in a) && a.kind === 'fieldBegin' && !('t' in b) && b.kind === 'fieldEnd') return a.cs;
  }
  return null;
}

// Shrink the range [a, b) that a Backspace ('back') or Delete ('forward') would remove so it
// keeps the field begin/end marks; null when nothing is left.
export function stopAtFields(p, a, b, dir) {
  let lo = a;
  let hi = b;
  let pos = 0;
  for (const it of p.items) {
    if (!('t' in it) && (it.kind === 'fieldBegin' || it.kind === 'fieldEnd') && pos >= a && pos < b) {
      if (dir === 'back') lo = Math.max(lo, pos + 1);
      else hi = Math.min(hi, pos);
    }
    pos += itemLen(it);
  }
  return lo >= hi ? null : (dir === 'back' ? lo : hi);
}

// Keys of the click-here fields marked as filled in (dirty).
export function dirtyFieldKeys(doc) {
  const out = new Set();
  const list = paragraphs => {
    for (const p of paragraphs) {
      for (const it of p.items) {
        if (it.kind === 'fieldBegin' && it.dirty === true) out.add(it.c);
        if (it.lists) for (const l of it.lists) list(l.paragraphs);
      }
    }
  };
  for (const sec of doc.sections) list(sec.paragraphs);
  return out;
}
