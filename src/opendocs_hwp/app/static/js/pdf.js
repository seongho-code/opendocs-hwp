// 파일 > PDF로 저장: the print pages (js/print.js) saved as a PDF file without the print window. The options are those of
// the print dialog, then the file is chosen. In the Mac app a web view of its own draws the pages (js/host.js hostPdf);
// otherwise, and when that fails, the server has an installed Chromium browser do it (POST /api/doc/<id>/pdf). Without
// either the print window is offered, where "PDF로 저장" does the same.

import { openPrintDialog, snapshotPrint, printDocument } from './print.js';
import { hostPdf, inApp } from './host.js';

// {editor, call, toast, pickSave, getInfo}: `pickSave` asks for a file name, `call` talks to the server.
export function setupPdf({ editor, call, toast, pickSave, getInfo }) {
  let busy = false;

  async function save(path, options) {
    const info = getInfo();
    const stem = (info.name || '문서').replace(/\.[^.]+$/, '');
    const page = await snapshotPrint(editor, options, stem);
    let appError = '';
    if (inApp()) {
      const done = await hostPdf({ path, html: pageHtml(page) });
      if (done?.ok) return { path, name: path.split(/[\\/]/).pop() };
      appError = done?.error || '앱에서 PDF를 만들지 못했습니다.';
    }
    try {
      return await call('POST', `/api/doc/${info.id}/pdf`, { path, ...page });
    } catch (err) {
      if (appError) err.message = `${appError} ${err.message}`;
      throw err;
    }
  }

  async function run(options) {
    if (busy) { toast('PDF를 만들고 있습니다.'); return; }
    const info = getInfo();
    if (!info) return;
    const path = await pickSave({ title: 'PDF로 저장', name: (info.name || '새 문서').replace(/\.[^.]+$/, ''), ext: '.pdf' });
    if (!path) return;
    busy = true;
    toast('PDF를 만들고 있습니다…');
    try {
      const done = await save(path, options);
      toast(`PDF로 저장했습니다: ${done.path}`);
    } catch (err) {
      if (err.code === 'no-browser' || err.code === 'browser') {
        if (window.confirm(`PDF를 만들지 못했습니다.\n${err.message}\n\n인쇄 창을 열까요? 인쇄 창에서 PDF로 저장할 수 있습니다.`)) {
          await printDocument(editor, options);
        }
      } else toast(`PDF를 만들지 못했습니다: ${err.message}`, 'error');
    } finally { busy = false; }
  }

  return {
    open() {
      if (editor.noPrint) { toast('이 배포용 문서는 인쇄할 수 없어 PDF로 저장할 수 없습니다.', 'error'); return; }
      openPrintDialog(editor, { pdf: true, onPrint: run });
    },
  };
}

// The snapshot as a whole page for the Mac app's web view (the server makes its own for the headless browser).
function pageHtml({ root, css, fonts, title }) {
  const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');
  const links = [...document.querySelectorAll('link[rel="stylesheet"]')].map(l => `<link rel="stylesheet" href="${l.getAttribute('href')}">`).join('');
  const style = s => `<style>${s.replace(/<\//g, '<\\/')}</style>`;
  return `<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:"><title>${esc(title)}</title>${links}${style(fonts)}${style(css)}</head><body>${root}</body></html>`;
}
