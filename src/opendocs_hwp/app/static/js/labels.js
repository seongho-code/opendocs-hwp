// 라벨 문서 만들기 (도구 > 라벨 문서 만들기…): a new document whose pages are sheets of labels (the server builds it,
// app/labels.py). The dialog picks a generic layout (named by its size) or takes a custom one, the text of a label, and either
// repeats it or makes one label per record of a 메일 머지 data file (js/merge.js reads the data; `{{필드}}` is the field syntax of
// the label text), and starts at a row and column of the first sheet.

import { h } from './dlgkit.js';
import { DATA_EXTS } from './merge.js';

const row = (label, ...controls) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);
const num = (id, value, attrs = {}) => h('input', { id, type: 'number', class: 'num', value: String(value), step: 'any', ...attrs });
const CUSTOM = '__custom__';

export function defineLabelCommands(registry) {
  registry.define([
    { id: 'tools.labels', label: '라벨 문서 만들기', menuLabel: '라벨 문서 만들기…', noRibbon: true, keepFocus: true,
      tip: '라벨 문서 만들기: 라벨 용지의 칸에 맞춘 표로 새 문서를 만든다 (같은 글 반복 또는 메일 머지 자료로 한 장씩)',
      icon: '<path d="M3 4h6v4H3z M11 4h6v4h-6z M3 10h6v4H3z M11 10h6v4h-6z"/>', run: ({ editor }) => editor.labelsUi?.open() },
  ]);
}

// the sheet as small SVG: rows x cols boxes, the boxes before `first` greyed (a partly used sheet)
export function sheetSvg(paperW, paperH, p, first = 0) {
  const k = 150 / paperH;
  const w = paperW * k;
  let boxes = '';
  for (let r = 0; r < p.rows; r++) {
    for (let c = 0; c < p.cols; c++) {
      const x = (p.left + c * (p.labelW + p.gapX)) * k;
      const y = (p.top + r * (p.labelH + p.gapY)) * k;
      const used = r * p.cols + c >= first;
      boxes += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${(p.labelW * k).toFixed(1)}" height="${(p.labelH * k).toFixed(1)}" fill="${used ? '#cfe2f3' : '#eee'}" stroke="#6d9eeb" stroke-width="0.5"/>`;
    }
  }
  return `<svg class="lb-sheet" width="${w.toFixed(0)}" height="150" viewBox="0 0 ${w.toFixed(1)} 150" aria-label="용지 미리 보기">${boxes}</svg>`;
}

