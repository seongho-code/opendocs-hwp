// Printing: every page is drawn at its true size (1 HWPUNIT = 1/7200 in) into a
// hidden print root, one page per sheet; the print stylesheet hides everything
// else and `@page` takes the paper size, so landscape sections and sections with
// another paper size print right. Pages are painted lazily on screen, so all of
// them are rendered here.

import { renderPage } from './render.js';

const INCH_MM = 25.4;
const ROOT = 'print-root';
const STYLE = 'print-style';

const mm = units => Number((units / 7200 * INCH_MM).toFixed(2));

function images(markup) {
  return [...new Set([...markup.matchAll(/<image href="([^"]+)"/g)].map(m => m[1].replace(/&amp;/g, '&')))];
}

function preload(urls) {
  return Promise.all(urls.map(src => new Promise(done => {
    const img = new Image();
    img.onload = img.onerror = () => done();
    img.src = src;
    setTimeout(done, 5000);
  })));
}

export function cleanupPrint() {
  document.getElementById(ROOT)?.remove();
  document.getElementById(STYLE)?.remove();
}

// Build the print root. Resolves when the page images are loaded.
export async function preparePrint(editor) {
  cleanupPrint();
  const { pages } = editor.layout;
  const sizes = new Map(); // "w x h" → named page
  let root = '';
  let urls = [];
  pages.forEach((page, i) => {
    const key = `${page.width}x${page.height}`;
    if (!sizes.has(key)) sizes.set(key, { name: `pg${sizes.size}`, w: mm(page.width), h: mm(page.height) });
    // gradient ids get their own prefix: the on-screen copies are hidden while printing
    const body = renderPage(page, editor.env, { binUrl: editor.binUrl }).replace(/\bp(\d+_g\d+)\b/g, 'pr$1');
    urls = urls.concat(images(body));
    root += `<div class="print-page" style="page:${sizes.get(key).name};width:${page.width / 7200}in;height:${page.height / 7200}in">` +
      `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${page.width} ${page.height}" width="${page.width / 7200}in" height="${page.height / 7200}in">${body}</svg></div>`;
  });
  let css = '@media screen { #print-root { display: none; } }\n@media print {\n' +
    '  html, body { height: auto !important; overflow: visible !important; background: #fff !important; display: block !important; }\n' +
    '  body > *:not(#print-root) { display: none !important; }\n' +
    '  #print-root { display: block; }\n' +
    '  .print-page { position: relative; overflow: hidden; break-after: page; page-break-after: always; margin: 0; padding: 0; }\n' +
    '  .print-page:last-child { break-after: auto; page-break-after: auto; }\n' +
    '  .print-page svg { display: block; overflow: hidden; }\n' +
    '  .print-page svg text { white-space: pre; }\n' +
    '  @page { margin: 0; }\n';
  for (const s of sizes.values()) css += `  @page ${s.name} { size: ${s.w}mm ${s.h}mm; margin: 0; }\n`;
  css += '}\n';
  const style = document.createElement('style');
  style.id = STYLE;
  style.textContent = css;
  const div = document.createElement('div');
  div.id = ROOT;
  div.innerHTML = root;
  document.head.append(style);
  document.body.append(div);
  await preload(urls);
  return pages.length;
}

export async function printDocument(editor) {
  await preparePrint(editor);
  const done = () => { cleanupPrint(); window.removeEventListener('afterprint', done); };
  window.addEventListener('afterprint', done);
  window.print();
  setTimeout(done, 1000); // browsers that do not block in print() or skip afterprint
}
