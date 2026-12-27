// Arranging several selected objects (개체 맞춤 / 배분 / 크기 같게), one undo step per command.
//
// Everything is computed from where the objects are drawn (page units), so objects anchored to the paper, the page, the
// column or a paragraph mix freely: the new place is written back as offsets from each object's own anchor. Moving an
// object can reflow the text and with it a paragraph anchored object, so the places are checked against a new layout
// and corrected (same undo step). Objects on different pages are aligned and distributed page by page.
//
// Left out, with a message: 글자처럼 취급 objects (their place belongs to the text), locked objects (개체 보호; they still
// count for the box the others are aligned to), and for the sizes also turned objects and size-protected ones.

import * as M from './model.js';
import { patchItem } from './objects.js';

export const ARRANGE = [
  ['left', '왼쪽 맞춤'], ['center', '가운데 맞춤'], ['right', '오른쪽 맞춤'], ['top', '위쪽 맞춤'], ['middle', '중간 맞춤'],
  ['bottom', '아래쪽 맞춤'], ['hspace', '가로 간격 같게'], ['vspace', '세로 간격 같게'], ['samew', '너비 같게'], ['sameh', '높이 같게'],
  ['samesize', '크기 같게'],
];

const HORZ = new Set(['left', 'center', 'right', 'hspace']);

// The target place {x} or {y} of each member of one page: Map(ctrl -> {x?, y?}).
function targets(how, members) {
  const out = new Map();
  const horz = HORZ.has(how);
  const [pos, len] = horz ? ['x', 'w'] : ['y', 'h'];
  if (how === 'hspace' || how === 'vspace') {
    const sorted = members.slice().sort((a, b) => (a.rect[pos] + a.rect[len] / 2) - (b.rect[pos] + b.rect[len] / 2));
    const start = Math.min(...sorted.map(m => m.rect[pos]));
    const end = Math.max(...sorted.map(m => m.rect[pos] + m.rect[len]));
    const gap = (end - start - sorted.reduce((s, m) => s + m.rect[len], 0)) / (sorted.length - 1);
    let at = start;
    for (const m of sorted) {
      out.set(m.c, { [pos]: at });
      at += m.rect[len] + gap;
    }
    return out;
  }
  const lo = Math.min(...members.map(m => m.rect[pos]));
  const hi = Math.max(...members.map(m => m.rect[pos] + m.rect[len]));
  for (const m of members) {
    if (how === 'left' || how === 'top') out.set(m.c, { [pos]: lo });
    else if (how === 'right' || how === 'bottom') out.set(m.c, { [pos]: hi - m.rect[len] });
    else out.set(m.c, { [pos]: (lo + hi - m.rect[len]) / 2 });
  }
  return out;
}

const attached = it => it.shape?.type === 'connectLine' && (it.shape.start || it.shape.end);

