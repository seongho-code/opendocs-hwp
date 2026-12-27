// Printing: the pages are drawn at their true size (1 HWPUNIT = 1/7200 in) into a hidden print root, one page (or one
// group of pages: 모아 찍기) per sheet; the print stylesheet hides everything else and `@page` takes the paper size, so
// landscape sections and sections with another paper size print right. Pages are painted lazily on screen, so all
// the printed ones are rendered here. `window.print()` is the browser's: no PDF library. PDF로 저장 (js/pdf.js) hands the
// same print root to a headless browser (the Mac app: to a web view of its own); choosing "PDF로 저장" in the print
// window works as well.
//
// The 인쇄 dialog (openPrintDialog) builds `options`; planPrint turns them into the list of sheets and buildPrint into
// the DOM, so the tests can check both without printing:
//   range     'all' | 'current' | 'pages' ("1-3,5", "7-" = to the end) | 'selection' (the pages the selection is on)
//   copies    1-99 (매수) and collate (한 부씩): the sheets are repeated in the print DOM (1 2 3 1 2 3, or 1 1 2 2 3 3),
//             the browser's own copies field then stays at 1
//   nup       1 | 2 | 4 | 8 pages per sheet (모아 찍기): scaled to fit, a hairline around each page
//   reverse   쪽 순서: the sheets come last to first (the pages on one sheet stay in reading order)
//   watermark false: no page background (fill, gradient, picture) and no picture of a 바탕쪽
//   memos     true: the memos of the printed pages are listed on extra sheets after the pages
//   hideFurniture  true: no 머리말 / 꼬리말 in this print (the document is not changed)

import { renderPage } from './render.js';
import { fontFaceCss } from './fonts.js';
import { flatten, caretRect } from './layout.js';
import { orderedMemos, memoText } from './memo.js';
import { open as openDialog, row, select, number, h } from './dlgkit.js';
import { hostPrint, inApp } from './host.js';

const INCH_MM = 25.4;
const ROOT = 'print-root';
const STYLE = 'print-style';
const MAX_COPIES = 99;
const MAX_SHEETS = 3000;
const MEMOS_PER_SHEET = 3000; // characters of memo text on a memo sheet, about
const OPTIONS_KEY = 'opendocs-print-options';

export const DEFAULTS = {
  range: 'all', pages: '', copies: 1, collate: true, nup: 1, reverse: false, watermark: true, memos: false, hideFurniture: false,
};
export const NUPS = [1, 2, 4, 8];
const GRIDS = { 2: [2, 1], 4: [2, 2], 8: [4, 2] }; // columns x rows on a sheet turned the way the pages need

const mm = units => Number((units / 7200 * INCH_MM).toFixed(2));
const inch = units => `${(units / 7200).toFixed(4)}in`;
const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

