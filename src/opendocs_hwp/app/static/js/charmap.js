// The data of the 문자표 (special characters) and 날짜/시간 dialogs of js/marks.js: categories like 한글's
// 문자표, the recently used characters (kept in this browser only) and the date/time formats.

const range = (from, to) => {
  let s = '';
  for (let c = from; c <= to; c++) s += String.fromCodePoint(c);
  return s;
};

// [id, label, characters]. Characters a font lacks show as boxes; 한글's own table has the same limit.
const GROUPS = [
  ['symbols', '기호', '※☆★○●◎◇◆□■△▲▽▼◁◀▷▶♤♠♡♥♧♣⊙◈▣◐◑▒▤▥▨▧▦▩♨☏☎☜☞¶†‡↕↗↙↖↘♩♪♬㉿㈜№㏇™㏂㏘℡®ªº' +
    '·‥…¨〃­―∥＼∼‘’“”〔〕〈〉《》「」『』【】＋－＜＝＞±×÷≠≤≥∞∴♂♀∠⊥⌒∂∇≡≒§'],
  ['shapes', '도형', '■□▢▣▤▥▦▧▨▩▪▫▬▭▮▯▰▱▲△▴▵▶▷▸▹►▻▼▽▾▿◀◁◂◃◄◅◆◇◈◉◊○◌◍◎●◐◑◒◓◔◕◖◗◘◙◚◛◜◝◞◟◠◡' +
    '◢◣◤◥◦◧◨◩◪◫◬◭◮◯☀☁☂☃☄★☆☇☈☉☊☋☌☍☎☏☐☑☒☓☔☕☖☗☘☙☚☛☜☝☞☟♠♡♢♣♤♥♦♧'],
  ['circled', '원/괄호 문자', range(0x2460, 0x2473) + range(0x2474, 0x2487) + range(0x249c, 0x24b5) + range(0x24d0, 0x24e9) +
    range(0x3260, 0x327b) + range(0x3200, 0x321b) + range(0x3251, 0x325f) + range(0x32b1, 0x32bf)],
  ['roman', '로마 숫자', range(0x2160, 0x216b) + range(0x2170, 0x217b)],
  ['arrows', '화살표', '←↑→↓↔↕↖↗↘↙⇐⇑⇒⇓⇔⇕⇖⇗⇘⇙↩↪↺↻↰↱↲↳↴↵⇄⇅⇆⇇⇈⇉⇊⇋⇌➔➘➙➚➛➜➝➞➟➠➡➢➣➤➥➦➧➨➩➪' +
    '↜↝↞↟↠↡↢↣↤↥↦↧↨⇠⇡⇢⇣☜☞☝☟'],
  ['math', '수학 기호', '±×÷≠≤≥≒≡≪≫√∝∞∴∵∠⊥⌒∂∇∈∋⊆⊇⊂⊃∪∩∧∨¬∀∃∫∬∭∮∑∏∥∼≈≅≃≦≧≶≷⊕⊗⊙∟∡∢△' +
    '½⅓⅔¼¾⅛⅜⅝⅞⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ₀₁₂₃₄₅₆₇₈₉∅℃℉°′″‰‱'],
  ['units', '단위', range(0x3380, 0x33dd) + '℃℉Å㏊ℓΩ℧‰‱′″'],
  ['greek', '그리스 문자', range(0x391, 0x3a1) + range(0x3a3, 0x3a9) + range(0x3b1, 0x3c1) + range(0x3c3, 0x3c9)],
  ['latin', '라틴 확장', 'ÆÐªĦĲĿŁØŒºÞŦŊæđðħıĳĸŀłøœßþŧŋŉÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖÙÚÛÜÝàáâãäåçèéêëìíîïñòóôõöùúûüýÿ'],
  ['jamo', '한글 자모', range(0x3131, 0x3163)],
  ['jamo-old', '한글 낱자 (초성·중성·종성)', range(0x1100, 0x1112) + range(0x1161, 0x1175) + range(0x11a8, 0x11c2)],
  ['kana', '일본어', range(0x3041, 0x3093) + range(0x30a1, 0x30f6)],
  ['box', '괘선', range(0x2500, 0x257f)],
  ['hanja', '자주 쓰는 한자', '一二三四五六七八九十百千萬億年月日時分秒上下中左右大小多少山川天地人心手足口目耳名文字語學校教生活國民韓'],
  ['currency', '화폐 기호', '￦￡￠￥$€£¥¢₩₤₣₱₹₽₿¤'],
  ['punct', '문장 부호', '。、，．・：；？！゛゜´｀¨＾￣＿ヽヾゝゞ〃仝々〆〇ー―‐／＼～∥｜…‥‘’“”（）〔〕［］｛｝〈〉《》「」『』【】'],
];

