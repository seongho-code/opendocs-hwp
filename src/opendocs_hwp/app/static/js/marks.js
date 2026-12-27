// Hyperlinks (Ctrl+K, H), bookmarks (Ctrl+K, B), click-here fields (Ctrl+K, E), hidden comments (Ctrl+N, H),
// special characters (Ctrl+F10) and date/time (Ctrl+K, D). Installed on the Editor prototype
// (installMarks); the new items follow the new-control protocol of app/common.py (kinds in app/marks.py):
//
//   fieldBegin {tmp, c: "~tmp", cs, fieldType: "HYPERLINK", target, name}
//   fieldBegin {tmp, c, cs, fieldType: "CLICK_HERE", guide, memo, name, dirty}
//   fieldEnd   {tmp, c, cs, begin: <tmp of its fieldBegin>}
//   bookmark   {tmp, c, cs, name}
//   comment    {tmp, c, cs, lists: [{tmp, vAlign, paragraphs}]}
//
// A hyperlink or click-here field is a fieldBegin and a fieldEnd with its text between them. The text of a
// hyperlink gets a blue, underlined character shape like the one 한글 gives it.

import * as M from './model.js';
import { caretRect } from './layout.js';
import { retireWithClose } from './dlgkit.js';
import { charGroups, recentChars, rememberChars, DATE_FORMATS, formatDate } from './charmap.js';
import { DATE_PATTERNS, formatPattern, FIELD_LABEL, COMPUTED } from './docfields.js';

export const LINK_COLOR = '#0000FF';
export const GUIDE_COLOR = '#FF0000';
const NAME_MAX = 255;
const TARGET_MAX = 2000;
const TEXT_MAX = 1000;

// ---------------------------------------------------------------- checks --
// The same rules the server applies (app/marks.py), so the dialogs can say what is wrong before saving.

const hasControl = s => [...s].some(c => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127);

export function checkBookmarkName(name) {
  if (!name) return '책갈피 이름을 쓰세요.';
  if (name.length > NAME_MAX) return `책갈피 이름은 ${NAME_MAX}자까지입니다.`;
  if (hasControl(name)) return '책갈피 이름에 제어 문자를 쓸 수 없습니다.';
  if (name !== name.trim()) return '책갈피 이름 앞뒤에 빈칸을 둘 수 없습니다.';
  if (/[;\\|]/.test(name)) return '책갈피 이름에 ; \\ | 를 쓸 수 없습니다.';
  return null;
}

export function checkTarget(target) {
  if (!target) return '연결할 대상을 쓰세요.';
  if (target.length > TARGET_MAX) return `대상은 ${TARGET_MAX}자까지입니다.`;
  if (hasControl(target)) return '대상에 제어 문자를 쓸 수 없습니다.';
  if (target !== target.trim()) return '대상 앞뒤에 빈칸을 둘 수 없습니다.';
  if (target.startsWith('#')) return checkBookmarkName(target.slice(1));
  const m = /^([A-Za-z][A-Za-z0-9+.-]*):/.exec(target);
  if (m && !['http', 'https', 'ftp', 'mailto'].includes(m[1].toLowerCase())) return `${m[1]}: 주소는 쓸 수 없습니다.`;
  if (m && m[1].toLowerCase() === 'mailto') {
    if (!/^[^@\s,]+@[^@\s,]+$/.test(target.slice(7).split('?')[0])) return '전자 메일 주소가 아닙니다.';
  } else if (m && !/^[A-Za-z]+:\/\/[^/\s]+/.test(target)) return '주소에 호스트 이름이 없습니다.';
  else if (!m && /\s/.test(target)) return '주소에 빈칸이 있습니다.';
  return null;
}

export function linkKind(target) {
  if (target.startsWith('#')) return 'bookmark';
  if (/^mailto:/i.test(target)) return 'mail';
  return 'url';
}

export const LINK_KIND_LABEL = { url: '웹 주소', mail: '전자 메일', bookmark: '책갈피' };

// The address to open for a web or mail target (an address without a scheme is a web address), or null.
export function openableUrl(target) {
  if (target.startsWith('#')) return null;
  const url = /^[A-Za-z][A-Za-z0-9+.-]*:/.test(target) ? target : `http://${target}`;
  return /^(https?:\/\/|mailto:)/i.test(url) ? url : null;
}

// ------------------------------------------------------------- document --

// Every bookmark: {c, name, pos}, in document order.
export function bookmarksOf(doc) {
  const out = [];
  for (const [list, info] of M.indexOf(doc).lists) {
    info.paragraphs.forEach((p, para) => {
      let off = 0;
      for (const it of p.items) {
        if (!('t' in it) && it.kind === 'bookmark') out.push({ c: it.c, name: it.name || '', pos: { list, para, off } });
        off += M.itemLen(it);
      }
    });
  }
  return out;
}

// The document with the control `c` replaced by fn(item) (an item, an array of items or null to remove it).
export function mapItem(doc, c, fn) {
  const loc = M.indexOf(doc).ctrls.get(c);
  if (!loc) return null;
  const p = M.paragraphsOf(doc, loc.list)[loc.para];
  const off = M.offsetOfItem(p, loc.item);
  const rep = fn(p.items[loc.item]);
  const items = p.items.slice();
  items.splice(loc.item, 1, ...(rep ? [].concat(rep) : []));
  return { doc: M.withPara(doc, loc.list, loc.para, { ...p, items: M.mergeItems(items) }), list: loc.list, para: loc.para, off, removed: !rep };
}