export function setupLabelsUi({ editor, registry, toast, call, getInfo, pickFile, show, confirmOpen }) {
  async function open() {
    document.getElementById('lb-dialog')?.remove();
    let layouts;
    try { layouts = (await call('GET', '/api/labels')).layouts; } catch (err) { toast(err.message, 'error'); return null; }
    const data = { spec: null, info: null };
    const dlg = h('dialog', { id: 'lb-dialog', class: 'fmt-dialog' });
    const layout = h('select', { id: 'lb-layout' }, ...layouts.map(l => h('option', { value: l.id, text: l.name })), h('option', { value: CUSTOM, text: '직접 입력…' }));
    layout.value = 'a4-2x5';
    const custom = h('div', { class: 'lb-custom lb-grid', id: 'lb-custom', hidden: true });
    const cf = {};
    for (const [key, label, value] of [['paperW', '용지 너비(mm)', 210], ['paperH', '용지 높이(mm)', 297], ['labelW', '라벨 너비(mm)', 99.1], ['labelH', '라벨 높이(mm)', 57],
      ['cols', '칸 수(가로)', 2], ['rows', '줄 수(세로)', 5], ['left', '왼쪽 여백(mm)', ''], ['top', '위쪽 여백(mm)', ''], ['gapX', '가로 간격(mm)', 0], ['gapY', '세로 간격(mm)', 0]]) {
      cf[key] = num(`lb-${key}`, value, { min: '0', ...(value === '' ? { placeholder: '가운데' } : {}) });
      custom.append(h('label', {}, label, cf[key]));
    }
    const sheet = h('div', { id: 'lb-sheet-box' });
    const text = h('textarea', { id: 'lb-text', rows: '4', spellcheck: 'false', placeholder: '라벨에 들어갈 글 (여러 줄 가능, 자료를 쓸 때는 {{이름}}처럼 필드를 씁니다)' });
    const size = num('lb-size', 10, { min: '4', max: '72' });
    const align = h('select', { id: 'lb-align' }, h('option', { value: 'left', text: '왼쪽' }), h('option', { value: 'center', text: '가운데' }), h('option', { value: 'right', text: '오른쪽' }));
    const valign = h('select', { id: 'lb-valign' }, h('option', { value: 'top', text: '위' }), h('option', { value: 'center', text: '가운데', selected: true }), h('option', { value: 'bottom', text: '아래' }));
    const bold = h('input', { type: 'checkbox', id: 'lb-bold' });
    const pad = num('lb-pad', 2, { min: '0', max: '30' });
    const guide = h('input', { type: 'checkbox', id: 'lb-guide' });
    const modeRepeat = h('input', { type: 'radio', name: 'lb-mode', id: 'lb-mode-repeat', value: 'repeat', checked: true });
    const modeMerge = h('input', { type: 'radio', name: 'lb-mode', id: 'lb-mode-merge', value: 'merge' });
    const count = num('lb-count', '', { min: '1', max: '20000', placeholder: '첫 쪽을 가득' });
    const startRow = num('lb-start-row', 1, { min: '1' });
    const startCol = num('lb-start-col', 1, { min: '1' });
    const format = h('select', { id: 'lb-format' }, h('option', { value: 'hwpx', text: 'HWPX 형식' }), h('option', { value: 'hwp', text: 'HWP 5.0 형식' }));
    const path = h('input', { id: 'lb-path', type: 'text', class: 'wide', spellcheck: 'false', placeholder: '자료 파일 (CSV, TSV, 문서의 표)' });
    const pick = h('button', { type: 'button', id: 'lb-pick', text: '고르기…' });
    const paste = h('textarea', { id: 'lb-paste', rows: '3', spellcheck: 'false', placeholder: '또는 첫 줄에 필드 이름이 있는 자료를 붙여 넣으세요' });
    const read = h('button', { type: 'button', id: 'lb-read', text: '붙여 넣은 자료 읽기' });
    const dataInfo = h('div', { class: 'lb-note', id: 'lb-data-info' });
    const fieldSel = h('select', { id: 'lb-field', title: '글에 필드 넣기' });
    const merge = h('div', { class: 'lb-merge', id: 'lb-merge', hidden: true }, row('자료 파일', path, pick), paste, h('div', { class: 'row' }, h('span', { class: 'lbl' }), read), dataInfo,
      row('필드 넣기', fieldSel));
    const note = h('div', { class: 'lb-note', id: 'lb-note' });
    const error = h('div', { class: 'dlg-error', id: 'lb-error', role: 'alert' });
    const make = h('button', { type: 'submit', id: 'lb-ok', class: 'primary', text: '만들기' });
    const cancel = h('button', { type: 'button', id: 'lb-cancel', text: '취소' });
    dlg.append(h('form', { method: 'dialog' }, h('h2', { text: '라벨 문서 만들기' }),
      h('div', { class: 'grid' }, row('라벨 종류', layout), custom, sheet,
        h('div', { class: 'row' }, h('span', { class: 'lbl', text: '글' }), text),
        row('글자', size, h('span', { text: 'pt' })), row('가로 정렬', align), row('세로 정렬', valign),
        h('div', { class: 'row' }, h('span', { class: 'lbl', text: '모양' }), h('label', {}, bold, ' 굵게'), h('label', {}, guide, ' 점선 안내선')),
        row('안쪽 여백', pad, h('span', { text: 'mm' })),
        h('div', { class: 'row' }, h('span', { class: 'lbl', text: '내용' }), h('label', {}, modeRepeat, ' 같은 글 반복'), h('label', {}, modeMerge, ' 메일 머지 자료로 한 장씩')),
        row('반복 개수', count), merge,
        row('시작 위치', h('span', { text: '줄' }), startRow, h('span', { text: '칸' }), startCol), row('파일 형식', format)),
      note, error, h('div', { class: 'buttons' }, cancel, make)));
    document.body.append(dlg);

    const value = el => (el.value.trim() === '' ? undefined : Number(el.value));
    const geometry = () => {
      if (layout.value !== CUSTOM) return layouts.find(l => l.id === layout.value);
      const g = {};
      for (const k of Object.keys(cf)) g[k] = value(cf[k]);
      return g;
    };
    const drawSheet = () => {
      const g = geometry();
      const ok = g && ['paperW', 'paperH', 'labelW', 'labelH', 'cols', 'rows'].every(k => Number.isFinite(g[k]) && g[k] > 0);
      if (!ok) { sheet.innerHTML = ''; note.textContent = ''; return; }
      const p = { rows: g.rows, cols: g.cols, labelW: g.labelW, labelH: g.labelH, gapX: g.gapX || 0, gapY: g.gapY || 0 };
      p.left = g.left ?? (g.paperW - (g.cols * p.labelW + (g.cols - 1) * p.gapX)) / 2;
      p.top = g.top ?? (g.paperH - (g.rows * p.labelH + (g.rows - 1) * p.gapY)) / 2;
      const first = Math.max(0, ((Number(startRow.value) || 1) - 1) * g.cols + ((Number(startCol.value) || 1) - 1));
      sheet.innerHTML = sheetSvg(g.paperW, g.paperH, p, first);
      note.textContent = `한 쪽에 ${g.cols * g.rows}개, 라벨 ${g.labelW}×${g.labelH} mm, 위쪽 여백 ${p.top.toFixed(1)} mm, 왼쪽 여백 ${p.left.toFixed(1)} mm`;
    };
    const sync = () => {
      custom.hidden = layout.value !== CUSTOM;
      merge.hidden = !modeMerge.checked;
      count.closest('label').hidden = modeMerge.checked;
      drawSheet();
    };
    for (const el of [layout, startRow, startCol, modeRepeat, modeMerge, ...Object.values(cf)]) el.addEventListener('input', sync);
    layout.addEventListener('change', sync);

    const readData = async spec => {
      try {
        const info = await call('POST', `/api/doc/${getInfo().id}/merge/source`, spec);
        data.spec = spec;
        data.info = info;
        dataInfo.textContent = `필드 ${info.fields.length}개 · 레코드 ${info.records.length}개 (${info.fields.join(', ')})${info.warnings.length ? ` · ${info.warnings.join(' ')}` : ''}`;
        fieldSel.replaceChildren(h('option', { value: '', text: '(고르면 글 끝에 넣음)' }), ...info.fields.map(f => h('option', { value: f, text: f })));
        error.textContent = '';
      } catch (err) {
        data.spec = null;
        data.info = null;
        dataInfo.textContent = '';
        error.textContent = err.message;
      }
    };
    pick.addEventListener('click', async () => {
      const chosen = await pickFile({ title: '라벨 자료 고르기', exts: DATA_EXTS });
      if (!chosen) return;
      path.value = chosen;
      await readData({ path: chosen });
    });
    path.addEventListener('keydown', async e => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      await readData({ path: path.value.trim() });
    });
    read.addEventListener('click', () => readData({ text: paste.value }));
    fieldSel.addEventListener('change', () => {
      if (!fieldSel.value) return;
      text.value += `{{${fieldSel.value}}}`;
      fieldSel.value = '';
    });

    const request = () => {
      const g = layout.value === CUSTOM ? { custom: Object.fromEntries(Object.keys(cf).map(k => [k, value(cf[k])]).filter(([, v]) => v !== undefined)) } : { layout: layout.value };
      const body = { format: format.value, ...g, text: text.value, size: Number(size.value), align: align.value, valign: valign.value, bold: bold.checked,
        pad: Number(pad.value), border: guide.checked ? 'dotted' : 'none', start: { row: Number(startRow.value), col: Number(startCol.value) } };
      if (modeMerge.checked) {
        if (!data.spec) return { error: '먼저 자료를 읽으세요.' };
        body.mode = 'merge';
        body.source = data.spec;
      } else {
        body.mode = 'repeat';
        body.count = count.value.trim() === '' ? null : Number(count.value);
      }
      return { body };
    };
    let busy = false;
    dlg.querySelector('form').addEventListener('submit', async e => {
      e.preventDefault();
      if (busy) return;
      const r = request();
      if (r.error) { error.textContent = r.error; return; }
      if (!confirmOpen()) { error.textContent = '취소했습니다.'; return; }
      busy = true;
      error.textContent = '';
      try {
        const res = await call('POST', '/api/labels', r.body);
        dlg.close();
        show(res);
        const w = res.labels.warnings;
        toast(`라벨 ${res.labels.labels}개를 ${res.labels.sheets}쪽으로 만들었습니다.${w.length ? ` 경고 ${w.length}건: ${w.slice(0, 2).join(' ')}` : ''}`, w.length ? 'error' : 'info');
      } catch (err) {
        error.textContent = err.message;
      } finally {
        busy = false;
      }
    });
    cancel.addEventListener('click', () => dlg.close());
    const retire = () => { dlg.remove(); editor.focus(); };
    dlg.addEventListener('close', retire);
    const closeNow = dlg.close.bind(dlg);
    dlg.close = (...a) => { closeNow(...a); retire(); };
    sync();
    dlg.showModal();
    return dlg;
  }

  void registry;
  editor.labelsUi = { open };
  return { open };
}
