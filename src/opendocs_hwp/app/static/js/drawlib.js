// 그리기마당 (입력 > 그리기마당…): a gallery of ready-made shapes and line-art (shapelib.js) that goes into the document at the
// caret as an ordinary, editable shape (one shape or a group), and the user's own gallery (사용자 그리기마당) kept in
// localStorage as JSON of the shape model. A gallery shape is inserted with the new-control protocol of objects.js
// (tmp item, saved by the server like any shape drawn with the shape tools).

import * as M from './model.js';
import { h } from './dlgkit.js';
import { newOid } from './objects.js';
import { arcPoints, curvePath } from './draw3render.js';
import { CATEGORIES, ITEMS, buildShape, checkUserEntry, checkUserShape, parseUserGallery, stripIds, USER_LIMIT } from './shapelib.js';

const MM = 7200 / 25.4;
const STORE = 'opendocs.drawlib.user';
const USER = '__user__';
const DEFAULT_MM = 30;

// ------------------------------------------------------------ user gallery --

export function loadUserGallery() {
  try { return parseUserGallery(localStorage.getItem(STORE) || '[]'); } catch (err) { return []; }
}

function saveUserGallery(list) {
  try {
    localStorage.setItem(STORE, JSON.stringify(list));
    return true;
  } catch (err) {
    return false;
  }
}

const newId = () => Math.random().toString(36).slice(2, 10);

// ---------------------------------------------------------------- previews --

const r1 = v => Math.round(v * 10) / 10;
const attrs = sh => {
  const fill = sh.fill ? `fill="${sh.fill.color}"` : 'fill="none"';
  const stroke = sh.line ? `stroke="${sh.line.color}" stroke-width="${r1(Math.max(1, sh.line.width / 33) * 0.9)}" vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round"` : 'stroke="none"';
  return `${fill} ${stroke}`;
};

// A shape model (own coordinates, matrix `m` into the parent) as SVG elements.
function shapeSvg(sh) {
  const m = sh.m || [1, 0, 0, 0, 1, 0];
  const tf = `transform="matrix(${m[0]} ${m[3]} ${m[1]} ${m[4]} ${m[2]} ${m[5]})"`;
  const [bw, bh] = sh.orig || [0, 0];
  const poly = pts => pts.map(p => `${p[0]},${p[1]}`).join(' ');
  let body = '';
  switch (sh.type) {
    case 'container': body = (sh.children || []).map(shapeSvg).join(''); break;
    case 'polygon': body = `<polygon points="${poly(sh.points)}" ${attrs(sh)}/>`; break;
    case 'rect': body = `<rect x="0" y="0" width="${bw}" height="${bh}" rx="${r1(Math.min(bw, bh) * (sh.radius || 0) / 100)}" ${attrs(sh)}/>`; break;
    case 'ellipse': body = `<ellipse cx="${bw / 2}" cy="${bh / 2}" rx="${bw / 2}" ry="${bh / 2}" ${attrs(sh)}/>`; break;
    case 'line': body = `<line x1="${sh.points[0][0]}" y1="${sh.points[0][1]}" x2="${sh.points[1][0]}" y2="${sh.points[1][1]}" ${attrs(sh)}/>`; break;
    case 'curve': body = `<path d="${curvePath(sh.points, sh.segs)}" ${attrs(sh)}/>`; break;
    case 'arc': {
      let d = `M${arcPoints(sh).map(p => `${r1(p[0])} ${r1(p[1])}`).join('L')}`;
      if (sh.arcType === 'PIE') d += `L${sh.arc[0]} ${sh.arc[1]}Z`;
      else if (sh.arcType === 'CHORD') d += 'Z';
      body = `<path d="${d}" ${attrs(sh)}/>`;
      break;
    }
    default: break;
  }
  return `<g ${tf}>${body}</g>`;
}

// A thumbnail of a built shape ({shape, width, height}).
export function previewSvg(built) {
  const pad = Math.max(built.width, built.height) * 0.04;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${-pad} ${-pad} ${built.width + 2 * pad} ${built.height + 2 * pad}" preserveAspectRatio="xMidYMid meet" aria-hidden="true">${shapeSvg(built.shape)}</svg>`;
}

// -------------------------------------------------------- inserting (editor) --

