// 한글 <-> 한자 without the editor: reading the data of GET /api/hanja (opendocs_hwp/hanja, made by
// tools/make_hanja_data.py from libhangul's hanja dictionary, BSD 3-clause), the readings of 한자 with 두음 법칙 and the
// words of a 한글 text. The same rules as opendocs_hwp/hanja/__init__.py (tests/test_hanja.py compares the two).

export const WORD_MAX = 4;

const NIEUN = 2;
const RIEUL = 5;
const IEUNG = 11;

// [초성, 중성, 종성] of a 한글 syllable, or null.
function parts(s) {
  const c = (s || '').charCodeAt(0) - 0xac00;
  return c >= 0 && c < 11172 ? [Math.floor(c / 588), Math.floor((c % 588) / 28), c % 28] : null;
}

// The syllable as written at the start of a word (두음 법칙): 녀→여, 료→요, 로→노.
export function initial(s) {
  const p = parts(s);
  if (!p) return s;
  let [cho] = p;
  const [, jung, jong] = p;
  if (cho === NIEUN && [6, 12, 17, 20].includes(jung)) cho = IEUNG;
  else if (cho === RIEUL && [2, 6, 7, 12, 17, 20].includes(jung)) cho = IEUNG;
  else if (cho === RIEUL && [0, 1, 8, 11, 13, 18].includes(jung)) cho = NIEUN;
  return String.fromCharCode(0xac00 + cho * 588 + jung * 28 + jong);
}

// 렬·률 after a vowel or ㄴ are written 열·율.
function inside(r, previous) {
  if (r !== '렬' && r !== '률') return r;
  const p = parts(previous);
  return p && (p[2] === 0 || p[2] === 4) ? initial(r) : r;
}

// 不 is read 부 before ㄷ and ㅈ.
function bu(run, out) {
  for (let i = 0; i + 1 < run.length; i++) {
    const n = parts(out[i + 1]);
    if (run[i] === '不' && out[i] === '불' && n && (n[0] === 3 || n[0] === 12)) out[i] = '부';
  }
  return out;
}

export function derive(word, primary) {
  const out = [];
  [...word].forEach((c, i) => {
    const r = primary.get(c) ?? c;
    out.push(i === 0 ? initial(r) : inside(r, out[i - 1]));
  });
  return bu([...word], out).join('');
}

// Compatibility ideographs as the unified characters (one code unit each).
export const normalize = text => text.replace(/[\uF900-\uFAFF]/g, c => c.normalize('NFC'));

export function parseData(text) {
  const chars = new Map(); // reading -> [characters], common first
  const meanings = new Map(); // character + reading -> 'meaning,meaning'
  const readingsOf = new Map(); // character -> [readings]
  const fixed = new Map();
  const rows = [];
  let section = '';
  for (const line of text.split('\n')) {
    if (!line || line[0] === '#') continue;
    if (line[0] === '@') section = line.slice(1);
    else if (section === 'words') rows.push(line);
    else if (section === 'primary') {
      const c = [...line];
      for (let i = 0; i + 1 < c.length; i += 2) fixed.set(c[i], c[i + 1]);
    } else if (section === 'chars') {
      const [key, meant, bare, rare] = line.split('\t');
      const shown = chars.get(key) || [];
      chars.set(key, shown);
      for (const entry of meant.split(';')) {
        if (!entry) continue;
        const c = String.fromCodePoint(entry.codePointAt(0));
        shown.push(c);
        meanings.set(c + key, entry.slice(c.length));
      }
      shown.push(...bare);
      for (const c of [...shown, ...rare]) {
        const list = readingsOf.get(c);
        if (list) list.push(key);
        else readingsOf.set(c, [key]);
      }
    }
  }
  const primary = new Map();
  for (const [c, rs] of readingsOf) {
    const originals = rs.filter(r => !rs.some(o => o !== r && initial(o) === r));
    primary.set(c, fixed.get(c) || (originals.length === 1 ? originals[0] : rs[0]));
  }
  const words = new Map(); // reading -> [words], common first
  const readings = new Map(); // word -> reading
  for (const row of rows) {
    const other = row[0] === '!'; // another reading of the word: only for 한글 → 한자
    const eq = row.indexOf('=');
    const word = row.slice(other ? 1 : 0, eq < 0 ? row.length : eq);
    const reading = eq < 0 ? derive(word, primary) : row.slice(eq + 1);
    const list = words.get(reading);
    if (list) list.push(word);
    else words.set(reading, [word]);
    if (!other) readings.set(word, reading);
  }
  return { chars, meanings, readingsOf, primary, words, readings };
}

