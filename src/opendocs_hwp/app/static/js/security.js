// 전자 서명, 파일 지문 and 문서 스크립트 (server: signature.py, docscripts.py).
//
// - A signed document is announced when it is opened; a save that changes it asks first and removes the signature
//   (a save that changes nothing keeps the file's bytes, so the signature stays).
// - 문서 정보 > 보안·서명 shows what the signature says. The digests are checked by the server, the signature value here
//   with WebCrypto. No trust, revocation or legal effect is judged, and nothing is ever signed.
// - 도구 > 문서 스크립트 shows the script text of a document and takes it out (one undo step). Scripts are text here:
//   they are never run.

import { h, open as openDialog } from './dlgkit.js';

export const SIGNATURE_CHOICE = '[signature-choice]';

// The notice shown above a document that was just opened ('' when there is nothing to say).
export function securityNotice(payload) {
  const out = [];
  if (payload?.signature) out.push('전자 서명 정보가 있는 문서입니다. 고쳐서 저장하면 서명이 맞지 않게 되어 지웁니다(파일 > 문서 정보 > 보안·서명).');
  if (payload?.model?.script) out.push('이 문서에는 스크립트(매크로)가 들어 있습니다. 이 편집기는 실행하지 않습니다(도구 > 문서 스크립트).');
  return out.join(' ');
}

export function askRemoveSignature() {
  return new Promise(resolve => {
    document.getElementById('signature-choice-dialog')?.remove();
    const dlg = h('dialog', { id: 'signature-choice-dialog', class: 'fmt-dialog' });
    let answer = false;
    const no = h('button', { type: 'button', id: 'signature-choice-cancel', text: '취소' });
    const yes = h('button', { type: 'button', id: 'signature-choice-remove', class: 'primary', text: '서명 지우고 저장' });
    no.addEventListener('click', () => dlg.close());
    yes.addEventListener('click', () => { answer = true; dlg.close(); });
    dlg.append(h('form', { method: 'dialog' }, h('h2', { text: '전자 서명이 있는 문서' }),
      h('p', { text: '문서가 바뀌어, 저장하면 전자 서명이 더는 맞지 않습니다. 서명을 지우고 저장할까요? 서명된 원본을 남기려면 취소하고 다른 이름으로 저장하세요.' }),
      h('div', { class: 'buttons' }, no, yes)));
    document.body.append(dlg);
    dlg.addEventListener('close', () => { dlg.remove(); resolve(answer); });
    dlg.showModal();
    no.focus();
  });
}

const bytes = b64 => Uint8Array.from(atob(b64), c => c.charCodeAt(0));

// The signature value of one signature, with the public key of the certificate it carries: true, false, or null (cannot tell).
export async function checkValue(v) {
  if (!v || !globalThis.crypto?.subtle) return null;
  try {
    const rsa = v.type === 'RSA';
    const key = await crypto.subtle.importKey('spki', bytes(v.key),
      rsa ? { name: 'RSASSA-PKCS1-v1_5', hash: v.hash } : { name: 'ECDSA', namedCurve: v.curve }, false, ['verify']);
    return await crypto.subtle.verify(rsa ? { name: 'RSASSA-PKCS1-v1_5' } : { name: 'ECDSA', hash: v.hash }, key, bytes(v.signature), bytes(v.data));
  } catch (err) {
    return null;
  }
}

const who = name => name ? [name.CN, name.O, name.OU].filter(Boolean).join(', ') || Object.values(name).join(', ') : '';
const STATUS = { ok: '맞음', changed: '바뀜', missing: '없음', unchecked: '확인 못 함' };
const COVERS = { all: '본문 전체를 서명 범위에 넣었습니다', some: '본문의 일부만 서명 범위에 있습니다', none: '본문은 서명 범위에 없거나 확인되지 않습니다' };

function line(label, value) {
  return h('div', { class: 'row' }, h('label', { text: label }), h('span', { class: 'ro', text: value || '—' }));
}

function certLines(cert) {
  return [line('서명자(인증서의 이름)', who(cert.subject)), line('발급자', who(cert.issuer)),
    line('인증서 기간', `${cert.notBefore.slice(0, 10)} ~ ${cert.notAfter.slice(0, 10)}`), line('일련 번호', cert.serial)];
}

async function signatureRows(sig) {
  const rows = [];
  const note = text => rows.push(h('p', { class: 'note', text }));
  if (!sig) {
    rows.push(line('전자 서명', '없습니다'));
    return rows;
  }
  rows.push(line('전자 서명', '있습니다'));
  if (sig.format === 'hwp') {
    note('HWP 5.0의 서명 데이터는 형식이 공개되지 않아, 서명이 맞는지 확인할 수 없습니다.');
    for (const cert of sig.certificates || []) rows.push(...certLines(cert));
    if (sig.certificates?.length) note('위 인증서는 서명 데이터 안에서 찾은 것입니다. 이 인증서로 서명했는지는 확인하지 못합니다.');
  }
  for (const [k, s] of (sig.signatures || []).entries()) {
    rows.push(h('h3', { text: `서명 ${k + 1}` }));
    if (s.signer) rows.push(...certLines(s.signer));
    if (s.signingTime) rows.push(line('서명에 적힌 시각', `${s.signingTime} (확인하지 않은 값)`));
    const value = await checkValue(s.verify);
    const changed = s.references.filter(r => r.status === 'changed' || r.status === 'missing');
    const unchecked = s.references.filter(r => r.status === 'unchecked');
    const allOk = s.references.length > 0 && !changed.length && !unchecked.length;
    rows.push(line('서명한 부분', changed.length ? '서명 뒤에 바뀌었습니다' : allOk ? '서명한 때 그대로입니다' : '일부를 확인하지 못했습니다'));
    rows.push(line('서명 값', value === true ? '인증서의 공개 키와 맞습니다' : value === false ? '맞지 않습니다' : '확인하지 못했습니다'));
    rows.push(line('서명 범위', COVERS[s.covers]));
    const list = h('ul', { class: 'sig-refs' });
    list.style.cssText = 'max-height:100px;overflow:auto;margin:2px 0;font-size:12px;';
    for (const r of s.references) list.append(h('li', { text: `${r.part || r.uri}: ${STATUS[r.status]}` }));
    rows.push(list);
    if (s.problem) note(s.problem);
  }
  for (const p of sig.problems || []) note(p);
  note('인증서를 믿을 수 있는지(발급 기관, 폐지 여부, 시점 확인)는 확인하지 않으며, 법적 효력을 판단하지 않습니다.');
  return rows;
}

