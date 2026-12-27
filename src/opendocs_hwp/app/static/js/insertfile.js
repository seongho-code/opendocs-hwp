// 입력 > 문서 끼워 넣기: the body of another HWPX / HWP 5.0 / HWP 3.0 file inserted at the caret.
//
// The server reads the other file and answers with its paragraphs in the editor's own form (new-control protocol:
// every paragraph, list and control has a `tmp`, pictures are uploads) together with the definitions (character
// and paragraph shapes, border fills, numberings, styles ...) the other file needs, already merged into this
// document's lists (app/insertfile.py). This module only puts the answer into the document: one `commit`, so one
// undo step, and the next save writes it like anything else the editor made.
//
//  - 쪽 모양 유지 off: the paragraphs flow in at the caret (the first joins the text before it, the last the text after).
//  - 쪽 모양 유지 on: the section is split at the caret; every section of the file becomes a new section with its own
//    page setup, and the text after the caret continues in a new section that copies the one it was in.

import * as M from './model.js';
import { shiftLinks } from './linkbox.js';
import { h, row, open as openDialog } from './dlgkit.js';
import { baseName } from './paths.js';

const DEF_KEYS = ['charShapes', 'paraShapes', 'tabDefs', 'borderFills', 'numberings', 'bullets', 'styles'];
export const OPTION_LABELS = [['char', '글자 모양 유지'], ['para', '문단 모양 유지'], ['style', '스타일 유지'], ['page', '쪽 모양 유지']];

// New controls live in the editor under `c: "~<tmp>"` (so layout and positions can address them).
function mark(items) {
  return items.map(it => {
    if ('t' in it) return it;
    const out = { ...it, c: `~${it.tmp}` };
    if (it.lists) out.lists = it.lists.map(l => ({ ...l, paragraphs: l.paragraphs.map(markPara) }));
    return out;
  });
}
const markPara = p => ({ ...p, items: mark(p.items) });
const markSection = s => ({
  ...s, paragraphs: s.paragraphs.map(markPara),
  ...(s.masterPages ? { masterPages: s.masterPages.map(mp => ({ ...mp, paragraphs: mp.paragraphs.map(markPara) })) } : {}),
});

const blank = p => p.items.every(it => !('t' in it) && M.STICKY.has(it.kind));
const refOf = it => (typeof it.c === 'string' && it.c.startsWith('~') ? it.c.slice(1) : it.c);

// The names of all bookmarks (the server renames the ones that would clash).
export function bookmarkNames(doc) {
  const names = [];
  const visit = paragraphs => {
    for (const p of paragraphs) {
      for (const it of p.items) {
        if ('t' in it) continue;
        if (it.kind === 'bookmark' && it.name) names.push(it.name);
        for (const l of it.lists || []) visit(l.paragraphs);
      }
    }
  };
  for (const s of doc.sections) visit(s.paragraphs);
  return names;
}

// The document with the answer's definitions in it (they only grow: the server appends to the lists it was sent).
function withDefs(doc, defs) {
  const out = { ...doc };
  for (const k of DEF_KEYS) if (defs[k] !== undefined) out[k] = defs[k];
  return out;
}

// Flow the paragraphs in at `pos` (a body position). Returns {doc, pos} (the caret after the insertion).
export function flowIn(doc, pos, paras) {
  const list = M.paragraphsOf(doc, pos.list);
  const p = list[pos.para];
  const off = M.canonical(p, pos.off);
  const first = paras[0];
  if (paras.length === 1) {
    let np = M.replaceInPara(p, off, off, first.items);
    if (blank(p)) np = { ...np, ps: first.ps, st: first.st, ecs: first.ecs };  // an empty paragraph takes the file's shapes
    const n = first.items.reduce((s, it) => s + M.itemLen(it), 0);
    const next = list.slice();
    next[pos.para] = np;
    return { doc: M.withList(doc, pos.list, next), pos: { list: pos.list, para: pos.para, off: off + n } };
  }
  const { parts: [head, tail], closers, openers } = M.splitParaAt(p, off);
  const at = M.paraLen(head) - closers;
  const lastIn = paras[paras.length - 1];
  const headBlank = blank(head);
  const tailBlank = blank(tail);
  const out = [{ ...M.replaceInPara(head, at, at, first.items), ...(headBlank ? { ps: first.ps, st: first.st, ecs: first.ecs } : {}) }];
  for (let i = 1; i < paras.length - 1; i++) out.push(paras[i]);
  const last = { ...M.replaceInPara(tail, openers, openers, lastIn.items),
    ...(tailBlank ? { ps: lastIn.ps, st: lastIn.st, ecs: lastIn.ecs, pageBreak: lastIn.pageBreak, columnBreak: lastIn.columnBreak } : {}) };
  out.push(last);
  const next = [...list.slice(0, pos.para), ...out, ...list.slice(pos.para + 1)];
  const n = lastIn.items.reduce((s, it) => s + M.itemLen(it), 0);
  return { doc: M.withList(doc, pos.list, next), pos: { list: pos.list, para: pos.para + paras.length - 1, off: openers + n } };
}

