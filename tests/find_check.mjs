// Run by tests/test_editor_find2.py with node: the matching engine of js/findlib.js and the pure parts of js/blocklib.js.
import * as F from '../src/opendocs_hwp/app/static/js/findlib.js';
import * as B from '../src/opendocs_hwp/app/static/js/blocklib.js';

const out = {};
const txt = (text, opts = {}) => F.compileQuery(opts.q ?? '', opts).find(text).map(m => text.slice(m.a, m.b));
const hits = (q, text, opts = {}) => txt(text, { ...opts, q });
const pos = (q, text, opts = {}) => F.compileQuery(q, opts).find(text).map(m => [m.a, m.b]);

out.basic = { plain: hits('문단', '첫 문단, 둘째 문단'), none: hits('zzz', 'abc'), empty: hits('', 'abc') };
out.case = { off: hits('word', 'Word word WORD'), on: hits('word', 'Word word WORD', { matchCase: true }) };
out.whole = {
  // 한글: a particle (조사) is part of the word, so 학교 is not found in 학교에서 [추정]
  particle: hits('학교', '학교에서 학교 학교, 학교.', { wholeWord: true }),
  loose: hits('학교', '학교에서 학교', {}),
  latin: hits('cat', 'cat concat cat. cat_1 (cat)', { wholeWord: true }),
  digit: hits('12', '12 123 a12 12.5', { wholeWord: true }),
  punctQuery: hits('(cat)', 'x(cat) (cat)', { wholeWord: true }),
};
out.nospace = {
  text: hits('한글 문서', '한글문서 한글  문서 한글 문서', { ignoreSpace: true }),
  off: hits('한글 문서', '한글문서 한글 문서'),
  queryNoSpace: hits('한글문서', '한글 문서', { ignoreSpace: true }),
  caseAndSpace: hits('a b', 'AB a  b', { ignoreSpace: true }),
};
out.choseong = {
  basic: hits('ㄱㄴ', '가나 그네 고니 다라 가', { choseong: true }),
  mixed: hits('가ㄴ', '가나 가다 각나', { choseong: true }),
  off: hits('ㄱㄴ', '가나 ㄱㄴ'),
  double: hits('ㄲ', '까 가 꼬', { choseong: true }),
  edge: hits('ㅎ', '힣 하 ㅎ 흐', { choseong: true }),
  word: hits('ㅎㄱ', '학교에서 학교 한글', { choseong: true, wholeWord: true }),
};
out.multi = {
  any: hits('사과, 배 ,포도', '사과와 배, 포도 귤', { multi: true }),
  longer: hits('사과,사과나무', '사과나무', { multi: true }),
  off: hits('사과,배', '사과,배 사과'),
  emptyItems: hits(',,', 'a,b', { multi: true }),
  order: pos('나,가', '가나', { multi: true }),
};
out.wild = {
  q: hits('가?다', '가나다 가다 가나나다', { mode: 'wild' }),
  star: hits('가*다', '가나다 가나나다', { mode: 'wild' }),
  literal: hits('a\\?b', 'a?b axb', { mode: 'wild' }),
  literalStar: hits('a\\*b', 'a*b axxb', { mode: 'wild' }),
  noCross: pos('a*b', 'a￼b ab', { mode: 'wild' }),
  groups: (() => { const q = F.compileQuery('(?)-*', { mode: 'wild' }); const m = q.find('(x)-yy')[0]; return q.expand('$2/$1', m); })(),
};
out.regex = {
  digits: hits('\\d+', 'a12 b345', { mode: 'regex' }),
  group: (() => { const q = F.compileQuery('(\\d+)-(\\d+)', { mode: 'regex' }); const m = q.find('x 12-34 y')[0]; return [q.expand('$2-$1', m), q.expand('[$&]', m), q.expand('$$1', m), q.expand('$9|', m)]; })(),
  caseI: hits('ABC', 'abc', { mode: 'regex' }),
  caseS: hits('ABC', 'abc ABC', { mode: 'regex', matchCase: true }),
  whole: hits('cat|dog', 'cat concat dog', { mode: 'regex', wholeWord: true }),
  zeroLen: hits('x*', 'abc', { mode: 'regex' }),
  unicode: hits('\\p{Script=Hangul}+', 'abc 한글 def', { mode: 'regex' }),
  bad: ['(', '[a-', '*a', 'a{2,1}', '\\', '(?<n'].map(q => { const c = F.compileQuery(q, { mode: 'regex' }); return [!!c.error, c.find('abc').length]; }),
  badMessage: F.compileQuery('(', { mode: 'regex' }).error,
  textIsLiteral: hits('(', 'a(b', {}),
  controlBlocks: pos('a.b', 'a￼b a-b', { mode: 'regex' }),
};
out.replaceText = (() => {
  const q = F.compileQuery('a.b', { mode: 'text' });
  return q.expand('$1', { text: 'a.b', groups: [] });
})();

