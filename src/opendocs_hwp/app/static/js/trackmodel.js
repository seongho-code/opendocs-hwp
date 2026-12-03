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

// -- which changes are where --

// The changes (ids) of the text next to `off` in a paragraph: the character after it, else the one before.
export function changesNear(p, off) {
  const st = itemStates(p);
  let pos = 0;
  let before = null;
  for (let i = 0; i < p.items.length; i++) {
    const it = p.items[i];
    const n = M.itemLen(it);
    if ('t' in it) {
      if (off >= pos && off < pos + n) return [...new Set([...st[i].ins, ...st[i].del])];
      if (off === pos + n) before = i;
    }
    pos += n;
  }
  return before === null ? [] : [...new Set([...st[before].ins, ...st[before].del])];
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
      else if ('t' in it) for (const tc of [...st[i].ins, ...st[i].del]) out.add(tc);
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
// of the picked changes go either way. Returns {doc, paragraphs: number of paragraphs changed}.
export function resolve(doc, pick, mode) {
  let next = doc;
  let count = 0;
  const lists = [...M.indexOf(doc).lists.values()];
  for (const info of lists) {
    let changed = false;
    const paras = [];
    let last = null;
    for (const p of info.paragraphs) {
      if (!hasMarks(p)) { paras.push(p); continue; }
      const q = resolveParagraph(p, pick, mode);
      if (q === p) { paras.push(p); continue; }
      changed = true;
      count += 1;
      // a range that took the paragraph mark with it (paraend) takes the paragraph, when nothing else is left in it
      if (!q.items.length && endsParagraph(p, pick, mode)) { last = q; continue; }
      paras.push(q);
    }
    if (changed) {
      if (!paras.length) paras.push(last);
      next = M.withList(next, info.id, paras);
    }
  }
  return { doc: next, paragraphs: count };
}

// Did a range of the kind `mode` removes (deleted text when accepting, inserted text when rejecting) end with the
// paragraph mark (`paraend`) in this paragraph?
function endsParagraph(p, pick, mode) {
  const word = mode === 'accept' ? 'delete' : 'insert';
  return p.items.some(it => isMark(it) && it.name === `${word}End` && it.paraend && pick(it.tc));
}

export function resolveParagraph(p, pick, mode) {
  const st = itemStates(p);
  const items = [];
  let changed = false;
  p.items.forEach((it, i) => {
    if (isMark(it)) {
      if (pick(it.tc)) { changed = true; return; }
    } else if ('t' in it || TRACKED_CONTROLS.has(it.kind)) {
      const gone = mode === 'accept' ? st[i].del.some(pick) : st[i].ins.some(pick);
      if (gone) { changed = true; return; }
    }
    items.push(it);
  });
  return changed ? { ...p, items: M.mergeItems(items) } : p;
}

// -- recording --

const isHigh = c => c >= 0xd800 && c < 0xdc00;
const isLow = c => c >= 0xdc00 && c < 0xe000;

function unitsOf(p) {
  const out = [];
  for (const it of p.items) {
    if ('t' in it) for (let k = 0; k < it.t.length; k++) out.push({ ch: it.t[k], cs: it.cs });
    else out.push({ it, cs: it.cs });
  }
  return out;
}

const sameUnit = (a, b) => (a.ch !== undefined ? a.ch === b.ch : b.it !== undefined && (a.it === b.it || (a.it.c !== undefined && a.it.c === b.it.c)));
const markOfUnit = u => (u && u.it && isMark(u.it) ? u.it : null);

function itemsOfUnits(units) {
  const items = [];
  for (const u of units) items.push(u.it ? u.it : { t: u.ch, cs: u.cs });
  return M.mergeItems(items);
}

// Wrap the text edits made to a document in tracked changes. `oldDoc` is the document before the edit, `newDoc`
// the edited one, `author` the author name (added to the table when new), `now` the date (ISO, UTC), `dir` 'fwd'
// when the caret should end up after text removed by Delete. Only text of paragraphs that kept their place in
// their list is looked at; any other edit passes unchanged. Returns {doc, sel}.
export function record(oldDoc, newDoc, sel, { author, now, dir = null }) {
  if (oldDoc === newDoc) return { doc: newDoc, sel };
  const oldIdx = M.indexOf(oldDoc).lists;
  const newIdx = M.indexOf(newDoc).lists;
  let doc = newDoc;
  const ctx = makeContext(newDoc, author, now);
  let outSel = sel;
  for (const [id, info] of newIdx) {
    const was = oldIdx.get(id);
    if (!was || was.paragraphs === info.paragraphs || was.paragraphs.length !== info.paragraphs.length) continue;
    let paras = null;
    info.paragraphs.forEach((np, i) => {
      const op = was.paragraphs[i];
      if (op === np) return;
      const r = recordParagraph(ctx, op, np, dir);
      if (!r) return;
      paras = paras || info.paragraphs.slice();
      paras[i] = r.para;
      outSel = mapSel(outSel, id, i, r.map);
    });
    if (paras) doc = M.withList(doc, id, paras);
  }
  if (ctx.fresh) doc = { ...doc, track: ctx.track };
  return { doc, sel: outSel };
}

function mapSel(sel, list, para, map) {
  const f = pos => (pos.list === list && pos.para === para ? { ...pos, off: map(pos.off) } : pos);
  return { ...sel, anchor: f(sel.anchor), focus: f(sel.focus) };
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

function newMark(name, tc, cs) {
  const tmp = M.newTmp();
  return { tmp, c: `~${tmp}`, cs, kind: 'marker', name, tc, id: tc, paraend: 0 };
}


function recordParagraph(ctx, op, np, dir) {
  const ou = unitsOf(op);
  const nu = unitsOf(np);
  const room = Math.min(ou.length, nu.length);
  let a = 0;
  while (a < room && sameUnit(ou[a], nu[a])) a++;
  let b = 0;
  while (b < room - a && sameUnit(ou[ou.length - 1 - b], nu[nu.length - 1 - b])) b++;
  if (a > 0 && ou[a - 1].ch !== undefined && isHigh(ou[a - 1].ch.charCodeAt(0))) a--;
  if (b > 0 && ou[ou.length - b].ch !== undefined && isLow(ou[ou.length - b].ch.charCodeAt(0))) b--;
  const del = ou.slice(a, ou.length - b);
  const ins = nu.slice(a, nu.length - b);
  if (!del.length && !ins.length) return null;
  const isPlainControl = u => u.it && !isMark(u.it);
  if (del.some(isPlainControl) || ins.some(isPlainControl)) return null; // objects and fields are not tracked
  const states = statesOf(ou, markOfUnit);

  const out = nu.slice(0, a); // the text before the edit, as the edited paragraph has it (its shapes)
  const suffix = nu.slice(nu.length - b);
  // is `u` a mark of the author's own change of this type that begins (ending: false) or ends (true) a range
  const owned = (u, ending, type) => {
    const m = u && markOfUnit(u);
    return !!m && isBegin(m) !== ending && ctx.owned(m.tc) && ctx.typeOf(m.tc) === type;
  };
  const markName = (type, end) => `${type === 'Insert' ? 'insert' : 'delete'}${end ? 'End' : 'Begin'}`;
  // Put `group` (units) into a range of `type`: join the author's range that ends right before or begins right
  // after (so typing or Delete/Backspace in a row stays one change), else open a new one.
  const emit = (group, type, peekNext, takeNext) => {
    const prev = out[out.length - 1];
    if (owned(prev, true, type)) {
      out.pop();
      out.push(...group, prev);
      return;
    }
    if (owned(peekNext(), false, type)) {
      out.push(takeNext(), ...group);
      return;
    }
    const tc = ctx.newChange(type);
    const cs = group[0].cs;
    out.push({ it: newMark(markName(type, false), tc, cs), cs }, ...group, { it: newMark(markName(type, true), tc, cs), cs });
  };

  // 1. what was deleted: text that is already deleted stays, the author's own inserted text really goes,
  //    anything else becomes a tracked deletion
  const seq = del.map((u, k) => {
    if (markOfUnit(u)) return { u, act: 'pass' };
    const s = states[a + k];
    if (s.del.length) return { u, act: 'pass' };
    if (s.ins.length && s.ins.every(tc => ctx.owned(tc))) return { u, act: 'drop' };
    return { u, act: 'wrap' };
  });
  const wrapped = [];
  let k = 0;
  while (k < seq.length) {
    if (seq[k].act === 'pass') { out.push(seq[k].u); k++; continue; }
    const group = [];
    while (k < seq.length && seq[k].act !== 'pass') {
      if (seq[k].act === 'wrap') group.push(seq[k].u);
      k++;
    }
    if (!group.length) continue;
    wrapped.push(...group);
    emit(group, 'Delete', () => (k < seq.length ? seq[k].u : suffix[0]), () => (k < seq.length ? seq.splice(k, 1)[0].u : suffix.shift()));
  }
  let delStart = out.length;
  let delEnd = out.length;
  if (wrapped.length) {
    // the caret goes before the range that was made (Backspace) or after it (Delete), outside its marks
    delStart = out.indexOf(wrapped[0]);
    delEnd = out.indexOf(wrapped[wrapped.length - 1]) + 1;
    const before = markOfUnit(out[delStart - 1]);
    if (before && isBegin(before) && !isInsert(before)) delStart -= 1;
    const after = markOfUnit(out[delEnd]);
    if (after && !isBegin(after) && !isInsert(after)) delEnd += 1;
  }

  // 2. what was typed or pasted: a tracked insertion, unless it lands inside the author's own insertion
  let insStart = out.length;
  let insEnd = out.length;
  if (ins.length) {
    const here = statesOf(out, markOfUnit);
    const state = here.length ? here[here.length - 1] : { ins: [], del: [] };
    if (state.ins.length && state.ins.every(tc => ctx.owned(tc)) && !state.del.length) {
      out.push(...ins);
    } else {
      emit(ins, 'Insert', () => suffix[0], () => suffix.shift());
    }
    insStart = out.indexOf(ins[0]);
    insEnd = insStart + ins.length;
  }
  out.push(...suffix);

  // 3. a range left empty (its text was the author's own insertion) is dropped with its marks
  const removed = [];
  for (let j = 0; j + 1 < out.length; j++) {
    const m1 = markOfUnit(out[j]);
    const m2 = markOfUnit(out[j + 1]);
    if (m1 && m2 && isBegin(m1) && !isBegin(m2) && m1.tc === m2.tc && isInsert(m1) === isInsert(m2)) {
      removed.push(j);
      out.splice(j, 2);
      j -= 1;
    }
  }
  // positions below are in the coordinates before step 3; `adj` maps them
  const total = out.length + 2 * removed.length;
  const adj = i => {
    let v = i;
    for (const j of removed) v -= i > j + 1 ? 2 : i > j ? i - j : 0;
    return Math.max(v, 0);
  };
  const tailStart = nu.length - b;
  // the editor puts a caret after the marks that follow it: those still count as "at the deletion"
  let skip = 0;
  while (skip < b && markOfUnit(nu[tailStart + skip])) skip++;
  const map = o => {
    let raw;
    if (ins.length && o >= a && o <= tailStart) raw = Math.min(insStart + (o - a), insEnd);
    else if (!ins.length && del.length && o >= a && o <= tailStart + skip) raw = dir === 'fwd' ? delEnd : delStart;
    else if (o <= a) raw = o;
    else raw = total - (nu.length - o);
    return adj(raw);
  };
  return { para: { ...np, items: itemsOfUnits(out) }, map };
}
