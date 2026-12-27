// Tracked changes (변경 추적) in the document model: pure functions, no DOM (see app/track.py for the model).
//
// A change is a range of text between two marker items of a paragraph,
//   {kind: 'marker', name: 'insertBegin' | 'insertEnd' | 'deleteBegin' | 'deleteEnd', tc, id, paraend}
// where `tc` names the change in doc.track.changes ({id, type, date, author, hide}; `author` counts from 1 into
// doc.track.authors). A range that is not closed in its paragraph runs to the paragraph end, an end without a begin
// starts at the paragraph start. Ranges may nest (text inserted by one author and deleted by another).

import * as M from './model.js';

export const MARK_NAMES = ['insertBegin', 'insertEnd', 'deleteBegin', 'deleteEnd'];
export const PALETTE = ['#c0392b', '#1f6fb2', '#2e8b57', '#8e44ad', '#d35400', '#16807a'];
export const VIEWS = ['all', 'final', 'original'];
// Objects that a tracked range takes with it (문서 비교 marks a deleted or inserted table, picture ... this way): they are
// removed with the range when it is accepted (deletion) or rejected (insertion), and hidden with it in the views.
// Fields, bookmarks and the like inside a range stay.
export const TRACKED_CONTROLS = new Set(['table', 'picture', 'shape', 'equation', 'ole', 'form', 'dutmal', 'compose', 'footnote', 'endnote']);
// What accepting and rejecting take out of a range, and what recording puts into one: the objects above and the
// controls that are only a place in the text. A field goes only when its begin and its end both do.
export const REMOVABLE = new Set([...TRACKED_CONTROLS, 'fieldBegin', 'fieldEnd', 'bookmark', 'indexMark', 'comment']);

export const isMark = it => !('t' in it) && it.kind === 'marker' && MARK_NAMES.includes(it.name);
const isBegin = it => it.name.endsWith('Begin');
const isInsert = it => it.name.startsWith('insert');

export const hasMarks = p => p.items.some(isMark);

// -- the tables --

export const tracks = doc => doc.track || { authors: [], changes: [] };

export function changeOf(doc, tc) {
  const t = tracks(doc);
  const change = t.changes.find(c => c.id === tc);
  if (!change) return null;
  const index = change.author - 1;
  const author = t.authors[index];
  return { ...change, authorName: author ? author.name : '?', authorIndex: index, color: PALETTE[Math.max(index, 0) % PALETTE.length] };
}

export const hasChanges = doc => {
  let found = false;
  const visit = paragraphs => {
    for (const p of paragraphs) {
      if (hasMarks(p)) { found = true; return; }
      for (const it of p.items) if (it.lists) for (const l of it.lists) { if (!found) visit(l.paragraphs); }
      if (found) return;
    }
  };
  for (const s of doc.sections) { if (!found) visit(s.paragraphs); }
  return found;
};

// -- ranges of a sequence --

// The state at each element of `seq`: {ins: [tc...], del: [tc...]}, the ranges open there (outermost first).
// `markOf(x)` returns the marker item of an element or null.
export function statesOf(seq, markOf) {
  const open = { i: [], d: [] };
  const init = { i: [], d: [] };
  for (const x of seq) {
    const m = markOf(x);
    if (!m) continue;
    const k = isInsert(m) ? 'i' : 'd';
    if (isBegin(m)) open[k].push(m.tc);
    else {
      const j = open[k].lastIndexOf(m.tc);
      if (j >= 0) open[k].splice(j, 1);
      else init[k].push(m.tc);
    }
  }
  let ins = init.i.slice();
  let del = init.d.slice();
  return seq.map(x => {
    const m = markOf(x);
    if (m) {
      const ending = !isBegin(m);
      if (isInsert(m)) ins = ending ? withoutLast(ins, m.tc) : [...ins, m.tc];
      else del = ending ? withoutLast(del, m.tc) : [...del, m.tc];
    }
    return { ins, del };
  });
}

function withoutLast(list, tc) {
  const j = list.lastIndexOf(tc);
  if (j < 0) return list;
  return [...list.slice(0, j), ...list.slice(j + 1)];
}

const stateCache = new WeakMap();
// The state of every item of a paragraph (see statesOf); a text item has one state throughout.
export function itemStates(p) {
  let s = stateCache.get(p);
  if (!s) {
    s = statesOf(p.items, it => (isMark(it) ? it : null));
    stateCache.set(p, s);
  }
  return s;
}

// The items of a paragraph without what is deleted (the marks stay).
export function finalItems(p) {
  if (!hasMarks(p)) return p.items;
  const st = itemStates(p);
  return p.items.filter((it, i) => isMark(it) || !st[i].del.length);
}

