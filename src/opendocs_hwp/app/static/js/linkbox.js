// 글상자 연결: text that does not fit a text box goes on in the next one of the chain.
//
// Model. A chain is read from `shape.text.link` = {id, next} of the text boxes (the OWPML attributes linkListIDRef
// and linkListNextIDRef). All paragraphs of a chain are in the list of its first box (the head); the lists of the
// others are empty. [관찰: rhwp, third party] 한글 keeps them like that in HWP 5.0, and it asks for an empty box to
// link to [스펙: 한컴 도움말]. The text is laid out box by box in layout.js (chainFlow); the caret, selection, find and
// export only ever see the head's list. What goes into a file is decided on the server (app/objects.py, link_attrs).
//
// A link that does not fit this model (the box it names is missing, is not empty, has another writing direction, or
// the links go round) is ignored: every box then shows its own text, so nothing is hidden.

import * as M from './model.js';
import { flatten } from './layout.js';

const BODY = /^s\d+$/;
const chainCache = new WeakMap();

// A list that holds nothing: one paragraph without text or controls.
export const emptyList = lst => !!lst && lst.paragraphs.length === 1 && lst.paragraphs[0].items.every(it => 't' in it && !it.t);

// The list of a text box's own text, or null when the item is no text box that could take part in a chain.
export function boxList(it) {
  const sh = it?.kind === 'shape' ? it.shape : null;
  if (!sh?.text || sh.type === 'container' || sh.children?.length || it.dropcap || it.wm) return null;
  return it.lists?.[sh.text.list] || null;
}

const dirOf = lst => lst.textDir || '';

// The text boxes of the body (not in tables, headers, master pages or groups), in document order.
function bodyBoxes(doc) {
  const out = [];
  const idx = M.indexOf(doc);
  for (const [ctrl, at] of idx.ctrls) {
    if (!BODY.test(at.list)) continue;
    const it = M.paragraphsOf(doc, at.list)[at.para].items[at.item];
    const lst = boxList(it);
    if (lst) out.push({ ctrl, item: it, lst, list: `${ctrl}:${it.shape.text.list}`, order: out.length });
  }
  return out;
}

// {chains: [[box, ...], ...], byCtrl: Map ctrl → {chain, k}}. A box is {ctrl, item, lst, list, order}.
export function chainsOf(doc) {
  let hit = chainCache.get(doc);
  if (hit) return hit;
  const chains = [];
  const byCtrl = new Map();
  chainCache.set(doc, (hit = { chains, byCtrl }));
  const boxes = bodyBoxes(doc);
  const byId = new Map();
  for (const b of boxes) {
    const id = b.item.shape.text.link?.id;
    if (!id) continue;
    if (byId.has(id)) byId.get(id).push(b); else byId.set(id, [b]);
  }
  if (!byId.size) return hit;
  const next = new Map();
  const taken = new Set();
  for (const b of boxes) {
    const link = b.item.shape.text.link;
    const to = link?.id && link.next; // a box without a number of its own does not link [관찰: 한글 뷰어]
    if (!to) continue;
    const fits = x => x !== b && !taken.has(x) && emptyList(x.lst) && dirOf(x.lst) === dirOf(b.lst);
    const cands = (byId.get(to) || []).filter(fits);
    const pick = cands.find(x => x.order > b.order) || cands[0]; // copies can carry the same numbers
    if (!pick) continue;
    next.set(b, pick);
    taken.add(pick);
  }
  for (const head of boxes) {
    if (taken.has(head) || !next.has(head)) continue;
    const chain = [];
    for (let b = head; b && !byCtrl.has(b.ctrl); b = next.get(b)) {
      byCtrl.set(b.ctrl, { chain, k: chain.length });
      chain.push(b);
    }
    chains.push(chain);
  }
  return hit;
}

