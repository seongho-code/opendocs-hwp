// 문서 정보 (File > 문서 정보): the document's summary fields and its statistics.
//
// The summary fields are the model's `meta` (see app/docinfo.py): saved to content.hpf (HWPX) or to the
// \005HwpSummaryInformation stream (HWP 5.0). The statistics are counted from the model and the layout.

import * as M from './model.js';
import { indexLines } from './layout.js';
import { h, row, open as openDialog } from './dlgkit.js';

const SKIP_ZONES = new Set(['header', 'footer', 'footnote', 'endnote']);
const OBJECTS = { table: '표', picture: '그림', equation: '수식', shape: '도형', ole: 'OLE 개체' };

// Counts of the body text: characters with and without white space, words, paragraphs, lines, pages, objects.
export function statsOf(editor) {
  const doc = editor.doc;
  let withSpaces = 0;
  let without = 0;
  let words = 0;
  let paragraphs = 0;
  const objects = Object.fromEntries(Object.keys(OBJECTS).map(k => [k, 0]));
  for (const [id, info] of M.indexOf(doc).lists) {
    if (SKIP_ZONES.has(info.zone)) continue;
    for (const p of info.paragraphs) {
      paragraphs += 1;
      let text = '';
      for (const it of p.items) {
        if ('t' in it) text += it.t;
        else if (it.kind in objects) objects[it.kind] += 1;
      }
      const chars = [...text];
      withSpaces += chars.length;
      without += chars.filter(ch => !/\s/u.test(ch)).length;
      words += text.split(/\s+/u).filter(Boolean).length;
    }
    void id;
  }
  const lines = indexLines(editor.layout).all.filter(r => !SKIP_ZONES.has(r.zone || 'body')).length;
  return { pages: editor.layout.pages.length, charsWithSpaces: withSpaces, charsWithoutSpaces: without, words, paragraphs, lines,
    tables: objects.table, pictures: objects.picture, equations: objects.equation, shapes: objects.shape, ole: objects.ole };
}

const fmtDate = iso => {
  if (!iso) return '';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('ko-KR', { dateStyle: 'long', timeStyle: 'medium' });
};

export const META_FIELDS = [['title', '제목'], ['subject', '주제'], ['author', '지은이'], ['keywords', '키워드'], ['comments', '설명'], ['lastAuthor', '마지막 저장한 사람']];

// The document with `meta` replaced (one undo step). Returns false when nothing changes.
export function setMeta(editor, changes) {
  const meta = editor.doc.meta;
  if (!meta) return false;
  const next = { ...meta, ...changes };
  if (META_FIELDS.every(([k]) => next[k] === meta[k])) return false;
  editor.commit({ ...editor.doc, meta: next }, editor.sel);
  return true;
}

export function openDocInfo(editor, { name = '', security = null } = {}) {
  const meta = editor.doc.meta;
  const st = statsOf(editor);
  const inputs = {};
  const infoRows = META_FIELDS.map(([key, label]) => {
    const el = key === 'comments' ? h('textarea', { id: `di-${key}`, rows: '3', spellcheck: 'false' }) : h('input', { id: `di-${key}`, type: 'text', spellcheck: 'false' });
    el.value = meta ? meta[key] || '' : '';
    el.disabled = !meta;
    inputs[key] = el;
    return row(label, el);
  });
  const readOnly = (label, value, id) => row(label, h('span', { id, class: 'ro', text: value || '—' }));
  const stats = [
    ['쪽', st.pages], ['글자 수 (공백 포함)', st.charsWithSpaces], ['글자 수 (공백 제외)', st.charsWithoutSpaces], ['낱말', st.words],
    ['문단', st.paragraphs], ['줄', st.lines], ['표', st.tables], ['그림', st.pictures], ['수식', st.equations], ['도형', st.shapes],
  ];
  const statRows = stats.map(([label, v], k) => readOnly(label, v.toLocaleString('ko-KR'), `di-stat${k}`));
  const dlg = openDialog(editor, {
    id: 'docinfo-dialog', title: '문서 정보', okLabel: '확인',
    tabs: [
      ['문서 요약', [readOnly('파일 이름', name, 'di-name'), ...infoRows, readOnly('만든 날짜', fmtDate(meta?.created), 'di-created'),
        readOnly('마지막 저장한 날짜', fmtDate(meta?.modified), 'di-modified')]],
      ['문서 통계', statRows],
      ...(security ? [['보안·서명', [security()]]] : []),
    ],
    onApply: () => {
      if (!meta) return null;
      const changes = {};
      for (const [key] of META_FIELDS) {
        const v = inputs[key].value;
        if (v.length > 1000) return '내용은 1000자까지 쓸 수 있습니다.';
        changes[key] = v;
      }
      setMeta(editor, changes);
      return null;
    },
  });
  return dlg;
}

export function setupDocInfoUi({ editor, $, name, security }) {
  const b = $('#vw-docinfo');
  if (b) {
    b.addEventListener('mousedown', e => e.preventDefault());
    b.addEventListener('click', () => openDocInfo(editor, { name: name(), security }));
  }
  const api = { open: () => openDocInfo(editor, { name: name(), security }), stats: () => statsOf(editor) };
  editor.docInfoUi = api;
  return api;
}
