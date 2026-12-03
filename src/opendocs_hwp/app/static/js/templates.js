// 문서마당: a gallery of templates to start a new document from (파일 > 새 문서 > 문서마당…) and the user's own templates
// (내 문서마당: 파일 > 새 문서 > 현재 문서를 문서마당에 저장…). The built-in templates are made by the server
// (app/templates.py); the thumbnails are the first page of each template, laid out and drawn here with the editor's own
// layout and renderer (no second layout code). A template opens as a new, unsaved document (a name with the template's
// name, no path); the 누름틀 of the template are the blanks. The user's templates are files in a per-user folder of the
// server (never in the repository); this module only names them by the id the server gives.

import { renderPage } from './render.js';
import { makeEnv, layoutDocument } from './layout.js';
import * as M from './model.js';
import { h } from './dlgkit.js';

const MINE = '__mine__';
const ALL = '__all__';
const thumbs = new Map(); // "b:id" / "u:id" -> svg markup | null (a template that cannot be drawn)

// The first page of a model as an SVG string.
export function pageThumbnail(model, prefix) {
  M.stampLines(model);
  const binUrl = () => '';
  const env = makeEnv(model, { binUrl });
  const layout = layoutDocument(model, env, null);
  const page = layout.pages[0];
  if (!page) return null;
  const body = renderPage(page, env, { binUrl }).replace(/\bp(\d+_g\d+)\b/g, `${prefix}$1`);
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${page.width} ${page.height}" preserveAspectRatio="xMidYMid meet">${body}</svg>`;
}

const reqOf = (card, format) => (card.user ? { user: card.id } : { template: card.id, format });

export async function openTemplateGallery(app) {
  const { call, toast, editor } = app;
  document.getElementById('tpl-dialog')?.remove();
  let data;
  try { data = await call('GET', '/api/templates'); } catch (err) { toast(err.message, 'error'); return null; }
  const cards = [
    ...data.builtin.map(t => ({ ...t, user: false })),
    ...data.user.map(t => ({ id: t.id, category: MINE, name: t.name, desc: `${t.format === 'hwp' ? 'HWP 5.0' : 'HWPX'} 문서`, user: true, format: t.format })),
  ];
  const dlg = h('dialog', { id: 'tpl-dialog', class: 'fmt-dialog' });
  const cats = h('ul', { class: 'tpl-cats', id: 'tpl-cats', role: 'listbox', 'aria-label': '분류' });
  const grid = h('div', { class: 'tpl-grid', id: 'tpl-grid' });
  const info = h('div', { class: 'tpl-info', id: 'tpl-info' });
  const format = h('select', { id: 'tpl-format', title: '새 문서의 파일 형식' },
    h('option', { value: 'hwpx', text: 'HWPX 형식' }), h('option', { value: 'hwp', text: 'HWP 5.0 형식' }));
  const make = h('button', { type: 'button', id: 'tpl-make', class: 'primary', text: '만들기', disabled: true });
  const del = h('button', { type: 'button', id: 'tpl-delete', text: '삭제', disabled: true });
  const close = h('button', { type: 'button', id: 'tpl-close', text: '닫기' });
  dlg.append(h('form', { method: 'dialog' }, h('h2', { text: '문서마당' }),
    h('div', { class: 'tpl-body' }, cats, grid), info,
    h('div', { class: 'tpl-foot' }, h('span', { text: '새 문서의 형식' }), format, h('span', { class: 'grow' }), del, close, make)));
  document.body.append(dlg);

  let category = ALL;
  let selected = null;
  let token = 0; // a newer drawing pass cancels the older one
  const labelOf = c => (c === ALL ? '전체' : c === MINE ? '내 문서마당' : c);
  const categories = [ALL, ...data.categories, MINE];

  function select(card) {
    selected = card;
    for (const el of grid.children) el.setAttribute('aria-selected', String(el.dataset.key === `${card?.user ? 'u' : 'b'}:${card?.id}`));
    make.disabled = !card;
    del.disabled = !card || !card.user;
    format.disabled = !!card?.user;
    if (card?.user) format.value = card.format;
    info.textContent = card ? `${card.name}: ${card.desc}` : '';
  }

  async function draw(card, thumb, mine) {
    const key = `${card.user ? 'u' : 'b'}:${card.id}`;
    if (!thumbs.has(key)) {
      try {
        const { model } = await call('POST', '/api/templates/model', card.user ? { user: card.id } : { template: card.id });
        thumbs.set(key, pageThumbnail(model, `tp${thumbs.size}_`));
      } catch (err) { thumbs.set(key, null); }
    }
    if (mine !== token) return;
    const svg = thumbs.get(key);
    thumb.innerHTML = svg || '<span class="tpl-desc">미리 볼 수 없습니다</span>';
    thumb.dataset.ready = svg ? '1' : '0';
  }

  function show() {
    token += 1;
    const mine = token;
    for (const li of cats.children) li.setAttribute('aria-selected', String(li.dataset.cat === category));
    grid.textContent = '';
    const list = cards.filter(c => category === ALL || c.category === category);
    if (!list.length) {
      grid.append(h('div', { class: 'tpl-empty', text: category === MINE ? '저장한 문서가 없습니다. 파일 > 새 문서 > 현재 문서를 문서마당에 저장…으로 만드세요.' : '문서가 없습니다.' }));
    }
    const jobs = [];
    for (const card of list) {
      const thumb = h('div', { class: 'tpl-thumb' });
      const el = h('button', { type: 'button', class: 'tpl-card', 'data-key': `${card.user ? 'u' : 'b'}:${card.id}`, 'data-id': card.id, 'data-user': card.user ? '1' : '0',
        'aria-selected': 'false', title: card.desc }, thumb, h('div', { class: 'tpl-name', text: card.name }), h('div', { class: 'tpl-desc', text: card.desc }));
      el.addEventListener('click', () => select(card));
      el.addEventListener('dblclick', () => create(card));
      grid.append(el);
      jobs.push(() => draw(card, thumb, mine));
    }
    if (!list.includes(selected)) select(null); else select(selected);
    (async () => { for (const job of jobs) { if (mine !== token) return; await job(); } })();
  }

  function create(card) {
    if (!card) return;
    const request = reqOf(card, format.value);
    dlg.close();
    app.newFromTemplate(request);
  }

  for (const c of categories) {
    const li = h('li', { role: 'option', 'data-cat': c, tabindex: '0', text: labelOf(c) });
    li.addEventListener('click', () => { category = c; show(); });
    cats.append(li);
  }
  make.addEventListener('click', () => create(selected));
  del.addEventListener('click', async () => {
    if (!selected?.user || !confirm(`내 문서마당에서 "${selected.name}"을(를) 지울까요?`)) return;
    try {
      await call('POST', '/api/templates/delete', { user: selected.id });
      thumbs.delete(`u:${selected.id}`);
      cards.splice(cards.indexOf(selected), 1);
      selected = null;
      show();
      toast('내 문서마당에서 지웠습니다.');
    } catch (err) { toast(err.message, 'error'); }
  });
  close.addEventListener('click', () => dlg.close());
  const retire = () => { token += 1; dlg.remove(); editor.focus(); };
  dlg.addEventListener('close', retire);
  const closeNow = dlg.close.bind(dlg);
  dlg.close = (...a) => { closeNow(...a); retire(); };
  show();
  dlg.showModal();
  return dlg;
}

