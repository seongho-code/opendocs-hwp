// Prints the gallery of js/shapelib.js as JSON: [{id, cat, name, text, width, height, shape}] at the width given as the
// first argument (HWPUNIT, default 8504 = 30 mm). Used by test_editor_drawlib.py (no DOM is needed).
import { ITEMS, buildShape } from '../src/opendocs_hwp/app/static/js/shapelib.js';

const width = Number(process.argv[2] || 8504);
const out = ITEMS.map(item => ({ id: item.id, cat: item.cat, name: item.name, ...buildShape(item, width) }));
process.stdout.write(JSON.stringify(out));