export const shiftPos = (pos, at, delta) => (pos.list === at.list && pos.para === at.para && pos.off > at.off ? { ...pos, off: pos.off + delta } : pos);

const textOfItems = items => items.map(it => ('t' in it ? it.t : '')).join('');

function newControl(cs, fields) {
  const tmp = M.newTmp();
  return { tmp, c: `~${tmp}`, cs, ...fields };
}

// ---------------------------------------------------------------- editor --

const methods = {
  // The innermost field of `type` ("HYPERLINK" / "CLICK_HERE") around the caret: {bi, ei, from, to, begin, list, para}.
  fieldAround(type, pos = this.sel.focus) {
    const p = M.indexOf(this.doc).lists.get(pos.list)?.paragraphs[pos.para];
    if (!p) return null;
    const spans = M.fieldSpans(p).filter(s => s.begin.fieldType === type && s.from <= pos.off && pos.off <= s.to);
    spans.sort((a, b) => (a.to - a.from) - (b.to - b.from));
    return spans[0] ? { ...spans[0], list: pos.list, para: pos.para } : null;
  },

  // The hyperlink the caret is in (or null), with its target.
  linkAt(pos = this.sel.focus) {
    const f = this.fieldAround('HYPERLINK', pos);
    return f ? { ...f, target: f.begin.target || '' } : null;
  },

  // The bookmark or hidden comment right before or after the caret (they take no room, so the caret is next to them).
  markNear(kind, pos = this.sel.focus) {
    const p = M.indexOf(this.doc).lists.get(pos.list)?.paragraphs[pos.para];
    if (!p) return null;
    let best = null;
    let off = 0;
    for (const it of p.items) {
      if (!('t' in it) && it.kind === kind && off <= pos.off && pos.off <= off + 1) {
        if (!best || Math.abs(off + 1 - pos.off) <= Math.abs(best.off + 1 - pos.off)) best = { item: it, off, list: pos.list, para: pos.para };
      }
      off += M.itemLen(it);
    }
    return best;
  },

  linkShape(cs) {
    return this.derive(this.doc.charShapes, cs, { color: LINK_COLOR, underline: 'BOTTOM', underlineColor: LINK_COLOR });
  },

  // Text typed right after the end of a hyperlink does not continue its blue underlined look.
  linkOutsideShape(doc, pos) {
    const p = M.paraAt(doc, pos);
    let off = 0;
    for (let i = 0; i < p.items.length; i++) {
      const it = p.items[i];
      off += M.itemLen(it);
      if (off === pos.off && !('t' in it) && it.kind === 'fieldEnd') {
        const span = M.fieldSpans(p).find(s => s.ei === i);
        if (span && span.begin.fieldType === 'HYPERLINK') return span.begin.cs;
      }
      if (off >= pos.off) break;
    }
    return null;
  },

  // ---------------------------------------------------------- hyperlinks --

  // Make the selection (or `text` at the caret) a hyperlink to `target`; with the caret in a hyperlink its
  // target changes. Returns an error message or null.
  applyHyperlink({ target, text = '' }) {
    const bad = checkTarget(target);
    if (bad) return bad;
    const around = this.fieldAround('HYPERLINK');
    if (around) {
      const r = mapItem(this.doc, around.begin.c, it => ({ ...it, target }));
      this.commit(r.doc, this.sel);
      return null;
    }
    const tb = M.newTmp();
    const te = M.newTmp();
    const begin = (cs) => ({ tmp: tb, c: `~${tb}`, cs, kind: 'fieldBegin', fieldType: 'HYPERLINK', target, name: '' });
    const end = (cs) => ({ tmp: te, c: `~${te}`, cs, kind: 'fieldEnd', begin: tb });
    if (!M.collapsed(this.sel)) {
      const [s, e] = M.orderedSel(this.sel);
      if (s.list !== e.list || s.para !== e.para) return '하이퍼링크는 한 문단 안의 글에만 만들 수 있습니다.';
      const p = M.paraAt(this.doc, s);
      const mid = M.sliceItems(p.items, s.off, e.off);
      if (!mid.length || !mid.every(it => 't' in it)) return '글만 선택했을 때 하이퍼링크를 만들 수 있습니다.';
      const shape = M.shapeAt(p, s.off);
      const items = [begin(shape), ...mid.map(it => ({ t: it.t, cs: this.linkShape(it.cs) })), end(shape)];
      const np = M.replaceInPara(p, s.off, e.off, items);
      const pos = { list: s.list, para: s.para, off: s.off + items.reduce((n, it) => n + M.itemLen(it), 0) };
      this.commit(M.withPara(this.doc, s.list, s.para, np), { anchor: pos, focus: pos });
      return null;
    }
    if (!text) return '하이퍼링크로 보일 글을 쓰세요.';
    if (hasControl(text)) return '글에 제어 문자를 쓸 수 없습니다.';
    const { doc, pos } = this.withoutSelection();
    const shape = this.typingShape(doc, pos);
    const items = [begin(shape), { t: text, cs: this.linkShape(shape) }, end(shape)];
    const r = M.insertChunks(doc, pos, [items]);
    this.commit(r.doc, { anchor: r.pos, focus: r.pos });
    return null;
  },

  // Remove the hyperlink the caret is in; its text stays, with the look of the text before the link.
  removeHyperlink() {
    const f = this.fieldAround('HYPERLINK');
    if (!f) return false;
    const p = M.paragraphsOf(this.doc, f.list)[f.para];
    const plain = this.env.cs(f.begin.cs);
    const memo = new Map();
    const unlink = cs => {
      if (!memo.has(cs)) {
        const sh = this.env.cs(cs);
        memo.set(cs, sh.color === LINK_COLOR || sh.underlineColor === LINK_COLOR
          ? this.derive(this.doc.charShapes, cs, { color: plain.color, underline: plain.underline, underlineColor: plain.underlineColor }) : cs);
      }
      return memo.get(cs);
    };
    const items = [];
    p.items.forEach((it, i) => {
      if (i === f.bi || i === f.ei) return;
      items.push(i > f.bi && i < f.ei && 't' in it ? { t: it.t, cs: unlink(it.cs) } : it);
    });
    const sel = { anchor: { ...this.sel.anchor }, focus: { ...this.sel.focus } };
    const fix = pos => (pos.list === f.list && pos.para === f.para ? { ...pos, off: pos.off - (pos.off > f.from - 1 ? 1 : 0) - (pos.off > f.to ? 1 : 0) } : pos);
    this.commit(M.withPara(this.doc, f.list, f.para, { ...p, items: M.mergeItems(items) }), { anchor: fix(sel.anchor), focus: fix(sel.focus) });
    return true;
  },

  // Follow a link target: web and mail addresses open in a new tab, a bookmark moves the caret.
  followLink(target) {
    if (target.startsWith('#')) {
      const bm = bookmarksOf(this.doc).find(b => b.name === target.slice(1));
      if (!bm) return `책갈피 "${target.slice(1)}"이(가) 없습니다.`;
      this.setSel(bm.pos);
      return null;
    }
    const url = openableUrl(target);
    if (!url) return '이 주소는 열 수 없습니다.';
    window.open(url, '_blank', 'noopener,noreferrer');
    return null;
  },

  // The hyperlink under a point of the page area ({list, para, ...} of the span), or null.
  linkAtPoint(clientX, clientY) {
    const pos = this.hit(clientX, clientY);
    if (!pos) return null;
    const p = M.indexOf(this.doc).lists.get(pos.list)?.paragraphs[pos.para];
    if (!p) return null;
    const spans = M.fieldSpans(p).filter(s => s.begin.fieldType === 'HYPERLINK' && s.to > s.from);
    if (!spans.length) return null;
    const pageEl = document.elementFromPoint(clientX, clientY)?.closest?.('.page');
    if (!pageEl) return null;
    const box = pageEl.getBoundingClientRect();
    const k = this.scale();
    const x = (clientX - box.left) / k;
    const y = (clientY - box.top) / k;
    const pageIndex = Number(pageEl.dataset.i);
    for (const s of spans) {
      const rects = this.selectionRects({ anchor: { list: pos.list, para: pos.para, off: s.from }, focus: { list: pos.list, para: pos.para, off: s.to } });
      if (rects.some(r => r.pageIndex === pageIndex && x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h)) {
        return { ...s, list: pos.list, para: pos.para, target: s.begin.target || '' };
      }
    }
    return null;
  },

  // ------------------------------------------------------------ bookmarks --

  bookmarks() { return bookmarksOf(this.doc); },

  // A bookmark at the caret (at the start of the selection). Returns an error message or null.
  insertBookmark(name) {
    const bad = checkBookmarkName(name);
    if (bad) return bad;
    if (bookmarksOf(this.doc).some(b => b.name === name)) return `"${name}" 책갈피가 이미 있습니다.`;
    const pos = M.collapsed(this.sel) ? this.strip(this.sel.focus) : this.strip(M.orderedSel(this.sel)[0]);
    const item = newControl(M.shapeAt(M.paraAt(this.doc, pos), pos.off), { kind: 'bookmark', name });
    const r = M.insertChunks(this.doc, pos, [[item]]);
    const caret = M.collapsed(this.sel) ? r.pos : this.sel.focus;
    this.commit(r.doc, M.collapsed(this.sel) ? { anchor: caret, focus: caret } : { anchor: shiftPos(this.sel.anchor, pos, 1), focus: shiftPos(this.sel.focus, pos, 1) });
    return null;
  },

  renameBookmark(c, name) {
    const bad = checkBookmarkName(name);
    if (bad) return bad;
    const cur = bookmarksOf(this.doc);
    if (cur.some(b => b.name === name && b.c !== c)) return `"${name}" 책갈피가 이미 있습니다.`;
    const r = mapItem(this.doc, c, it => ({ ...it, name }));
    if (!r) return '책갈피를 찾을 수 없습니다.';
    this.commit(r.doc, this.sel);
    return null;
  },

  removeBookmark(c) {
    const r = mapItem(this.doc, c, () => null);
    if (!r) return false;
    this.commit(r.doc, { anchor: shiftPos(this.sel.anchor, r, -1), focus: shiftPos(this.sel.focus, r, -1) });
    return true;
  },

  gotoBookmark(c) {
    const bm = bookmarksOf(this.doc).find(b => b.c === c);
    if (!bm) return false;
    this.setSel(bm.pos);
    return true;
  },

  // -------------------------------------------------------- click-here (누름틀) --

  // A new click-here field at the caret with its guide text selected (typing replaces it).
  insertClickHere({ guide = '', memo = '', name = '' }) {
    for (const [v, what] of [[guide, '안내문'], [memo, '메모']]) {
      if (v.length > TEXT_MAX) return `${what}은(는) ${TEXT_MAX}자까지입니다.`;
      if (hasControl(v)) return `${what}에 제어 문자를 쓸 수 없습니다.`;
    }
    if (name.length > NAME_MAX || hasControl(name) || name !== name.trim()) return '누름틀 이름이 올바르지 않습니다.';
    const { doc, pos } = this.withoutSelection();
    const cs = this.typingShape(doc, pos);
    const tb = M.newTmp();
    const te = M.newTmp();
    const items = [{ tmp: tb, c: `~${tb}`, cs, kind: 'fieldBegin', fieldType: 'CLICK_HERE', name, dirty: false, guide, memo }];
    if (guide) items.push({ t: guide, cs: this.derive(doc.charShapes, cs, { color: GUIDE_COLOR, italic: true }) });
    items.push({ tmp: te, c: `~${te}`, cs, kind: 'fieldEnd', begin: tb });
    const r = M.insertChunks(doc, pos, [items]);
    const from = pos.off + 1;
    const sel = guide
      ? { anchor: { ...pos, off: from }, focus: { ...pos, off: from + guide.length } }
      : { anchor: { ...pos, off: from }, focus: { ...pos, off: from } };
    this.commit(r.doc, sel);
    return null;
  },

  // Change the guide, memo and name of the click-here field around the caret. An untouched field shows
  // its guide text, so that text changes too.
  editClickHere({ guide = '', memo = '', name = '' }) {
    const f = this.fieldAround('CLICK_HERE');
    if (!f) return '누름틀 안에 커서를 놓으세요.';
    for (const [v, what] of [[guide, '안내문'], [memo, '메모']]) {
      if (v.length > TEXT_MAX) return `${what}은(는) ${TEXT_MAX}자까지입니다.`;
      if (hasControl(v)) return `${what}에 제어 문자를 쓸 수 없습니다.`;
    }
    if (name.length > NAME_MAX || hasControl(name) || name !== name.trim()) return '누름틀 이름이 올바르지 않습니다.';
    const p = M.paragraphsOf(this.doc, f.list)[f.para];
    const items = p.items.slice();
    const begin = { ...f.begin, guide, memo, name };
    items[f.bi] = begin;
    let sel = this.sel;
    if (f.begin.dirty === false && guide !== f.begin.guide) {
      const inner = items.slice(f.bi + 1, f.ei);
      const cs = inner.find(it => 't' in it)?.cs ?? this.derive(this.doc.charShapes, f.begin.cs, { color: GUIDE_COLOR, italic: true });
      items.splice(f.bi + 1, f.ei - f.bi - 1, ...(guide ? [{ t: guide, cs }] : []));
      const from = f.from;
      sel = { anchor: { list: f.list, para: f.para, off: from }, focus: { list: f.list, para: f.para, off: from + guide.length } };
    }
    this.commit(M.withPara(this.doc, f.list, f.para, { ...p, items: M.mergeItems(items) }), sel);
    return null;
  },

  // ------------------------------------------------------- hidden comment --

  commentText(item) {
    return item.lists[0].paragraphs.map(p => textOfItems(p.items)).join('\n');
  },

  // A hidden comment (숨은 설명) at the caret holding `text` (lines are paragraphs).
  insertComment(text) {
    const bad = this.checkCommentText(text);
    if (bad) return bad;
    const { doc, pos } = this.withoutSelection(false);
    const cs = M.shapeAt(M.paraAt(doc, pos), pos.off);
    const paragraphs = text.split(/\r?\n/).map(line => ({
      tmp: M.newTmp(), ps: 0, st: 0, pageBreak: false, columnBreak: false, ecs: 0, items: line ? [{ t: line, cs: 0 }] : [],
    }));
    const item = newControl(cs, { kind: 'comment', lists: [{ tmp: M.newTmp(), vAlign: 'TOP', paragraphs }] });
    const r = M.insertChunks(doc, pos, [[item]]);
    this.commit(r.doc, { anchor: r.pos, focus: r.pos });
    return null;
  },

  checkCommentText(text) {
    if (!text.trim()) return '숨은 설명의 내용을 쓰세요.';
    if ([...text].some(c => c.charCodeAt(0) < 32 && c !== '\n' && c !== '\r' && c !== '\t')) return '내용에 제어 문자를 쓸 수 없습니다.';
    return null;
  },

  // Replace the text of the comment `c`; its paragraphs keep their keys as far as the line count allows.
  editComment(c, text) {
    const bad = this.checkCommentText(text);
    if (bad) return bad;
    const r = mapItem(this.doc, c, it => {
      const lst = it.lists[0];
      const first = lst.paragraphs[0];
      const cs = first.items.find(x => 't' in x)?.cs ?? first.ecs ?? 0;
      const paragraphs = text.split(/\r?\n/).map((line, i) => {
        const items = line ? [{ t: line, cs }] : [];
        return i < lst.paragraphs.length ? { ...lst.paragraphs[i], items }
          : { tmp: M.newTmp(), ps: first.ps, st: first.st, pageBreak: false, columnBreak: false, ecs: first.ecs, items };
      });
      return { ...it, lists: [{ ...lst, paragraphs }] };
    });
    if (!r) return '숨은 설명을 찾을 수 없습니다.';
    this.commit(r.doc, this.sel);
    return null;
  },

  removeComment(c) {
    const r = mapItem(this.doc, c, () => null);
    if (!r) return false;
    this.commit(r.doc, { anchor: shiftPos(this.sel.anchor, r, -1), focus: shiftPos(this.sel.focus, r, -1) });
    return true;
  },

  // ------------------------------------------------- characters and dates --

  insertSpecial(text) {
    if (!text) return;
    this.insertText(text);
  },

  // ------------------------------------------------------------- display --

  // Marks drawn over the page while "조판 부호" is on: small labels where bookmarks, comments, hyperlinks and
  // click-here fields begin and end. They take no room in the text.
  markOverlay(i) {
    if (!this.layout) return '';
    let out = '';
    for (const m of markerList(this.doc)) {
      if (!this.showMarks && m.cls !== 'revision') continue; // proofreading marks (교정 부호) are always marked
      const r = caretRect(this.layout, m);
      if (!r || r.pageIndex !== i) continue;
      const em = 520;
      const w = [...m.label].reduce((n, ch) => n + (ch.charCodeAt(0) > 0x2e80 ? 1 : 0.58), 0) * em + 160;
      const y = Math.max(r.y - 20, em + 10);
      out += `<g class="mk ${m.cls}"><rect x="${Math.round(r.x)}" y="${Math.round(y - em)}" width="${Math.round(w)}" height="${em + 70}" rx="60"/>` +
        `<text x="${Math.round(r.x + 70)}" y="${Math.round(y - 50)}" font-size="${em}">${esc(m.label)}</text></g>`;
    }
    return out;
  },

  toggleMarks() {
    this.showMarks = !this.showMarks;
    this.paintSelection();
    this.onChange(this);
    return this.showMarks;
  },

  // -------------------------------------------------------------- keys --

  // Ctrl+K, H / B / E / D (하이퍼링크, 책갈피, 누름틀, 날짜), Ctrl+N, H (숨은 설명), Ctrl+F10 (문자표).
  marksKey(e) {
    if (['Control', 'Shift', 'Alt', 'Meta'].includes(e.key)) return false;
    const chord = this.markChord && Date.now() - this.markChord.time < 2000 ? this.markChord.key : null;
    this.markChord = null;
    const ui = this.marksUi;
    if (!ui) return false;
    if (chord && !e.altKey && !e.metaKey && !e.shiftKey) {
      const action = chord === 'K' ? { KeyH: ui.link, KeyB: ui.bookmark, KeyE: ui.clickHere, KeyD: ui.date }[e.code]
        : chord === 'N' && e.code === 'KeyH' ? ui.comment : null;
      if (action) {
        e.preventDefault();
        action();
        return true;
      }
    }
    if (e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey) {
      if (e.code === 'KeyK') {
        e.preventDefault();
        this.markChord = { key: 'K', time: Date.now() };
        return true;
      }
      if (e.code === 'KeyN') this.markChord = { key: 'N', time: Date.now() }; // furnitureKey takes the key itself
      if (e.code === 'F10') {
        e.preventDefault();
        ui.charmap();
        return true;
      }
    }
    return false;
  },

  // The entries the context menu adds for the caret.
  marksContext() {
    const ui = this.marksUi;
    if (!ui) return [];
    const out = [];
    const link = this.linkAt();
    if (link) {
      out.push({ id: 'link-open', label: '하이퍼링크 열기', run: () => ui.follow(link.target) });
      out.push({ id: 'link-edit', label: '하이퍼링크 고치기…', run: () => ui.link() });
      out.push({ id: 'link-del', label: '하이퍼링크 지우기', run: () => this.removeHyperlink() });
    }
    if (this.fieldAround('CLICK_HERE')) out.push({ id: 'click-edit', label: '누름틀 고치기…', run: () => ui.clickHere() });
    const comment = this.markNear('comment');
    if (comment) {
      out.push({ id: 'comment-edit', label: '숨은 설명 고치기…', run: () => ui.comment() });
      out.push({ id: 'comment-del', label: '숨은 설명 지우기', run: () => this.removeComment(comment.item.c) });
    }
    return out;
  },
};

