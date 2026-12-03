// 표 > 계산식: the dialog that puts a formula field (%fmu, see formula.js and docfields.js) into the cell the caret is in,
// or changes the one that is there. The result follows the cells the formula reads (docfields.js settleFields).
// The block 합계/평균/곱 (table.sum …, tables2.js) still write plain numbers and are left as they are.

import * as M from './model.js';
import { h, row, open as openDialog } from './dlgkit.js';
import { buildCommand, parseCommand, parseFormat, colName, checkSyntax } from './formula.js';
import { caretCell, previewFormula } from './docfields.js';

export const PRESETS = [
  ['=SUM(ABOVE)', '합계 (위쪽 칸)'], ['=SUM(LEFT)', '합계 (왼쪽 칸)'], ['=AVG(ABOVE)', '평균 (위쪽 칸)'], ['=AVG(LEFT)', '평균 (왼쪽 칸)'],
  ['=PRODUCT(LEFT)', '곱 (왼쪽 칸)'], ['=MAX(ABOVE)', '최댓값 (위쪽 칸)'], ['=MIN(ABOVE)', '최솟값 (위쪽 칸)'], ['=COUNT(ABOVE)', '개수 (위쪽 칸)'],
  ['=SUM(A1:A3)', '합계 (범위 A1:A3)'], ['=B2*C2', '곱 (B2*C2)'], ['=ROUND(A1/3,2)', '반올림 (ROUND)'], ['=IF(A1>=60,1,0)', '조건 (IF)'],
];
export const FUNCTION_HELP = 'SUM, AVG, PRODUCT, MIN, MAX, COUNT, ABS, INT, TRUNC, ROUND, ROUNDUP, ROUNDDOWN, SQRT, MOD, POW, EXP, LN, LOG, SIGN, IF, AND, OR, NOT, PI';

export function setupTableFormulaUi({ editor, toast }) {
  const dialog = () => {
    const at = caretCell(editor);
    if (!at) { toast('계산식은 표 안의 칸에서만 넣을 수 있습니다.', 'error'); return; }
    const field = editor.computedFieldAt(['FORMULA']);
    const cur = field ? parseCommand(field.begin.command) : null;
    const format = cur ? cur.format : parseFormat('#,##0');
    const formula = h('input', { id: 'fm-formula', type: 'text', value: cur ? cur.formula : '=SUM(ABOVE)', spellcheck: 'false', autocomplete: 'off' });
    const preset = h('select', { id: 'fm-preset' }, h('option', { value: '', text: '(고르기)' }), ...PRESETS.map(([f, t]) => h('option', { value: f, text: `${t}   ${f}` })));
    const comma = h('input', { id: 'fm-comma', type: 'checkbox', checked: format.comma });
    const decimals = h('select', { id: 'fm-decimals' }, h('option', { value: '', text: '자동 (최대 6자리)' }),
      ...[0, 1, 2, 3, 4, 5, 6, 7, 8].map(n => h('option', { value: String(n), text: `${n}자리` })));
    decimals.value = format.decimals === null ? '' : String(format.decimals);
    const preview = h('span', { id: 'fm-preview', class: 'ro' });
    const where = h('div', { class: 'info', id: 'fm-where', text: `이 칸: ${colName(at.cell.col)}${at.cell.row + 1}   (왼쪽 위 칸이 A1, 위쪽·왼쪽·아래쪽·오른쪽은 ABOVE LEFT BELOW RIGHT)` });
    const help = h('div', { class: 'info', id: 'fm-help', text: `함수: ${FUNCTION_HELP}` });
    const fmt = () => ({ comma: comma.checked, decimals: decimals.value === '' ? null : Number(decimals.value) });
    const command = () => buildCommand(formula.value, fmt());
    const sync = () => {
      const bad = checkSyntax(formula.value);
      if (bad) { preview.textContent = bad; preview.dataset.error = '1'; return; }
      const r = previewFormula(editor, at.table, at.cell, command());
      preview.textContent = r.text;
      preview.dataset.error = r.error ? '1' : '';
    };
    preset.addEventListener('change', () => { if (preset.value) { formula.value = preset.value; sync(); } });
    for (const el of [formula, comma, decimals]) el.addEventListener('input', sync);
    decimals.addEventListener('change', sync);
    openDialog(editor, {
      id: 'formula-dialog', title: field ? '계산식 고치기' : '계산식', okLabel: field ? '고치기' : '넣기',
      rows: [row('계산식', formula), row('자주 쓰는 식', preset), row('1000 단위 쉼표', comma), row('소수점 아래', decimals), row('결과 미리 보기', preview), where, help],
      onApply: () => {
        const bad = checkSyntax(formula.value);
        if (bad) return bad;
        if (field) return editor.setFieldCommand(field.begin.c, command());
        const r = previewFormula(editor, at.table, at.cell, command());
        return editor.insertComputedField({ fieldType: 'FORMULA', command: command(), text: r.text });
      },
    });
    sync();
    formula.focus();
    formula.select();
  };
  editor.tableFormulaUi = { dialog };
  void M;
  return editor.tableFormulaUi;
}