// The document with `fn(item)` in place of the object `ctrl`.
function withItem(doc, ctrl, fn) {
  const at = M.indexOf(doc).ctrls.get(ctrl);
  const p = M.paragraphsOf(doc, at.list)[at.para];
  const items = p.items.slice();
  items[at.item] = fn(items[at.item]);
  return M.withPara(doc, at.list, at.para, { ...p, items, lines: null });
}

// Every link of the text boxes anywhere under `node` (paragraphs, sections, table cells, master pages ...).
function eachLink(node, fn) {
  if (!node || typeof node !== 'object') return;
  if (node.text?.link) fn(node.text.link);
  for (const v of Object.values(node)) eachLink(v, fn);
}

function topLink(doc) {
  let top = 0;
  eachLink(doc.sections, l => { top = Math.max(top, l.id || 0, l.next || 0); });
  return top;
}

// The text of another document put into `doc` (문서 끼워 넣기): its link numbers move past this document's, so that
// boxes of the two never get chained to each other. Changes `incoming` in place.
export function shiftLinks(doc, incoming) {
  const top = topLink(doc);
  if (!top) return;
  eachLink(incoming, l => {
    if (l.id) l.id += top;
    if (l.next) l.next += top;
  });
}

// `link` = {id, next}, or null to take it away. A box that is in no chain has no link at all.
const withLink = (it, link) => {
  const text = { ...it.shape.text };
  if (link && (link.id || link.next)) text.link = link; else delete text.link;
  return { ...it, shape: { ...it.shape, text } };
};

function itemOf(doc, ctrl) {
  const at = M.indexOf(doc).ctrls.get(ctrl);
  return at ? { at, it: M.paragraphsOf(doc, at.list)[at.para].items[at.item] } : null;
}

// Why `from` cannot be the start of a link (a message), or null.
export function sourceRefusal(doc, from) {
  const hit = itemOf(doc, from);
  if (!hit || !hit.it.shape?.text) return '글상자를 먼저 선택하세요.';
  if (hit.it.shape.type === 'container' || hit.it.shape.children?.length) return '묶은 개체 안의 글상자는 연결할 수 없습니다.';
  if (!BODY.test(hit.at.list)) return '본문에 놓인 글상자만 연결할 수 있습니다. 표 칸, 머리말·꼬리말, 각주, 바탕쪽, 글상자 안의 글상자는 연결할 수 없습니다.';
  if (hit.it.dropcap || hit.it.wm) return '첫 글자 장식이나 워터마크 글상자는 연결할 수 없습니다.';
  if (hit.it.locked) return '잠긴 글상자는 연결할 수 없습니다.';
  const c = chainsOf(doc).byCtrl.get(from);
  if (c && c.k < c.chain.length - 1) return '이 글상자는 이미 다음 글상자와 연결되어 있습니다. 먼저 연결을 끊으세요.';
  return null;
}

// Why `from` cannot be linked to `to` (a message), or null.
export function linkRefusal(doc, from, to) {
  const source = sourceRefusal(doc, from);
  if (source) return source;
  if (from === to) return '같은 글상자에는 연결할 수 없습니다.';
  const hit = itemOf(doc, to);
  if (!hit || !hit.it.shape?.text) return '글상자가 아닌 개체에는 연결할 수 없습니다.';
  const { chains, byCtrl } = chainsOf(doc);
  const mine = byCtrl.get(from);
  const theirs = byCtrl.get(to);
  if (theirs && mine && theirs.chain === mine.chain) return '이미 같은 연결에 있는 글상자입니다. 연결이 고리가 될 수 없습니다.';
  if (theirs) return '이미 연결되어 있는 글상자에는 연결할 수 없습니다.';
  const to2 = sourceRefusal(doc, to);
  if (to2) return to2;
  if (!emptyList(boxList(hit.it))) return '연결할 글상자는 비어 있어야 합니다. 글을 지운 뒤 다시 연결하세요.';
  if (dirOf(boxList(hit.it)) !== dirOf(boxList(itemOf(doc, from).it))) return '글자 방향이 다른 글상자에는 연결할 수 없습니다.';
  return null;
}