// The 보안·서명 tab of 문서 정보: filled when the answer of the server is there.
export function securityTab(load) {
  const box = h('div', { id: 'di-security' }, h('p', { class: 'note', text: '확인하는 중…' }));
  (async () => {
    try {
      const r = await load();
      const rows = await signatureRows(r.signature);
      const hash = h('input', { id: 'di-sha256', type: 'text', readonly: 'readonly', size: '66', spellcheck: 'false' });
      hash.value = r.sha256 || '';
      rows.push(h('div', { class: 'row' }, h('label', { for: 'di-sha256', text: '파일 지문(SHA-256)' }), hash));
      rows.push(h('p', { class: 'note', text: r.sha256
        ? `저장된 파일(${r.size.toLocaleString('ko-KR')}바이트)의 값입니다. 두 사본의 값이 같으면 같은 파일입니다. 전자 서명은 아닙니다.`
        : '저장한 파일이 있어야 계산합니다.' }));
      box.replaceChildren(...rows);
    } catch (err) {
      box.replaceChildren(h('p', { class: 'note', text: err.message }));
    }
  })();
  return box;
}

const ICON = '<path d="M7 6l-4 4 4 4 M13 6l4 4-4 4 M11 4l-2 12"/>';

export function defineScriptCommands(registry) {
  registry.define([
    { id: 'tools.scripts', label: '문서 스크립트', menuLabel: '문서 스크립트…', noRibbon: true, icon: ICON, keepFocus: true,
      tip: '문서에 든 스크립트를 읽고 지웁니다(실행하지 않습니다)', run: ({ editor }) => editor.scriptUi?.open(),
      enabled: ctx => !ctx.editor.previewing },
  ]);
}

export function setupScriptUi({ editor, toast, call, getInfo }) {
  async function open() {
    const info = getInfo();
    if (!info) return null;
    let r;
    try { r = await call('POST', `/api/doc/${info.id}/scripts`, {}); } catch (err) { toast(err.message, 'error'); return null; }
    const removed = editor.doc.script === false;
    const rows = [h('p', { class: 'note', text: '문서의 스크립트와 양식 개체(명령 단추 등)의 매크로는 실행하지 않습니다. 아래는 읽기만 하는 글입니다.' })];
    if (removed && r.has) rows.push(h('p', { class: 'note', id: 'script-state', text: '지우기로 되어 있습니다. 저장하면 파일에서 사라집니다(되돌리기로 취소할 수 있습니다).' }));
    else if (r.removedInFile) rows.push(h('p', { class: 'note', id: 'script-state', text: editor.doc.script ? '되돌렸습니다. 저장하면 스크립트가 다시 들어갑니다.' : '스크립트를 지운 문서입니다.' }));
    else if (!r.has) rows.push(h('p', { class: 'note', id: 'script-state', text: '이 문서에는 스크립트가 없습니다(한글이 모든 문서에 넣는 빈 틀은 스크립트로 보지 않습니다).' }));
    for (const part of r.parts) {
      const pre = h('pre', { class: 'script-text', tabindex: '0', text: part.text });
      pre.style.cssText = 'max-height:220px;overflow:auto;white-space:pre-wrap;margin:4px 0;padding:4px;border:1px solid #8886;font-size:12px;';
      rows.push(h('h3', { text: `${part.label} (${part.length.toLocaleString('ko-KR')}자${part.truncated ? ', 앞부분만 보임' : ''})` }), pre);
    }
    if (r.unreadable.length) rows.push(h('p', { class: 'note', text: `읽을 수 없는 스크립트: ${r.unreadable.join(', ')}` }));
    const present = editor.doc.script === true && r.has;
    if (present) rows.push(h('p', { class: 'note', text: '문서 이력에 저장한 예전 버전에는 스크립트가 남아 있습니다.' }));
    return openDialog(editor, {
      id: 'script-dialog', title: '문서 스크립트', okLabel: present && !editor.readOnly ? '모든 스크립트 지우기' : '닫기', rows,
      onApply: () => {
        if (present && !editor.readOnly) {
          editor.commit({ ...editor.doc, script: false }, editor.sel);
          toast('스크립트를 지웠습니다. 저장하면 파일에서 사라집니다.');
        }
        return null;
      },
    });
  }

  editor.scriptUi = { open };
  return editor.scriptUi;
}
