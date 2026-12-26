// 보안 > 배포용 문서로 저장: a dialog (file name, password, 인쇄 제한, 복사 제한) and one request that writes a NEW
// HWP 5.0 배포용 문서. The open document stays an ordinary, editable one (server: Session.save_distribution).
// The restriction bit mapping is a guess ([추정], see docs/hwp5-notes.md).

import { h, row, open as openDialog } from './dlgkit.js';
import { dirName, joinPath } from './paths.js';

export function defaultPath(info, home) {
  const base = (info?.name || '새 문서').replace(/\.(hwpx?|HWPX?)$/, '');
  const dir = info?.path ? dirName(info.path) : home || '';
  return joinPath(dir, `${base}_배포용.hwp`);
}

// `ctx`: {editor, call(method, path, body), toast(msg, kind), info(): the open document's info}
export async function openDistributionDialog(ctx) {
  const { editor } = ctx;
  const info = ctx.info();
  if (!info) return null;
  if (editor.readOnly) { ctx.toast('이미 배포용 문서입니다. 읽기 전용이라 다시 배포용 문서로 저장할 수 없습니다.', 'error'); return null; }
  let home = '';
  if (!info.path) {
    try { home = (await ctx.call('POST', '/api/fs', {})).path; } catch (err) { /* the field stays empty */ }
  }
  const path = h('input', { id: 'dist-path', type: 'text', spellcheck: 'false', value: defaultPath(info, home), size: '48' });
  const pw = h('input', { id: 'dist-pw', type: 'password', autocomplete: 'new-password' });
  const pw2 = h('input', { id: 'dist-pw2', type: 'password', autocomplete: 'new-password' });
  const noPrint = h('input', { id: 'dist-noprint', type: 'checkbox' });
  const noCopy = h('input', { id: 'dist-nocopy', type: 'checkbox' });
  return openDialog(editor, {
    id: 'dist-dialog', title: '배포용 문서로 저장', okLabel: '저장',
    rows: [
      row('저장할 파일', path), row('암호', pw), row('암호 확인', pw2),
      row('인쇄 제한', noPrint), row('복사 제한', noCopy),
      h('p', { class: 'note', text: '새 .hwp 파일로만 저장합니다. 지금 열려 있는 문서는 그대로 고칠 수 있습니다. 배포용 문서는 읽기 전용이며, 암호는 나중에 배포용 설정을 풀 때 필요합니다.' }),
    ],
    onApply: () => {
      const file = path.value.trim();
      if (!file) return '저장할 파일 이름을 쓰세요.';
      if (!/\.hwp$/i.test(file)) return '배포용 문서는 .hwp 파일로만 저장합니다.';
      if (pw.value !== pw2.value) return '암호와 암호 확인이 다릅니다.';
      const body = { model: editor.serialize(), path: file, password: pw.value, noPrint: noPrint.checked, noCopy: noCopy.checked };
      ctx.call('POST', `/api/doc/${info.id}/distribution`, body)
        .then(res => ctx.toast(`${res.name}을(를) 배포용 문서로 저장했습니다.${(res.warnings || []).map(w => `\n· ${w}`).join('')}`,
          res.warnings?.length ? 'warn' : 'info'))
        .catch(err => ctx.toast(err.message, 'error'));
      return null;
    },
  });
}