// How much of the deleted content of a paragraph lies before `off`.
export function deletedBefore(p, off) {
  if (!hasMarks(p)) return 0;
  const st = itemStates(p);
  let pos = 0;
  let n = 0;
  p.items.forEach((it, i) => {
    const len = M.itemLen(it);
    if (pos < off && !isMark(it) && st[i].del.length) n += Math.min(len, off - pos);
    pos += len;
  });
  return n;
}

// -- display --

// How text in `state` shows in `view`: {hide} or {kind: 'i' | 'd', color} or null (plain).
export function displayFor(doc, state, view) {
  if (!state.ins.length && !state.del.length) return null;
  if (view === 'final') return state.del.length ? { hide: true } : null;
  if (view === 'original') return state.ins.length ? { hide: true } : null;
  const tc = state.del.length ? state.del[state.del.length - 1] : state.ins[state.ins.length - 1];
  const ch = changeOf(doc, tc);
  return { kind: state.del.length ? 'd' : 'i', color: ch ? ch.color : PALETTE[0] };
}

// A character shape id for text drawn with the mark of a change: the base shape plus the mark, as a string
// "<shape>|<i|d>|<color>" that env.cs() understands.
export const trackShapeId = (cs, kind, color) => `${cs}|${kind}|${color}`;

export function trackShape(base, id) {
  const [, kind, color] = id.split('|');
  return kind === 'd'
    ? { ...base, strike: true, strikeColor: color, color }
    : { ...base, underline: 'BOTTOM', underlineColor: color, color };
}

// -- the paragraph mark --
//
// A paragraph mark that was inserted or deleted (Enter, joining paragraphs) is the end of a range with `paraend` 1
// that only zero-width things follow, in the paragraph the mark ends.

export function paraMarkState(p) {
  const out = { ins: [], del: [] };
  for (let i = p.items.length - 1; i >= 0; i--) {
    const it = p.items[i];
    if ('t' in it || !M.zeroWidth(it)) break;
    if (isMark(it) && !isBegin(it) && it.paraend) (isInsert(it) ? out.ins : out.del).push(it.tc);
  }
  return out;
}

// Whether the view leaves the paragraph mark out (and with it the line of a paragraph that shows nothing else).
export function hidesParaMark(p, view) {
  if (view === 'final') return paraMarkState(p).del.length > 0;
  if (view === 'original') return paraMarkState(p).ins.length > 0;
  return false;
}

// Nothing is left of the paragraph but what belongs to the section, not to the text.
const isBare = p => p.items.every(it => !('t' in it) && M.STICKY.has(it.kind));

// -- which changes are where --

// The changes (ids) next to `off` in a paragraph: of the character or object after it, else the one before; at the
// end of the paragraph also the ones of its paragraph mark.
export function changesNear(p, off) {
  const st = itemStates(p);
  const solid = it => 't' in it || !M.zeroWidth(it);
  let pos = 0;
  let before = null;
  let found = null;
  let after = false;
  for (let i = 0; i < p.items.length; i++) {
    const it = p.items[i];
    const n = M.itemLen(it);
    if (solid(it)) {
      if (off >= pos && off < pos + n) { found = i; break; }
      if (pos + n <= off) before = i;
      else after = true;
    }
    pos += n;
  }
  if (found === null && !after) {
    pos = 0;
    for (const it of p.items) {
      if (solid(it) && pos >= off) after = true;
      pos += M.itemLen(it);
    }
  }
  const at = found ?? before;
  const out = new Set(at === null ? [] : [...st[at].ins, ...st[at].del]);
  if (found === null && !after) {
    const end = paraMarkState(p);
    for (const tc of [...end.ins, ...end.del]) out.add(tc);
  }
  return [...out];
}

// The changes touched by [a, b) of one paragraph (text inside it, or its marks).
export function changesIn(p, a, b) {
  const st = itemStates(p);
  const out = new Set();
  let pos = 0;
  p.items.forEach((it, i) => {
    const n = M.itemLen(it);
    if (pos < b && pos + n > a) {
      if (isMark(it)) out.add(it.tc);
      else for (const tc of [...st[i].ins, ...st[i].del]) out.add(tc);
    }
    pos += n;
  });
  return out;
}

// The changes touched by a selection (one list), or the ones next to a collapsed caret.
export function changesInSel(doc, sel) {
  const [s, e] = M.orderedSel(sel);
  const paras = M.paragraphsOf(doc, s.list);
  const out = new Set();
  if (M.comparePos(s, e) === 0) {
    for (const tc of changesNear(paras[s.para], s.off)) out.add(tc);
    return out;
  }
  for (let pi = s.para; pi <= e.para; pi++) {
    const p = paras[pi];
    const a = pi === s.para ? s.off : 0;
    const b = pi === e.para ? e.off : M.paraLen(p);
    for (const tc of changesIn(p, a, b)) out.add(tc);
  }
  return out;
}

export function allChanges(doc) {
  const out = new Set();
  const visit = paragraphs => {
    for (const p of paragraphs) {
      for (const it of p.items) {
        if (isMark(it)) out.add(it.tc);
        if (it.lists) for (const l of it.lists) visit(l.paragraphs);
      }
    }
  };
  for (const s of doc.sections) visit(s.paragraphs);
  return out;
}