const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = s => String(s).replace(/[&<>"']/g, c => ESC[c]);

const markerCache = new WeakMap();

// 교정 부호 (proofreading marks): the spec names the field ids (%%*d ... = REVISION_DELETE ...) but not what the field
// holds, so they are only shown and kept. The name is the spec's constant (`DELETE`, `SIMPLECHANGE` ...); an HWP 5.0 file
// that 한글 wrote has them as `%unk` fields whose command is `$Revision<Name>;` (basic_etc.hwp).
export function revisionName(it) {
  if (!it || it.kind !== 'fieldBegin') return null;
  if (typeof it.fieldType === 'string' && it.fieldType.startsWith('REVISION_')) return it.fieldType.slice(9);
  const m = /^\$Revision(\w+)/.exec(it.command || '');
  return m ? m[1].toUpperCase() : null;
}

// {list, para, off, label, cls} of every mark worth drawing in the document.
function markerList(doc) {
  let out = markerCache.get(doc);
  if (out) return out;
  out = [];
  const TYPES = { HYPERLINK: ['하이퍼링크', 'link'], CLICK_HERE: ['누름틀', 'click'], MAILMERGE: ['메일 머지', 'merge'], ...Object.fromEntries(COMPUTED.map(t => [t, [FIELD_LABEL[t], 'click']])) };
  for (const [list, info] of M.indexOf(doc).lists) {
    info.paragraphs.forEach((p, para) => {
      const spans = M.fieldSpans(p);
      const ends = new Map(spans.map(s => [s.ei, s.begin.fieldType]));
      const revEnds = new Map(spans.filter(s => revisionName(s.begin)).map(s => [s.ei, revisionName(s.begin)]));
      let off = 0;
      p.items.forEach((it, i) => {
        if (!('t' in it)) {
          const at = { list, para, off };
          if (it.kind === 'bookmark') out.push({ ...at, label: `책갈피 ${it.name || ''}`, cls: 'bookmark' });
          else if (it.kind === 'comment') out.push({ ...at, label: '숨은 설명', cls: 'comment' });
          else if (it.kind === 'fieldBegin' && revisionName(it)) out.push({ ...at, label: `교정 부호 ${revisionName(it)}`, cls: 'revision' });
          else if (it.kind === 'fieldEnd' && revEnds.has(i)) out.push({ ...at, label: `교정 부호 끝`, cls: 'revision' });
          else if (it.kind === 'indexMark') out.push({ ...at, label: `찾아보기 ${it.first || ''}${it.second ? ` / ${it.second}` : ''}`, cls: 'bookmark' });
          else if (it.kind === 'fieldBegin' && TYPES[it.fieldType]) out.push({ ...at, label: `${TYPES[it.fieldType][0]} 시작`, cls: TYPES[it.fieldType][1] });
          else if (it.kind === 'fieldEnd' && TYPES[ends.get(i)]) out.push({ ...at, label: `${TYPES[ends.get(i)][0]} 끝`, cls: TYPES[ends.get(i)][1] });
        }
        off += M.itemLen(it);
      });
    });
  }
  markerCache.set(doc, out);
  return out;
}

export function installMarks(Editor) {
  Object.assign(Editor.prototype, methods);
}

// ------------------------------------------------------------------- UI --

const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (v === true) el.setAttribute(k, '');
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids) el.append(kid);
  return el;
};

