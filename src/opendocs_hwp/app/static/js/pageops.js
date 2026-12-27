// 쪽 단위 편집 (쪽 > 현재 쪽 지우기 / 현재 쪽 복제): the paragraphs that START on the page the caret is on are removed, or
// copied after the last of them behind a page break. 한글 has no "page" in its file (the pages come from the layout), so the
// unit is defined here, from the layout the editor shows:
//   * a paragraph belongs to the first page on which one of its lines (or the first rows of its table) is drawn;
//   * the paragraphs that continue from the page before are not on this page (they stay, with the part of them shown here);
//   * the last paragraph of the page, when it goes on to the next page, is taken whole (its spill goes with it).
// Cases that cannot be done cleanly are refused with a message (nothing changes): nothing starts on the page, the page
// has more than one section, a field that is not closed inside the block, or, for a copy, controls that cannot be made
// again (an unknown control, 홀짝 조정). The copy is made with js/clone.js, like a pasted one.

import * as M from './model.js';
import { currentPageIndex } from './print.js';
import { COPYABLE, formNamesOf, makeCloner } from './clone.js';

const SECTION_LIST = /^s\d+$/;
const MARKS = new Set(['fieldBegin', 'fieldEnd', 'bookmark', 'indexMark', 'marker']);
const KIND_NAMES = { pageOddEven: '홀짝 조정', other: '알 수 없는 컨트롤' };

const isSticky = it => !('t' in it) && M.STICKY.has(it.kind);

// ------------------------------------------------------------------- block --

// {list, from, to, paragraphs, page} for the page the caret is on, or {error}.
export function pageBlock(editor, pageIndex = currentPageIndex(editor)) {
  const pages = editor.layout?.pages;
  if (!pages?.length) return { error: '쪽 배치를 아직 계산하지 못했습니다.' };
  const first = new Map();
  pages.forEach((page, k) => {
    for (const it of page.items) {
      if (it.float || !SECTION_LIST.test(it.list || '') || !Number.isInteger(it.pi)) continue;
      if (it.k !== 'line' && it.k !== 'table') continue;
      const id = `${it.list}#${it.pi}`;
      if (!first.has(id)) first.set(id, k);
    }
  });
  const here = [...first].filter(([, k]) => k === pageIndex).map(([id]) => {
    const [list, pi] = id.split('#');
    return { list, pi: Number(pi) };
  });
  if (!here.length) return { error: '이 쪽에서 시작하는 문단이 없습니다. (앞 쪽에서 이어지는 내용뿐입니다.)' };
  if (new Set(here.map(x => x.list)).size > 1) return { error: '이 쪽에는 구역이 둘 이상 있어 한 번에 다룰 수 없습니다.' };
  const list = here[0].list;
  const pis = here.map(x => x.pi).sort((a, b) => a - b);
  const from = pis[0];
  const to = pis[pis.length - 1];
  if (to - from + 1 !== pis.length) return { error: '이 쪽에서 시작하는 문단이 이어져 있지 않습니다.' };
  const paragraphs = M.paragraphsOf(editor.doc, list).slice(from, to + 1);
  if (paragraphs.length !== pis.length) return { error: '쪽 배치가 문서와 맞지 않습니다. 잠시 뒤에 다시 해 보세요.' };
  return { list, from, to, paragraphs, page: pageIndex };
}

// Fields must open and close inside the block (inside one paragraph when `perParagraph`).
function fieldsClosed(paragraphs, perParagraph) {
  let depth = 0;
  for (const p of paragraphs) {
    for (const it of p.items) {
      if ('t' in it) continue;
      if (it.kind === 'fieldBegin') depth += 1;
      else if (it.kind === 'fieldEnd') { depth -= 1; if (depth < 0) return false; }
    }
    if (perParagraph && depth !== 0) return false;
  }
  return depth === 0;
}

function* controls(paragraphs) {
  for (const p of paragraphs) {
    for (const it of p.items) {
      if ('t' in it) continue;
      yield it;
      for (const l of it.lists || []) yield* controls(l.paragraphs);
    }
  }
}

// ------------------------------------------------------------------ delete --