// -- format conditions and the document search ----------------------------------------------------------------------
const charShapes = [
  { id: 0, bold: false, italic: false, underline: 'NONE', color: '#000000', faces: ['함초롬바탕', 'Times'], size: 1000, shade: null },
  { id: 1, bold: true, italic: false, underline: 'NONE', color: '#000000', faces: ['함초롬바탕', 'Times'], size: 1000, shade: null },
  { id: 2, bold: false, italic: true, underline: 'BOTTOM', color: '#FF0000', faces: ['맑은 고딕', 'Arial'], size: 1400, shade: null },
  { id: 3, bold: true, italic: false, underline: 'NONE', color: '#000000', faces: ['함초롬바탕', 'Times'], size: 1000, shade: '#FFFF00' },
];
const paraShapes = [{ align: 'JUSTIFY' }, { align: 'CENTER' }];
const P = (items, extra = {}) => ({ key: 'p', ps: 0, st: 0, ecs: 0, items, ...extra });
const doc = {
  charShapes, paraShapes, styles: [{ id: 0, name: '바탕글' }, { id: 1, name: '제목' }],
  sections: [{ paragraphs: [
    P([{ t: '굵은 글씨 ', cs: 1 }, { t: '보통 글씨 ', cs: 0 }, { t: '기울임 글씨', cs: 2 }]),
    P([{ t: '굵은 보통', cs: 1 }, { t: ' 이어서', cs: 3 }], { ps: 1, st: 1 }),
    P([{ t: '표 앞 ', cs: 0 }, { c: 'T', kind: 'table', cs: 0, lists: [{ paragraphs: [P([{ t: '칸 안의 글씨', cs: 1 }])] }] }, { t: ' 뒤', cs: 0 }]),
    P([{ t: '쪽 나눔', cs: 0 }], { pageBreak: true }),
  ] }, { paragraphs: [P([{ t: '둘째 구역', cs: 0 }, { c: 'B', kind: 'bookmark', cs: 0 }])] }],
};
const ctx = { cs: id => charShapes[id], ps: id => paraShapes[id], styleName: id => (doc.styles.find(s => s.id === id) || {}).name || '' };
const find = (spec) => F.findInDoc(doc, spec, ctx);
const show = r => r.matches.map(m => `${m.list}#${m.para}:${m.a}-${m.b}:${m.text}`);
const fmt = o => ({ bold: null, italic: null, underline: null, strike: null, color: null, face: '', size: null, shade: null, ...o });