const methods = {
  // {count, pages} of the selection the arrange commands work on; null when fewer than two objects are selected.
  arrangeState() {
    if (this.readOnly || this.previewing || (this.multi || []).length < 2) return null;
    const members = this.multiRects();
    return members.length < 2 ? null : { count: members.length };
  },

  arrangeObjects(how) {
    const label = ARRANGE.find(a => a[0] === how)?.[1];
    if (!label || !this.arrangeState()) {
      this.toast?.('맞출 개체를 Shift를 누른 채 두 개 이상 고르세요.', 'error');
      return false;
    }
    const all = this.multiRects();
    const notes = [];
    const left = (list, why) => {
      if (list.length) notes.push(`${why} ${list.length}개`);
    };
    const inline = all.filter(m => m.item.inline);
    left(inline, '글자처럼 취급하는 개체');
    // a connect line attached to objects follows them
    let members = all.filter(m => !m.item.inline && !attached(m.item));
    const locked = members.filter(m => m.item.locked);
    if (how.startsWith('same')) return this.sameSize(how, members, locked, notes, left);
    left(locked, '보호된 개체');
    const byPage = new Map();
    for (const m of members) {
      // locked objects keep their place: aligned to, but not part of an equal spacing
      if ((how === 'hspace' || how === 'vspace') && m.item.locked) continue;
      if (!byPage.has(m.rect.pageIndex)) byPage.set(m.rect.pageIndex, []);
      byPage.get(m.rect.pageIndex).push(m);
    }
    const need = how === 'hspace' || how === 'vspace' ? 3 : 2;
    const want = new Map();
    let short = 0;
    for (const list of byPage.values()) {
      if (list.length < need) short += list.length;
      else for (const [c, t] of targets(how, list)) if (!list.find(m => m.c === c).item.locked) want.set(c, t);
    }
    if (!want.size) {
      this.toast?.(need === 3 ? '간격을 같게 하려면 같은 쪽에서 글자처럼 취급하지 않는 개체를 세 개 이상 고르세요.'
        : '맞추려면 같은 쪽에서 글자처럼 취급하지 않는 개체를 두 개 이상 고르세요.', 'error');
      return false;
    }
    if (short) notes.push(`${need}개가 되지 않는 쪽의 개체 ${short}개`);
    else if (byPage.size > 1) notes.push('쪽마다 따로 맞췄습니다');
    this.placeAll(want);
    this.tellArrange(label, notes);
    return true;
  },

  sameSize(how, members, locked, notes, left) {
    // the object clicked last gives the size
    const cur = this.selectedObject()?.item.c;
    const ref = members.find(m => m.c === cur) || members[members.length - 1];
    if (!ref) {
      this.toast?.('글자처럼 취급하지 않는 개체를 두 개 이상 고르세요.', 'error');
      return false;
    }
    left(locked.filter(m => m !== ref), '보호된 개체');
    const turned = members.filter(m => m !== ref && !m.item.locked && m.item.angle);
    left(turned, '회전한 개체');
    const fixed = members.filter(m => m !== ref && !m.item.locked && !m.item.angle && m.item.sizeLocked);
    left(fixed, '크기를 고정한 개체');
    const patches = [];
    for (const m of members) {
      if (m === ref || m.item.locked || m.item.angle || m.item.sizeLocked) continue;
      const patch = {};
      // a flat line stays flat: a size of 0 is not stretched
      if (how !== 'sameh' && m.item.width && ref.item.width && m.item.width !== ref.item.width) patch.width = ref.item.width;
      if (how !== 'samew' && m.item.height && ref.item.height && m.item.height !== ref.item.height) patch.height = ref.item.height;
      if (Object.keys(patch).length) patches.push([m.c, patch]);
    }
    if (!patches.length) {
      this.toast?.(notes.length ? `바꿀 개체가 없습니다. 빼놓은 개체: ${notes.join(', ')}.` : '크기가 이미 같습니다.');
      return false;
    }
    const before = this.undoStack.length;
    this.setObjects(patches);
    for (const [c] of patches) this.followConnectors(c);
    this.joinUndo(before);
    this.tellArrange(ARRANGE.find(a => a[0] === how)[1], notes);
    return true;
  },

  tellArrange(label, notes) {
    if (!notes.length) return;
    const skipped = notes.filter(n => n !== '쪽마다 따로 맞췄습니다');
    const parts = skipped.length ? [`빼놓은 개체: ${skipped.join(', ')}`] : [];
    if (skipped.length !== notes.length) parts.push('개체가 여러 쪽에 있어 쪽마다 따로 맞췄습니다');
    this.toast?.(`${label}: ${parts.join('. ')}.`);
  },

  // Keep only the first of the undo steps made since the stack was `before` long.
  joinUndo(before) {
    if (this.undoStack.length > before + 1) this.undoStack.length = before + 1;
  },

  // Put objects at their target places (page units), correcting for text that moved with them; one undo step.
  placeAll(want) {
    const before = this.undoStack.length;
    const patches = () => {
      const out = [];
      for (const [c, t] of want) {
        const rect = this.objectRect(c);
        const full = rect && this.offsetsFor(rect, t.x ?? rect.x, t.y ?? rect.y);
        if (!full) continue;
        const pos = t.x === undefined ? { vertAlign: full.vertAlign, vertOffset: full.vertOffset }
          : { horzAlign: full.horzAlign, horzOffset: full.horzOffset };
        const off = t.x === undefined ? Math.abs(rect.y - t.y) : Math.abs(rect.x - t.x);
        if (off > 1) out.push([c, { pos }]);
      }
      return out;
    };
    const first = patches();
    if (!first.length) return;
    this.setObjects(first);
    for (let pass = 0; pass < 2; pass++) {
      const again = patches();
      if (!again.length) break;
      let doc = this.doc;
      for (const [c, patch] of again) {
        const at = M.indexOf(doc).ctrls.get(c);
        const p = M.paragraphsOf(doc, at.list)[at.para];
        const items = p.items.slice();
        items[at.item] = patchItem(items[at.item], patch);
        doc = M.withPara(doc, at.list, at.para, { ...p, items, lines: null });
      }
      this.doc = doc; // the same step: no new undo entry
      this.update();
    }
    for (const c of want.keys()) this.followConnectors(c);
    this.joinUndo(before);
  },
};

export function installArrange(Editor) {
  Object.assign(Editor.prototype, methods);
}
