// Small DOM helpers and the modal dialog shell shared by the format dialogs (글자/문단 모양, 스타일, 쪽 테두리/배경).

export const h = (tag, attrs = {}, ...kids) => {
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

export function select(id, options, value) {
  const s = h('select', { id });
  for (const [v, label] of options) s.append(h('option', { value: v, text: label }));
  s.value = value;
  return s;
}

export function number(id, value, { min, max, step = 1 } = {}) {
  return h('input', { id, type: 'number', value: String(value), min, max, step, class: 'num' });
}

export function row(label, ...controls) {
  return h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);
}

// A closed dialog is removed and the editor gets the focus back at once, not when Chrome gets around to the 'close' event
// (it dispatches that with the animation frame events: late on a busy or frameless page). Esc closes the dialog natively,
// right after a 'cancel' event: that is seen to at the next task (the dialog is gone if nobody called preventDefault), so
// Esc does not wait for the late 'close' event either.
export function retireWithClose(dlg, editor) {
  let retired = false;
  const retire = () => {
    if (retired) return;
    retired = true;
    dlg.remove();
    editor.focus();
  };
  const close = dlg.close.bind(dlg);
  dlg.close = (...args) => { close(...args); retire(); };
  dlg.addEventListener('close', retire);
  dlg.addEventListener('cancel', () => setTimeout(() => { if (!dlg.open) retire(); }, 0));
}

// A modal dialog. `rows` fill one grid, or `tabs` ([[label, rows], ...]) several panels; `onApply(dlg)` may return
// a text that is shown as an error (the dialog then stays open).
export function open(editor, { id, title, rows, tabs, extra, onApply, okLabel = '설정' }) {
  document.getElementById(id)?.remove();
  const preview = extra || '';
  const dlg = h('dialog', { id, class: 'fmt-dialog' });
  const error = h('div', { class: 'dlg-error', id: `${id}-error`, role: 'alert' });
  let body;
  if (tabs) {
    const bar = h('div', { class: 'tabs', role: 'tablist' });
    const panels = tabs.map(([label, tabRows], k) => {
      const tab = h('button', { type: 'button', class: 'tab', id: `${id}-tab${k}`, role: 'tab', 'aria-selected': k === 0 ? 'true' : 'false', text: label });
      const panel = h('div', { class: 'grid tabpanel', id: `${id}-panel${k}`, role: 'tabpanel', hidden: k !== 0 }, ...tabRows);
      tab.addEventListener('click', () => {
        tabs.forEach((_, j) => {
          bar.children[j].setAttribute('aria-selected', j === k ? 'true' : 'false');
          bar.parentElement.querySelector(`#${id}-panel${j}`).hidden = j !== k;
        });
      });
      bar.append(tab);
      return panel;
    });
    body = h('div', { class: 'tabbed' }, bar, ...panels);
  } else {
    body = h('div', { class: 'grid' }, ...rows);
  }
  const form = h('form', { method: 'dialog' }, h('h2', { text: title }), body, preview, error,
    h('div', { class: 'buttons' }, h('button', { type: 'button', id: `${id}-cancel`, text: '취소' }),
      h('button', { type: 'submit', id: `${id}-ok`, class: 'primary', text: okLabel })));
  dlg.append(form);
  document.body.append(dlg);
  form.addEventListener('submit', e => {
    e.preventDefault();
    let problem;
    try { problem = onApply(dlg); } catch (err) { problem = err.message; }
    if (typeof problem === 'string' && problem) error.textContent = problem;
    else dlg.close();
  });
  dlg.querySelector(`#${id}-cancel`).addEventListener('click', () => dlg.close());
  retireWithClose(dlg, editor);
  dlg.showModal();
  dlg.querySelector('input, select')?.focus();
  return dlg;
}

