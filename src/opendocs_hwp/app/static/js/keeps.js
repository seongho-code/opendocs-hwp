// Where a re-laid-out paragraph may be split between pages or columns (문단 모양 > 확장): 과부/고아 줄 보호
// (widowOrphan), 문단 보호 (keepLines) and 다음 문단과 함께 (keepWithNext). Used by `flow` in layout.js for paragraphs
// whose lines are measured here; lines that keep 한글's stored positions are never moved (한글 already applied its rules).
//
// [관찰] none of the 60 sample files sets any of these three options (every sample paragraph shape has them off), so
// they cannot be compared with 한글's stored lines. The rules follow the option names:
//   widowOrphan: at least two lines of a split paragraph stay on each page (a paragraph of fewer than four lines that
//                would be split moves as a whole) [추정: 한글's "외톨이줄 보호" is read as widow and orphan control];
//   keepLines:   a paragraph that fits on one page is never split;
//   keepWithNext: the paragraph (and a chain of such paragraphs) stays on the page of the first line of the next one.

// How many leading lines fit into `room` (the last needs only its own height, as the placing loop checks).
export function fitCount(lines, room) {
  let acc = 0;
  let k = 0;
  for (const line of lines) {
    if (acc + line.ascent + line.descent > room) break;
    acc += line.height;
    k += 1;
  }
  return k;
}

const heightOf = lines => lines.reduce((s, l) => s + l.height, 0);

// Index of the first line that starts the next page; lines.length when the paragraph is not split.
export function splitAt(L, room, pageH) {
  const n = L.lines.length;
  const k = fitCount(L.lines, room);
  if (k >= n) return n;
  const ps = L.ps;
  let at = k;
  if (ps.keepLines && heightOf(L.lines) <= pageH) at = 0;
  else if (ps.widowOrphan && n > 1) {
    if (at < 2) at = 0; // orphan
    else if (n - at < 2) at = n - 2; // widow
    if (at < 2) at = 0;
  }
  return at;
}

// Height that a keepWithNext paragraph needs on its page: itself, the following keepWithNext paragraphs and the first
// line of the paragraph after them. `lay(q)` is the layout of paragraph q; 0 when `pi` does not keep with the next.
export function keepNeed(paragraphs, pi, lay) {
  let L = lay(pi);
  if (!L.ps.keepWithNext) return 0;
  let h = 0;
  let q = pi;
  for (;;) {
    h += L.before + heightOf(L.lines) + L.after;
    if (!L.ps.keepWithNext || q + 1 >= paragraphs.length) return h;
    q += 1;
    L = lay(q);
    if (L.ps.pageBreakBefore || paragraphs[q].pageBreak || paragraphs[q].columnBreak) return h - lay(q - 1).after;
    if (!L.ps.keepWithNext) {
      const first = L.lines[0];
      return h + L.before + (first ? first.ascent + first.descent : 0);
    }
  }
}
