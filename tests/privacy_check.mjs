// Run by tests/test_editor_privacy.py with node: the patterns of js/privacylib.js on texts with known personal information and
// on plain numbers that must not match.
import * as P from '../src/opendocs_hwp/app/static/js/privacylib.js';

const kinds = (text, opts = {}) => P.scanText(text, opts).map(f => `${f.kind}:${f.text}`);
const out = {};

out.positive = {
  rrn: kinds('주민번호 900101-1234567 입니다'),
  frn: kinds('외국인등록번호 900101-5234567'),
  rrnNoHyphenBadCheck: kinds('9001011234567'),
  rrnNoHyphenGoodCheck: kinds('9001011234568'),
  rrnCheckOn: kinds('900101-1234567', { checkDigit: true }),
  rrnCheckOnGood: kinds('900101-1234568', { checkDigit: true }),
  mobile: kinds('010-1234-5678 / 01012345678 / 010.1234.5678 / +82 10-1234-5678'),
  phone: kinds('02-123-4567, 031-123-4567, (02) 1234-5678, 070-1234-5678'),
  email: kinds('hong.gildong+x@example.co.kr, a@b.c, x@@y.com'),
  card: kinds('4111-1111-1111-1111, 4111 1111 1111 1112, 4111111111111111, 3782-822463-10005'),
  account: kinds('110-123-456789, 123-456-7890, 계좌번호: 12345678901234, 국민 12345678901'),
  passport: kinds('여권 M12345678, 여권번호: A1234567, ZZ12345678, M1234567'),
  license: kinds('11-12-345678-90, 서울 11-12-345678-90'),
  ip: kinds('192.168.0.1, 10.0.0.255, 256.1.1.1, 1.2.3.4.5, 0.0.0.0'),
  birth: kinds('생년월일: 1990.01.15, 생일 1985년 2월 28일, 출생일 1985-02-30, 2024-03-01'),
  birthAny: kinds('2024-03-01 and 2024.13.01', { anyDate: true }),
  custom: P.scanText('사번 AB-1234 와 ab-1234', { kinds: {}, custom: [{ name: '사번', type: 'regex', pattern: 'AB-\\d{4}' }, { name: '리터럴', type: 'literal', pattern: 'ab-1234' }] }).map(f => `${f.kind}:${f.name}:${f.text}`),
};
out.plain = kinds('2024-01-01 12:30 문서번호 2024-0001 가격 1,234,567원 123456789012 12-34 3.14159 v1.2.3 1234567890123 0000000000000 4111111111111112');
out.off = kinds('900101-1234567 010-1234-5678 a@b.com', { kinds: { email: true } });
out.overlap = kinds('010-1234-5678 11-12-345678-90 4111-1111-1111-1111');
out.mask = {
  digits: P.maskText('900101-1234567', { keep: 6 }),
  none: P.maskText('900101-1234567'),
  email: P.maskText('hong@x.com', { keep: 2, char: '#' }),
  korean: P.maskText('서울 11-12-345678-90', { char: 'X', keep: 0 }),
};
out.checks = {
  mask: [P.checkMask('*', 0), P.checkMask('', 0), P.checkMask('ab', 0), P.checkMask('1', 0), P.checkMask(' ', 0), P.checkMask('#', -1), P.checkMask('#', 21), P.checkMask('#', 1.5), P.checkMask('●', '3')],
  custom: [P.compileCustom({ type: 'regex', pattern: '(' }).error ? 'bad' : 'ok', P.compileCustom({ type: 'regex', pattern: 'a*' }).error ? 'bad' : 'ok',
    P.compileCustom({ type: 'regex', pattern: '(a+)+$' }).error ? 'bad' : 'ok', P.compileCustom({ type: 'literal', pattern: '(' }).error ? 'bad' : 'ok',
    P.compileCustom({ type: 'regex', pattern: 'x'.repeat(201) }).error ? 'bad' : 'ok', P.compileCustom({ type: 'regex', pattern: '' }).error ? 'bad' : 'ok'],
  clean: P.cleanCustom([{ name: 'a', type: 'regex', pattern: 'x+' }, { type: 'regex', pattern: '(' }, 5, null, { pattern: 'lit' }]).length,
  luhn: [P.luhn('4111111111111111'), P.luhn('4111111111111112'), P.luhn('123')],
  rrn: [P.rrnCheck('9001011234568'), P.rrnCheck('9001011234567')],
};
// a long text does not take long (no catastrophic pattern), and the number of items is capped
const big = ('가나다 010-1234-5678 hong@example.com ' + '1'.repeat(40) + ' ').repeat(2000);
const t0 = Date.now();
const found = P.scanText(big, {});
out.big = { count: found.length, ms: Date.now() - t0 };
console.log(JSON.stringify(out));