// -- accept / reject --

// Resolve the changes `pick(tc)` selects: 'accept' removes deleted text, 'reject' removes inserted text; the marks
// of the picked changes go either way, and a paragraph mark that goes joins its paragraph with the next one.
// Returns {doc, paragraphs: number of paragraphs changed}.
export function resolve(doc, pick, mode) {
  let next = doc;
  let count = 0;
  const lists = [...M.indexOf(doc).lists.values()];
  for (const info of lists) {
    if (!info.paragraphs.some(hasMarks)) continue;
    // (a list inside a paragraph rewritten above is read again)
    const now = M.indexOf(next).lists.get(info.id);
    if (!now) continue;
    const r = resolveList(now.paragraphs, pick, mode);
    if (!r.count) continue;
    count += r.count;
    next = M.withList(next, info.id, r.paragraphs);
  }
  return { doc: next, paragraphs: count };
}

// The items of a list (per paragraph, by index) that resolving takes out.
function goneItems(paragraphs, pick, mode) {
  const gone = paragraphs.map(() => new Set());
  const fields = [];
  paragraphs.forEach((p, pi) => {
    const st = hasMarks(p) ? itemStates(p) : null;
    p.items.forEach((it, i) => {
      if (isMark(it)) return;
      const hit = !!st && (mode === 'accept' ? st[i].del.some(pick) : st[i].ins.some(pick));
      if (!('t' in it) && it.kind === 'fieldBegin') { fields.push({ pi, i, hit }); return; }
      if (!('t' in it) && it.kind === 'fieldEnd') {
        const begin = fields.pop();
        if (hit && begin?.hit) { gone[pi].add(i); gone[begin.pi].add(begin.i); }
        return;
      }
      if (hit && ('t' in it || REMOVABLE.has(it.kind))) gone[pi].add(i);
    });
  });
  return gone;
}

export function resolveList(paragraphs, pick, mode) {
  const gone = goneItems(paragraphs, pick, mode);
  const out = [];
  let carry = null; // a paragraph whose mark went: it joins the next one
  let count = 0;
  paragraphs.forEach((p, pi) => {
    let q = p;
    let ends = false;
    if (hasMarks(p) || gone[pi].size) {
      const end = paraMarkState(p);
      ends = (mode === 'accept' ? end.del : end.ins).some(pick);
      const items = p.items.filter((it, i) => !gone[pi].has(i) && !(isMark(it) && pick(it.tc)));
      if (items.length !== p.items.length) { q = { ...p, items: M.mergeItems(items) }; count += 1; }
    }
    if (carry) {
      const items = M.mergeItems([...carry.items, ...q.items]);
      q = isBare(carry) ? { ...q, items } : { ...carry, items, ecs: q.ecs };
      count += 1;
      carry = null;
    }
    if (ends && pi + 1 < paragraphs.length) carry = q;
    else if (ends && isBare(q) && out.length) {
      if (q.items.length) {
        const last = out[out.length - 1];
        out[out.length - 1] = { ...last, items: M.mergeItems([...last.items, ...q.items]) };
      }
      count += 1;
    } else out.push(q);
  });
  return { paragraphs: count ? out : paragraphs, count };
}

// -- recording --
//
// The document before and after an edit are compared list by list. The paragraphs that changed are read as one
// sequence of units (characters, controls and one unit per paragraph mark), so splitting, joining and deleting
// across paragraphs are the same thing as editing text: what is gone comes back inside a deletion, what is new is
// put inside an insertion. What the marks cannot say (shapes, properties ...) is returned as `notes`.

const isHigh = c => c >= 0xd800 && c < 0xdc00;
const isLow = c => c >= 0xdc00 && c < 0xe000;

function unitsOf(paragraphs) {
  const out = [];
  for (const p of paragraphs) {
    const states = hasMarks(p) ? itemStates(p) : null;
    p.items.forEach((it, i) => {
      const s = states ? states[i] : NONE;
      if ('t' in it) for (let k = 0; k < it.t.length; k++) out.push({ ch: it.t[k], cs: it.cs, s });
      else out.push({ it, cs: it.cs, s });
    });
    out.push({ pm: p, cs: p.ecs, s: states ? paraMarkState(p) : NONE });
  }
  return out;
}

const NONE = { ins: [], del: [] };

const sameUnit = (a, b) => {
  if (a.ch !== undefined) return a.ch === b.ch;
  if (a.pm) return !!b.pm;
  if (!b.it) return false;
  return a.it === b.it || (a.it.c !== undefined && a.it.c === b.it.c) || (a.it.kind === 'fieldEnd' && b.it.kind === 'fieldEnd');
};
const markOfUnit = u => (u && u.it && isMark(u.it) ? u.it : null);
const pid = p => p.key || p.tmp;