function images(markup) {
  return [...new Set([...markup.matchAll(/<image href="([^"]+)"/g)].map(m => m[1].replace(/&amp;/g, '&')))];
}

function preload(urls) {
  return Promise.all(urls.map(src => new Promise(done => {
    const img = new Image();
    img.onload = img.onerror = () => done();
    img.src = src;
    setTimeout(done, 5000);
  })));
}

export function cleanupPrint() {
  document.getElementById(ROOT)?.remove();
  document.getElementById(STYLE)?.remove();
}

// ------------------------------------------------------------- the plan --

// "1-3,5" → {pages: [0, 1, 2, 4]} (0-based, ascending, no repeats) or {error}. "7-" runs to the last page, "-3" from the first.
export function parsePageRange(text, total) {
  const src = String(text ?? '').trim();
  if (!src) return { error: '인쇄할 쪽을 쓰세요. 예: 1-3,5' };
  const set = new Set();
  for (const raw of src.split(/[,;\s]+/)) {
    if (!raw) continue;
    const m = /^(\d*)(-?)(\d*)$/.exec(raw);
    if (!m || (!m[1] && !m[3])) return { error: `"${raw}"을(를) 알아볼 수 없습니다. 예: 1-3,5` };
    let a;
    let b;
    if (!m[2]) { a = Number(m[1]); b = a; } else { a = m[1] ? Number(m[1]) : 1; b = m[3] ? Number(m[3]) : total; }
    if (a < 1 || b < 1) return { error: '쪽 번호는 1부터입니다.' };
    if (a > total || b > total) return { error: `이 문서는 ${total}쪽까지입니다.` };
    if (a > b) return { error: `"${raw}": 앞 쪽이 뒤 쪽보다 클 수 없습니다.` };
    for (let k = a; k <= b; k++) set.add(k - 1);
  }
  return { pages: [...set].sort((x, y) => x - y) };
}

// The 0-based index of the page the caret is on.
export function currentPageIndex(editor) {
  const r = editor.layout && caretRect(editor.layout, editor.sel.focus);
  return r && Number.isFinite(r.pageIndex) ? r.pageIndex : 0;
}

// The pages the selection touches (empty when there is no selection).
export function selectionPages(editor) {
  const s = editor.sel;
  if (!s || (s.anchor.list === s.focus.list && s.anchor.para === s.focus.para && s.anchor.off === s.focus.off)) return [];
  let rects = [];
  try { rects = editor.selectionRects(); } catch (err) { rects = []; }
  return [...new Set(rects.map(r => r.pageIndex).filter(Number.isFinite))].sort((a, b) => a - b);
}

// Which options make sense for this document: {memos, background, selection}.
export function printFacts(editor) {
  const env = editor.env;
  const pages = editor.layout?.pages || [];
  const background = pages.some(p => flatten(p, env).some(e => (e.k === 'pageBorder' && (e.bf.fill || e.bf.gradient || e.bf.image))
    || (e.master && e.k === 'picture')));
  return { memos: orderedMemos(editor).length, background, selection: selectionPages(editor).length > 0, pages: pages.length };
}

// {sheets: [[page index, ...], ...] (in printing order, copies included), pages: the chosen page indices, memos: [...],
// options} or {error}.
export function planPrint(editor, options = {}) {
  const o = { ...DEFAULTS, ...options };
  const total = editor.layout?.pages.length || 0;
  if (!total) return { error: '인쇄할 쪽이 없습니다.' };
  let pages;
  if (o.range === 'current') pages = [Math.min(currentPageIndex(editor), total - 1)];
  else if (o.range === 'pages') {
    const r = parsePageRange(o.pages, total);
    if (r.error) return { error: r.error };
    pages = r.pages;
  } else if (o.range === 'selection') {
    pages = selectionPages(editor);
    if (!pages.length) return { error: '선택한 글이 없습니다. 먼저 인쇄할 부분을 블록으로 지정하세요.' };
  } else if (o.range === 'all') pages = Array.from({ length: total }, (_, i) => i);
  else return { error: '인쇄 범위를 고르세요.' };
  const copies = Math.round(Number(o.copies));
  if (!Number.isFinite(copies) || copies < 1 || copies > MAX_COPIES) return { error: `매수는 1에서 ${MAX_COPIES} 사이여야 합니다.` };
  if (!NUPS.includes(Number(o.nup))) return { error: '모아 찍기는 1, 2, 4, 8쪽 중에서 고르세요.' };
  const nup = Number(o.nup);
  let sheets = [];
  for (let k = 0; k < pages.length; k += nup) sheets.push(pages.slice(k, k + nup));
  if (o.reverse) sheets.reverse();
  const once = sheets;
  sheets = [];
  if (o.collate) for (let c = 0; c < copies; c++) sheets.push(...once);
  else for (const s of once) for (let c = 0; c < copies; c++) sheets.push(s);
  const chosen = new Set(pages);
  const memos = o.memos ? orderedMemos(editor).filter(m => chosen.has(m.pageIndex)) : [];
  if (sheets.length > MAX_SHEETS) return { error: `한 번에 ${MAX_SHEETS}장까지 인쇄할 수 있습니다. 매수나 범위를 줄이세요.` };
  return { sheets, pages, memos, options: { ...o, copies, nup } };
}

// ----------------------------------------------------------- the DOM --

// The sheet size and the grid of cells for a group of pages. 4 pages keep the orientation of the first page; 2 and 8
// pages turn the sheet so that the pages stand side by side (a portrait page: a landscape sheet, 2 x 1 and 4 x 2).
function sheetFor(group, pagesInfo, nup) {
  const first = pagesInfo[group[0]];
  if (nup === 1) return { w: first.width, h: first.height, cols: 1, rows: 1 };
  if (nup === 4) return { w: first.width, h: first.height, cols: 2, rows: 2 };
  const [c, r] = GRIDS[nup];
  const lo = Math.min(first.width, first.height);
  const hi = Math.max(first.width, first.height);
  return first.height >= first.width ? { w: hi, h: lo, cols: c, rows: r } : { w: lo, h: hi, cols: r, rows: c };
}

export function memoSheets(plan, size) {
  const sheets = [];
  let cur = [];
  let used = 0;
  const flush = () => { if (cur.length) sheets.push(cur); cur = []; used = 0; };
  for (const m of plan.memos) {
    const len = memoText(m.item).length + m.anchor.length + 80;
    if (cur.length && used + len > MEMOS_PER_SHEET) flush();
    cur.push(m);
    used += len;
  }
  flush();
  return sheets.map((list, k) => {
    const body = list.map(m => {
      const text = memoText(m.item);
      const meta = [m.item.author, m.item.date].filter(Boolean).map(esc).join(' · ');
      return `<section class="memo-entry"><h3>메모 ${m.no} <small>(${m.pageIndex + 1}쪽${meta ? ` · ${meta}` : ''})</small></h3>` +
        (m.anchor ? `<p class="memo-anchor">${esc(m.anchor.length > 120 ? `${m.anchor.slice(0, 120)}…` : m.anchor)}</p>` : '') +
        `<p class="memo-text">${esc(text).replace(/\n/g, '<br>')}</p></section>`;
    }).join('');
    return `<div class="print-page print-memo" data-memos="${list.map(m => m.no).join(',')}" style="page:${size.name};width:${inch(size.w)};height:${inch(size.h)};padding:${inch(1500)};box-sizing:border-box">` +
      `<h2>메모${sheets.length > 1 ? ` (${k + 1}/${sheets.length})` : ''}</h2>${body}</div>`;
  }).join('');
}

// The SVG body of page `i` as printed (and as the 미리 보기 shows it): without the page background and the pictures of a
// 바탕쪽 when `o.watermark` is off, without 머리말/꼬리말 when `o.hideFurniture`. The document and the screen are not
// changed (a copy of the page is drawn). Gradient ids get `prefix`: the editor's own copies are on the screen at the same time.
export function pageMarkup(editor, i, o, prefix = 'pr') {
  let page = editor.layout.pages[i];
  const hide = { ...(page.hide || {}) };
  if (o.hideFurniture) { hide.header = true; hide.footer = true; }
  if (!o.watermark) hide.fill = true;
  // a copy of the page: the layout's own page keeps its drawing cache
  if (o.hideFurniture || !o.watermark) page = { ...page, hide, flat: undefined, flatKey: undefined, idx: undefined };
  const skip = o.watermark ? null : e => e.master && e.k === 'picture';
  return renderPage(page, editor.env, { binUrl: editor.binUrl, skip }).replace(/\bp(\d+_g\d+)\b/g, `${prefix}$1`);
}

// Build the print root and its stylesheet for `plan`. {sheets: number of sheet elements, urls}.
export function buildPrint(editor, plan) {
  const { options: o } = plan;
  const env = editor.env;
  const pages = editor.layout.pages;
  const sizes = new Map(); // "w x h" → named page
  const sizeOf = (w, hh) => {
    const key = `${w}x${hh}`;
    if (!sizes.has(key)) sizes.set(key, { name: `pg${sizes.size}`, w, h: hh, mmw: mm(w), mmh: mm(hh) });
    return sizes.get(key);
  };
  const cache = new Map(); // page index → svg body
  let urls = [];
  const bodyOf = i => {
    if (cache.has(i)) return cache.get(i);
    const body = pageMarkup(editor, i, o, 'pr');
    urls = urls.concat(images(body));
    cache.set(i, body);
    return body;
  };
  const svg = (i, w, hh) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${pages[i].width} ${pages[i].height}" width="${w}" height="${hh}">${bodyOf(i)}</svg>`;
  let root = '';
  for (const group of plan.sheets) {
    const nup = o.nup;
    const sheet = sheetFor(group, pages, nup);
    const size = sizeOf(sheet.w, sheet.h);
    const attrs = `data-pages="${group.map(i => i + 1).join(',')}" data-nup="${nup}" style="page:${size.name};width:${inch(sheet.w)};height:${inch(sheet.h)}"`;
    if (nup === 1) {
      const i = group[0];
      root += `<div class="print-page" ${attrs}>${svg(i, inch(pages[i].width), inch(pages[i].height))}</div>`;
      continue;
    }
    const margin = 1417; // 5 mm
    const gap = 850; // 3 mm
    const cw = (sheet.w - 2 * margin - gap * (sheet.cols - 1)) / sheet.cols;
    const ch = (sheet.h - 2 * margin - gap * (sheet.rows - 1)) / sheet.rows;
    let cells = '';
    group.forEach((i, k) => {
      const col = k % sheet.cols;
      const rw = Math.floor(k / sheet.cols);
      const s = Math.min(cw / pages[i].width, ch / pages[i].height);
      const w = pages[i].width * s;
      const hh = pages[i].height * s;
      const x = margin + col * (cw + gap) + (cw - w) / 2;
      const y = margin + rw * (ch + gap) + (ch - hh) / 2;
      cells += `<div class="nup-cell" data-page="${i + 1}" data-scale="${s.toFixed(4)}" style="left:${inch(x)};top:${inch(y)};width:${inch(w)};height:${inch(hh)}">${svg(i, inch(w), inch(hh))}</div>`;
    });
    root += `<div class="print-page print-nup" ${attrs}>${cells}</div>`;
  }
  let count = plan.sheets.length;
  if (plan.memos.length) {
    const first = pages[plan.pages[0]];
    const size = sizeOf(first.width, first.height);
    const memo = memoSheets(plan, size);
    count += (memo.match(/class="print-page print-memo"/g) || []).length;
    root += memo;
  }
  let css = '@media screen { #print-root { display: none; } }\n@media print {\n' +
    '  html, body { height: auto !important; overflow: visible !important; background: #fff !important; display: block !important; }\n' +
    '  body > *:not(#print-root) { display: none !important; }\n' +
    '  #print-root { display: block; }\n' +
    '  .print-page { position: relative; overflow: hidden; break-after: page; page-break-after: always; margin: 0; padding: 0; }\n' +
    '  .print-page:last-child { break-after: auto; page-break-after: auto; }\n' +
    '  .print-page svg { display: block; overflow: hidden; }\n' +
    '  .print-page svg text { white-space: pre; }\n' +
    '  .nup-cell { position: absolute; outline: 0.1mm solid #9a9a9a; overflow: hidden; }\n' +
    '  .print-memo { font-family: "Malgun Gothic", "Noto Sans CJK KR", sans-serif; font-size: 10pt; color: #000; }\n' +
    '  .print-memo h2 { font-size: 14pt; margin: 0 0 6mm; }\n' +
    '  .print-memo h3 { font-size: 10.5pt; margin: 0 0 1mm; }\n' +
    '  .print-memo small { font-weight: normal; color: #444; }\n' +
    '  .print-memo p { margin: 0 0 1mm; }\n' +
    '  .memo-entry { margin: 0 0 5mm; break-inside: avoid; }\n' +
    '  .memo-anchor { color: #555; font-size: 9pt; }\n' +
    '  @page { margin: 0; }\n';
  for (const s of sizes.values()) css += `  @page ${s.name} { size: ${s.mmw}mm ${s.mmh}mm; margin: 0; }\n`;
  css += '}\n';
  const style = document.createElement('style');
  style.id = STYLE;
  style.textContent = css;
  const div = document.createElement('div');
  div.id = ROOT;
  div.innerHTML = root;
  document.head.append(style);
  document.body.append(div);
  return { count, urls };
}

// Build the print root. Resolves with the number of sheets (rejects with the reason when the options do not work).
export async function preparePrint(editor, options = {}) {
  cleanupPrint();
  const plan = planPrint(editor, options);
  if (plan.error) throw new Error(plan.error);
  const { count, urls } = buildPrint(editor, plan);
  await preload(urls);
  return count;
}

export async function printDocument(editor, options = {}) {
  await preparePrint(editor, options);
  // the Mac app prints with the system panel and answers when it is closed: the print root stays until then
  const native = hostPrint();
  if (native) {
    try { await native; } finally { cleanupPrint(); }
    return;
  }
  const done = () => { cleanupPrint(); window.removeEventListener('afterprint', done); };
  window.addEventListener('afterprint', done);
  window.print();
  setTimeout(done, 1000); // browsers that do not block in print() or skip afterprint
}

// The print pages as parts of a page of their own, for PDF로 저장 (js/pdf.js): the print root and its style sheet as the
// print command builds them (with the unsaved changes and `options`), the fonts and the document's title.
export async function snapshotPrint(editor, options = {}, title = '') {
  await preparePrint(editor, options);
  try {
    const meta = editor.doc.meta;
    return { root: document.getElementById(ROOT).outerHTML, css: document.getElementById(STYLE).textContent,
      fonts: fontFaceCss(), title: (meta?.title || '').trim() || title };
  } finally { cleanupPrint(); }
}

// ------------------------------------------------------------- dialog --

export function storedOptions() {
  try { return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(OPTIONS_KEY) || '{}') }; } catch (err) { return { ...DEFAULTS }; }
}

