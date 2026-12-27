// 차트 모양 dialog: formatting of an existing chart in tabs (영역·제목·범례, 축, 계열, 색 구성표). Every control writes into a
// copy of the chart model (see opendocs_hwp/chart.py), the preview is redrawn from it, and 설정 sends it as one undo step
// (`editor.setChart`); the server patches only the elements that changed. Commands: `chart.format` (js/chartfmt.js, placed
// in cmd-layout.js), the context menu of a chart.

import { chartSvg, PALETTES, PALETTE, normChart } from './chartsvg.js';
import { viewOf } from './chart3d.js';

const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (v === true) el.setAttribute(k, '');
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids) el.append(kid);
  return el;
};
const clone = c => JSON.parse(JSON.stringify(c));
const walk = (obj, path) => path.split('.').reduce((o, k) => (o == null ? o : o[k]), obj);
const put = (obj, path, v) => { const ks = path.split('.'); const last = ks.pop(); const o = ks.reduce((a, k) => a[k], obj); o[last] = v; };

const DASHES = [['', '기본'], ['solid', '실선'], ['dot', '점선'], ['dash', '파선'], ['lgDash', '긴 파선'], ['dashDot', '일점쇄선'], ['lgDashDot', '긴 일점쇄선'], ['sysDot', '촘촘한 점선']];
const MARKERS = [['', '기본'], ['none', '없음'], ['circle', '원'], ['square', '사각형'], ['diamond', '마름모'], ['triangle', '삼각형'], ['x', 'X'], ['plus', '+'], ['star', '별'], ['dash', '막대'], ['dot', '점']];
const TICKS = [['out', '바깥쪽'], ['in', '안쪽'], ['cross', '교차'], ['none', '없음']];
const LABELPOS = [['nextTo', '축 옆'], ['low', '아래/왼쪽 끝'], ['high', '위/오른쪽 끝'], ['none', '표시 안 함']];
const LEGENDS = [['', '없음'], ['r', '오른쪽'], ['l', '왼쪽'], ['t', '위'], ['b', '아래'], ['tr', '오른쪽 위']];
const AXIS_ROLES = { cat: '가로(항목) 축', val: '세로(값) 축', val2: '보조 값 축' };
const LABEL_POS_BY = {
  col: ['', 'ctr', 'inEnd', 'inBase', 'outEnd'], line: ['', 'ctr', 'l', 'r', 't', 'b'], pie: ['', 'bestFit', 'ctr', 'inEnd', 'outEnd'],
};
const LABEL_POS_NAMES = { '': '기본', ctr: '가운데', inEnd: '안쪽 끝', inBase: '안쪽 아래', outEnd: '바깥쪽 끝', bestFit: '알아서', l: '왼쪽', r: '오른쪽', t: '위', b: '아래' };

