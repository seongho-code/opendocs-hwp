// 탭 설정: the tab stops of a paragraph (position, kind, fill) and the two automatic tabs.
// The result is a tab definition {autoLeft, autoRight, tabs}; `editor.tabDefFor` finds an equal one or appends it
// (see format2.js and app/common.py new_tab_defs). Positions are shown in pt from the paragraph's left margin.

import { h, select, number, row, open } from './dlgkit.js';
import { TAB_TYPES, LEADERS } from './tabs.js';

const pt = units => Number((units / 100).toFixed(2));
const units = points => Math.round(Number(points) * 100);

// `opts.def`: the definition to start from; `opts.onChanges({tabDef: id})` is called when it was changed (default:
// give the selected paragraphs that definition).
export function openTabDialog(editor, opts = {}) {
  const start = opts.def && !opts.def.gap ? opts.def : { autoLeft: false, autoRight: false, tabs: [] };
  let stops = start.tabs.map(t => ({ ...t }));
  const list = h('div', { class: 'tablist', id: 'td-list' });
  const draw = () => {
    list.textContent = '';
    stops.forEach((t, i) => {
      list.append(h('div', { class: 'tabstop', 'data-i': String(i) },
        number(`td-pos-${i}`, pt(t.pos), { min: 0, max: 20000, step: 0.5 }),
        select(`td-type-${i}`, TAB_TYPES, t.type),
        select(`td-leader-${i}`, LEADERS, t.leader || 'NONE'),
        h('button', { type: 'button', id: `td-del-${i}`, title: '이 탭 지우기', text: '지우기' })));
      const q = id => list.querySelector(`#${id}`);
      q(`td-pos-${i}`).addEventListener('change', e => { t.pos = units(e.target.value); });
      q(`td-type-${i}`).addEventListener('change', e => { t.type = e.target.value; });
      q(`td-leader-${i}`).addEventListener('change', e => { t.leader = e.target.value; });
      q(`td-del-${i}`).addEventListener('click', () => { stops.splice(i, 1); draw(); });
    });
    if (!stops.length) list.append(h('div', { class: 'info', text: '지정한 탭이 없습니다. 기본 탭 간격을 씁니다.' }));
  };
  draw();
  const rows = [
    h('div', { class: 'row tabhead' }, h('span', { class: 'lbl', text: '위치 (pt)' }), h('span', { text: '종류 · 채움' })),
    list,
    h('div', { class: 'row' }, h('span', { class: 'lbl' }),
      h('span', { class: 'checks' },
        h('button', { type: 'button', id: 'td-add', text: '탭 추가' }),
        h('button', { type: 'button', id: 'td-clear', text: '모두 지우기' }))),
    row('자동 탭', h('span', { class: 'checks' },
      h('label', { class: 'inline' }, h('input', { id: 'td-auto-left', type: 'checkbox', checked: start.autoLeft }), ' 내어쓰기용 자동 탭'),
      h('label', { class: 'inline' }, h('input', { id: 'td-auto-right', type: 'checkbox', checked: start.autoRight }), ' 문단 오른쪽 끝 자동 탭'))),
  ];
  const dlg = open(editor, {
    id: 'tab-dialog', title: '탭 설정', rows, okLabel: '설정',
    onApply: d => {
      // pending edits of a number box that was not left yet
      stops.forEach((t, i) => { t.pos = units(d.querySelector(`#td-pos-${i}`).value); });
      if (stops.some(t => !Number.isFinite(t.pos) || t.pos < 0 || t.pos > 2000000)) return '탭 위치는 0 이상이어야 합니다.';
      if (new Set(stops.map(t => t.pos)).size !== stops.length) return '같은 위치에 탭이 둘 있습니다.';
      const def = { autoLeft: d.querySelector('#td-auto-left').checked, autoRight: d.querySelector('#td-auto-right').checked, tabs: stops };
      const id = editor.tabDefFor(def);
      if (opts.onChanges) opts.onChanges({ tabDef: id });
      else editor.setPara({ tabDef: id });
      return null;
    },
  });
  dlg.querySelector('#td-add').addEventListener('click', () => {
    const last = stops.reduce((m, t) => Math.max(m, t.pos), 0);
    stops.push({ pos: last + 4000, type: 'LEFT', leader: 'NONE' });
    draw();
    dlg.querySelector(`#td-pos-${stops.length - 1}`).focus();
  });
  dlg.querySelector('#td-clear').addEventListener('click', () => { stops = []; draw(); });
  return dlg;
}
