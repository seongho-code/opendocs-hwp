// 문단 정렬 and 블록 계산 without the DOM (tested by tests/find_check.mjs).

const SEPS = { tab: /\t/, comma: /[,，]/, space: /[ \t ]+/ };

// The text a paragraph is sorted by: the whole line, or its `field`-th (1-based) field split at tab / comma / space.
export function sortKey(text, { by = 'line', field = 1, sep = 'tab' } = {}) {
  if (by !== 'field') return text.trim();
  const parts = text.trim().split(SEPS[sep] || SEPS.tab);
  return (parts[Math.max(1, field) - 1] ?? '').trim();
}

// The order of `texts` as indexes: 가나다 (Korean collation); `numeric` compares digit runs by value; ties keep the original order.
export function sortOrder(texts, { descending = false, numeric = false, by = 'line', field = 1, sep = 'tab' } = {}) {
  const coll = new Intl.Collator('ko', { numeric });
  const keys = texts.map(t => sortKey(t, { by, field, sep }));
  const idx = texts.map((_, i) => i);
  idx.sort((x, y) => {
    // an empty key always goes last, ascending or not
    if (!keys[x] !== !keys[y]) return keys[x] ? -1 : 1;
    const c = coll.compare(keys[x], keys[y]);
    return (descending ? -c : c) || x - y;
  });
  return idx;
}

// Numbers in a text: 1,234.5 / -3 / −3 / (1,234) (a number in parentheses is negative, as in a ledger [추정]).
// A minus sign counts only when no letter or digit stands right before it ("2024-01-02" is 2024, 1, 2).
const NUM = /(?<![\p{L}\p{N}.])(\()?([-−–])?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)(\))?/gu;

export function numbersIn(text) {
  const out = [];
  let commas = false;
  for (const m of text.matchAll(NUM)) {
    let v = Number(m[3].replace(/,/g, ''));
    if (m[3].includes(',')) commas = true;
    if (m[2] || (m[1] && m[4])) v = -v;
    out.push(v);
  }
  return { numbers: out, commas };
}

const round = x => Number.parseFloat(x.toFixed(10));

export function calcNumbers(text) {
  const { numbers, commas } = numbersIn(text);
  const count = numbers.length;
  const sum = round(numbers.reduce((a, b) => a + b, 0));
  return { count, sum, avg: count ? round(sum / count) : 0, min: count ? Math.min(...numbers) : 0, max: count ? Math.max(...numbers) : 0, commas };
}

// 1234567.5 → "1,234,567.5" (at most 6 decimals) when `commas`.
export function formatNumber(v, commas = false) {
  const s = round(v).toFixed(6).replace(/\.?0+$/, '');
  if (!commas) return s;
  const [i, d] = s.split('.');
  return i.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (d ? `.${d}` : '');
}