function newMark(name, tc, cs, paraend = 0) {
  const tmp = M.newTmp();
  return { tmp, c: `~${tmp}`, cs, kind: 'marker', name, tc, id: tc, paraend };
}

const markName = (type, end) => `${type === 'Insert' ? 'insert' : 'delete'}${end ? 'End' : 'Begin'}`;
const markUnit = (name, tc, cs, paraend = 0) => ({ it: newMark(name, tc, cs, paraend), cs, s: NONE });

// The field units of `units` whose other half is among them too.
function wholeFields(units) {
  const open = [];
  const out = new Set();
  for (const u of units) {
    if (!u.it) continue;
    if (u.it.kind === 'fieldBegin') open.push(u);
    else if (u.it.kind === 'fieldEnd' && open.length) { out.add(open.pop()); out.add(u); }
  }
  return out;
}

const PROP_SKIP = new Set(['lists', 'cs', 'tmp', 'c', 'key']);
function sameProps(a, b) {
  for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) {
    if (!PROP_SKIP.has(k) && a[k] !== b[k] && JSON.stringify(a[k]) !== JSON.stringify(b[k])) return false;
  }
  return true;
}

// What differs between two units that count as the same one (not recorded).
function noteDifference(ctx, o, n) {
  if (o.pm) {
    if (o.pm === n.pm) return;
    if (o.pm.ps !== n.pm.ps || o.pm.st !== n.pm.st || !!o.pm.pageBreak !== !!n.pm.pageBreak ||
      !!o.pm.columnBreak !== !!n.pm.columnBreak) ctx.notes.add('para');
    return;
  }
  if (o.cs !== n.cs && !(o.it && M.zeroWidth(o.it))) ctx.notes.add('char');
  if (o.it && o.it !== n.it && OBJECT_NOTES.has(o.it.kind) && !sameProps(o.it, n.it)) {
    ctx.notes.add(o.it.kind === 'table' ? 'table' : 'object');
  }
}

const OBJECT_NOTES = new Set(['table', 'picture', 'shape', 'equation', 'ole', 'form', 'dutmal', 'compose']);

// The rows, columns and cells of a table: when they change, the cells' paragraphs cannot be compared.
const tableShape = it => (it.kind === 'table'
  ? JSON.stringify([it.rows, it.cols, (it.lists || []).map(l => [l.key || l.tmp, l.row, l.col, l.rowSpan, l.colSpan])])
  : `${(it.lists || []).length}`);

// Wrap the edit made to a document in tracked changes. `oldDoc` is the document before the edit, `newDoc` the edited
// one, `author` the author name (added to the table when new), `now` the date (ISO, UTC), `dir` 'fwd' when the caret
// should end up after text removed by Delete, `oldSel` the selection before the edit (it says where the edit was
// when the text alone does not). Returns {doc, sel, notes: Set of what changed without being recorded}.
export function record(oldDoc, newDoc, sel, { author, now, dir = null, oldSel = null }) {
  const notes = new Set();
  if (oldDoc === newDoc) return { doc: newDoc, sel, notes };
  const oldIdx = M.indexOf(oldDoc);
  const newIdx = M.indexOf(newDoc);
  let doc = newDoc;
  let outSel = sel;
  const ctx = makeContext(newDoc, author, now);
  Object.assign(ctx, { notes, oldIdx, newIdx, dir });
  noteDocument(oldDoc, newDoc, notes);
  const skip = new Set(); // lists that are not compared (and the lists inside them)
  const oldLists = listsByIdentity(oldDoc, oldIdx);
  for (const [name, info] of listsByIdentity(newDoc, newIdx)) {
    const was = oldLists.get(name);
    const parent = info.parent;
    if (parent) {
      const owner = newIdx.lists.get(parent.list).paragraphs[parent.para];
      const it = owner.items[parent.item];
      const oldAt = oldIdx.ctrls.get(it.c);
      const before = oldAt && oldIdx.lists.get(oldAt.list).paragraphs[oldAt.para].items[oldAt.item];
      const state = hasMarks(owner) ? itemStates(owner)[parent.item] : NONE;
      // a new object, or one the author inserted: all of it is that insertion already
      if (skip.has(parent.list) || !before || (state.ins.length && state.ins.every(ctx.owned))) { skip.add(info.id); continue; }
      if (before !== it && tableShape(before) !== tableShape(it)) {
        notes.add(it.kind === 'table' ? 'table' : 'other');
        skip.add(info.id);
        continue;
      }
    }
    if (!was || was.paragraphs === info.paragraphs) continue;
    const current = M.indexOf(doc).lists.get(info.id);
    if (!current) continue;
    const places = s => (s ? [s.anchor, s.focus].filter(p => p.list === info.id) : []);
    const r = recordList(ctx, was.paragraphs, info.paragraphs, { before: places(oldSel), after: places(sel) });
    if (!r) continue;
    doc = M.withList(doc, info.id, r.paragraphs);
    const move = pos => (pos.list === info.id ? { ...pos, ...r.map(pos) } : pos);
    outSel = { ...outSel, anchor: move(outSel.anchor), focus: move(outSel.focus) };
  }
  if (ctx.fresh && ctx.authorNo) doc = { ...doc, track: ctx.track };
  return { doc, sel: outSel, notes };
}