export function deleteBlock(editor, block) {
  if (!fieldsClosed(block.paragraphs, false)) return '이 쪽의 필드가 다른 쪽까지 이어져 있어 지울 수 없습니다.';
  const all = M.paragraphsOf(editor.doc, block.list);
  // paragraphs holding section / header / page-number controls stay, emptied: the section's settings survive
  const kept = block.paragraphs.filter(p => p.items.some(isSticky)).map(p => {
    const items = p.items.filter(isSticky);
    return { ...p, items, lines: undefined };
  });
  const after = all.slice(block.to + 1);
  if (kept.length && after.length) { // ... and go to the paragraph that follows, so no empty page is left behind
    const lead = after[0];
    after[0] = { ...lead, lines: undefined, items: [...kept.flatMap(p => p.items), ...lead.items],
      pageBreak: block.from === 0 ? false : lead.pageBreak };
    kept.length = 0;
  }
  let next = [...all.slice(0, block.from), ...kept, ...after];
  if (!next.length) next = [M.blankPara(all[0])];
  const doc = M.withList(editor.doc, block.list, next);
  const at = Math.min(block.from, next.length - 1);
  const pos = editor.firstPos ? { list: block.list, para: at, off: M.canonical(next[at], 0) } : null;
  editor.commit(doc, { anchor: pos, focus: pos });
  return true;
}

// -------------------------------------------------------------------- copy --

// The first thing that makes a copy impossible, or null.
function copyProblem(block) {
  if (!fieldsClosed(block.paragraphs, true)) return '여러 문단에 걸친 필드가 있어 복제할 수 없습니다.';
  for (const it of controls(block.paragraphs)) {
    if (MARKS.has(it.kind) || M.STICKY.has(it.kind)) continue;
    if (!COPYABLE.has(it.kind)) return `${KIND_NAMES[it.kind] || it.kind}이(가) 있는 쪽은 복제할 수 없습니다.`;
  }
  return null;
}

export async function copyBlock(editor, block) {
  const problem = copyProblem(block);
  if (problem) return problem;
  const cloner = makeCloner({ keyOfTmp: editor.keyOfTmp, formNames: formNamesOf(editor.doc) });
  const copy = cloner.paragraphs(block.paragraphs, { nested: false });
  cloner.finish();
  copy[0].pageBreak = true;
  const all = M.paragraphsOf(editor.doc, block.list);
  const next = [...all.slice(0, block.to + 1), ...copy, ...all.slice(block.to + 1)];
  const doc = M.withList(editor.doc, block.list, next);
  if (editor.checkModel) { // the server makes new controls under stricter rules than it reads them: ask before changing anything
    try {
      await editor.checkModel(editor.withTrack(M.serialize(doc, editor.keyOfTmp, editor.dirtyFields)));
    } catch (err) {
      return `이 쪽은 복제할 수 없습니다. (${String(err.message).replace(/^cannot save: /, '')})`;
    }
  }
  if (editor.doc !== block.doc) return '복제하는 동안 문서가 바뀌었습니다. 다시 해 보세요.';
  const at = block.to + 1;
  const pos = { list: block.list, para: at, off: M.canonical(next[at], 0) };
  editor.commit(doc, { anchor: pos, focus: pos });
  return true;
}

// ----------------------------------------------------------------- editor --

export function installPageOps(Editor) {
  Editor.prototype.pageBlock = function pageBlock$(index) { return pageBlock(this, index); };

  // Returns true, or the reason for the refusal. The caller asks for the confirmation (see definePageOpsCommands).
  Editor.prototype.deletePageContent = function deletePageContent() {
    if (this.readOnly) return '읽기 전용 문서입니다.';
    const block = pageBlock(this);
    if (block.error) return block.error;
    return deleteBlock(this, block);
  };

  Editor.prototype.duplicatePageContent = async function duplicatePageContent() {
    if (this.readOnly) return '읽기 전용 문서입니다.';
    const block = pageBlock(this);
    if (block.error) return block.error;
    block.doc = this.doc;
    return copyBlock(this, block);
  };
}

export function definePageOpsCommands(registry, app) {
  const { toast } = app;
  const report = r => { if (r !== true) toast(r, 'error'); };
  registry.define([
    { id: 'page.copy', label: '현재 쪽 복제', menuLabel: '현재 쪽 복제', noRibbon: true, keepFocus: true,
      tip: '현재 쪽 복제: 이 쪽에서 시작하는 문단들을 그대로 복사해 이 쪽 다음에 새 쪽으로 넣는다',
      run: async ({ editor }) => report(await editor.duplicatePageContent()), enabled: ctx => !ctx.editor.readOnly },
    { id: 'page.delete', label: '현재 쪽 지우기', menuLabel: '현재 쪽 지우기', noRibbon: true, keepFocus: true,
      tip: '현재 쪽 지우기: 이 쪽에서 시작하는 문단들을 지운다 (되돌리기 한 번으로 되살릴 수 있다)',
      run: ({ editor }) => {
        const block = editor.pageBlock();
        if (block.error) return report(block.error);
        const n = block.paragraphs.length;
        if (!window.confirm(`${block.page + 1}쪽에서 시작하는 문단 ${n}개를 지울까요?`)) return undefined;
        return report(editor.deletePageContent());
      }, enabled: ctx => !ctx.editor.readOnly },
  ]);
}
