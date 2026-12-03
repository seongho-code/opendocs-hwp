// 바탕쪽 (master pages) in the editor: making, deleting and editing them (쪽 → 바탕쪽). The pages are part of the
// model (`sections[k].masterPages`, see app/masterpage.py); their paragraph lists are the lists `m<section>:<k>`.
// While one is edited (`editor.masterEdit = {si, k}`) the caret lives in it, the body is drawn dimmed and every
// editing path of a header/footer/text box works unchanged (the list is an ordinary paragraph list). Edit mode is
// derived from the caret: it ends as soon as the caret is outside a master page (undo, 닫기).
//
// A section without master pages of its own shows the ones of the section before it (한글's "앞 구역 바탕쪽 사용");
// making one for such a section starts from an empty page, it does not copy the inherited ones [추정].

import * as M from './model.js';
import { geometry, masterOwner } from './layout.js';

export const MASTER_TYPES = [
  ['BOTH', '양쪽'], ['ODD', '홀수쪽'], ['EVEN', '짝수쪽'], ['LAST_PAGE', '마지막 쪽'], ['OPTIONAL_PAGE', '임의 쪽'],
];
const HWP_TYPES = new Set(['BOTH', 'ODD', 'EVEN']); // HWP 5.0 keeps only these three
export const typeLabel = t => MASTER_TYPES.find(x => x[0] === t)?.[1] || t;

// The same page (type, and for 임의 쪽 the page number)?
const same = (mp, type, page) => mp.type === type && (type !== 'OPTIONAL_PAGE' || (mp.pageNumber || 0) === page);

const methods = {
  // {si, k} of the master page whose list `list` is, or lies inside; null in the body.
  masterRoot(list, doc = this.doc) {
    const lists = M.indexOf(doc).lists;
    let cur = lists.get(list);
    while (cur && cur.parent) cur = lists.get(cur.parent.list);
    return cur?.master || null;
  },

  inMaster() {
    return !!this.masterRoot(this.sel.focus.list);
  },

  // Called at the start of update(): edit mode follows the caret.
  syncMasterEdit() {
    if (!this.masterEdit) return;
    const root = this.masterRoot(this.sel.focus.list);
    if (!root) this.masterEdit = null;
    else if (root.sec !== this.masterEdit.si || root.k !== this.masterEdit.k) this.masterEdit = { si: root.sec, k: root.k };
  },

  masterPagesOf(si, doc = this.doc) {
    return doc.sections[si]?.masterPages || [];
  },

  // What the 바탕쪽 dialog and commands need to know about the caret's section.
  masterState() {
    const si = this.masterEdit ? this.masterEdit.si : this.focusSection();
    const own = this.masterPagesOf(si);
    return {
      si, own, editing: this.masterEdit,
      owner: masterOwner(this.doc, si), // the section whose pages the section shows (-1: none)
      inherits: !own.length && masterOwner(this.doc, si) >= 0,
    };
  },

  // Put the caret in master page k of section si; the body is dimmed until leaveMaster().
  enterMaster(si, k) {
    if (!this.masterPagesOf(si)[k]) return false;
    if (!this.masterEdit) this.masterReturn = this.sel;
    this.masterEdit = { si, k };
    const pos = this.firstPos(`m${si}:${k}`);
    this.sel = { anchor: pos, focus: pos };
    this.cellSel = null;
    this.goalX = null;
    this.update();
    return true;
  },

  leaveMaster() {
    if (!this.masterEdit) return false;
    const { si } = this.masterEdit;
    const back = this.masterReturn;
    this.masterEdit = null;
    this.masterReturn = null;
    const ok = p => {
      try { return M.paraAt(this.doc, p) && p.off <= M.paraLen(M.paraAt(this.doc, p)); } catch (err) { return false; }
    };
    let sel;
    if (back && !this.masterRoot(back.focus.list) && ok(back.anchor) && ok(back.focus)) sel = back;
    else { const pos = this.firstPos(`s${si}`); sel = { anchor: pos, focus: pos }; }
    this.sel = sel;
    this.cellSel = null;
    this.goalX = null;
    this.update();
    return true;
  },

  // Make (or find) the master page `type` of section `si`, and edit it. `flags` {pageDuplicate, pageFront} are set
  // on an existing page too. Returns null or the reason it could not be done.
  openMaster(si, { type, pageNumber = 0, pageDuplicate = false, pageFront = false }) {
    const own = this.masterPagesOf(si);
    const page = type === 'OPTIONAL_PAGE' ? Math.round(pageNumber) : 0;
    if (type === 'OPTIONAL_PAGE' && !(page >= 1 && page <= 65535)) return '임의 쪽의 쪽 번호를 1 이상으로 정하세요.';
    const at = own.findIndex(mp => same(mp, type, page));
    if (at >= 0) {
      const mp = own[at];
      if (!!mp.pageDuplicate !== !!pageDuplicate || !!mp.pageFront !== !!pageFront) {
        const masterPages = own.map((m, i) => (i === at ? { ...m, pageDuplicate: !!pageDuplicate, pageFront: !!pageFront } : m));
        const sections = this.doc.sections.map((s, i) => (i === si ? { ...s, masterPages } : s));
        const pos = this.firstPos(`m${si}:${at}`, { ...this.doc, sections });
        if (!this.masterEdit) this.masterReturn = this.sel;
        this.masterEdit = { si, k: at };
        this.commit({ ...this.doc, sections }, { anchor: pos, focus: pos });
      } else this.enterMaster(si, at);
      return null;
    }
    if (own.length >= 8) return '바탕쪽은 구역마다 8개까지 만들 수 있습니다.';
    const sec = this.doc.sections[si];
    const g = geometry(sec);
    const like = this.styleLike('바탕글', sec.paragraphs[0]);
    const mp = {
      tmp: M.newTmp(), type, pageNumber: page, pageDuplicate: !!pageDuplicate, pageFront: !!pageFront,
      width: Math.round(g.body.w), height: Math.round(g.body.h),
      paragraphs: [{ ps: like.ps, st: like.st, pageBreak: false, columnBreak: false, ecs: like.cs, items: [], tmp: M.newTmp() }],
    };
    const masterPages = [...own, mp];
    const sections = this.doc.sections.map((s, i) => (i === si ? { ...s, masterPages } : s));
    const doc = { ...this.doc, sections };
    const pos = this.firstPos(`m${si}:${masterPages.length - 1}`, doc);
    if (!this.masterEdit) this.masterReturn = this.sel;
    this.masterEdit = { si, k: masterPages.length - 1 };
    this.commit(doc, { anchor: pos, focus: pos });
    return null;
  },

  // Delete master page k of section si; the caret goes back to the body.
  deleteMaster(si, k) {
    const own = this.masterPagesOf(si);
    if (!own[k]) return false;
    const masterPages = own.filter((_, i) => i !== k);
    const sections = this.doc.sections.map((s, i) => {
      if (i !== si) return s;
      const out = { ...s, masterPages };
      if (!masterPages.length) delete out.masterPages;
      return out;
    });
    const doc = { ...this.doc, sections };
    const back = this.masterReturn;
    this.masterEdit = null;
    this.masterReturn = null;
    const ok = back && !this.masterRoot(back.focus.list, doc) && M.indexOf(doc).lists.has(back.focus.list)
      && M.indexOf(doc).lists.has(back.anchor.list);
    const pos = this.firstPos(`s${si}`, doc);
    this.commit(doc, ok ? back : { anchor: pos, focus: pos });
    return true;
  },

  // 앞 구역 바탕쪽 사용: the section drops its own master pages and shows the previous section's.
  inheritMasters(si) {
    const own = this.masterPagesOf(si);
    if (!own.length) return false;
    const sections = this.doc.sections.map((s, i) => {
      if (i !== si) return s;
      const out = { ...s };
      delete out.masterPages;
      return out;
    });
    const doc = { ...this.doc, sections };
    const pos = this.firstPos(`s${si}`, doc);
    this.masterEdit = null;
    this.masterReturn = null;
    this.commit(doc, { anchor: pos, focus: pos });
    return true;
  },
};

