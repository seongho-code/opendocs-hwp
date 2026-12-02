// 글자 모양 (Alt+L) and 문단 모양 (Alt+T) dialogs. They read the shape at the
// caret/selection and apply only the fields the user changed, through
// editor.setChar / editor.setPara, so mixed selections keep what they had.
// Units in the UI: pt (1 pt = 100 HWPUNIT); line spacing in % or pt.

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

const pt = units => Number((units / 100).toFixed(2));
const units = points => Math.round(Number(points) * 100);

function select(id, options, value) {
  const s = h('select', { id });
  for (const [v, label] of options) s.append(h('option', { value: v, text: label }));
  s.value = value;
  return s;
}

function number(id, value, { min, max, step = 1 } = {}) {
  return h('input', { id, type: 'number', value: String(value), min, max, step, class: 'num' });
}

function row(label, ...controls) {
  return h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);
}

function open(editor, { id, title, rows, extra, onApply }) {
  document.getElementById(id)?.remove();
  const preview = extra || '';
  const dlg = h('dialog', { id, class: 'fmt-dialog' });
  const form = h('form', { method: 'dialog' }, h('h2', { text: title }), h('div', { class: 'grid' }, ...rows), preview,
    h('div', { class: 'buttons' }, h('button', { type: 'button', id: `${id}-cancel`, text: '취소' }),
      h('button', { type: 'submit', id: `${id}-ok`, class: 'primary', text: '설정' })));
  dlg.append(form);
  document.body.append(dlg);
  form.addEventListener('submit', e => {
    e.preventDefault();
    try { onApply(dlg); } finally { dlg.close(); }
  });
  dlg.querySelector(`#${id}-cancel`).addEventListener('click', () => dlg.close());
  dlg.addEventListener('close', () => { dlg.remove(); editor.focus(); });
  dlg.showModal();
  dlg.querySelector('input, select')?.focus();
  return dlg;
}

// ------------------------------------------------------------ character --

const UNDERLINES = [['NONE', '없음'], ['BOTTOM', '아래쪽'], ['CENTER', '가운데'], ['TOP', '위쪽']];

export function openCharDialog(editor) {
  const cur = editor.env.cs(editor.currentCharShape());
  const script = cur.sup ? 'sup' : cur.sub ? 'sub' : 'none';
  const face = h('input', { id: 'cd-face', list: 'fmt-faces', value: cur.faces[0] || '', spellcheck: false, autocomplete: 'off' });
  const shadeNone = h('input', { id: 'cd-shade-none', type: 'checkbox', checked: !cur.shade });
  const preview = h('div', { class: 'preview', id: 'cd-preview', text: '가나다라 ABCabc 123' });
  const rows = [
    row('글꼴', face),
    row('크기 (pt)', number('cd-size', pt(cur.size), { min: 1, max: 4096, step: 0.5 })),
    row('장평 (%)', number('cd-ratio', cur.ratio?.[0] ?? 100, { min: 50, max: 200 })),
    row('자간 (%)', number('cd-spacing', cur.spacing?.[0] ?? 0, { min: -50, max: 50 })),
    row('글자 색', h('input', { id: 'cd-color', type: 'color', value: (cur.color || '#000000').toLowerCase() })),
    row('음영 색', h('input', { id: 'cd-shade', type: 'color', value: (cur.shade || '#ffff00').toLowerCase() }),
      h('label', { class: 'inline' }, shadeNone, ' 없음')),
    row('밑줄', select('cd-underline', UNDERLINES, cur.underline || 'NONE')),
    row('위/아래 첨자', select('cd-script', [['none', '없음'], ['sup', '위 첨자'], ['sub', '아래 첨자']], script)),
    row('속성', h('span', { class: 'checks' },
      h('label', { class: 'inline' }, h('input', { id: 'cd-bold', type: 'checkbox', checked: !!cur.bold }), ' 진하게'),
      h('label', { class: 'inline' }, h('input', { id: 'cd-italic', type: 'checkbox', checked: !!cur.italic }), ' 기울임'),
      h('label', { class: 'inline' }, h('input', { id: 'cd-strike', type: 'checkbox', checked: !!cur.strike }), ' 취소선'))),
  ];
  const dlg = open(editor, {
    id: 'char-dialog', title: '글자 모양', rows, extra: preview,
    onApply: d => {
      const q = id => d.querySelector(`#${id}`);
      const changes = {};
      const name = q('cd-face').value.trim();
      if (name && name !== cur.faces[0]) changes.faces = Array(7).fill(name);
      const size = units(q('cd-size').value);
      if (size >= 100 && size <= 409600 && size !== cur.size) changes.size = size;
      const ratio = Math.round(Number(q('cd-ratio').value));
      if (ratio >= 50 && ratio <= 200 && ratio !== (cur.ratio?.[0] ?? 100)) changes.ratio = Array(7).fill(ratio);
      const spacing = Math.round(Number(q('cd-spacing').value));
      if (spacing >= -50 && spacing <= 50 && spacing !== (cur.spacing?.[0] ?? 0)) changes.spacing = Array(7).fill(spacing);
      const color = q('cd-color').value.toUpperCase();
      if (color !== (cur.color || '#000000').toUpperCase()) changes.color = color;
      const shade = q('cd-shade-none').checked ? null : q('cd-shade').value.toUpperCase();
      if (shade !== (cur.shade ? cur.shade.toUpperCase() : null)) changes.shade = shade;
      if (q('cd-underline').value !== (cur.underline || 'NONE')) changes.underline = q('cd-underline').value;
      for (const [f, key] of [['cd-bold', 'bold'], ['cd-italic', 'italic'], ['cd-strike', 'strike']]) {
        if (q(f).checked !== !!cur[key]) changes[key] = q(f).checked;
      }
      const sc = q('cd-script').value;
      if (sc !== script) Object.assign(changes, { sup: sc === 'sup', sub: sc === 'sub' });
      if (Object.keys(changes).length) editor.setChar(changes);
    },
  });
  const q = id => dlg.querySelector(`#${id}`);
  const paint = () => {
    const p = q('cd-preview');
    p.style.fontFamily = `"${q('cd-face').value}", sans-serif`;
    p.style.fontSize = `${Math.min(Math.max(Number(q('cd-size').value) || 10, 6), 48)}px`;
    p.style.color = q('cd-color').value;
    p.style.fontWeight = q('cd-bold').checked ? 'bold' : 'normal';
    p.style.fontStyle = q('cd-italic').checked ? 'italic' : 'normal';
    p.style.letterSpacing = `${(Number(q('cd-spacing').value) || 0) / 100}em`;
    p.style.background = q('cd-shade-none').checked ? 'transparent' : q('cd-shade').value;
    const deco = [];
    if (q('cd-underline').value !== 'NONE') deco.push(q('cd-underline').value === 'TOP' ? 'overline' : 'underline');
    if (q('cd-strike').checked) deco.push('line-through');
    p.style.textDecoration = deco.join(' ') || 'none';
  };
  dlg.addEventListener('input', paint);
  dlg.addEventListener('change', paint);
  paint();
  return dlg;
}