export function openChartFormatDialog(editor, item) {
  document.getElementById('chart-format-dialog')?.remove();
  const orig = normChart(item.chart);
  const m = clone(item.chart);
  if (m.is3d) m.view3d = viewOf(m);
  const locked = !!item.chart.legacy;
  const preview = h('div', { id: 'cf-preview', class: 'ch-preview' });
  const err = h('div', { id: 'cf-error', class: 'dlg-error', role: 'alert' });
  const refresh = () => {
    const W = 3600;
    const H = 2200;
    preview.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W * 10} ${H * 10}" width="${W / 9}" height="${H / 9}"><rect width="${W * 10}" height="${H * 10}" fill="#fff" stroke="#ccc" stroke-width="20"/>${chartSvg(m, W * 10, H * 10)}</svg>`;
  };
  const idOf = path => `cf-${path.replace(/\./g, '-')}`;
  // -- controls: each reads and writes a path of the model
  const row = (label, ...c) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...c);
  const sel = (path, label, options, { to = v => v, from = v => v ?? '' } = {}) => {
    const s = h('select', { id: idOf(path), disabled: locked });
    for (const [v, t] of options) s.append(h('option', { value: v, text: t }));
    s.value = from(walk(m, path));
    s.addEventListener('input', () => { put(m, path, to(s.value)); refresh(); });
    return row(label, s);
  };
  const number = (path, label, { min, max, step = 1, unit = '' } = {}) => {
    const i = h('input', { id: idOf(path), type: 'number', step: String(step), min, max, class: 'cf-num', disabled: locked });
    const v = walk(m, path);
    i.value = v === null || v === undefined ? '' : String(v);
    i.addEventListener('input', () => { put(m, path, i.value === '' ? null : Number(i.value)); refresh(); });
    return row(label, i, unit ? h('span', { text: unit }) : '');
  };
  const check = (path, label) => {
    const c = h('input', { id: idOf(path), type: 'checkbox', disabled: locked });
    c.checked = !!walk(m, path);
    c.addEventListener('input', () => { put(m, path, c.checked); refresh(); });
    return h('label', { class: 'row inline' }, c, ` ${label}`);
  };
  const text = (path, label, { area = false } = {}) => {
    const i = h(area ? 'textarea' : 'input', { id: idOf(path), type: area ? null : 'text', rows: area ? '1' : null, class: area ? 'ch-title' : 'cf-text', disabled: locked });
    i.value = walk(m, path) ?? '';
    i.addEventListener('input', () => { put(m, path, i.value); refresh(); });
    return row(label, i);
  };
  // a colour that may be automatic (null) or none
  const colour = (path, label, { none = true, fallback = '#808080' } = {}) => {
    const cur = walk(m, path);
    const s = h('select', { id: idOf(path), disabled: locked }, h('option', { value: 'auto', text: '자동' }), none ? h('option', { value: 'none', text: '없음' }) : '', h('option', { value: 'color', text: '색' }));
    const c = h('input', { id: `${idOf(path)}-color`, type: 'color', value: /^#[0-9a-f]{6}$/i.test(cur || '') ? cur : fallback, disabled: locked });
    s.value = cur === null || cur === undefined ? 'auto' : cur === 'none' ? 'none' : 'color';
    const apply = () => { put(m, path, s.value === 'auto' ? null : s.value === 'none' ? 'none' : c.value); refresh(); };
    s.addEventListener('input', apply);
    c.addEventListener('input', () => { s.value = 'color'; apply(); });
    return row(label, s, c);
  };
  const shape = (base, label) => h('fieldset', { class: 'cf-set' }, h('legend', { text: label }),
    colour(`${base}.fill`, '채우기'), colour(`${base}.line`, '테두리 색'), number(`${base}.lineWidth`, '테두리 굵기', { min: 0, max: 100, step: 0.25, unit: 'pt' }),
    sel(`${base}.dash`, '테두리 모양', DASHES));

  const panels = {};
  // -- 영역·제목·범례
  panels.area = [
    shape('chartArea', '차트 영역'), shape('plotArea', '그림 영역'),
    h('fieldset', { class: 'cf-set' }, h('legend', { text: '제목' }), text('title', '제목', { area: true }), number('titleSize', '글자 크기', { min: 1, max: 400, step: 0.5, unit: 'pt' })),
    h('fieldset', { class: 'cf-set' }, h('legend', { text: '범례' }), sel('legend', '위치', LEGENDS), check('legendOverlay', '차트 위에 겹쳐 놓기'),
      number('legendSize', '글자 크기', { min: 1, max: 400, step: 0.5, unit: 'pt' })),
  ];
  // -- 축
  const axisPane = h('div', { class: 'cf-axis' });
  const roles = Object.keys(m.axes || {}).filter(r => AXIS_ROLES[r]);
  const roleSel = h('select', { id: 'cf-axis-role' });
  for (const r of roles) roleSel.append(h('option', { value: r, text: AXIS_ROLES[r] }));
  const buildAxis = () => {
    axisPane.textContent = '';
    const r = roleSel.value;
    if (!r) { axisPane.append(h('p', { text: '이 차트에는 축이 없습니다.' })); return; }
    const p = `axes.${r}`;
    const titleKey = r === 'val2' ? 'y2Title' : (m.type === 'bar') === (r === 'cat') ? 'yTitle' : 'xTitle';
    axisPane.append(
      text(titleKey, '축 제목'),
      number(`${p}.min`, '최솟값', { step: 'any' }), number(`${p}.max`, '최댓값', { step: 'any' }), number(`${p}.major`, '주 눈금 간격', { step: 'any' }), number(`${p}.minor`, '보조 눈금 간격', { step: 'any' }),
      text(`${p}.numFmt`, '숫자 서식'),
      check(`${p}.reverse`, '항목(값) 거꾸로'), check(`${p}.log`, '로그 눈금'),
      check(`${p}.gridMajor`, '주 눈금선'), check(`${p}.gridMinor`, '보조 눈금선'), check(`${p}.line`, '축 선'), check(`${p}.hidden`, '축 숨기기'),
      sel(`${p}.majorTick`, '주 눈금 표시', TICKS), sel(`${p}.minorTick`, '보조 눈금 표시', TICKS), sel(`${p}.labelPos`, '눈금 레이블 위치', LABELPOS),
      number(`${p}.size`, '글자 크기', { min: 1, max: 400, step: 0.5, unit: 'pt' }));
    const nf = axisPane.querySelector(`#${idOf(`${p}.numFmt`)}`);
    nf?.addEventListener('input', () => { if (nf.value === '') { put(m, `${p}.numFmt`, null); refresh(); } });
  };
  roleSel.addEventListener('input', buildAxis);
  panels.axes = [row('축', roleSel), axisPane];
  // -- 계열
  const serPane = h('div', { class: 'cf-series' });
  const serSel = h('select', { id: 'cf-ser-index' });
  m.series.forEach((s, k) => serSel.append(h('option', { value: String(k), text: s.name || `계열 ${k + 1}` })));
  const pie = m.type === 'pie' || m.type === 'doughnut';
  const lineKind = k => !m.is3d && ['line', 'scatter', 'stock'].includes(m.type === 'col' || m.type === 'bar' || m.type === 'line' || m.type === 'area' ? (m.series[k].kind || m.type) : m.type)
    || (!m.is3d && m.type === 'radar' && m.style !== 'filled');
  const buildSeries = () => {
    serPane.textContent = '';
    const k = Number(serSel.value || 0);
    const p = `series.${k}`;
    const line = lineKind(k);
    serPane.append(colour(`${p}.color`, line ? '선·표식 색' : '채우기 색', { none: !line }));
    if (!line) serPane.append(colour(`${p}.line`, '테두리 색'));
    serPane.append(number(`${p}.lineWidth`, line ? '선 굵기 (0 = 선 없음)' : '테두리 굵기', { min: 0, max: 100, step: 0.25, unit: 'pt' }), sel(`${p}.dash`, line ? '선 모양' : '테두리 모양', DASHES));
    if (line && m.type !== 'stock') {
      serPane.append(sel(`${p}.marker`, '표식 모양', MARKERS, { to: v => v || null }), number(`${p}.markerSize`, '표식 크기', { min: 2, max: 72 }));
      if (m.type !== 'radar') serPane.append(sel(`${p}.smooth`, '선 모양', [['', '기본'], ['true', '곡선'], ['false', '직선']], { to: v => (v === '' ? null : v === 'true'), from: v => (v === null || v === undefined ? '' : String(v)) }));
    }
    if (pie) serPane.append(number(`${p}.explosion`, '조각 떼어내기', { min: 0, max: 400, unit: '%' }));
    if (m.series.length > 1 && ['col', 'bar', 'line', 'area'].includes(m.type) && !locked && m.type !== 'bar' && !m.is3d) {
      serPane.append(sel(`${p}.kind`, '종류', [['col', '세로 막대'], ['line', '꺾은선'], ['area', '영역']], { to: v => v, from: v => v || m.type }),
        sel(`${p}.axis`, '값 축', [['', '첫째 축'], ['secondary', '보조 축']], { to: v => v || null }));
    }
  };
  serSel.addEventListener('input', buildSeries);
  const chartLevel = [];
  if (m.type === 'col' || m.type === 'bar') chartLevel.push(number('gapWidth', '막대 간격', { min: 0, max: 500, unit: '%' }));
  if ((m.type === 'col' || m.type === 'bar') && !m.is3d) chartLevel.push(number('overlap', '막대 겹침', { min: -100, max: 100, unit: '%' }));
  if (pie && !m.is3d) chartLevel.push(number('firstSliceAng', '첫째 조각 각도', { min: 0, max: 360, unit: '°' }));
  if (m.type === 'doughnut') chartLevel.push(number('holeSize', '구멍 크기', { min: 10, max: 90, unit: '%' }));
  if (m.type === 'bubble') chartLevel.push(number('bubbleScale', '거품 크기', { min: 0, max: 300, unit: '%' }));
  const posKey = ['pie', 'doughnut'].includes(m.type) ? 'pie' : ['line', 'scatter', 'bubble'].includes(m.type) ? 'line' : 'col';
  const lblPos = ((m.is3d && !pie) || m.type === 'surface' || m.type === 'doughnut' || m.type === 'area' || m.type === 'radar' || m.type === 'stock') ? [['', '기본']]
    : (LABEL_POS_BY[posKey].filter(v => !(m.grouping !== 'clustered' && v === 'outEnd')).map(v => [v, LABEL_POS_NAMES[v]]));
  panels.series = [
    row('계열', serSel), serPane,
    h('fieldset', { class: 'cf-set' }, h('legend', { text: '데이터 레이블' }), check('labels', '데이터 레이블 표시'), check('labelOpts.value', '값'), check('labelOpts.percent', '백분율'),
      check('labelOpts.category', '항목 이름'), check('labelOpts.series', '계열 이름'), sel('labelOpts.pos', '위치', lblPos)),
    ...chartLevel,
  ];
  // -- 색 구성표
  const palettes = h('div', { class: 'cf-palettes' });
  Object.entries(PALETTES).forEach(([name, colors], i) => {
    const b = h('button', { type: 'button', id: `cf-palette-${i}`, class: 'cf-palette', title: name, disabled: locked },
      h('span', { text: name }), ...colors.slice(0, 6).map(c => h('i', { style: `background:${c}` })));
    b.addEventListener('click', () => {
      if (pie) { m.series[0].pointColors = m.categories.map((_, j) => colors[j % colors.length]); m.series[0].color = null; }
      else m.series.forEach((s, k) => { s.color = colors[k % colors.length]; delete s.pointColors; });
      if (serSel.value !== undefined) buildSeries();
      refresh();
    });
    palettes.append(b);
  });
  // -- 3차원
  if (m.is3d) {
    const flat = m.type === 'pie';
    panels.view = [
      number('view3d.rotX', flat ? '기울기 (10~90°)' : '상하 회전', { min: -90, max: 90, unit: '°' }),
      number('view3d.rotY', flat ? '첫째 조각 각도' : '좌우 회전', { min: 0, max: 360, unit: '°' }),
    ];
    if (!flat) panels.view.push(check('view3d.rAngAx', '직각 축 (원근 없음)'), number('view3d.perspective', '원근', { min: 0, max: 240 }),
      number('view3d.depthPercent', '깊이', { min: 20, max: 2000, unit: '%' }), number('view3d.hPercent', '높이 (빈 칸: 자동)', { min: 5, max: 500, unit: '%' }));
    if (m.type === 'col' || m.type === 'bar') panels.view.push(sel('shape', '막대 모양', [['box', '상자'], ['cylinder', '원통'], ['cone', '원뿔'], ['coneToMax', '원뿔 (최댓값까지)'], ['pyramid', '피라미드'], ['pyramidToMax', '피라미드 (최댓값까지)']], { from: v => v || 'box' }),
      number('gapDepth', '앞뒤 간격', { min: 0, max: 500, unit: '%' }));
  }
  panels.colors = [h('p', { text: '색 구성표를 누르면 계열(원형은 조각) 색이 차례로 바뀝니다.' }), palettes];

  const tabs = [['area', '영역·제목·범례'], ['axes', '축'], ['series', '계열·레이블'], ['colors', '색 구성표']];
  if (m.is3d) tabs.push(['view', '3차원']);
  const bar = h('div', { class: 'cf-tabs', role: 'tablist' });
  const body = h('div', { class: 'cf-body' });
  const show = name => {
    for (const [n] of tabs) { bar.querySelector(`#cf-tab-${n}`).setAttribute('aria-selected', String(n === name)); body.querySelector(`[data-tab="${n}"]`).hidden = n !== name; }
  };
  for (const [n, label] of tabs) {
    bar.append(h('button', { type: 'button', id: `cf-tab-${n}`, role: 'tab', text: label, onclick: null }));
    body.append(h('div', { class: 'cf-panel', 'data-tab': n, role: 'tabpanel' }, ...panels[n]));
    bar.lastChild.addEventListener('click', () => show(n));
  }
  const dlg = h('dialog', { id: 'chart-format-dialog', class: 'fmt-dialog ch-dialog cf-dialog' });
  const form = h('form', { method: 'dialog' }, h('h2', { text: '차트 모양' }),
    locked ? h('p', { class: 'ch-note', text: '이 차트는 구형 한글 형식입니다. 모양을 바꿀 수 없습니다.' }) : '',
    bar, body, preview, err,
    h('div', { class: 'buttons' }, h('button', { type: 'button', id: 'chart-format-cancel', text: '취소' }),
      locked ? '' : h('button', { type: 'submit', id: 'chart-format-ok', class: 'primary', text: '설정' })));
  dlg.append(form);
  document.body.append(dlg);
  buildAxis();
  buildSeries();
  show('area');
  refresh();
  form.addEventListener('submit', ev => {
    ev.preventDefault();
    if (!editor.readOnly && JSON.stringify(normChart(m)) !== JSON.stringify(orig)) editor.setChart(item.c, m);
    dlg.close();
  });
  dlg.querySelector('#chart-format-cancel').addEventListener('click', () => dlg.close());
  dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
  dlg.showModal();
  return dlg;
}

export { PALETTE };