export function linkBoxes(doc, from, to) {
  const top = topLink(doc);
  const id = chainsOf(doc).byCtrl.has(from) ? itemOf(doc, from).it.shape.text.link.id : top + 1;
  const toId = Math.max(top, id) + 1;
  const out = withItem(doc, from, it => withLink(it, { id, next: toId }));
  return withItem(out, to, it => withLink(it, { id: toId, next: 0 }));
}

// 연결 끊기: the link from `ctrl` to the next box, or (for the last box) the one that leads into it. The text stays in
// the boxes before the cut; the box after it starts empty. Returns null when the box is in no chain.
export function unlinkBoxes(doc, ctrl) {
  const c = chainsOf(doc).byCtrl.get(ctrl);
  if (!c) return null;
  const k = c.k < c.chain.length - 1 ? c.k : c.k - 1;
  const a = c.chain[k];
  const b = c.chain[k + 1];
  let out = withItem(doc, a.ctrl, it => withLink(it, k ? { id: it.shape.text.link.id, next: 0 } : null));
  if (k + 1 === c.chain.length - 1) out = withItem(out, b.ctrl, it => withLink(it, null));
  return out;
}

// After an edit that removed boxes of a chain (Delete, cut, a selection over them): the boxes that are left stay
// linked in their order, and when the head is gone the text goes to the first of them.
export function repairChains(before, after) {
  const { chains } = chainsOf(before);
  if (!chains.length) return after;
  let doc = after;
  for (const chain of chains) {
    const idx = M.indexOf(doc);
    const alive = chain.filter(b => idx.ctrls.has(b.ctrl));
    if (!alive.length || alive.length === chain.length) continue;
    if (alive[0] !== chain[0]) {
      const paragraphs = chain[0].lst.paragraphs;
      doc = M.withList(doc, alive[0].list, paragraphs);
    }
    alive.forEach((b, k) => {
      const id = b.item.shape.text.link.id;
      const next = alive[k + 1]?.item.shape.text.link.id || 0;
      doc = withItem(doc, b.ctrl, it => withLink(it, alive.length > 1 ? { id, next } : null));
    });
  }
  return doc;
}

// The clipboard's copy of boxes of a chain is an unlinked box. When the head is cut and other boxes stay, the text
// stays with them (repairChains), so the box on the clipboard is empty: pasted again it can be linked once more.
export function unlinkedCopies(doc, chunks, cut) {
  const { byCtrl } = chainsOf(doc);
  if (!byCtrl.size) return chunks;
  const copied = new Set(chunks.flat().filter(it => !('t' in it)).map(it => it.c));
  return chunks.map(chunk => chunk.map(it => {
    if ('t' in it || !it.shape?.text?.link) return it;
    let out = withLink(it, null);
    const c = byCtrl.get(it.c);
    if (cut && c && c.k === 0 && c.chain.some(b => !copied.has(b.ctrl))) {
      const k = it.shape.text.list;
      const lists = it.lists.slice();
      const p = lists[k].paragraphs[0];
      lists[k] = { ...lists[k], paragraphs: [{ ...p, items: [], lines: null }] };
      out = { ...out, lists };
    }
    return out;
  }));
}

// ----------------------------------------------------------------- commands --