// Split the caret's section and put the file's sections in between. Returns {doc, pos} or null (not in a body).
export function sectionsIn(doc, pos, sections) {
  const info = M.indexOf(doc).lists.get(pos.list);
  if (!info || info.parent || info.zone !== 'body') return null;
  const si = info.sec;
  const sec = doc.sections[si];
  const paras = sec.paragraphs;
  const p = paras[pos.para];
  const off = M.canonical(p, pos.off);
  const lead = paras[0].items.filter(it => !('t' in it));
  const secd = lead.find(it => it.kind === 'secd');
  const cold = lead.find(it => it.kind === 'cold');
  if (!secd) return null;
  let before;
  let first;
  if (off <= M.canonical(p, 0) && pos.para > 0) {
    before = paras.slice(0, pos.para);
    first = p;
  } else {
    const [a, b] = M.splitPara(p, off);
    before = [...paras.slice(0, pos.para), a];
    first = b;
  }
  const rest = paras.slice(pos.para + 1);
  const tailParas = (blank(first) && !rest.length) ? [] : [first, ...rest];
  const mk = (kind, extra) => { const t = M.newTmp(); return { tmp: t, c: `~${t}`, cs: (kind === 'secd' ? secd : cold ?? secd).cs, kind, ...extra }; };
  const made = sections.map(s => {
    const items = [mk('secd', { from: refOf(secd) })];
    if (s.cols) items.push(mk('cold', { cols: s.cols }));
    const ps = s.paragraphs.length ? s.paragraphs : [{ tmp: M.newTmp(), ps: 0, st: 0, pageBreak: false, columnBreak: false, ecs: 0, items: [] }];
    const head = { ...ps[0], items: [...items, ...ps[0].items] };
    const { cols, ...keep } = s;
    return { ...markSection({ ...keep, paragraphs: [head, ...ps.slice(1)] }), tmp: M.newTmp(), tabStop: sec.tabStop, outline: sec.outline, pageStart: 0 };
  });
  let tailSection = null;
  if (tailParas.length) {
    const items = [mk('secd', { from: refOf(secd) })];
    if (cold) items.push(mk('cold', { from: refOf(cold), cols: cold.cols }));
    const head = { ...tailParas[0], items: [...items, ...tailParas[0].items] };
    tailSection = { tmp: M.newTmp(), page: { ...sec.page }, tabStop: sec.tabStop, outline: sec.outline, pageStart: 0,
      ...(sec.pageBorder ? { pageBorder: sec.pageBorder } : {}),
      ...(sec.lineNumbers ? { lineNumbers: { ...sec.lineNumbers } } : {}), paragraphs: [head, ...tailParas.slice(1)] };
  }
  const sectionsOut = [...doc.sections.slice(0, si), { ...sec, paragraphs: before }, ...made, ...(tailSection ? [tailSection] : []),
    ...doc.sections.slice(si + 1)];
  const lastIdx = si + made.length;
  const lastSec = made[made.length - 1];
  const lp = lastSec.paragraphs[lastSec.paragraphs.length - 1];
  return { doc: { ...doc, sections: sectionsOut }, pos: { list: `s${lastIdx}`, para: lastSec.paragraphs.length - 1, off: M.paraLen(lp) } };
}

// Put the server's answer into the editor (one undo step). Returns an error text, or null.
export function applyInsert(editor, payload) {
  if (editor.readOnly) return '읽기 전용 문서에는 끼워 넣을 수 없습니다.';
  editor.expandUntouched();
  const { doc: base, pos } = editor.withoutSelection();
  const info = M.indexOf(base).lists.get(pos.list);
  if (!info || info.parent || info.zone !== 'body') return '문서 끼워 넣기는 본문에서만 할 수 있습니다 (표·머리말·각주 안은 안 됩니다).';
  const doc = withDefs(base, payload.defs);
  shiftLinks(doc, payload.sections);
  let r;
  if (payload.keepPage) {
    r = sectionsIn(doc, pos, payload.sections);
  } else {
    const paras = payload.sections.flatMap(s => s.paragraphs).map(markPara);
    r = paras.length ? flowIn(doc, pos, paras) : { doc, pos };
  }
  if (!r) return '여기에는 끼워 넣을 수 없습니다.';
  editor.commit(r.doc, { anchor: r.pos, focus: r.pos });
  return null;
}