// 현재 문서를 문서마당에 저장: asks for a name, the server stores the document as it would save it.
export function saveAsTemplate(app) {
  const { call, toast, editor, info } = app;
  const docInfo = info();
  if (!docInfo) return null;
  document.getElementById('tpl-save-dialog')?.remove();
  const stem = (docInfo.name || '새 문서').replace(/\.(hwpx?|HWPX?)$/, '');
  const dlg = h('dialog', { id: 'tpl-save-dialog', class: 'fmt-dialog' });
  const name = h('input', { id: 'tpl-save-name', type: 'text', value: stem.slice(0, 60), maxlength: '60', class: 'wide' });
  const error = h('div', { class: 'dlg-error', id: 'tpl-save-error', role: 'alert' });
  dlg.append(h('form', { method: 'dialog' }, h('h2', { text: '현재 문서를 문서마당에 저장' }),
    h('div', { class: 'grid' }, h('label', { class: 'row' }, h('span', { class: 'lbl', text: '이름' }), name)),
    h('p', { class: 'info', text: '이 컴퓨터의 내 문서마당 폴더에 저장합니다. 문서 파일은 바뀌지 않습니다.' }), error,
    h('div', { class: 'buttons' }, h('button', { type: 'button', id: 'tpl-save-cancel', text: '취소' }),
      h('button', { type: 'submit', id: 'tpl-save-ok', class: 'primary', text: '저장' }))));
  document.body.append(dlg);
  const retire = () => { dlg.remove(); editor.focus(); };
  dlg.addEventListener('close', retire);
  const closeNow = dlg.close.bind(dlg);
  dlg.close = (...a) => { closeNow(...a); retire(); };
  dlg.querySelector('#tpl-save-cancel').addEventListener('click', () => dlg.close());
  let busy = false;
  dlg.querySelector('form').addEventListener('submit', async e => {
    e.preventDefault();
    if (busy) return;
    busy = true;
    try {
      const body = { model: editor.serialize(), name: name.value.trim() };
      try {
        await call('POST', `/api/doc/${docInfo.id}/template`, body);
      } catch (err) {
        if (!/같은 이름/.test(err.message) || !confirm(`"${body.name}"이(가) 이미 있습니다. 바꿀까요?`)) throw err;
        await call('POST', `/api/doc/${docInfo.id}/template`, { ...body, replace: true });
      }
      thumbs.clear();
      dlg.close();
      toast(`내 문서마당에 "${body.name}"을(를) 저장했습니다.`);
    } catch (err) {
      error.textContent = err.message;
    } finally {
      busy = false;
    }
  });
  dlg.showModal();
  name.focus();
  name.select();
  return dlg;
}