// A shape model with a new object id on every shape; the matrix of a plain shape is honoured by the server (the gallery's
// width may have scaled it, see scaledUser). Children of a group have no such flag (their matrix always counts).
function withOids(sh, top = true) {
  const out = { ...sh, oid: newOid() };
  if (top && !['container', 'arc', 'curve'].includes(sh.type)) out.honorMatrix = true;
  if (sh.children) out.children = sh.children.map(c => withOids(c, false));
  return out;
}

const methods = {
  // Put a gallery shape `{shape, width, height, text}` into the text at the caret, selected. `inline`: treated as a
  // character (글자처럼 취급), else floating in front of the text, a little below and right of the caret's line.
  // A rectangle of the gallery that holds text (a 글상자) gets its text list and the caret goes into it.
  insertGalleryShape(entry, { inline = true } = {}) {
    if (this.readOnly) return null;
    const err = checkUserShape(entry.shape);
    if (err) {
      this.toast?.(err, 'error');
      return null;
    }
    // a selected object is kept: the new shape goes after it (a text selection is replaced, as when typing)
    const obj = this.selectedObject?.();
    const { doc, pos } = obj ? { doc: this.doc, pos: { list: obj.list, para: obj.para, off: obj.off + 1 } } : this.withoutSelection();
    const info = M.indexOf(doc).lists.get(pos.list);
    if (!info) {
      this.toast?.('여기에는 도형을 넣을 수 없습니다.', 'error');
      return null;
    }
    const at = { list: pos.list, para: pos.para, off: M.canonical(M.paraAt(doc, pos), pos.off) };
    const tmp = M.newTmp();
    const cs = this.typingShape(doc, at);
    const shape = withOids(entry.shape, !!entry.user);
    const item = {
      tmp, c: `~${tmp}`, cs, kind: 'shape', inline, width: entry.width, height: entry.height, zOrder: this.nextZ(doc), outMargin: [0, 0, 0, 0], oid: newOid(),
      pos: { vertRelTo: 'PARA', vertAlign: 'TOP', horzRelTo: 'COLUMN', horzAlign: 'LEFT', vertOffset: 0, horzOffset: 0, flowWithText: true,
        allowOverlap: false, textWrap: inline ? 'TOP_AND_BOTTOM' : 'IN_FRONT_OF_TEXT', textFlow: 'BOTH_SIDES' },
      shape,
    };
    if (entry.text && shape.type === 'rect') {
      const st = (doc.styles || [])[0];
      const okShape = id => doc.charShapes[id] && !doc.charShapes[id].gap;
      const base = M.paraAt(doc, at);
      const like = {
        ps: st && doc.paraShapes[st.paraShape] && !doc.paraShapes[st.paraShape].gap ? st.paraShape : base.ps,
        st: st ? st.id : base.st,
        ecs: st && okShape(st.charShape) ? st.charShape : cs,
      };
      shape.text = { list: 0, margin: [283, 283, 283, 283] };
      item.lists = [{ tmp: M.newTmp(), vAlign: 'CENTER',
        paragraphs: [{ ps: like.ps, st: like.st, pageBreak: false, columnBreak: false, ecs: like.ecs, items: [], tmp: M.newTmp() }] }];
    }
    const r = M.insertChunks(doc, at, [[item]]);
    if (item.lists) {
      const caret = this.firstPos(`${item.c}:0`, r.doc);
      this.commit(r.doc, { anchor: caret, focus: caret });
    } else {
      this.commit(r.doc, { anchor: at, focus: { ...at, off: at.off + 1 } });
    }
    return item.c;
  },

  // The selected shape (one object that is a drawing shape or a group) as an entry for the user gallery, or an error text.
  galleryEntryOfSelection(name) {
    const sel = this.selectedObject?.();
    if (!sel || sel.item.kind !== 'shape') return { error: '그리기마당에 저장할 도형이나 묶음을 먼저 고르세요.' };
    const it = sel.item;
    if ((it.lists || []).length || it.shape?.text) return { error: '글이 든 도형은 그리기마당에 저장하지 않습니다.' };
    const shape = stripIds(it.shape);
    const entry = { id: newId(), name: String(name || '').trim().slice(0, 40), width: Math.round(it.width), height: Math.round(it.height), shape };
    if (!entry.name) entry.name = '내 도형';
    const err = checkUserEntry(entry);
    return err ? { error: err } : { entry };
  },
};

export function installDrawlib(Editor) {
  Object.assign(Editor.prototype, methods);
}

// ---------------------------------------------------------------- commands --

