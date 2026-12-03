// Run by tests/test_editor_docfields.py with node: the formula language of js/formula.js on a small table.
import * as F from '../src/opendocs_hwp/app/static/js/formula.js';

// A B C
// 1 | 10  | 20   | 30
// 2 | 1,5 | 2.5  | text
// 3 |     | -4   | (7)
const grid = [['10', '20', '30'], ['1,5', '2.5', 'text'], ['', '-4', '(7)']];
const env = (row, col, extra = {}) => ({
  rows: 3, cols: 3, row, col, number: (r, c) => F.parseCellNumber(grid[r][c]), ...extra,
});
const results = {};
const ev = (key, text, e = env(2, 0)) => {
  try { results[key] = F.evaluate(text, e); } catch (err) { results[key] = err instanceof F.FormulaError ? `!${err.message}` : `EXC ${err.message}`; }
};
ev('sum', '=SUM(A1:A3)');
ev('sum2', '=SUM(A1:C1)');
ev('mul', '=B1*C1');
ev('prec', '=1+2*3^2');
ev('neg', '=-A1+B1');
ev('avgAbove', '=AVG(ABOVE)', env(2, 1));
ev('avgLeft', '=AVERAGE(LEFT)', env(0, 2));
ev('sumLeft', '=SUM(LEFT)', env(0, 2));
ev('sumRight', '=sum(right)', env(0, 0));
ev('sumBelow', '=SUM(BELOW)', env(0, 1));
ev('max', '=MAX(A1:C3)');
ev('min', '=MIN(A1:C3)');
ev('count', '=COUNT(A1:C3)');
ev('prod', '=PRODUCT(A1:B1)');
ev('round', '=ROUND(B2/3,2)');
ev('roundNeg', '=ROUND(-2.5)');
ev('roundup', '=ROUNDUP(2.11,1)');
ev('rounddown', '=ROUNDDOWN(2.99,1)');
ev('mod', '=MOD(-7,3)');
ev('if', '=IF(A1>B1,1,2)');
ev('ifTrue', '=IF(A1<B1,A1,B1)');
ev('pow', '=POW(2,10)');
ev('pct', '=A1*50%');
ev('sqrt', '=SQRT(16)');
ev('textCell', '=C2+1');
ev('divZero', '=A1/0');
ev('outside', '=D1');
ev('outsideRange', '=SUM(A1:A9)');
ev('badFn', '=NOPE(1)');
ev('syntax', '=1+');
ev('unclosed', '=SUM(A1');
ev('weird', '=1 $ 2');
ev('semicolon', '=SUM(A1;B1)');

const fmt = {
  plain: F.formatNumber(1234.5),
  comma: F.formatNumber(1234567.891, { comma: true, decimals: null }),
  fixed: F.formatNumber(1234.5, { comma: true, decimals: 2 }),
  zero: F.formatNumber(2.5, { comma: false, decimals: 0 }),
  small: F.formatNumber(1 / 3, { comma: false, decimals: null }),
  negZero: F.formatNumber(-0.001, { comma: false, decimals: 1 }),
  parsed: [F.parseFormat('#,##0.00'), F.parseFormat('G'), F.parseFormat('0'), F.parseFormat('')],
  text: [F.formatText({ comma: true, decimals: 2 }), F.formatText({ comma: false, decimals: null }), F.formatText({ comma: true, decimals: 0 })],
  cmd: F.buildCommand('SUM(A1:A3)', { comma: true, decimals: 2 }),
  back: F.parseCommand('=SUM(A1:A3);#,##0.00'),
  noFmt: F.parseCommand('=A1+B1'),
  refs: F.referencedRefs('=SUM(A1:B2)+C3'),
  names: [F.colName(0), F.colName(25), F.colName(26), F.colName(701)],
  syntaxOk: F.checkSyntax('=SUM(A1:A3)'),
  syntaxBad: F.checkSyntax('=SUM('),
  shown: F.resultText('=SUM(A1:A3);#,##0.00', env(2, 0)),
  shownErr: F.resultText('=A1/0', env(2, 0)),
};
console.log(JSON.stringify({ results, fmt }));