function remember(o) {
  try { localStorage.setItem(OPTIONS_KEY, JSON.stringify({ ...o, range: 'all', pages: '' })); } catch (err) { /* private window */ }
}

const checkbox = (id, checked, disabled = false) => h('input', { id, type: 'checkbox', checked: !!checked, disabled });

// 인쇄: what to print and how. `onPrint(options)` runs after the dialog closed (the default prints with the browser).
// `pdf`: the options of PDF로 저장 (no 매수: a file holds each page once), `onPrint` then asks where to save.
export function openPrintDialog(editor, { onPrint = o => printDocument(editor, o), initial = {}, pdf = false } = {}) {
  const facts = printFacts(editor);
  const cur = { ...storedOptions(), ...initial };
  const ranges = [['all', `모두 (${facts.pages}쪽)`], ['current', `현재 쪽 (${currentPageIndex(editor) + 1}쪽)`], ['pages', '쪽 지정'],
    ...(facts.selection ? [['selection', '선택한 부분이 있는 쪽']] : [])];
  const note = pdf ? h('div', { class: 'dlg-note', id: 'print-note' },
    h('p', { text: '인쇄할 모양 그대로 PDF 파일을 만듭니다. 저장하지 않은 변경도 들어갑니다.' })) : h('div', { class: 'dlg-note', id: 'print-note' },
    h('p', { text: inApp() ? '인쇄 창 아래의 PDF 단추에서 "PDF로 저장"을 고르면 PDF 파일로 저장됩니다.'
      : '인쇄 창에서 대상을 "PDF로 저장"으로 고르면 PDF 파일로 저장됩니다.' }),
    h('p', { text: `프린터 고르기, 양면, 용지 칸은 ${inApp() ? '' : '브라우저의 '}인쇄 창에서 정합니다. 매수와 한 부씩은 여기서 쪽을 되풀이해 만들기 때문에 인쇄 창의 매수는 1로 두세요.` }));
  let dlg;
  const sync = () => {
    const q = id => dlg.querySelector(`#${id}`);
    q('pr-pages').disabled = q('pr-range').value !== 'pages';
    if (!pdf) q('pr-collate').disabled = Number(q('pr-copies').value) <= 1;
  };
  dlg = openDialog(editor, {
    id: 'print-dialog', title: pdf ? 'PDF로 저장' : '인쇄', okLabel: pdf ? '다음' : '인쇄', extra: note,
    rows: [
      row(pdf ? '쪽 범위' : '인쇄 범위', select('pr-range', ranges, ranges.some(r => r[0] === cur.range) ? cur.range : 'all')),
      row('쪽 (예: 1-3,5)', h('input', { id: 'pr-pages', type: 'text', value: cur.pages || '', placeholder: '1-3,5', class: 'num', disabled: true })),
      ...(pdf ? [] : [row('매수', number('pr-copies', cur.copies, { min: 1, max: MAX_COPIES })),
        row('한 부씩 인쇄', checkbox('pr-collate', cur.collate))]),
      row('모아 찍기', select('pr-nup', NUPS.map(n => [String(n), n === 1 ? '하지 않음' : `한 장에 ${n}쪽`]), String(cur.nup))),
      row('쪽 순서', select('pr-order', [['forward', '쪽 번호 순서'], ['reverse', '역순']], cur.reverse ? 'reverse' : 'forward')),
      row(pdf ? '워터마크 넣기' : '워터마크 인쇄', checkbox('pr-watermark', cur.watermark, !facts.background)),
      row(pdf ? '메모 넣기' : '메모 인쇄', checkbox('pr-memos', cur.memos && facts.memos > 0, !facts.memos)),
      row('머리말·꼬리말 숨기기', checkbox('pr-hide', cur.hideFurniture)),
    ],
    onApply: d => {
      const q = id => d.querySelector(`#${id}`);
      const options = {
        range: q('pr-range').value, pages: q('pr-pages').value,
        copies: pdf ? 1 : Number(q('pr-copies').value), collate: pdf ? true : q('pr-collate').checked,
        nup: Number(q('pr-nup').value), reverse: q('pr-order').value === 'reverse',
        watermark: !facts.background || q('pr-watermark').checked, memos: q('pr-memos').checked, hideFurniture: q('pr-hide').checked,
      };
      const plan = planPrint(editor, options);
      if (plan.error) return plan.error;
      remember(pdf ? { ...options, copies: cur.copies, collate: cur.collate } : options);
      setTimeout(() => onPrint(options), 0);
      return null;
    },
  });
  dlg.querySelector('#pr-range').addEventListener('change', sync);
  dlg.querySelector('#pr-copies')?.addEventListener('input', sync);
  sync();
  return dlg;
}
