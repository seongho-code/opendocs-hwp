// 도움말 menu: 'opendocs-hwp 정보' shows the notices this program carries. The terms of 한컴's open HWP format documents
// ask for the notice below "in the user interface, the manual, the help and the source" of a product built from them
// (README.md, NOTICE and src/opendocs_hwp/__init__.py carry it too); then the licence and the trademarks.

import { h } from './dlgkit.js';

export const HANCOM_NOTICE = '본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.';

export function openAbout(editor) {
  document.getElementById('about-dialog')?.remove();
  const dlg = h('dialog', { id: 'about-dialog', class: 'fmt-dialog' });
  const p = (text, id) => h('p', { id, text });
  dlg.append(h('form', { method: 'dialog' },
    h('h2', { text: 'opendocs-hwp 정보' }),
    p(HANCOM_NOTICE, 'about-hancom'),
    p('Apache License 2.0으로 배포합니다(LICENSE, NOTICE 파일).', 'about-license'),
    p('한글, HWP, 한컴은 한글과컴퓨터의 상표입니다. opendocs-hwp는 한글과컴퓨터와 관계없는 독립 프로젝트입니다.', 'about-marks'),
    p('함초롬바탕·함초롬돋움·한컴돋움은 이 컴퓨터에 설치된 한컴 프로그램의 글꼴 파일이 있으면 그것으로 그립니다. 글꼴 파일은 이 프로그램과 함께 배포하지 않습니다.', 'about-fonts'),
    h('div', { class: 'buttons' }, h('button', { type: 'submit', id: 'about-close', class: 'primary', text: '닫기' }))));
  document.body.append(dlg);
  dlg.addEventListener('close', () => { dlg.remove(); editor?.focus(); });
  dlg.showModal();
  return dlg;
}

export function defineHelpCommands(registry, app) {
  registry.define([
    { id: 'help.about', label: 'opendocs-hwp 정보', menuLabel: 'opendocs-hwp 정보…', noRibbon: true, keepFocus: true,
      tip: '이 프로그램의 고지(한컴 공개 문서 참고), 라이선스, 상표', icon: '<circle cx="10" cy="10" r="7"/><path d="M10 9v5 M10 6v1"/>',
      run: () => openAbout(app.editor) },
  ]);
}