// The lists of a document under names that stay when rows or paragraphs move: the control's key and the list's.
function listsByIdentity(doc, idx) {
  const out = new Map();
  for (const info of idx.lists.values()) {
    let name = info.id;
    if (info.parent) {
      const { list, para, item, k, ctrl } = info.parent;
      const l = idx.lists.get(list).paragraphs[para].items[item].lists[k];
      name = `${ctrl}/${l.key || l.tmp || k}`;
    } else if (!info.master) {
      const sec = doc.sections[info.sec];
      name = `section ${sec.key || sec.tmp || info.id}`;
    }
    out.set(name, info);
  }
  return out;
}

function noteDocument(oldDoc, newDoc, notes) {
  if (oldDoc.styles !== newDoc.styles) notes.add('para');
  if (oldDoc.sections === newDoc.sections) return;
  if (oldDoc.sections.length !== newDoc.sections.length) { notes.add('page'); return; }
  newDoc.sections.forEach((s, i) => {
    const o = oldDoc.sections[i];
    if (o === s) return;
    for (const k of new Set([...Object.keys(o), ...Object.keys(s)])) {
      if (k !== 'paragraphs' && k !== 'masterPages' && o[k] !== s[k]) notes.add('page');
    }
  });
}

// One list. The paragraphs both versions share stay; each stretch between them is compared on its own.
// Returns {paragraphs, map(pos in the new list) -> {para, off}} or null when nothing was to be marked.
function recordList(ctx, before, after, places) {
  const oldAt = new Map(before.map((p, i) => [p, i]));
  const spans = []; // [old from, old to, new from, new to]
  let oi = 0;
  let ni = 0;
  const stretch = (oe, ne) => {
    if (oe === oi && ne === ni) return;
    if (oe - oi === ne - ni && after.slice(ni, ne).every((p, k) => pid(p) === pid(before[oi + k]))) {
      for (let k = 0; k < ne - ni; k++) spans.push([oi + k, oi + k + 1, ni + k, ni + k + 1]);
    } else spans.push([oi, oe, ni, ne]);
  };
  after.forEach((p, j) => {
    const i = oldAt.get(p);
    if (i === undefined || i < oi) return;
    stretch(i, j);
    oi = i + 1;
    ni = j + 1;
  });
  stretch(before.length, after.length);

  const out = []; // {p, old: taken from the old document}
  const maps = []; // {from, to, map}
  let done = 0;
  let changed = false;
  const keep = upto => {
    if (upto <= done) return;
    maps.push({ from: done, to: upto, at: out.length, map: null });
    for (let j = done; j < upto; j++) out.push({ p: after[j] });
    done = upto;
  };
  for (const [os, oe, ns, ne] of spans) {
    keep(ns);
    const local = (list, from, to) => list.filter(pos => pos.para >= from && pos.para < to)
      .map(pos => ({ para: pos.para - from, off: pos.off }));
    const r = recordSpan(ctx, before.slice(os, oe), after.slice(ns, ne),
      [...local(places.before, os, oe).map(pos => ({ ...pos, old: true })), ...local(places.after, ns, ne)], out[out.length - 1]?.p);
    if (r) {
      changed = true;
      maps.push({ from: ns, to: ne, at: out.length, map: r.map });
      out.push(...r.paragraphs);
      done = ne;
    } else keep(ne);
  }
  keep(after.length);
  if (!changed) return null;
  // a paragraph kept from the old document may not take the key of one that lives on elsewhere
  const taken = new Set(out.filter(o => !o.old).map(o => pid(o.p)));
  const paragraphs = out.map(o => {
    if (!o.old || !taken.has(pid(o.p))) { if (o.old) taken.add(pid(o.p)); return o.p; }
    const copy = { ...o.p, tmp: M.newTmp() };
    delete copy.key;
    return copy;
  });
  const map = pos => {
    const m = maps.find(x => pos.para >= x.from && pos.para < x.to);
    if (!m) return { para: Math.min(pos.para, paragraphs.length - 1), off: pos.off };
    if (!m.map) return { para: m.at + pos.para - m.from, off: pos.off };
    const q = m.map({ para: pos.para - m.from, off: pos.off });
    return { para: m.at + q.para, off: q.off };
  };
  return { paragraphs, map };
}

// The offset of a position in a unit sequence of `paragraphs`.
const unitIndex = (paragraphs, pos) => paragraphs.slice(0, pos.para).reduce((n, p) => n + M.paraLen(p) + 1, pos.off);