out.format = {
  bold: show(find({ query: '', fmt: fmt({ bold: true }) })),
  boldText: show(find({ query: '글씨', fmt: fmt({ bold: true }) })),
  boldTextNone: show(find({ query: '보통', fmt: fmt({ bold: true }) })),
  notBold: show(find({ query: '글씨', fmt: fmt({ bold: false }) })),
  italicUnder: show(find({ query: '', fmt: fmt({ italic: true, underline: true }) })),
  color: show(find({ query: '', fmt: fmt({ color: '#ff0000' }) })),
  face: show(find({ query: '', fmt: fmt({ face: '맑은 고딕' }) })),
  latinFace: show(find({ query: '', fmt: fmt({ face: 'Arial' }) })),
  size: show(find({ query: '', fmt: fmt({ size: 14 }) })),
  shadeAny: show(find({ query: '', fmt: fmt({ shade: 'any' }) })),
  shadeColor: show(find({ query: '', fmt: fmt({ shade: '#ffff00' }) })),
  shadeNone: show(find({ query: '글씨', fmt: fmt({ shade: 'none', bold: true }) })),
  runsJoin: show(find({ query: '', fmt: fmt({ bold: true }), para: { style: '제목' } })),
  // a match that spans two shapes fails a condition that only one of them meets
  spanning: show(find({ query: '글씨 보통', fmt: fmt({ bold: true }) })),
  spanningFree: show(find({ query: '글씨 보통' })),
  align: show(find({ query: '', fmt: fmt({ bold: true }), para: { align: 'CENTER' } })),
  paraOnly: show(find({ query: '', para: { style: '제목' } })),
  paraText: show(find({ query: '이어서', para: { style: '제목' } })),
  paraTextOther: show(find({ query: '이어서', para: { style: '바탕글' } })),
  tableCell: show(find({ query: '칸', fmt: fmt({ bold: true }) })),
  none: show(find({ query: '', fmt: fmt({}) })),
  error: find({ query: '(', mode: 'regex' }).error,
  condition: [F.hasCharCondition(fmt({})), F.hasCharCondition(fmt({ size: 0 })), F.hasCharCondition(fmt({ bold: false })), F.hasCharCondition(null)],
  changes: F.shapeChanges({ bold: true, color: '#ff0000', face: 'X', size: 12.5, shade: 'none', underline: false }),
};

out.scope = {
  all: show(find({ query: '글씨' })).map(s => s.split(':')[0]),
  lists: [...new Set(show(find({ query: '칸' })).map(s => s.split('#')[0]))],
  secondSection: show(find({ query: '둘째 구역' })),
};
out.controls = Object.fromEntries(['table', 'bookmark', 'pagebreak', 'section', 'picture', 'note'].map(k => [k, F.findControls(doc, k).map(m => `${m.list}#${m.para}:${m.a}-${m.b}`)]));
out.controlKinds = F.CONTROL_KINDS.map(k => k[0]);
out.place = [F.placeOf(doc, 's0'), F.placeOf(doc, 'T:0')];

// -- 문단 정렬, 블록 계산 --------------------------------------------------------------------------------------------------
const order = (texts, o) => B.sortOrder(texts, o).map(i => texts[i]);
out.sort = {
  korean: order(['다람쥐', '가방', '나비', '라면', '가위', '마차'], {}),
  desc: order(['다람쥐', '가방', '나비'], { descending: true }),
  mixed: order(['b', '나', 'a', '가', 'B', 'A', '1', '다'], {}),
  numericOff: order(['file10', 'file2', 'file1'], {}),
  numericOn: order(['file10', 'file2', 'file1'], { numeric: true }),
  field: order(['x\t3\ta', 'y\t1\tb', 'z\t2\tc'], { by: 'field', field: 2, sep: 'tab' }),
  fieldNumeric: order(['x,10', 'y,9', 'z,100'], { by: 'field', field: 2, sep: 'comma', numeric: true }),
  fieldSpace: order(['a  나', 'b  가', 'c  다'], { by: 'field', field: 2, sep: 'space' }),
  missingField: order(['a,나', 'b', 'c,가'], { by: 'field', field: 2, sep: 'comma' }),
  missingFieldDesc: order(['a,나', 'b', 'c,가'], { by: 'field', field: 2, sep: 'comma', descending: true }),
  stable: B.sortOrder(['가 1', '가 2', '가 3'], { by: 'field', field: 1, sep: 'space' }),
  already: B.sortOrder(['가', '나', '다'], {}),
};
const calc = t => { const r = B.calcNumbers(t); return [r.count, r.sum, r.avg, r.min, r.max, r.commas]; };
out.calc = {
  simple: calc('1 2 3'),
  commas: calc('1,234 와 5,678.5'),
  negative: calc('-5 와 3 그리고 −2'),
  paren: calc('(1,000) 500'),
  dates: calc('2024-01-02'),
  none: calc('숫자 없음'),
  decimals: calc('0.1 0.2'),
  leadingDot: calc('.5 .25'),
  badComma: calc('1,23'),
  inWords: calc('A1 B22'),
  fmt: [B.formatNumber(1234567.5, true), B.formatNumber(1234567.5, false), B.formatNumber(0.30000000000000004), B.formatNumber(-1234, true), B.formatNumber(100), B.formatNumber(0)],
};

console.log(JSON.stringify(out));