const methods = {
  // {canLink, canUnlink} for the selected text box (or the one the caret is in), or null.
  linkState() {
    const box = this.linkBox();
    if (!box) return null;
    return { canLink: !sourceRefusal(this.doc, box), canUnlink: chainsOf(this.doc).byCtrl.has(box) };
  },

  // The text box a link command is about: the selected one, else the one (of a chain) the caret is in.
  linkBox() {
    const sel = this.selectedObject();
    if (sel) return sel.item.shape?.text ? sel.item.c : null;
    const f = this.sel.focus;
    const owner = this.shapeOf(f.list);
    return owner && (this.caretChainBox() || owner);
  },

  // The box of a chain that shows the caret, or null.
  caretChainBox() {
    return this.caretBoxRecord?.()?.chain || null;
  },

  // 글상자 연결: pick the box the text goes on in. Click it, or Tab to it and press Enter; Esc cancels.
  startLink() {
    if (this.linkPick) return this.endLink(true);
    const from = this.linkBox();
    const say = text => this.toast?.(text, 'error');
    if (this.readOnly) return false;
    const why = sourceRefusal(this.doc, from);
    if (why) { say(why); return false; }
    this.selectObject(from);
    this.linkPick = { from };
    this.pagesEl.classList.add('linking');
    this.toast?.('이어질 빈 글상자를 누르세요. 키보드는 Tab으로 고르고 Enter, 취소는 Esc.');
    return true;
  },

  endLink(restore = false) {
    const pick = this.linkPick;
    if (!pick) return false;
    this.linkPick = null;
    this.pagesEl.classList.remove('linking');
    if (restore) this.selectObject(pick.from);
    return true;
  },

  // Link to the box `to`: one undo step. False (with the reason) when it cannot be.
  linkTo(to) {
    const { from } = this.linkPick;
    const why = linkRefusal(this.doc, from, to);
    if (why) { this.toast?.(why, 'error'); return false; }
    this.endLink();
    this.selectObject(from);
    this.commit(linkBoxes(this.doc, from, to), this.sel);
    this.toast?.('글상자를 연결했습니다.');
    return true;
  },

  unlinkBox() {
    this.endLink();
    const box = this.linkBox();
    const doc = !this.readOnly && box && unlinkBoxes(this.doc, box);
    if (!doc) { this.toast?.('연결된 글상자를 먼저 선택하세요.', 'error'); return false; }
    this.selectObject(box);
    this.commit(doc, this.sel);
    this.toast?.('연결을 끊었습니다. 글은 앞 글상자에 남습니다.');
    return true;
  },

  // Keys while a box is being picked: true when used.
  linkKey(e) {
    if (!this.linkPick) return false;
    if (/^(Shift|Control|Meta|Alt)$/.test(e.key)) return true;
    e.preventDefault();
    if (e.key === 'Escape') { this.endLink(true); return true; }
    if (e.key === 'Tab') {
      const { from } = this.linkPick;
      const cands = bodyBoxes(this.doc).map(b => b.ctrl).filter(c => !linkRefusal(this.doc, from, c));
      if (!cands.length) { this.toast?.('연결할 수 있는 빈 글상자가 없습니다. 빈 글상자를 먼저 넣으세요.', 'error'); return true; }
      const at = cands.indexOf(this.selectedObject()?.item.c);
      const next = at < 0 ? (e.shiftKey ? cands.length - 1 : 0) : (at + (e.shiftKey ? cands.length - 1 : 1)) % cands.length;
      this.selectObject(cands[next]);
      return true;
    }
    if (e.key === 'Enter') {
      const at = this.selectedObject()?.item.c;
      if (at && at !== this.linkPick.from) this.linkTo(at);
      else this.toast?.('Tab으로 이어질 글상자를 먼저 고르세요.', 'error');
    }
    return true;
  },

  // A click while a box is being picked: the whole inside of a box counts, not only its outline.
  linkClick(e) {
    e.preventDefault();
    if (e.button !== 0) { this.endLink(true); return; }
    const s = this.scale();
    for (let i = 0; i < this.pageEls.length; i++) {
      const r = this.pageEls[i].getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) continue;
      const x = (e.clientX - r.left) / s;
      const y = (e.clientY - r.top) / s;
      let found = null;
      for (const q of flatten(this.layout.pages[i], this.env)) {
        if (q.k === 'shape' && q.item?.shape?.text && x >= q.x && x <= q.x + q.w && y >= q.y && y <= q.y + q.h) found = q;
      }
      if (found) { this.linkTo(found.item.c); return; }
    }
    this.toast?.('빈 글상자를 누르세요. 취소하려면 Esc.', 'error');
  },
};

export function installLinkBox(Editor) {
  Object.assign(Editor.prototype, methods);
}