function commonEnds(ou, nu, limit) {
  const room = Math.min(ou.length, nu.length);
  const prefix = max => {
    let a = 0;
    while (a < max && sameUnit(ou[a], nu[a])) a++;
    return a;
  };
  const suffix = max => {
    let b = 0;
    while (b < max && sameUnit(ou[ou.length - 1 - b], nu[nu.length - 1 - b])) b++;
    return b;
  };
  let a = prefix(room);
  let b = suffix(room - a);
  // "aa" from "a", a blank line among blank lines ...: the edit is where the caret was
  if (limit < a) {
    const b2 = suffix(room - limit);
    if (limit + b2 >= a + b) { a = limit; b = b2; }
  }
  if (a > 0 && ou[a - 1].ch !== undefined && isHigh(ou[a - 1].ch.charCodeAt(0))) a--;
  if (b > 0 && ou[ou.length - b].ch !== undefined && isLow(ou[ou.length - b].ch.charCodeAt(0))) b--;
  return [a, b];
}

// A stretch of paragraphs before and after the edit. Returns {paragraphs: [{p, old}], map} or null (nothing to mark).
// `lead` is the paragraph before the stretch: a range that ends with its mark goes on in it.
function recordSpan(ctx, before, after, places, lead) {
  const ou = unitsOf(before);
  const nu = unitsOf(after);
  const limit = places.reduce((m, pos) => Math.min(m, unitIndex(pos.old ? before : after, pos)), Infinity);
  const [a, b] = commonEnds(ou, nu, limit);
  for (let k = 0; k < a; k++) noteDifference(ctx, ou[k], nu[k]);
  let del = ou.slice(a, ou.length - b);
  const ins = nu.slice(a, nu.length - b);
  if (!del.length && !ins.length) {
    for (let k = 1; k <= b; k++) noteDifference(ctx, ou[ou.length - k], nu[nu.length - k]);
    return null;
  }

  // What cannot be inside a range: a control that only moved stays where it is now, what belongs to the section
  // is left alone, and so is what is not known.
  const plain = new Set();
  for (const u of ins) {
    if (!u.it || isMark(u.it)) continue;
    if (ctx.oldIdx.ctrls.has(u.it.c)) { plain.add(u); if (!M.STICKY.has(u.it.kind)) ctx.notes.add('move'); }
    else if (M.STICKY.has(u.it.kind)) { plain.add(u); ctx.notes.add('furniture'); }
    else if (!REMOVABLE.has(u.it.kind)) { plain.add(u); ctx.notes.add('other'); }
  }
  const whole = wholeFields(del);
  del = del.filter(u => {
    if (!u.it) return true;
    if (isMark(u.it)) {
      if (ctx.newIdx.ctrls.has(u.it.c)) u.it = newMark(u.it.name, u.it.tc, u.cs, u.it.paraend);
      return true;
    }
    if (ctx.newIdx.ctrls.has(u.it.c)) return false; // moved: noted with the place it is now
    if (M.STICKY.has(u.it.kind)) { ctx.notes.add('furniture'); return false; }
    if (!REMOVABLE.has(u.it.kind) || (u.it.kind.startsWith('field') && !whole.has(u))) { ctx.notes.add('other'); return false; }
    return true;
  });

  const out = nu.slice(0, a); // the text before the edit, as the edited paragraphs have it (their shapes)
  const suffix = nu.slice(nu.length - b);
  const startOfSuffix = suffix[0];

  // is `u` a mark of the author's own change of this type that begins (ending: false) or ends (true) a range
  const owned = (u, ending, type) => {
    const m = u && markOfUnit(u);
    return !!m && isBegin(m) !== ending && ctx.owned(m.tc) && ctx.typeOf(m.tc) === type;
  };
  // the ranges open at the end of `out`, outermost first
  const openAtEnd = () => {
    let from = out.length;
    while (from > 0 && !out[from - 1].pm) from--;
    const open = [];
    for (let k = from; k < out.length; k++) {
      const m = markOfUnit(out[k]);
      if (!m) continue;
      if (isBegin(m)) { open.push(m); continue; }
      const j = open.findLastIndex(x => isInsert(x) === isInsert(m) && x.tc === m.tc);
      if (j >= 0) open.splice(j, 1);
    }
    return open;
  };
  // the paragraph mark `pm` is put at the end of `out` as part of an insertion the author already has open there,
  // or closing the ranges around it and opening them again after it
  const breakInside = (pm, own) => {
    const open = openAtEnd();
    for (let j = open.length - 1; j >= 0; j--) {
      const m = open[j];
      const mine = own && j === open.length - 1;
      out.push(markUnit(m.name.replace('Begin', 'End'), m.tc, pm.cs, mine ? 1 : 0));
    }
    if (!own) {
      const tc = ctx.newChange('Insert');
      out.push(markUnit('insertBegin', tc, pm.cs), markUnit('insertEnd', tc, pm.cs, 1));
    }
    out.push(pm);
    for (const m of open) out.push(markUnit(m.name, m.tc, pm.cs));
  };

  // Put `group` (units) into ranges of `type`, one for each paragraph it touches: join the author's range that ends
  // right before or begins right after (so typing or Delete/Backspace in a row stays one change), else open one.
  const emit = (group, type, peek, take) => {
    let tc = null;
    let extend = false;
    const prev = out[out.length - 1];
    if (owned(prev, true, type) && !markOfUnit(prev).paraend) { tc = markOfUnit(prev).tc; extend = true; out.pop(); }
    else if (prev?.pm && owned(out[out.length - 2], true, type) && markOfUnit(out[out.length - 2]).paraend) {
      tc = markOfUnit(out[out.length - 2]).tc; // the paragraph before ends inside the author's range
    } else if (!out.length && lead) {
      const end = paraMarkState(lead);
      tc = (type === 'Insert' ? end.ins : end.del).findLast(ctx.owned) ?? null;
    }
    let next = peek(0);
    const join = !extend && owned(next, false, type) && !group[group.length - 1].pm;
    if (tc === null && join) tc = markOfUnit(next).tc;
    if (tc === null && group[group.length - 1].pm) {
      let k = 0;
      while (peek(k) && markOfUnit(peek(k)) && !owned(peek(k), false, type)) k++;
      if (owned(peek(k), false, type)) tc = markOfUnit(peek(k)).tc;
    }
    if (tc === null) tc = ctx.newChange(type);
    let open = extend;
    group.forEach((u, k) => {
      if (u.pm) {
        if (!open) out.push(markUnit(markName(type, false), tc, u.cs));
        out.push(markUnit(markName(type, true), tc, u.cs, 1), u);
        open = false;
        return;
      }
      if (!open) { out.push(markUnit(markName(type, false), tc, u.cs)); open = true; }
      out.push(u);
    });
    if (!open) return;
    next = peek(0);
    if (!extend && owned(next, false, type) && markOfUnit(next).tc === tc) take(); // the range goes on: no new end
    else out.push(markUnit(markName(type, true), tc, group[group.length - 1].cs));
  };

  // a paragraph mark that really goes: the ranges before it no longer end a paragraph
  const dropBreak = () => {
    for (let k = out.length - 1; k >= 0 && !out[k].pm; k--) {
      const m = markOfUnit(out[k]);
      if (!m) { if (out[k].it && M.zeroWidth(out[k].it)) continue; break; }
      if (m.paraend) out[k] = markUnit(m.name, m.tc, out[k].cs, 0);
    }
  };

  // 1. what was deleted: text that is already deleted stays, the author's own inserted text really goes,
  //    anything else becomes a tracked deletion
  const seq = del.map(u => {
    if (markOfUnit(u)) return { u, act: 'pass' };
    if (u.s.del.length) return { u, act: 'pass' };
    if (u.s.ins.length && u.s.ins.every(ctx.owned)) return { u, act: 'drop' };
    return { u, act: 'wrap' };
  });
  const startDel = out.length;
  const kept = [];
  let breaksKept = false;
  let k = 0;
  const pass = u => { out.push(u); kept.push(u); if (u.pm) { u.old = true; breaksKept = true; } };
  while (k < seq.length) {
    if (seq[k].act === 'pass') { pass(seq[k].u); k++; continue; }
    const group = [];
    while (k < seq.length && seq[k].act !== 'pass') {
      const { u, act } = seq[k];
      if (act === 'wrap') { group.push(u); kept.push(u); if (u.pm) { u.old = true; breaksKept = true; } }
      else if (u.pm) {
        if (group.length) break;
        dropBreak();
      }
      k++;
    }
    if (!group.length) continue;
    const rest = () => [...seq.slice(k).map(x => x.u), ...suffix];
    emit(group, 'Delete', n => rest()[n], () => (k < seq.length ? seq.splice(k, 1) : suffix.shift()));
  }
  // the caret goes before what was deleted (Backspace) or after it (Delete), outside its marks
  let delStart = startDel;
  let delEnd = out.length;
  if (kept.length) {
    delStart = out.indexOf(kept[0]);
    delEnd = out.indexOf(kept[kept.length - 1]) + 1;
    const lead = markOfUnit(out[delStart - 1]);
    if (lead && isBegin(lead) && !isInsert(lead)) delStart -= 1;
    const tail = markOfUnit(out[delEnd]);
    if (tail && !isBegin(tail) && !isInsert(tail)) delEnd += 1;
  }

  // The paragraph the deletion reached into is still there: it keeps its own shape, not the joined one's.
  if (breaksKept) {
    const first = suffix.find(u => u.pm);
    let n = 0;
    for (let j = ou.length - b; j < ou.length; j++) if (ou[j].pm) { n = j; break; }
    if (first && ou[n]?.pm) { first.pm = ou[n].pm; first.old = true; }
  }
  for (let j = 1; j <= b; j++) noteDifference(ctx, ou[ou.length - j], nu[nu.length - j]);

  // 2. what was typed or pasted: a tracked insertion, unless it lands inside the author's own insertion
  if (ins.length) {
    let group = [];
    const flush = () => {
      if (!group.length) return;
      const open = openAtEnd();
      const inOwn = open.length > 0 && open.every(m => isInsert(m) && ctx.owned(m.tc));
      if (inOwn) for (const u of group) { if (u.pm) breakInside(u, true); else out.push(u); }
      else if (open.length) {
        // inside somebody else's range: text nests in it, a paragraph mark cuts it
        let run = [];
        const nest = () => { if (run.length) emit(run, 'Insert', n => suffix[n], () => suffix.shift()); run = []; };
        for (const u of group) { if (u.pm) { nest(); breakInside(u, false); } else run.push(u); }
        nest();
      } else emit(group, 'Insert', n => suffix[n], () => suffix.shift());
      group = [];
    };
    for (const u of ins) {
      if (plain.has(u) || markOfUnit(u)) { flush(); out.push(u); } else group.push(u);
    }
    flush();
  }
  out.push(...suffix);
  const lastIns = ins[ins.length - 1];
  const afterIns = lastIns ? out.indexOf(lastIns) + 1 : 0;
  // the editor puts a caret after the marks that follow it: those still count as "at the deletion"
  let skipped = 0;
  while (skipped < b && markOfUnit(nu[nu.length - b + skipped])) skipped++;
  const mapIndex = o => {
    if (ins.length && o === a + ins.length) return afterIns;
    if (!ins.length && del.length && o >= a && o <= a + skipped) return ctx.dir === 'fwd' ? delEnd : delStart;
    if (o >= nu.length) return out.length;
    let j = out.indexOf(nu[o]);
    if (j < 0 && nu[o] === startOfSuffix) j = out.indexOf(suffix[0]);
    return j < 0 ? Math.min(o, out.length) : j;
  };
  const wanted = new Map(); // new position -> index in `out`
  const key = pos => `${pos.para}:${pos.off}`;
  for (const pos of places) if (!pos.old) wanted.set(key(pos), mapIndex(unitIndex(after, pos)));

  // 3. a range left empty (its text was the author's own insertion) is dropped with its marks
  for (let j = 0; j + 1 < out.length; j++) {
    const m1 = markOfUnit(out[j]);
    const m2 = markOfUnit(out[j + 1]);
    if (m1 && m2 && isBegin(m1) && !isBegin(m2) && !m2.paraend && m1.tc === m2.tc && isInsert(m1) === isInsert(m2)) {
      out.splice(j, 2);
      for (const [p, v] of wanted) wanted.set(p, v > j + 1 ? v - 2 : Math.min(v, j));
      j = Math.max(j - 2, -1);
    }
  }

  const paragraphs = [];
  const starts = [];
  let items = [];
  let from = 0;
  out.forEach((u, j) => {
    if (u.pm) {
      paragraphs.push({ p: { ...u.pm, items: M.mergeItems(items) }, old: !!u.old });
      starts.push(from);
      items = [];
      from = j + 1;
    } else items.push(u.it ? u.it : { t: u.ch, cs: u.cs });
  });
  const map = pos => {
    const v = wanted.get(key(pos)) ?? Math.min(unitIndex(after, pos), out.length - 1);
    let para = starts.length - 1;
    while (para > 0 && starts[para] > v) para--;
    const off = v - starts[para];
    return { para, off };
  };
  return { paragraphs, map };
}

// The author and change tables only grow, like the shape tables: they are shared by every version of the document
// (so undo never makes them shorter than what the server has).
function makeContext(doc, author, now) {
  const ctx = { track: tracks(doc), author, now, authorNo: 0, made: {}, fresh: !doc.track };
  const known = ctx.track.authors.findIndex(a => a.name === author);
  ctx.authorNo = known >= 0 ? known + 1 : 0; // 1-based like change.author; 0: not in the table yet
  ctx.owned = tc => {
    const c = ctx.track.changes.find(x => x.id === tc);
    return !!c && ctx.authorNo > 0 && c.author === ctx.authorNo;
  };
  ctx.typeOf = tc => ctx.track.changes.find(x => x.id === tc)?.type;
  ctx.newChange = type => {
    if (ctx.made[type]) return ctx.made[type];
    const t = ctx.track;
    if (!ctx.authorNo) {
      t.authors.push({ id: t.authors.length, name: author, mark: 1 });
      ctx.authorNo = t.authors.length;
    }
    const id = t.changes.reduce((m, c) => Math.max(m, c.id), 0) + 1;
    t.changes.push({ id, type, date: now, author: ctx.authorNo, hide: 0 });
    ctx.made[type] = id;
    return id;
  };
  return ctx;
}
