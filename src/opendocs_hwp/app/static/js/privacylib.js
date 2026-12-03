// 개인 정보 찾기 (보안 > 개인 정보 보호): the patterns and checks, with no DOM, so they can be tested alone (node).
//
// The patterns are conservative on purpose: a plain number must not match. Where a number has a check, the check is used
// (카드 번호: Luhn, 주민등록번호 without hyphen: the check digit); where it has none (계좌, 여권, 면허) the shape is strict or a
// keyword in front is needed. What 한글's own 개인 정보 보호 looks for is not public; this list is this editor's.

export const KINDS = [
  { id: 'rrn', label: '주민등록번호' },
  { id: 'frn', label: '외국인등록번호' },
  { id: 'mobile', label: '휴대전화 번호' },
  { id: 'phone', label: '전화 번호' },
  { id: 'email', label: '전자 메일' },
  { id: 'card', label: '신용카드 번호' },
  { id: 'passport', label: '여권 번호' },
  { id: 'license', label: '운전면허 번호' },
  { id: 'account', label: '계좌 번호' },
  { id: 'ip', label: 'IP 주소' },
  { id: 'birth', label: '생년월일' },
];
export const KIND_LABEL = Object.fromEntries(KINDS.map(k => [k.id, k.label]));
export const DEFAULT_ON = Object.fromEntries(KINDS.map(k => [k.id, true]));
export const MAX_MATCHES = 5000;
export const MAX_CUSTOM = 20;
export const MAX_PATTERN = 200;

const digits = s => s.replace(/\D/g, '');

// 주민등록번호 check digit: weights 2..9,2..5 over the first 12 digits; (11 - sum % 11) % 10. 외국인등록번호 adds 2 more (mod 10).
export function rrnCheck(num, foreign = false) {
  const d = digits(num);
  if (d.length !== 13) return false;
  const w = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5];
  let sum = 0;
  for (let i = 0; i < 12; i++) sum += Number(d[i]) * w[i];
  let c = (11 - (sum % 11)) % 10;
  if (foreign) c = (c + 2) % 10;
  return c === Number(d[12]);
}

export function luhn(num) {
  const d = digits(num);
  if (d.length < 13 || d.length > 19) return false;
  let sum = 0;
  let dbl = false;
  for (let i = d.length - 1; i >= 0; i--) {
    let n = Number(d[i]);
    if (dbl) { n *= 2; if (n > 9) n -= 9; }
    sum += n;
    dbl = !dbl;
  }
  return sum % 10 === 0;
}

const validDate = (y, m, d) => {
  const t = new Date(Date.UTC(y, m - 1, d));
  return t.getUTCFullYear() === y && t.getUTCMonth() === m - 1 && t.getUTCDate() === d;
};

const NOT_DIGIT_BEFORE = '(?<![\\d])';
const NOT_DIGIT_AFTER = '(?![\\d])';
const SEP = '[-‐‑–. ]';