export function installMasterPages(Editor) {
  Object.assign(Editor.prototype, methods);
  // Controls that belong to the body only: refused inside a master page (the server refuses them there too).
  for (const name of ['insertHeaderFooter', 'setPageNumber', 'insertNote', 'breakSection']) {
    const orig = Editor.prototype[name];
    if (!orig) continue;
    Editor.prototype[name] = function guarded(...args) {
      if (this.inMaster()) { this.masterToast?.('바탕쪽 안에는 머리말, 꼬리말, 쪽 번호, 각주, 미주와 구역 나누기를 넣을 수 없습니다.'); return false; }
      return orig.apply(this, args);
    };
  }
}

// ------------------------------------------------------------------ UI --

const YES_NO = [['no', '아니요'], ['yes', '예']];

// The 바탕쪽 dialog: what to do with which master page of the caret's section.
async function masterDialog(app) {
  const { editor, ask, toast } = app;
  const st = editor.masterState();
  const hwp = app.saveFormat?.() === 'hwp';
  const have = (type, page = 0) => st.own.some(mp => same(mp, type, page));
  const types = MASTER_TYPES.filter(([t]) => !hwp || HWP_TYPES.has(t))
    .map(([t, label]) => [t, have(t, t === 'OPTIONAL_PAGE' ? 1 : 0) ? `${label} (있음)` : label]);
  const actions = [['edit', '만들기 / 고치기'], ['delete', '지우기']];
  if (st.si > 0 && st.own.length) actions.push(['parent', '앞 구역 바탕쪽 사용 (이 구역 것을 모두 지움)']);
  const cur = st.editing ? st.own[st.editing.k] : null;
  const r = await ask(`바탕쪽 (${st.si + 1}구역${st.inherits ? ', 앞 구역 것을 쓰는 중' : ''})`, [
    { name: 'action', label: '할 일', type: 'choice', value: 'edit', options: actions },
    { name: 'type', label: '종류', type: 'choice', value: cur?.type || 'BOTH', options: types },
    { name: 'page', label: '임의 쪽 번호', type: 'number', value: cur?.pageNumber || 1, min: 1, max: 65535 },
    { name: 'dup', label: '겹치기 (마지막/임의 쪽: 기본 바탕쪽도 같이 그림)', type: 'choice', value: cur?.pageDuplicate ? 'yes' : 'no', options: YES_NO },
    { name: 'front', label: '본문 앞에 놓기', type: 'choice', value: cur?.pageFront ? 'yes' : 'no', options: YES_NO },
  ], '확인');
  if (!r) return;
  const page = r.type === 'OPTIONAL_PAGE' ? Number(r.page) : 0;
  if (r.action === 'edit') {
    const err = editor.openMaster(st.si, { type: r.type, pageNumber: page, pageDuplicate: r.dup === 'yes', pageFront: r.front === 'yes' });
    if (err) toast(err, 'error');
  } else if (r.action === 'delete') {
    const k = st.own.findIndex(mp => same(mp, r.type, page));
    if (k < 0) toast('그 종류의 바탕쪽이 이 구역에 없습니다.', 'error');
    else editor.deleteMaster(st.si, k);
  } else if (!editor.inheritMasters(st.si)) toast('이 구역에는 지울 바탕쪽이 없습니다.', 'error');
}