// What the caret's paragraph looks like: the shapes the file's text takes when an option is off.
function shapesAtCaret(editor) {
  const pos = editor.sel.focus;
  const p = M.paraAt(editor.doc, pos);
  return { cs: M.shapeAt(p, pos.off), ps: p.ps, st: p.st };
}

const summary = payload => {
  const s = payload.stats || {};
  return `${payload.name}: 문단 ${s.paragraphs || 0}개, 글자 ${s.chars || 0}자, 개체 ${s.controls || 0}개를 끼워 넣었습니다`
    + (payload.keepPage && payload.sections.length ? ` (구역 ${payload.sections.length}개)` : '') + '.';
};

function showReport(editor, payload) {
  const dropped = payload.dropped || [];
  const added = payload.added || {};
  const names = { charShapes: '글자 모양', paraShapes: '문단 모양', tabDefs: '탭 설정', borderFills: '테두리/배경', numberings: '문단 번호', bullets: '글머리표', styles: '스타일' };
  const addedText = Object.entries(added).map(([k, n]) => `${names[k] || k} ${n}개`).join(', ');
  return openDialog(editor, {
    id: 'insert-report', title: '문서 끼워 넣기', okLabel: '확인',
    rows: [
      h('p', { id: 'insert-summary', text: summary(payload) }),
      ...(addedText ? [h('p', { id: 'insert-added', class: 'note', text: `이 문서에 새로 더한 것: ${addedText}` })] : []),
      dropped.length
        ? h('div', { id: 'insert-dropped-box' }, h('p', { text: '끼워 넣지 못한 것' }),
          h('ul', { id: 'insert-dropped' }, ...dropped.map(d => h('li', { text: `${d.what} ${d.count}개 - ${d.why}` }))))
        : h('p', { id: 'insert-nothing-dropped', class: 'note', text: '끼워 넣지 못한 것이 없습니다.' }),
    ],
    onApply: () => null,
  });
}

// The options dialog for the file at `path`. `ctx`: {editor, call, toast, info()}.
export function openInsertFileDialog(ctx, path) {
  const { editor } = ctx;
  const info = ctx.info();
  if (!info) return null;
  if (editor.readOnly) { ctx.toast('읽기 전용 문서에는 끼워 넣을 수 없습니다.', 'error'); return null; }
  const boxes = OPTION_LABELS.map(([key, label]) => {
    const input = h('input', { id: `ins-${key}`, type: 'checkbox', checked: key !== 'page' });
    return [key, input, h('label', { class: 'inline' }, input, ` ${label}`)];
  });
  return openDialog(editor, {
    id: 'insert-dialog', title: '문서 끼워 넣기', okLabel: '끼워 넣기',
    rows: [
      row('끼워 넣을 문서', h('input', { id: 'ins-path', type: 'text', value: path, readonly: true, size: '48' })),
      row('유지할 것', h('span', { class: 'checks', id: 'ins-options' }, ...boxes.map(b => b[2]))),
      h('p', { class: 'note', text: '끄면 그 모양은 캐럿이 있는 곳의 모양을 따릅니다. 쪽 모양 유지를 켜면 구역으로 나눠 넣고, 끄면 지금 구역에 이어서 넣습니다.' }),
    ],
    onApply: () => {
      const options = Object.fromEntries(boxes.map(([key, input]) => [key, input.checked]));
      const body = {
        path, options, at: shapesAtCaret(editor), bookmarks: bookmarkNames(editor.doc),
        defs: Object.fromEntries(DEF_KEYS.map(k => [k, editor.doc[k]])),
      };
      ctx.toast('문서를 읽는 중…');
      ctx.call('POST', `/api/doc/${info.id}/insert`, body)
        .then(payload => {
          payload.name = payload.name || baseName(path);
          const problem = applyInsert(editor, payload);
          if (problem) { ctx.toast(problem, 'error'); return; }
          showReport(editor, payload);
        })
        .catch(err => ctx.toast(err.message, 'error'));
      return null;
    },
  });
}
