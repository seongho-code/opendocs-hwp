// Run by tests/test_editor_chart2_draw.py with node: the SVG that js/chartsvg.js draws for a chart model on stdin
// (a JSON list of [name, model]); prints, per chart, counts of the SVG elements and a few facts (NaN anywhere, number
// formats, scales).
import fs from 'node:fs';
import * as D from '../src/opendocs_hwp/app/static/js/chartsvg.js';

const specs = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = {};
for (const [name, chart] of specs.charts) {
  const svg = D.chartSvg(chart, 32250, 18750, 'sans-serif');
  const count = tag => (svg.match(new RegExp(`<${tag}[ >/]`, 'g')) || []).length;
  out[name] = {
    rect: count('rect'), path: count('path'), circle: count('circle'), line: count('line'), polygon: count('polygon'), polyline: count('polyline'), text: count('text'),
    nan: /NaN|undefined|Infinity/.test(svg), parts: [...new Set([...svg.matchAll(/data-part="([\w-]+)"/g)].map(m => m[1]))].sort(),
    texts: [...svg.matchAll(/<text [^>]*>([^<]*)<\/text>/g)].map(m => m[1]),
    fills: [...new Set([...svg.matchAll(/fill="(#[0-9a-f]{6})"/g)].map(m => m[1]))],
    len: svg.length,
    rectX: [...new Set([...svg.matchAll(/<rect [^>]*?x="(-?[\d.]+)"/g)].map(m => m[1]))],
  };
}
const nf = {};
for (const [v, code] of specs.formats || []) nf[`${v}|${code}`] = D.formatNumber(v, code);
out.__formats = nf;
const sc = D.valueScale(0, 1000, { log: true });
out.__log = { min: sc.min, max: sc.max, ticks: sc.ticks, p: sc.pos(10) };
const lin = D.valueScale(1, 9, { min: 0, max: 10, major: 5 });
out.__lin = { ticks: lin.ticks, p: lin.pos(5) };
const rev = D.valueScale(0, 10, { reverse: true });
out.__rev = rev.pos(0);
console.log(JSON.stringify(out));