export function defineDrawlibCommands(registry, app) {
  const { toast } = app;
  const icon = '<path d="M4 15l4-9 3 6 2-3 3 6z M13 4h3v3h-3z"/>';
  registry.define([
    { id: 'insert.drawlib', label: '그리기마당', menuLabel: '그리기마당…', noRibbon: true, keepFocus: true, icon,
      tip: '그리기마당: 기본 도형, 순서도, 수학 기호, 블록 화살표, 클립아트를 캐럿 자리에 넣는다',
      run: ({ editor }) => editor.drawlibUi?.open(), enabled: ctx => !ctx.editor.readOnly },
    { id: 'insert.drawlib.save', label: '그리기마당에 저장', menuLabel: '그리기마당에 저장…', noRibbon: true, keepFocus: true, icon,
      tip: '그리기마당에 저장: 고른 도형이나 묶음을 내 그리기마당에 둔다',
      run: ({ editor }) => editor.drawlibUi?.saveSelection(),
      enabled: ctx => !!ctx.editor.selectedObject?.() && ctx.editor.selectedObject().item.kind === 'shape' },
  ]);
  void toast;
}

// ---------------------------------------------------------------------- UI --

export function setupDrawlibUi({ editor, toast }) {
  let category = CATEGORIES[0][0];
  let selected = null; // {kind: 'item' | 'user', id}
  const widthOf = mm => Math.max(1, Math.round(mm * MM));

  function builtFor(sel, mm) {
    if (!sel) return null;
    if (sel.kind === 'item') {
      const item = ITEMS.find(i => i.id === sel.id);
      return item ? { ...buildShape(item, widthOf(mm)), name: item.name } : null;
    }
    const u = loadUserGallery().find(e => e.id === sel.id);
    if (!u) return null;
    const k = widthOf(mm) / Math.max(u.width, 1);
    return { ...scaledUser(u, k), name: u.name };
  }

  // A user entry at a different size: its matrix is scaled like the object dialog does (the geometry is untouched).
  function scaledUser(u, k) {
    const m = u.shape.m || [1, 0, 0, 0, 1, 0];
    const shape = { ...u.shape, m: [m[0] * k, m[1] * k, m[2] * k, m[3] * k, m[4] * k, m[5] * k] };
    return { shape, width: Math.max(1, Math.round(u.width * k)), height: Math.max(0, Math.round(u.height * k)), text: false, user: true };
  }

  function open() {
    document.getElementById('dl-dialog')?.remove();
    const dlg = h('dialog', { id: 'dl-dialog', class: 'fmt-dialog' });
    const cats = h('ul', { class: 'dl-cats', id: 'dl-cats', role: 'listbox', 'aria-label': '분류' });
    const grid = h('div', { class: 'dl-grid', id: 'dl-grid' });
    const info = h('div', { class: 'dl-info', id: 'dl-info' });
    const inline = h('input', { type: 'checkbox', id: 'dl-inline', checked: true });
    const width = h('input', { type: 'number', id: 'dl-width', class: 'num', min: '3', max: '400', step: '1', value: String(DEFAULT_MM) });
    const make = h('button', { type: 'button', id: 'dl-insert', class: 'primary', text: '넣기', disabled: true });
    const del = h('button', { type: 'button', id: 'dl-delete', text: '지우기', disabled: true });
    const save = h('button', { type: 'button', id: 'dl-save', text: '고른 도형 저장…' });
    const close = h('button', { type: 'button', id: 'dl-close', text: '닫기' });
    const error = h('div', { class: 'dlg-error', id: 'dl-error', role: 'alert' });
    dlg.append(h('form', { method: 'dialog' }, h('h2', { text: '그리기마당' }),
      h('div', { class: 'dl-body' }, cats, grid), info,
      h('div', { class: 'dl-foot' }, h('label', {}, inline, ' 글자처럼 취급'), h('label', {}, '너비 ', width, ' mm'), h('span', { class: 'grow' }), del, save),
      error, h('div', { class: 'buttons' }, close, make)));
    document.body.append(dlg);

    const catList = [...CATEGORIES, [USER, '내 그리기마당']];
    const select = sel => {
      selected = sel;
      for (const el of grid.children) el.setAttribute('aria-selected', String(!!sel && el.dataset.key === `${sel.kind}:${sel.id}`));
      make.disabled = !sel;
      del.disabled = !sel || sel.kind !== 'user';
      const b = builtFor(sel, Number(width.value) || DEFAULT_MM);
      info.textContent = b ? `${b.name}${b.text ? ' (글을 넣을 수 있습니다)' : ''}` : '';
    };
    const card = (key, sel, name, svg) => {
      const el = h('button', { type: 'button', class: 'dl-card', 'data-key': key, 'data-id': sel.id, 'aria-selected': 'false', title: name });
      el.innerHTML = `<span class="dl-thumb">${svg}</span>`;
      el.append(h('span', { class: 'dl-name', text: name }));
      el.addEventListener('click', () => select(sel));
      el.addEventListener('dblclick', () => { select(sel); make.click(); });
      return el;
    };
    const show = () => {
      error.textContent = '';
      for (const li of cats.children) li.setAttribute('aria-selected', String(li.dataset.cat === category));
      grid.textContent = '';
      if (category === USER) {
        const list = loadUserGallery();
        if (!list.length) grid.append(h('div', { class: 'dl-empty', text: '저장한 도형이 없습니다. 문서에서 도형이나 묶음을 고른 뒤 "고른 도형 저장…"을 누르세요.' }));
        for (const u of list) grid.append(card(`user:${u.id}`, { kind: 'user', id: u.id }, u.name, previewSvg({ shape: u.shape, width: u.width, height: u.height })));
      } else {
        for (const item of ITEMS.filter(i => i.cat === category)) {
          grid.append(card(`item:${item.id}`, { kind: 'item', id: item.id }, item.name, previewSvg(buildShape(item, 10000))));
        }
      }
      select(selected && [...grid.children].some(el => el.dataset.key === `${selected.kind}:${selected.id}`) ? selected : null);
    };
    for (const [id, label] of catList) {
      const li = h('li', { role: 'option', 'data-cat': id, tabindex: '0', text: label });
      li.addEventListener('click', () => { category = id; show(); });
      cats.append(li);
    }
    width.addEventListener('input', () => select(selected));
    make.addEventListener('click', () => {
      const mm = Number(width.value);
      if (!(mm >= 3 && mm <= 400)) { error.textContent = '너비는 3mm에서 400mm 사이로 쓰세요.'; return; }
      const b = builtFor(selected, mm);
      if (!b) return;
      dlg.close();
      const ok = editor.insertGalleryShape(b, { inline: inline.checked });
      if (ok) toast(`"${b.name}"을(를) 넣었습니다.`);
    });
    del.addEventListener('click', () => {
      if (selected?.kind !== 'user' || !confirm('내 그리기마당에서 이 도형을 지울까요?')) return;
      saveUserGallery(loadUserGallery().filter(e => e.id !== selected.id));
      selected = null;
      show();
    });
    save.addEventListener('click', () => {
      const msg = saveSelection(true);
      if (msg) error.textContent = msg;
      else { category = USER; show(); }
    });
    close.addEventListener('click', () => dlg.close());
    const retire = () => { dlg.remove(); editor.focus(); };
    dlg.addEventListener('close', retire);
    const closeNow = dlg.close.bind(dlg);
    dlg.close = (...a) => { closeNow(...a); retire(); };
    show();
    dlg.showModal();
    return dlg;
  }

  // Save the selected shape or group under a name. Returns an error text (in `quiet` mode, which only reports it) or null.
  function saveSelection(quiet = false, name = null) {
    const answer = name ?? prompt('내 그리기마당에 저장할 이름', '내 도형');
    if (answer === null) return quiet ? '취소했습니다.' : null;
    const got = editor.galleryEntryOfSelection(answer);
    const fail = text => { if (!quiet) toast(text, 'error'); return text; };
    if (got.error) return fail(got.error);
    const list = loadUserGallery();
    if (list.length >= USER_LIMIT) return fail(`내 그리기마당에는 ${USER_LIMIT}개까지 둘 수 있습니다. 먼저 지우세요.`);
    list.push(got.entry);
    if (!saveUserGallery(list)) return fail('이 브라우저에 저장하지 못했습니다(저장 공간이 없거나 막혀 있습니다).');
    toast(`"${got.entry.name}"을(를) 내 그리기마당에 저장했습니다.`);
    return null;
  }

  const ui = { open, saveSelection: (name) => saveSelection(false, name), load: loadUserGallery };
  editor.drawlibUi = ui;
  return ui;
}
