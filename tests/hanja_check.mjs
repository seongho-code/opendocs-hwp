// Runs js/hanjalib.js on the data and the cases that tests/test_hanja.py gives on stdin.
import { readFileSync } from 'node:fs';
import * as L from '../src/opendocs_hwp/app/static/js/hanjalib.js';

const { path, texts, words, runs } = JSON.parse(readFileSync(0, 'utf8'));
const data = L.parseData(readFileSync(path, 'utf8'));
process.stdout.write(JSON.stringify({
  hangul: texts.map(t => L.toHangul(data, t)),
  candidates: words.map(w => L.candidates(data, w)),
  before: runs.map(r => L.wordBefore(data, r)),
  inside: runs.map(r => L.wordsIn(data, r)),
}));