export const isHanja = (data, c) => data.primary.has(normalize(c));
export const isSyllable = c => c >= '가' && c <= '힣';

// One run of 한자 (an array of characters): the longest listed words left to right, other characters by their own reading.
function runReading(data, run) {
  const out = [];
  let i = 0;
  while (i < run.length) {
    let taken = 0;
    for (let n = Math.min(WORD_MAX, run.length - i); n > 1 && !taken; n--) {
      const reading = data.readings.get(run.slice(i, i + n).join(''));
      if (reading) {
        out.push(...reading);
        taken = n;
      }
    }
    if (!taken) {
      const r = data.primary.get(run[i]) ?? run[i];
      out.push(i === 0 ? derive(run[0], data.primary) : inside(r, out[i - 1]));
      taken = 1;
    }
    i += taken;
  }
  return bu(run, out).join('');
}

// [{from, to, out}] for the runs of 한자 in `text` (offsets in UTF-16 units; `out` has one syllable per character).
export function hanjaRuns(data, text) {
  const chars = [...normalize(text)];
  const runs = [];
  let at = 0;
  let run = null;
  const end = () => {
    if (run) runs.push({ from: run.from, to: at, out: runReading(data, run.chars) });
    run = null;
  };
  for (const c of chars) {
    if (data.primary.has(c)) {
      run = run || { from: at, chars: [] };
      run.chars.push(c);
    } else end();
    at += c.length;
  }
  end();
  return runs;
}

export function toHangul(data, text) {
  let out = '';
  let at = 0;
  for (const r of hanjaRuns(data, text)) {
    out += text.slice(at, r.from) + r.out;
    at = r.to;
  }
  return out + text.slice(at);
}

export function candidates(data, hangul) {
  return (hangul.length > 1 ? data.words.get(hangul) : data.chars.get(hangul)) || [];
}

// The meaning (훈) of `c` read as `syllable`, with the reading added ('나라 이름 한'), or '' when the data has none.
export function meaning(data, c, syllable) {
  const key = normalize(c);
  let reading = syllable;
  let m = data.meanings.get(key + reading);
  if (m === undefined) {
    reading = (data.readingsOf.get(key) || []).find(r => initial(r) === syllable || initial(syllable) === r);
    m = reading && data.meanings.get(key + reading);
  }
  return m ? m.split(',').map(g => `${g} ${syllable}`).join(', ') : '';
}

// The longest listed word (of 2 or more syllables) starting at `i` of the 한글 run, or 0.
function wordAt(data, run, i) {
  for (let n = Math.min(WORD_MAX, run.length - i); n > 1; n--) if (data.words.has(run.slice(i, i + n))) return n;
  return 0;
}

// The word to change before the caret in the 한글 `run` that ends there: the longest listed word (of the longest, the
// one nearest the caret), else the last syllable. {from, length}, or null.
export function wordBefore(data, run) {
  let best = null;
  for (let i = 0; i < run.length; i++) {
    for (let n = Math.min(WORD_MAX, run.length - i); n > 1; n--) {
      if (!data.words.has(run.slice(i, i + n))) continue;
      if (!best || n > best.length || (n === best.length && i + n > best.from + best.length)) best = { from: i, length: n };
      break;
    }
  }
  if (best) return best;
  return run && data.chars.has(run[run.length - 1]) ? { from: run.length - 1, length: 1 } : null;
}

// The listed words of a selected 한글 run, left to right: [{from, length}].
export function wordsIn(data, run) {
  const out = [];
  let i = 0;
  while (i < run.length) {
    const n = wordAt(data, run, i);
    if (n) out.push({ from: i, length: n });
    i += n || 1;
  }
  return out;
}

export const syllablesIn = (data, run) => [...run].map((c, i) => ({ from: i, length: 1 })).filter(w => data.chars.has(run[w.from]));
