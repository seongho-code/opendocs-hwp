// 보안 > 개인 정보 보호: find personal information in the whole document (body, tables, text boxes, headers/footers, notes),
// list it masked with its place, and replace it with a mask character in one undoable edit; and 보안 문서로 저장, which sets
// the HWP 5.0 FileHeader bit 13 (개인 정보 보안 문서). The patterns are in privacylib.js. The masking is irreversible: the
// original is not kept anywhere (한글 keeps an encrypted copy in a way the public spec does not describe), see
// docs/editor-notes.md "보안: 개인 정보 보호와 문서 이력".

import * as M from './model.js';
import { h } from './dlgkit.js';
import { KINDS, KIND_LABEL, DEFAULT_ON, MAX_CUSTOM, scanText, maskText, checkMask, compileCustom, cleanCustom } from './privacylib.js';

const ICON = '<path d="M10 3l6 2v5c0 4-3 6-6 7-3-1-6-3-6-7V5z M7 10h6 M7 12.5h4"/>';
const STORE = 'opendocs-privacy';
const CTRL = '￼';
const ZONE_LABEL = { header: '머리말', footer: '꼬리말', footnote: '각주', endnote: '미주', master: '바탕쪽' };
const CTRL_LABEL = { table: '표', shape: '도형', textbox: '글상자', picture: '그림', comment: '숨은 설명', memo: '메모' };

export function privacyNotice(p) {
  if (!p || (!p.flag && !p.fields)) return '';
  return `${p.flag ? '개인 정보 보안 문서로 표시된 문서입니다(파일 머리의 비트 13). ' : ''}${p.fields ? `개인 정보 보호 필드(%cpr) ${p.fields}개가 들어 있습니다. ` : ''}` +
    '한글이 숨겨 둔 원본은 풀 수 없고, 필드와 표시는 저장해도 그대로 둡니다.';
}

export function definePrivacyCommands(registry, app) {
  void app;
  registry.define([
    { id: 'security.privacy', label: '개인 정보 보호', menuLabel: '개인 정보 보호…', noRibbon: true, icon: ICON,
      tip: '주민등록번호·전화·계좌 같은 개인 정보를 찾아 가립니다', run: ({ editor }) => editor.privacyUi?.open(), enabled: ctx => !ctx.editor.previewing, keepFocus: true },
    { id: 'security.privacy.save', label: '보안 문서로 저장', menuLabel: '개인 정보 보안 문서로 저장…', noRibbon: true, icon: ICON,
      tip: '.hwp 파일의 머리에 개인 정보 보안 문서 표시(비트 13)를 쓰고 저장합니다', run: ({ editor }) => editor.privacyUi?.openSave(),
      enabled: ctx => !ctx.editor.readOnly && !ctx.editor.previewing, keepFocus: true },
  ]);
}

const loadPrefs = () => {
  try { return JSON.parse(localStorage.getItem(STORE) || '{}') || {}; } catch (err) { return {}; }
};
const savePrefs = prefs => {
  try { localStorage.setItem(STORE, JSON.stringify(prefs)); } catch (err) { /* storage may be unavailable */ }
};

// Every item of the document: [{list, para, a, b, kind, name?, text}] in document order.
export function scanDocument(doc, opts) {
  const out = [];
  for (const { id, paragraphs } of M.indexOf(doc).lists.values()) {
    paragraphs.forEach((p, para) => {
      let text = '';
      for (const it of p.items) text += 't' in it ? it.t : CTRL;
      if (!text || text === CTRL) return;
      for (const f of scanText(text, opts)) {
        if (f.text.includes(CTRL)) continue;
        out.push({ ...f, list: id, para });
        if (out.length >= 5000) return;
      }
    });
  }
  return out;
}

// Where a list is: "2구역 5문단 · 표 3문단", "1구역 1문단 · 머리말 1문단" ...
export function describePlace(doc, list, para) {
  const idx = M.indexOf(doc);
  const chain = [];
  let info = idx.lists.get(list);
  let topPara = para;
  while (info && info.parent) {
    const parentList = idx.lists.get(info.parent.list);
    const it = parentList?.paragraphs[info.parent.para]?.items[info.parent.item];
    chain.unshift(ZONE_LABEL[it?.kind] || CTRL_LABEL[it?.kind] || '개체');
    topPara = info.parent.para;
    info = parentList;
  }
  const where = info?.master ? `${info.sec + 1}구역 바탕쪽` : `${(info?.sec ?? 0) + 1}구역`;
  return `${where} ${topPara + 1}문단${chain.length ? ` · ${chain.join(' › ')} ${para + 1}문단` : ''}`;
}