// A modal form. `body` is an element; `buttons` are extra [label, id, handler] buttons next to the
// cancel/ok pair; `ok(dlg)` returns an error message (the dialog stays open) or null/undefined (it closes).
function openForm(editor, { id, title, body, okLabel = '확인', ok, extra = [], wide = false }) {
  document.getElementById(id)?.remove();
  const err = h('div', { class: 'dlg-error', role: 'alert' });
  const buttons = h('div', { class: 'buttons' });
  const dlg = h('dialog', { id, class: `fmt-dialog marks-dialog${wide ? ' wide' : ''}` });
  const form = h('form', { method: 'dialog' }, h('h2', { text: title }), body, err, buttons);
  for (const [label, bid, handler] of extra) {
    const b = h('button', { type: 'button', id: `${id}-${bid}`, text: label });
    b.addEventListener('click', () => {
      const msg = handler(dlg);
      err.textContent = msg || '';
    });
    buttons.append(b);
  }
  const cancel = h('button', { type: 'button', id: `${id}-cancel`, text: '취소' });
  buttons.append(cancel);
  if (ok) buttons.append(h('button', { type: 'submit', id: `${id}-ok`, class: 'primary', text: okLabel }));
  dlg.append(form);
  document.body.append(dlg);
  form.addEventListener('submit', e => {
    e.preventDefault();
    err.textContent = '';
    const msg = ok ? ok(dlg) : null;
    if (msg) err.textContent = msg;
    else dlg.close();
  });
  cancel.addEventListener('click', () => dlg.close());
  retireWithClose(dlg, editor);
  dlg.showModal();
  return dlg;
}

