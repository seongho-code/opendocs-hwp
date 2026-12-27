// The Mac app (macos/) shows this page in a WKWebView and does what a page cannot do on its own: print through the
// system print panel, mark the window as edited, keep the system's recent documents. It listens on the message handler
// `odhHost` (window.webkit.messageHandlers.odhHost, a WKScriptMessageHandlerWithReply: postMessage answers with a promise).
// In a browser there is no such handler and every function here does nothing (or returns false), so the page behaves as
// before. The app calls into the page through `appApi.openPath` and `tabsUi.anyDirty` (app.js).

const handler = () => (typeof window !== 'undefined' && window.webkit?.messageHandlers?.odhHost) || null;

// Whether the page runs inside the Mac app.
export const inApp = () => !!handler();

function post(message) {
  const h = handler();
  if (!h) return null;
  try {
    return Promise.resolve(h.postMessage(message)).catch(() => null);
  } catch (err) {
    return null;
  }
}

// Prints the page with the system print panel (the print root js/print.js built is what shows in @media print).
// Resolves when the panel is done; null when there is no app (the caller uses window.print()).
let printing = false;
export function hostPrint() {
  const p = post({ op: 'print' });
  if (!p) return null;
  printing = true;
  return p.finally(() => { printing = false; });
}
// The Mac app writes the print pages (`html`, a whole page) to the file at `path` as PDF without any panel:
// {ok} or {ok: false, error}; null when there is no app.
export function hostPdf({ path, html }) {
  return post({ op: 'pdf', path, html });
}
// While the app's print panel is up (WebKit sends 'afterprint' before the pages are printed, the print root must stay).
export const hostPrinting = () => printing;

// The shown document's name, file and whether any tab has unsaved changes: the app's window title bar (the dot in the
// close button, the file's icon). Sent only when something changed.
let last = '';
export function hostState({ name, path, dirty }) {
  if (!handler()) return;
  const key = JSON.stringify([name, path || '', !!dirty]);
  if (key === last) return;
  last = key;
  post({ op: 'state', name, path: path || '', dirty: !!dirty });
}

// A file was opened or saved: the app adds it to the recent documents (파일 > 최근 문서, the Dock menu).
export function hostRecent(path) {
  if (path) post({ op: 'recent', path });
}