// A new document with every item of `items` ([{list, para, a, b, text}] of one scan) replaced by its masked text.
export function maskItems(doc, items, mask) {
  const byList = new Map();
  for (const m of items) {
    if (!byList.has(m.list)) byList.set(m.list, []);
    byList.get(m.list).push(m);
  }
  let out = doc;
  for (const [list, ms] of byList) {
    const paras = M.paragraphsOf(out, list).slice();
    for (const m of ms.slice().sort((x, y) => y.para - x.para || y.a - x.a)) {
      const p = paras[m.para];
      paras[m.para] = M.replaceInPara(p, m.a, m.b, [{ t: maskText(m.text, mask), cs: M.shapeAt(p, m.a + 1) }]);
    }
    out = M.withList(out, list, paras);
  }
  return out;
}

export function setupPrivacyUi({ editor, toast, call, getInfo, save }) {
  const prefs = { kinds: { ...DEFAULT_ON }, checkDigit: false, anyDate: false, char: '*', keep: 0, custom: [], ...loadPrefs() };
  prefs.kinds = { ...DEFAULT_ON, ...(prefs.kinds || {}) };
  prefs.custom = cleanCustom(prefs.custom);
  let results = null; // {doc, items}

  function open() {
    document.getElementById('privacy-dialog')?.remove();
    const dlg = h('dialog', { id: 'privacy-dialog', class: 'fmt-dialog marks-dialog wide privacy-dialog' });
    dlg.style.cssText = 'position:fixed;right:16px;top:96px;left:auto;margin:0;max-height:80vh;overflow:auto;';
    const err = h('div', { class: 'dlg-error', role: 'alert', id: 'pv-error' });
    const status = h('div', { class: 'cm-info', id: 'pv-status', text: '찾을 종류를 고르고 [찾기]를 누르세요.' });
    const list = h('ul', { class: 'pv-results', id: 'pv-results' });
    list.style.cssText = 'max-height:240px;overflow:auto;padding:0;margin:6px 0;list-style:none;';
    const boxes = {};
    const kinds = h('div', { class: 'pv-kinds', id: 'pv-kinds' });
    kinds.style.cssText = 'display:flex;flex-wrap:wrap;gap:2px 12px;';
    for (const k of KINDS) {
      const cb = h('input', { type: 'checkbox', id: `pv-kind-${k.id}` });
      cb.checked = !!prefs.kinds[k.id];
      cb.addEventListener('change', () => { prefs.kinds[k.id] = cb.checked; savePrefs(prefs); });
      boxes[k.id] = cb;
      kinds.append(h('label', {}, cb, ` ${k.label}`));
    }
    const check = h('input', { type: 'checkbox', id: 'pv-check' });
    check.checked = !!prefs.checkDigit;
    const anyDate = h('input', { type: 'checkbox', id: 'pv-anydate' });
    anyDate.checked = !!prefs.anyDate;
    const maskChar = h('input', { id: 'pv-char', type: 'text', maxlength: '2', size: '2', value: prefs.char });
    const keep = h('input', { id: 'pv-keep', type: 'number', min: '0', max: '20', value: String(prefs.keep), class: 'num' });
    // custom patterns
    const custom = h('ul', { id: 'pv-custom', class: 'pv-custom' });
    custom.style.cssText = 'list-style:none;padding:0;margin:4px 0;';
    const cName = h('input', { id: 'pv-cname', type: 'text', maxlength: '30', placeholder: '이름', size: '8' });
    const cType = h('select', { id: 'pv-ctype' }, h('option', { value: 'literal', text: '글자 그대로' }), h('option', { value: 'regex', text: '정규식' }));
    const cPat = h('input', { id: 'pv-cpat', type: 'text', maxlength: '200', placeholder: '찾을 내용 또는 정규식', size: '20', spellcheck: 'false', autocomplete: 'off' });
    const cAdd = h('button', { type: 'button', id: 'pv-add', text: '추가' });
    const drawCustom = () => {
      custom.textContent = '';
      prefs.custom.forEach((c, k) => {
        const cb = h('input', { type: 'checkbox', class: 'pv-con' });
        cb.checked = c.on !== false;
        cb.addEventListener('change', () => { c.on = cb.checked; savePrefs(prefs); });
        const del = h('button', { type: 'button', class: 'pv-cdel', text: '지우기' });
        del.addEventListener('click', () => { prefs.custom.splice(k, 1); savePrefs(prefs); drawCustom(); });
        custom.append(h('li', {}, h('label', {}, cb, ` ${c.name || c.pattern} `), h('code', { text: `${c.type === 'regex' ? '/' : '"'}${c.pattern}${c.type === 'regex' ? '/' : '"'}` }), ' ', del));
      });
    };
    drawCustom();
    cAdd.addEventListener('click', () => {
      err.textContent = '';
      if (prefs.custom.length >= MAX_CUSTOM) { err.textContent = `내 패턴은 ${MAX_CUSTOM}개까지입니다.`; return; }
      const c = { name: cName.value.trim(), type: cType.value, pattern: cPat.value, on: true };
      const bad = compileCustom(c).error;
      if (bad) { err.textContent = bad; return; }
      prefs.custom.push(c);
      savePrefs(prefs);
      cName.value = cPat.value = '';
      drawCustom();
    });

    const find = h('button', { type: 'button', id: 'pv-find', class: 'primary', text: '찾기' });
    const maskSel = h('button', { type: 'button', id: 'pv-mask-sel', text: '선택 항목 가리기', disabled: true });
    const maskAll = h('button', { type: 'button', id: 'pv-mask-all', text: '모두 가리기', disabled: true });
    const close = h('button', { type: 'button', id: 'pv-close', text: '닫기' });
    const note = h('div', { class: 'cm-info', id: 'pv-note', text: '가리면 되돌릴 수 없습니다(편집기의 되돌리기로만 되돌립니다). 원본은 파일 어디에도 남기지 않습니다.' });
    const current = () => {
      const r = checkMask(maskChar.value, keep.value);
      return r;
    };
    const options = () => ({ kinds: { ...prefs.kinds }, checkDigit: check.checked, anyDate: anyDate.checked, custom: prefs.custom });

    const maskedOf = item => {
      const m = checkMask(maskChar.value, keep.value);
      return maskText(item.text, m.error ? {} : m);
    };
    const select = item => {
      const p = M.paragraphsOf(editor.doc, item.list)[item.para];
      if (!p) return;
      editor.setSel({ list: item.list, para: item.para, off: item.a }, { list: item.list, para: item.para, off: item.b });
    };
    function draw() {
      list.textContent = '';
      const doc = results.doc;
      results.items.forEach((item, k) => {
        const cb = h('input', { type: 'checkbox', class: 'pv-pick', 'data-k': String(k) });
        cb.addEventListener('change', updateButtons);
        const label = item.kind === 'custom' ? `내 패턴(${item.name})` : KIND_LABEL[item.kind];
        const li = h('li', { class: 'pv-item', tabindex: '0', 'data-kind': item.kind, 'data-k': String(k) },
          cb, h('span', { class: 'pv-kind', text: ` ${label} ` }), h('code', { class: 'pv-text', text: maskedOf(item) }),
          h('span', { class: 'pv-where', text: ` ${describePlace(doc, item.list, item.para)}` }));
        li.style.cssText = 'padding:2px 4px;cursor:pointer;border-bottom:1px solid #8884;';
        li.addEventListener('click', e => { if (e.target !== cb) select(item); });
        li.addEventListener('keydown', e => { if (e.key === 'Enter') select(item); });
        list.append(li);
      });
      updateButtons();
    }
    function updateButtons() {
      const any = !!results && results.items.length > 0;
      maskAll.disabled = !any;
      maskSel.disabled = !any || ![...list.querySelectorAll('.pv-pick')].some(c => c.checked);
    }
    function run() {
      err.textContent = '';
      prefs.checkDigit = check.checked;
      prefs.anyDate = anyDate.checked;
      savePrefs(prefs);
      const items = scanDocument(editor.doc, options());
      results = { doc: editor.doc, items };
      const counts = {};
      for (const i of items) counts[i.kind === 'custom' ? '내 패턴' : KIND_LABEL[i.kind]] = (counts[i.kind === 'custom' ? '내 패턴' : KIND_LABEL[i.kind]] || 0) + 1;
      status.textContent = items.length ? `${items.length}건: ${Object.entries(counts).map(([k, n]) => `${k} ${n}`).join(', ')}` : '개인 정보로 보이는 것이 없습니다.';
      draw();
    }
    function apply(items) {
      err.textContent = '';
      const m = current();
      if (m.error) { err.textContent = m.error; return; }
      if (!results || results.doc !== editor.doc) { err.textContent = '문서가 바뀌었습니다. 다시 찾으세요.'; return; }
      if (!items.length) return;
      prefs.char = m.char;
      prefs.keep = m.keep;
      savePrefs(prefs);
      const doc = maskItems(editor.doc, items, m);
      const f = editor.sel.focus;
      const paras = M.paragraphsOf(doc, f.list);
      const para = Math.min(f.para, paras.length - 1);
      const pos = { list: f.list, para, off: Math.min(f.off, M.paraLen(paras[para])) };
      editor.commit(doc, { anchor: pos, focus: pos });
      toast(`${items.length}건을 가렸습니다.`);
      run();
    }
    find.addEventListener('click', run);
    maskAll.addEventListener('click', () => apply(results ? results.items : []));
    maskSel.addEventListener('click', () => apply(results ? [...list.querySelectorAll('.pv-pick')].filter(c => c.checked).map(c => results.items[Number(c.dataset.k)]) : []));
    close.addEventListener('click', () => dlg.close());
    dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
    dlg.addEventListener('keydown', e => { if (e.key === 'Escape') { e.preventDefault(); dlg.close(); } });
    const optRow = (...kids) => h('div', { class: 'row' }, ...kids);
    dlg.append(h('form', { method: 'dialog' }, h('h2', { text: '개인 정보 보호' }),
      h('div', { class: 'grid' },
        h('div', { class: 'lbl', text: '찾을 종류' }), kinds,
        optRow(h('label', {}, check, ' 주민등록번호는 검증 번호까지 확인'), h('label', {}, anyDate, ' 날짜는 모두 생년월일로 봄')),
        h('div', { class: 'lbl', text: '내 패턴 (이 브라우저에 저장)' }), custom, optRow(cName, cType, cPat, cAdd),
        optRow(h('label', {}, '가림 글자 ', maskChar), h('label', {}, ' 앞에서 남길 글자 수 ', keep)),
      ), h('div', { class: 'buttons' }, find), status, list, err, note,
      h('div', { class: 'buttons' }, maskSel, maskAll, close)));
    dlg.querySelector('form').addEventListener('submit', e => e.preventDefault());
    document.body.append(dlg);
    dlg.show();
    find.focus();
    editor.privacyDialog = { run, results: () => results };
    return dlg;
  }

  // 보안 문서로 저장
  function openSave() {
    document.getElementById('privacysave-dialog')?.remove();
    const info = getInfo();
    const p = info?.privacy || null;
    const on = h('input', { type: 'checkbox', id: 'pps-on' });
    on.checked = true;
    const err = h('div', { class: 'dlg-error', role: 'alert', id: 'pps-error' });
    const dlg = h('dialog', { id: 'privacysave-dialog', class: 'fmt-dialog marks-dialog' });
    const cancel = h('button', { type: 'button', id: 'pps-cancel', text: '취소' });
    const ok = h('button', { type: 'submit', id: 'pps-ok', class: 'primary', text: '저장' });
    dlg.append(h('form', { method: 'dialog' }, h('h2', { text: '개인 정보 보안 문서로 저장' }),
      h('div', { class: 'cm-info', id: 'pps-state', text: p && p.flag ? '지금 문서는 개인 정보 보안 문서로 표시되어 있습니다.' : '지금 문서는 개인 정보 보안 문서로 표시되어 있지 않습니다.' }),
      p && p.fields ? h('div', { class: 'cm-info', id: 'pps-fields', text: `개인 정보 보호 필드(%cpr) ${p.fields}개가 들어 있습니다. 저장해도 그대로 둡니다.` }) : '',
      h('label', { class: 'row' }, on, ' 개인 정보 보안 문서로 표시하고 저장 (HWP 5.0 파일의 머리 비트 13)'),
      h('div', { class: 'cm-info', text: '글 파일의 표시만 씁니다. 가려 둔 글은 [개인 정보 보호]로 먼저 가리세요. 한글이 암호화해 두는 원본은 만들지 않으므로 한글에서 보호를 푸는 기능으로는 원래대로 돌릴 수 없습니다. HWPX에는 이 표시가 없습니다.' }),
      err, h('div', { class: 'buttons' }, cancel, ok)));
    document.body.append(dlg);
    cancel.addEventListener('click', () => dlg.close());
    dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
    dlg.querySelector('form').addEventListener('submit', async e => {
      e.preventDefault();
      err.textContent = '';
      const now = getInfo();
      if (now.saveFormat !== 'hwp') { err.textContent = '이 표시는 .hwp 파일에만 쓸 수 있습니다. 먼저 [다른 이름으로 저장]에서 .hwp로 저장하세요.'; return; }
      ok.disabled = true;
      const res = await save(null, { privacy: on.checked });
      ok.disabled = false;
      if (res) dlg.close();
    });
    dlg.showModal();
    ok.focus();
  }

  editor.privacyUi = { open, openSave, scan: () => scanDocument(editor.doc, { kinds: { ...prefs.kinds }, custom: prefs.custom, checkDigit: prefs.checkDigit, anyDate: prefs.anyDate }) };
  void call;
  return editor.privacyUi;
}