// ------------------------------------------------------------ paragraph --

const PARA_ALIGNS = [['JUSTIFY', '양쪽 정렬'], ['LEFT', '왼쪽 정렬'], ['CENTER', '가운데 정렬'], ['RIGHT', '오른쪽 정렬'],
  ['DISTRIBUTE', '배분 정렬'], ['DISTRIBUTE_SPACE', '나눔 정렬']];
const LINE_KINDS = [['PERCENT', '글자에 따라 (%)'], ['FIXED', '고정 값 (pt)'], ['BETWEEN_LINES', '여백만 지정 (pt)'],
  ['AT_LEAST', '최소 (pt)']];

export function openParaDialog(editor) {
  const cur = editor.env.ps(editor.para(editor.sel.focus).ps);
  const first = cur.indent > 0 ? 'in' : cur.indent < 0 ? 'out' : 'none';
  const lineValue = cur.lineType === 'PERCENT' ? cur.lineValue : pt(cur.lineValue);
  const rows = [
    row('정렬', select('pd-align', PARA_ALIGNS, cur.align)),
    row('왼쪽 여백 (pt)', number('pd-left', pt(cur.left), { min: -10000, max: 10000, step: 0.5 })),
    row('오른쪽 여백 (pt)', number('pd-right', pt(cur.right), { min: -10000, max: 10000, step: 0.5 })),
    row('첫 줄', select('pd-first', [['none', '보통'], ['in', '들여쓰기'], ['out', '내어쓰기']], first),
      number('pd-indent', pt(Math.abs(cur.indent)), { min: 0, max: 10000, step: 0.5 })),
    row('문단 위 간격 (pt)', number('pd-before', pt(cur.before), { min: 0, max: 10000, step: 0.5 })),
    row('문단 아래 간격 (pt)', number('pd-after', pt(cur.after), { min: 0, max: 10000, step: 0.5 })),
    row('줄 간격', select('pd-linetype', LINE_KINDS, cur.lineType), number('pd-linevalue', lineValue, { min: 0, max: 10000, step: 0.5 })),
  ];
  const dlg = open(editor, {
    id: 'para-dialog', title: '문단 모양', rows,
    onApply: d => {
      const q = id => d.querySelector(`#${id}`);
      const changes = {};
      const n = id => Number(q(id).value);
      if (q('pd-align').value !== cur.align) changes.align = q('pd-align').value;
      for (const [id, key] of [['pd-left', 'left'], ['pd-right', 'right'], ['pd-before', 'before'], ['pd-after', 'after']]) {
        const v = units(n(id));
        if (Number.isFinite(v) && v !== cur[key]) changes[key] = v;
      }
      const mag = units(n('pd-indent'));
      const indent = q('pd-first').value === 'none' ? 0 : q('pd-first').value === 'in' ? mag : -mag;
      if (Number.isFinite(indent) && indent !== cur.indent) changes.indent = indent;
      const kind = q('pd-linetype').value;
      const lv = kind === 'PERCENT' ? Math.round(n('pd-linevalue')) : units(n('pd-linevalue'));
      if (Number.isFinite(lv) && lv >= 0 && (kind !== cur.lineType || lv !== cur.lineValue)) {
        changes.lineType = kind;
        changes.lineValue = lv;
      }
      if (Object.keys(changes).length) editor.setPara(changes);
    },
  });
  const sync = () => {
    dlg.querySelector('#pd-indent').disabled = dlg.querySelector('#pd-first').value === 'none';
  };
  // switching the line spacing kind converts nothing: the number is a new value
  dlg.querySelector('#pd-linetype').addEventListener('change', e => {
    const v = dlg.querySelector('#pd-linevalue');
    if (e.target.value === 'PERCENT' && Number(v.value) < 50) v.value = '160';
    else if (e.target.value !== 'PERCENT' && Number(v.value) > 500) v.value = '15';
  });
  dlg.querySelector('#pd-first').addEventListener('change', sync);
  sync();
  return dlg;
}