export function charGroups() {
  return GROUPS.map(([id, label, chars]) => ({ id, label, chars: [...new Set([...chars])].join('') }));
}

const KEY = 'opendocs-charmap-recent';
const MAX_RECENT = 32;

export function recentChars() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '[]');
    return Array.isArray(raw) ? raw.filter(c => typeof c === 'string').join('') : '';
  } catch (err) {
    return '';
  }
}

export function rememberChars(text) {
  try {
    const list = [...text, ...[...recentChars()]];
    localStorage.setItem(KEY, JSON.stringify([...new Set(list)].slice(0, MAX_RECENT)));
  } catch (err) { /* storage may be unavailable */ }
}

// -- date and time: one format is [label, fn(parts)] ------------------------------------------------

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];
const pad = n => String(n).padStart(2, '0');

export function dateParts(d) {
  const hour = d.getHours();
  return {
    y: d.getFullYear(), m: d.getMonth() + 1, d: d.getDate(), wd: WEEKDAYS[d.getDay()], hour, min: d.getMinutes(),
    sec: d.getSeconds(), ampm: hour < 12 ? '오전' : '오후', h12: hour % 12 === 0 ? 12 : hour % 12,
  };
}

export const DATE_FORMATS = [
  ['2026년 12월 3일 목요일', t => `${t.y}년 ${t.m}월 ${t.d}일 ${t.wd}요일`],
  ['2026년 12월 3일', t => `${t.y}년 ${t.m}월 ${t.d}일`],
  ['2026-12-03', t => `${t.y}-${pad(t.m)}-${pad(t.d)}`],
  ['2026. 12. 3.', t => `${t.y}. ${t.m}. ${t.d}.`],
  ['2026. 12. 3. (목)', t => `${t.y}. ${t.m}. ${t.d}. (${t.wd})`],
  ['2026/12/03', t => `${t.y}/${pad(t.m)}/${pad(t.d)}`],
  ['26. 12. 3.', t => `${String(t.y).slice(-2)}. ${t.m}. ${t.d}.`],
  ['12월 3일', t => `${t.m}월 ${t.d}일`],
  ['목요일', t => `${t.wd}요일`],
  ['오후 3:05', t => `${t.ampm} ${t.h12}:${pad(t.min)}`],
  ['오후 3시 5분', t => `${t.ampm} ${t.h12}시 ${t.min}분`],
  ['15:05', t => `${pad(t.hour)}:${pad(t.min)}`],
  ['15:05:09', t => `${pad(t.hour)}:${pad(t.min)}:${pad(t.sec)}`],
  ['2026년 12월 3일 오후 3:05', t => `${t.y}년 ${t.m}월 ${t.d}일 ${t.ampm} ${t.h12}:${pad(t.min)}`],
  ['2026-12-03 15:05', t => `${t.y}-${pad(t.m)}-${pad(t.d)} ${pad(t.hour)}:${pad(t.min)}`],
];

// The text of format `f` ([label, fn]) at time `d`.
export function formatDate(f, d = new Date()) {
  return f[1](dateParts(d));
}
