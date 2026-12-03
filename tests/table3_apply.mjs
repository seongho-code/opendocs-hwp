// Run by tests/test_editor_table3.py with node: applies the table operations of js/tables3.js (the code the editor
// calls) to a model exported by the server and prints the changed model, so the server tests can save what the browser
// would send. Usage: node table3_apply.mjs <input.json>; input {model, ops: [...]}; output {model, results}.
import fs from 'node:fs';
import * as X from '../src/opendocs_hwp/app/static/js/tables3.js';
import * as T from '../src/opendocs_hwp/app/static/js/tables.js';
import { defaultChart, newChartItem } from '../src/opendocs_hwp/app/static/js/chart.js';
import { installTableEditing } from '../src/opendocs_hwp/app/static/js/table-editor.js';

const shapeKey = sh => JSON.stringify(Object.keys(sh).filter(k => k !== 'id' && k !== 'base' && k !== 'gap').sort().map(k => [k, sh[k]]));

class Host {
  constructor(doc) { this.doc = doc; }
  derive(table, baseId, changes) { // as Editor.derive
    const base = table[baseId] && !table[baseId].gap ? table[baseId] : null;
    if (!base) return baseId;
    const want = { ...base, ...changes };
    delete want.base;
    const key = shapeKey(want);
    if (key === shapeKey(base)) return baseId;
    const found = table.findIndex(sh => !sh.gap && shapeKey(sh) === key);
    if (found >= 0) return found;
    const id = table.length;
    table.push({ ...want, id, base: baseId });
    return id;
  }
}
installTableEditing(Host);

const input = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const model = input.model;
const host = new Host(model);
const results = [];

const tables = () => {
  const out = [];
  for (const sec of model.sections) for (let pi = 0; pi < sec.paragraphs.length; pi++) {
    sec.paragraphs[pi].items.forEach((it, ii) => { if (it.kind === 'table') out.push({ sec, pi, ii, table: it }); });
  }
  return out;
};

for (const op of input.ops) {
  const at = tables()[op.table ?? 0];
  const t = at.table;
  let res;
  if (op.op === 'preset') {
    const preset = X.PRESETS.find(p => p.id === op.id);
    const opts = { ...X.presetOptions(preset), ...(op.opts || {}) };
    at.sec.paragraphs[at.pi].items[at.ii] = X.applyPreset(t, preset, opts, host);
    res = true;
  } else if (op.op === 'turn') {
    const r = X.turnTable(t, op.kind, op.rect || null, host);
    if (r.error) res = { error: r.error };
    else { at.sec.paragraphs[at.pi].items[at.ii] = r.table; res = true; }
  } else if (op.op === 'fill') {
    const plan = X.fillPlan(t, op.rect, op.opts || {});
    if (plan.error) res = { error: plan.error };
    else { at.sec.paragraphs[at.pi].items[at.ii] = X.writeCells(t, plan.writes); res = true; }
  } else if (op.op === 'numfmt') {
    const rect = op.rect ? T.cellsIn(t, op.rect) : T.cellList(t);
    const plan = X.numberFormatPlan(rect, op.opts || {});
    if (!plan.writes.length) res = { error: 'nothing', numbers: plan.numbers };
    else { at.sec.paragraphs[at.pi].items[at.ii] = X.writeCells(t, plan.writes); res = true; }
  } else if (op.op === 'chart') {
    const data = X.chartData(t, op.rect || null, op.opts || {});
    if (data.error) res = { error: data.error };
    else {
      const p = at.sec.paragraphs[at.pi];
      const chart = { ...defaultChart(op.type || 'col'), title: op.title || '', categories: data.categories, series: data.series };
      if (chart.type === 'pie') chart.series = chart.series.slice(0, 1);
      const item = newChartItem(p.ecs, chart);
      at.sec.paragraphs.splice(at.pi + 1, 0, { ps: p.ps, st: p.st, pageBreak: false, columnBreak: false, ecs: p.ecs, items: [item], tmp: `${item.tmp}p` });
      res = true;
    }
  } else {
    res = { error: `unknown op ${op.op}` };
  }
  results.push(res);
}
console.log(JSON.stringify({ model, results }));