// The commands (called from cmd-defs.js, before the ribbon is built) and the banner shown while editing.
export function defineMasterCommands(registry, app) {
  const { editor } = app;
  editor.masterToast = m => app.toast(m, 'error');
  const editing = ctx => !!ctx.editor.masterEdit;
  registry.define([
    { id: 'page.master', el: 'pg-master', label: '바탕쪽', menuLabel: '바탕쪽…', tip: '바탕쪽 만들기/고치기/지우기 (쪽 뒤에 깔리는 내용)',
      run: () => masterDialog(app), keepFocus: true,
      icon: '<rect x="3" y="3" width="14" height="14" rx="1"/><rect x="6" y="6" width="8" height="8" stroke-dasharray="2 1.5"/>' },
    { id: 'page.masterClose', el: 'pg-master-close', label: '바탕쪽 닫기', tip: '바탕쪽 편집을 마치고 본문으로 돌아가기', shortcut: 'Shift+Esc',
      run: ({ editor: ed }) => ed.leaveMaster(), enabled: editing,
      icon: '<path d="M5 5l10 10 M15 5L5 15"/>' },
    { id: 'page.masterDel', el: 'pg-master-del', label: '바탕쪽 지우기', tip: '편집 중인 바탕쪽 지우기',
      run: ({ editor: ed }) => { const m = ed.masterEdit; if (m) ed.deleteMaster(m.si, m.k); }, enabled: editing,
      icon: '<path d="M5 6h10 M8 6V4h4v2 M6 6l1 10h6l1-10"/>' },
    { id: 'page.masterParent', el: 'pg-master-parent', label: '앞 구역 바탕쪽 사용', tip: '이 구역의 바탕쪽을 지우고 앞 구역의 것을 쓰기',
      run: ({ editor: ed }) => { const s = ed.masterState(); if (!ed.inheritMasters(s.si)) app.toast('이 구역에는 지울 바탕쪽이 없습니다.', 'error'); },
      enabled: ctx => { const s = ctx.editor.masterState?.(); return !!s && s.si > 0 && s.own.length > 0; },
      icon: '<path d="M4 4h8v8H4z M8 8h8v8H8z"/>' },
  ]);
}

// A bar above the pages while a master page is edited ("바탕쪽 편집 중: 양쪽 (1구역) [닫기]").
export function setupMasterUi({ editor, registry }) {
  const bar = document.createElement('div');
  bar.id = 'master-banner';
  bar.hidden = true;
  const text = document.createElement('span');
  const close = document.createElement('button');
  close.type = 'button';
  close.textContent = '바탕쪽 닫기';
  close.addEventListener('mousedown', e => e.preventDefault());
  close.addEventListener('click', () => registry.run('page.masterClose'));
  bar.append(text, close);
  editor.scroller.parentNode.insertBefore(bar, editor.scroller);
  registry.onRefresh(() => {
    const m = editor.masterEdit;
    bar.hidden = !m;
    editor.pagesEl.classList.toggle('master-editing', !!m);
    if (!m) return;
    const mp = editor.masterPagesOf(m.si)[m.k];
    if (!mp) return;
    text.textContent = `바탕쪽 편집 중: ${typeLabel(mp.type)}${mp.type === 'OPTIONAL_PAGE' ? ` (${mp.pageNumber}쪽)` : ''} · ${m.si + 1}구역`;
  });
  editor.input.addEventListener('keydown', e => {
    if (e.key === 'Escape' && e.shiftKey && editor.masterEdit) {
      e.preventDefault();
      e.stopImmediatePropagation();
      editor.leaveMaster();
    }
  }, true);
}