const row = (label, ...controls) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);
const input = (id, value = '', attrs = {}) => h('input', { id, type: 'text', value, spellcheck: 'false', autocomplete: 'off', ...attrs });

function selectOf(id, options, value) {
  const s = h('select', { id });
  for (const [v, label] of options) s.append(h('option', { value: v, text: label }));
  s.value = value;
  return s;
}

export function setupMarksUi({ editor, toast, $ }) {
  const say = (msg, kind = 'error') => toast(msg, kind);

  // -------------------------------------------------------- hyperlink --
  const link = () => {
    const cur = editor.linkAt();
    const hasSel = !M.collapsed(editor.sel);
    const target = cur?.target || '';
    const kind = cur ? linkKind(target) : 'url';
    const marks = bookmarksOf(editor.doc);
    const kindSel = selectOf('lk-kind', Object.entries(LINK_KIND_LABEL), kind);
    const addr = input('lk-target', kind === 'bookmark' ? '' : kind === 'mail' ? target.replace(/^mailto:/i, '') : target);
    const bm = selectOf('lk-bookmark', marks.length ? marks.map(b => [b.name, b.name]) : [['', '(책갈피 없음)']],
      kind === 'bookmark' ? target.slice(1) : (marks[0]?.name || ''));
    const text = input('lk-text', '');
    const rowAddr = row('주소', addr);
    const rowBm = row('책갈피', bm);
    const rowText = row('표시할 글', text);
    const sync = () => {
      const k = kindSel.value;
      rowAddr.hidden = k === 'bookmark';
      rowBm.hidden = k !== 'bookmark';
      addr.placeholder = k === 'mail' ? 'name@example.com' : 'https://';
      rowText.hidden = !!cur || hasSel;
    };
    kindSel.addEventListener('change', sync);
    const build = () => {
      const k = kindSel.value;
      if (k === 'bookmark') return bm.value ? `#${bm.value}` : '';
      const v = addr.value.trim();
      if (k === 'mail') return v ? (/^mailto:/i.test(v) ? v : `mailto:${v}`) : '';
      return v;
    };
    const body = h('div', { class: 'grid' }, row('연결 대상', kindSel), rowAddr, rowBm, rowText);
    sync();
    const dlg = openForm(editor, {
      id: 'link-dialog', title: cur ? '하이퍼링크 고치기' : '하이퍼링크 넣기', body, okLabel: cur ? '고치기' : '넣기',
      ok: () => editor.applyHyperlink({ target: build(), text: text.value }),
      extra: cur ? [['링크 지우기', 'remove', d => { editor.removeHyperlink(); d.close(); return null; }]] : [],
    });
    (kindSel.value === 'bookmark' ? bm : addr).focus();
    void dlg;
  };

  // ---------------------------------------------------------- bookmark --
  const bookmark = () => {
    const name = input('bm-name', '');
    const list = h('select', { id: 'bm-list', size: '8', class: 'bm-list' });
    const fill = () => {
      const marks = bookmarksOf(editor.doc);
      list.replaceChildren(...marks.map(b => h('option', { value: b.c, text: b.name })));
      return marks;
    };
    fill();
    list.addEventListener('change', () => { name.value = list.selectedOptions[0]?.textContent || ''; });
    list.addEventListener('dblclick', () => { if (list.value && editor.gotoBookmark(list.value)) list.closest('dialog').close(); });
    const need = () => (list.value ? null : '목록에서 책갈피를 고르세요.');
    openForm(editor, {
      id: 'bookmark-dialog', title: '책갈피', okLabel: '넣기',
      body: h('div', { class: 'grid' }, row('책갈피 이름', name), h('div', { class: 'row list' }, h('span', { class: 'lbl', text: '목록' }), list)),
      ok: () => { const m = editor.insertBookmark(name.value); return m; },
      extra: [
        ['이동', 'goto', d => need() || (editor.gotoBookmark(list.value), d.close(), null)],
        ['이름 바꾸기', 'rename', () => {
          const c = list.value;
          if (!c) return '목록에서 책갈피를 고르세요.';
          const msg = editor.renameBookmark(c, name.value);
          if (!msg) { fill(); list.value = c; }
          return msg;
        }],
        ['지우기', 'remove', () => {
          const c = list.value;
          if (!c) return '목록에서 책갈피를 고르세요.';
          editor.removeBookmark(c);
          fill();
          name.value = '';
          return null;
        }],
      ],
    });
    name.focus();
  };

  // ------------------------------------------------------------ click-here --
  const clickHere = () => {
    const f = editor.fieldAround('CLICK_HERE');
    const guide = input('ch-guide', f ? f.begin.guide || '' : '이곳을 마우스로 누르고 내용을 입력하세요.');
    const memo = input('ch-memo', f ? f.begin.memo || '' : '');
    const name = input('ch-name', f ? f.begin.name || '' : '');
    openForm(editor, {
      id: 'click-dialog', title: f ? '누름틀 고치기' : '누름틀 만들기', okLabel: f ? '고치기' : '넣기',
      body: h('div', { class: 'grid' }, row('입력할 내용의 안내문', guide), row('메모 (도움말)', memo), row('필드 이름', name)),
      ok: () => (f ? editor.editClickHere : editor.insertClickHere).call(editor, { guide: guide.value, memo: memo.value, name: name.value.trim() }),
    });
    guide.focus();
    guide.select();
  };

  // ---------------------------------------------------------- hidden comment --
  const comment = () => {
    const cur = editor.markNear('comment');
    const area = h('textarea', { id: 'cm-text', rows: '6', spellcheck: 'false' });
    area.value = cur ? editor.commentText(cur.item) : '';
    openForm(editor, {
      id: 'comment-dialog', title: cur ? '숨은 설명 고치기' : '숨은 설명 넣기', okLabel: cur ? '고치기' : '넣기',
      body: h('div', { class: 'grid' }, h('div', { class: 'row list' }, h('span', { class: 'lbl', text: '내용' }), area)),
      ok: () => (cur ? editor.editComment(cur.item.c, area.value) : editor.insertComment(area.value)),
      extra: cur ? [['지우기', 'remove', d => { editor.removeComment(cur.item.c); d.close(); return null; }]] : [],
    });
    area.focus();
  };

  // -------------------------------------------------------- special characters --
  const charmap = () => {
    const recent = recentChars();
    const groups = [...(recent.length ? [{ id: 'recent', label: '최근 사용한 문자', chars: recent }] : []), ...charGroups()];
    const cats = h('select', { id: 'cm-cats', size: '12', class: 'cm-cats' });
    groups.forEach((g, i) => cats.append(h('option', { value: String(i), text: g.label })));
    cats.value = '0';
    const grid = h('div', { class: 'cm-grid', id: 'cm-grid' });
    const buffer = input('cm-buffer', '');
    const info = h('div', { class: 'cm-info', id: 'cm-info', text: '문자를 누르면 아래 칸에 쌓입니다. 두 번 누르면 바로 넣습니다.' });
    let dlgRef = null;
    const paint = () => {
      grid.replaceChildren(...[...groups[Number(cats.value)].chars].map(ch => {
        const hex = `U+${ch.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')}`;
        const note = editor.hanjaUi?.describe(ch) || ''; // 훈음 of a 한자 (js/hanja.js)
        const b = h('button', { type: 'button', class: 'cm-ch', text: ch, title: note ? `${hex} ${note}` : hex });
        b.addEventListener('click', () => {
          buffer.value += ch;
          info.textContent = `${ch}  ${hex}${note ? `  ${note}` : ''}`;
        });
        b.addEventListener('dblclick', () => {
          buffer.value = buffer.value.slice(0, -ch.length) || ch; // the first click already added it
          insertAndClose();
        });
        return b;
      }));
    };
    const insertAndClose = () => {
      const text = buffer.value;
      if (!text) return;
      editor.insertSpecial(text);
      rememberChars(text);
      dlgRef.close();
    };
    cats.addEventListener('change', paint);
    paint();
    editor.hanjaUi?.load().then(data => { if (data && grid.isConnected) paint(); });
    dlgRef = openForm(editor, {
      id: 'charmap-dialog', title: '문자표', okLabel: '넣기', wide: true,
      body: h('div', { class: 'cm' }, h('div', { class: 'cm-top' }, cats, grid), info, row('입력할 문자', buffer)),
      ok: () => { if (!buffer.value) return '넣을 문자를 고르세요.'; editor.insertSpecial(buffer.value); rememberChars(buffer.value); return null; },
      extra: [['지우기', 'clear', () => { buffer.value = ''; return null; }]],
    });
  };

  // -------------------------------------------------------------------- date --
  const date = () => {
    const now = new Date();
    const list = h('select', { id: 'dt-list', size: String(Math.min(DATE_FORMATS.length, 10)), class: 'dt-list' });
    DATE_FORMATS.forEach((f, i) => list.append(h('option', { value: String(i), text: formatDate(f, now) })));
    list.value = '0';
    // 날짜 코드: the date as a field (docfields.js) that is made again when the file is opened and by 필드 새로 고침
    const asField = h('input', { id: 'dt-field', type: 'checkbox' });
    openForm(editor, {
      id: 'date-dialog', title: '날짜/시간 넣기', okLabel: '넣기',
      body: h('div', { class: 'grid' }, h('div', { class: 'row list' }, h('span', { class: 'lbl', text: '모양' }), list),
        row('날짜 필드로 넣기 (열 때 바뀜)', asField)),
      ok: () => {
        const at = Number(list.value);
        if (asField.checked) return editor.insertComputedField({ fieldType: 'DATE', command: DATE_PATTERNS[at], text: formatPattern(DATE_PATTERNS[at], new Date()) });
        editor.insertSpecial(formatDate(DATE_FORMATS[at], new Date()));
        return null;
      },
    });
    list.focus();
    list.addEventListener('dblclick', () => document.getElementById('date-dialog-ok')?.click());
  };

  const follow = target => { const msg = editor.followLink(target); if (msg) say(msg); };
  editor.marksUi = { link, bookmark, clickHere, comment, charmap, date, follow };

  // ------------------------------------------------------------- toolbar --
  const buttons = {
    '#in-link': link, '#in-bookmark': bookmark, '#in-click': clickHere, '#in-comment': comment,
    '#in-charmap': charmap, '#in-date': date,
  };
  for (const [id, fn] of Object.entries(buttons)) {
    const b = $(id);
    if (!b) continue;
    b.addEventListener('mousedown', e => e.preventDefault());
    b.addEventListener('click', () => fn());
  }
  const marksBtn = $('#in-marks');
  if (marksBtn) {
    marksBtn.addEventListener('mousedown', e => e.preventDefault());
    marksBtn.addEventListener('click', () => {
      marksBtn.setAttribute('aria-pressed', editor.toggleMarks() ? 'true' : 'false');
      editor.focus();
    });
  }

  // ---------------------------------------------- Ctrl+click and hover on a hyperlink --
  const modKey = e => (/Mac|iPhone|iPad/.test(navigator.platform || '') ? e.metaKey : e.ctrlKey);
  editor.pagesEl.addEventListener('mousedown', e => {
    if (e.button !== 0 || !modKey(e)) return;
    const hit = editor.linkAtPoint(e.clientX, e.clientY);
    if (!hit) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    follow(hit.target);
  }, true);

  const tip = h('div', { class: 'link-tip', id: 'link-tip', hidden: true });
  document.body.append(tip);
  let pending = null;
  const hideTip = () => { tip.hidden = true; };
  editor.pagesEl.addEventListener('mousemove', e => {
    if (e.buttons) { hideTip(); return; }
    if (pending) cancelAnimationFrame(pending);
    const { clientX, clientY } = e;
    pending = requestAnimationFrame(() => {
      pending = null;
      const hit = editor.linkAtPoint(clientX, clientY);
      if (!hit) { hideTip(); return; }
      const kind = linkKind(hit.target);
      tip.textContent = `${hit.target.replace(/^mailto:/i, '')}  (${modKey(e) ? '' : (/Mac/.test(navigator.platform || '') ? '⌘' : 'Ctrl+') + '클릭: '}${kind === 'bookmark' ? '이동' : '열기'})`;
      tip.style.left = `${Math.min(clientX + 12, window.innerWidth - 300)}px`;
      tip.style.top = `${clientY + 18}px`;
      tip.hidden = false;
    });
  });
  editor.pagesEl.addEventListener('mouseleave', hideTip);
  editor.scroller.addEventListener('scroll', hideTip);
  return { link, bookmark, clickHere, comment, charmap, date };
}