// Each detector: {kind, re, accept(match, opts) → {a, b} | boolean}. `a`/`b` are offsets inside the match when only a part is the item.
const DETECTORS = [
  {
    kind: 'rrn',
    re: new RegExp(`${NOT_DIGIT_BEFORE}(\\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\\d|3[01])(-?)([1-48-9])(\\d{6})${NOT_DIGIT_AFTER}`, 'g'),
    accept: (m, o) => {
      if (!validDate(2000 + Number(m[1]), Number(m[2]), Number(m[3])) && !validDate(1900 + Number(m[1]), Number(m[2]), Number(m[3]))) return false;
      // with the hyphen the shape is enough unless the check is asked for; without it only a number with a good check digit is one
      return m[4] ? (!o.checkDigit || rrnCheck(m[0])) : rrnCheck(m[0]);
    },
  },
  {
    kind: 'frn',
    re: new RegExp(`${NOT_DIGIT_BEFORE}(\\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\\d|3[01])(-?)([5-8])(\\d{6})${NOT_DIGIT_AFTER}`, 'g'),
    accept: (m, o) => {
      if (!validDate(2000 + Number(m[1]), Number(m[2]), Number(m[3])) && !validDate(1900 + Number(m[1]), Number(m[2]), Number(m[3]))) return false;
      return m[4] ? (!o.checkDigit || rrnCheck(m[0], true)) : rrnCheck(m[0], true);
    },
  },
  {
    kind: 'card',
    re: new RegExp(`${NOT_DIGIT_BEFORE}(?:\\d{4}([- ])\\d{4}\\1\\d{4}\\1\\d{4}|\\d{4}([- ])\\d{6}\\2\\d{5}|\\d{15,16})${NOT_DIGIT_AFTER}(?!-\\d)`, 'g'),
    accept: m => luhn(m[0]),
  },
  {
    kind: 'mobile',
    re: new RegExp(`(?<![\\d-])(?:\\+82[- ]?)?0?1[016-9]([- .]?)\\d{3,4}\\1\\d{4}${NOT_DIGIT_AFTER}(?!-\\d)`, 'g'),
    accept: m => /^(?:\+82)/.test(m[0]) || m[0].startsWith('01'),
  },
  {
    kind: 'phone',
    re: new RegExp(`(?<![\\d-])(?:\\(?0(?:2|[3-6][1-5]|70)\\)?)([- .)]\\s?)\\d{3,4}\\1?[- .]?\\d{4}${NOT_DIGIT_AFTER}(?!-\\d)`, 'g'),
    accept: () => true,
  },
  {
    kind: 'email',
    re: /(?<![A-Za-z0-9._%+-])[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.[A-Za-z]{2,24}(?![A-Za-z0-9])/g,
    accept: () => true,
  },
  {
    kind: 'passport',
    re: /(?<![A-Za-z0-9])(?:[MSROD]\d{8}(?!\d)|(?<=여권(?:\s?번호)?\s?[:：]?\s?)[A-Z]\d{7,8}(?!\d))/g,
    accept: () => true,
  },
  {
    kind: 'license',
    re: new RegExp(`${NOT_DIGIT_BEFORE}(?:(?:서울|부산|경기|강원|충북|충남|전북|전남|경북|경남|제주|대구|인천|광주|대전|울산)\\s?)?\\d{2}-\\d{2}-\\d{6}-\\d{2}${NOT_DIGIT_AFTER}`, 'g'),
    accept: () => true,
  },
  {
    kind: 'ip',
    re: /(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?![\d.]\d|\d)/g,
    accept: m => m[0] !== '0.0.0.0',
  },
  {
    kind: 'account',
    // three or four hyphenated groups of 10-14 digits, or 10-14 digits after 계좌 / a bank name
    re: new RegExp(`(?<![\\d-])(?:\\d{2,6}-\\d{2,6}-\\d{2,8}(?:-\\d{1,3})?|(?<=(?:계좌(?:\\s?번호)?|은행|농협|국민|신한|우리|하나|기업|새마을금고|우체국|카카오뱅크|토스뱅크|케이뱅크)\\s?[:：]?\\s?)\\d{10,14})${NOT_DIGIT_AFTER}(?!-\\d)`, 'g'),
    accept: m => {
      const n = digits(m[0]).length;
      return n >= 10 && n <= 14;
    },
  },
  {
    kind: 'birth',
    re: new RegExp(`(?:생년월일|생\\s?일|출생(?:일)?|birth(?:\\s?date|day)?|DOB)[\\s:：()]*((?:19|20)\\d{2}\\s?[-./년]\\s?(?:1[0-2]|0?[1-9])\\s?[-./월]\\s?(?:[12]\\d|3[01]|0?[1-9])(?!\\d)(?:\\s?일)?)`, 'gi'),
    accept: m => {
      const [y, mo, d] = m[1].match(/\d+/g).map(Number);
      return validDate(y, mo, d) ? { a: m[0].length - m[1].length, b: m[0].length } : false;
    },
  },
];

// A date anywhere (생년월일 without a keyword): off unless asked for.
const ANY_DATE = {
  kind: 'birth',
  re: /(?<![\d])(?:19|20)\d{2}\s?[-./년]\s?(?:1[0-2]|0?[1-9])\s?[-./월]\s?(?:[12]\d|3[01]|0?[1-9])(?!\d)(?:\s?일)?/g,
  accept: m => {
    const [y, mo, d] = m[0].match(/\d+/g).map(Number);
    return validDate(y, mo, d);
  },
};

// ---------------------------------------------------------------- custom patterns --

// Check a user pattern: {name, type: 'literal' | 'regex', pattern}. Returns {re} or {error}.
export function compileCustom(c) {
  if (!c || typeof c.pattern !== 'string' || !c.pattern) return { error: '찾을 내용을 쓰세요.' };
  if (c.pattern.length > MAX_PATTERN) return { error: `패턴은 ${MAX_PATTERN}자까지입니다.` };
  try {
    const src = c.type === 'regex' ? c.pattern : c.pattern.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const re = new RegExp(src, 'gu');
    if (re.test('')) return { error: '빈 글에 맞는 패턴은 쓸 수 없습니다.' };
    re.lastIndex = 0;
    // nested quantifiers like (a+)+ can run for minutes: the pattern is refused when a short probe takes long
    if (c.type === 'regex' && /\([^()]*[+*][^()]*\)[+*{]/.test(c.pattern)) return { error: '반복이 겹친 패턴은 쓸 수 없습니다.' };
    return { re };
  } catch (err) {
    return { error: `정규식이 올바르지 않습니다: ${err.message}` };
  }
}

export function cleanCustom(list) {
  if (!Array.isArray(list)) return [];
  const out = [];
  for (const c of list.slice(0, MAX_CUSTOM)) {
    if (!c || typeof c !== 'object') continue;
    const item = { name: String(c.name || '').slice(0, 30), type: c.type === 'regex' ? 'regex' : 'literal', pattern: String(c.pattern || ''), on: c.on !== false };
    if (!compileCustom(item).error) out.push(item);
  }
  return out;
}

// ----------------------------------------------------------------------- scanning --

// Every item in `text`: [{kind, name?, a, b, text}] in text order. `opts`: {kinds: {id: bool}, checkDigit, anyDate, custom: [...]}.
// Where two kinds overlap, the one found first in DETECTORS wins (a phone number is not also an account number).
export function scanText(text, opts = {}) {
  const on = opts.kinds || DEFAULT_ON;
  const found = [];
  const detectors = DETECTORS.filter(d => on[d.kind]);
  if (opts.anyDate && on.birth) detectors.push(ANY_DATE);
  for (const d of detectors) {
    d.re.lastIndex = 0;
    for (let m = d.re.exec(text); m; m = d.re.exec(text)) {
      const r = d.accept(m, opts);
      if (r) {
        const a = m.index + (r === true ? 0 : r.a);
        const b = m.index + (r === true ? m[0].length : r.b);
        found.push({ kind: d.kind, a, b, text: text.slice(a, b) });
      }
      if (m[0] === '') d.re.lastIndex++;
      if (found.length > MAX_MATCHES) break;
    }
  }
  for (const c of opts.custom || []) {
    if (c.on === false) continue;
    const { re } = compileCustom(c);
    if (!re) continue;
    for (let m = re.exec(text); m; m = re.exec(text)) {
      if (m[0] === '') { re.lastIndex++; continue; }
      found.push({ kind: 'custom', name: c.name || c.pattern, a: m.index, b: m.index + m[0].length, text: m[0] });
      if (found.length > MAX_MATCHES) break;
    }
  }
  // earlier detectors win overlaps; a custom pattern never loses to a built-in one
  const rank = f => (f.kind === 'custom' ? -1 : KINDS.findIndex(k => k.id === f.kind));
  found.sort((x, y) => rank(x) - rank(y) || x.a - y.a);
  const kept = [];
  for (const f of found) if (!kept.some(k => f.a < k.b && k.a < f.b)) kept.push(f);
  return kept.sort((x, y) => x.a - y.a).slice(0, MAX_MATCHES);
}

// ------------------------------------------------------------------------ masking --

// `text` with its letters and digits replaced by `char`, the first `keep` of them left; separators (- . @ space) stay.
export function maskText(text, { char = '*', keep = 0 } = {}) {
  let left = Math.max(0, Math.floor(keep) || 0);
  let out = '';
  for (const ch of text) {
    if (/[\p{L}\p{N}]/u.test(ch)) {
      if (left > 0) { out += ch; left--; } else out += char;
    } else out += ch;
  }
  return out;
}

export function checkMask(char, keep) {
  const c = [...String(char ?? '')];
  if (c.length !== 1 || /[\p{L}\p{N}\s]/u.test(c[0]) || c[0].charCodeAt(0) < 33) return { error: '가림 글자는 숫자·글자·빈칸이 아닌 한 글자여야 합니다.' };
  const k = Number(keep);
  if (!Number.isInteger(k) || k < 0 || k > 20) return { error: '남길 글자 수는 0에서 20 사이의 정수입니다.' };
  return { char: c[0], keep: k };
}
