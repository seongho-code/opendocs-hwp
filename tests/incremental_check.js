// Run in the editor page by tests/test_editor_perf.py: random edits, and after each one the incremental layout
// (what the editor holds) is compared with a layout of the same document made from scratch.
(async () => {
  const L = await import('/js/layout.js');
  const M = await import('/js/model.js');
  return {
    async run(seed, steps, { verbose = false } = {}) {
      let s = seed >>> 0;
      const rnd = () => (s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 4294967296;
      const pick = list => list[Math.floor(rnd() * list.length)];
      const ids = new WeakMap();
      let serial = 0;
      const id = o => { if (!ids.has(o)) ids.set(o, ++serial); return ids.get(o); };
      const val = v => {
        if (v === null || v === undefined) return String(v);
        if (typeof v !== 'object') return typeof v === 'number' ? String(Math.round(v * 1e6) / 1e6) : JSON.stringify(v);
        if (Array.isArray(v)) return `[${v.map(val).join(',')}]`;
        return `#${id(v)}`;
      };
      const itemSig = e => Object.keys(e).sort().map(k => `${k}=${val(e[k])}`).join(' ');
      const pageSig = page => {
        const head = ['index', 'si', 'number', 'width', 'height', 'notesH', 'header', 'footer', 'pageNum']
          .map(k => `${k}=${val(page[k])}`).join(' ') + ` hide=${JSON.stringify(page.hide)} g=${JSON.stringify(page.g)}`;
        return [head, ...page.items.map(itemSig), ...page.notes.map(n => `note ${val(n.item)} ${val(n.R)}`)];
      };
      const compare = (a, b) => {
        if (a.pages.length !== b.pages.length) return `pages ${a.pages.length} != ${b.pages.length}`;
        for (let i = 0; i < a.pages.length; i++) {
          const x = pageSig(a.pages[i]);
          const y = pageSig(b.pages[i]);
          if (x.length !== y.length) return `page ${i}: ${x.length} entries != ${y.length}`;
          for (let k = 0; k < x.length; k++) if (x[k] !== y[k]) return `page ${i} entry ${k}:\n  ${x[k]}\n  ${y[k]}`;
        }
        return null;
      };
      const full = () => L.layoutDocument(editor.doc, L.makeEnv(editor.doc, { binUrl: editor.binUrl, trackView: editor.trackView || 'all' }));
      const bad = [];
      const log = [];
      let incremental = 0;
      const check = what => {
        const err = compare(editor.layout, full());
        if (err) bad.push(`${what}: ${err}`);
      };
      check('initial');
      for (let step = 0; step < steps && bad.length < 3; step++) {
        const lists = [...M.indexOf(editor.doc).lists.values()];
        const body = lists.filter(l => l.id.startsWith('s'));
        const l = rnd() < 0.75 ? pick(body) : pick(lists);
        if (!l.paragraphs.length) continue;
        const para = Math.floor(rnd() * l.paragraphs.length);
        const p = l.paragraphs[para];
        const pos = { list: l.id, para, off: M.canonical(p, Math.floor(rnd() * (M.paraLen(p) + 1))) };
        const act = pick(['type', 'type', 'type', 'split', 'back', 'back', 'del', 'text', 'range', 'break', 'undo', 'redo']);
        const before = editor.layout;
        try {
          editor.setSel(pos, pos);
          if (act === 'type') editor.insertInline(pick(['가', '나다라', 'abc', ' ', '긴 문장을 넣어서 줄이 바뀌게 합니다 ']));
          else if (act === 'split') editor.splitParagraph();
          else if (act === 'back') editor.backspace();
          else if (act === 'del') editor.deleteForward();
          else if (act === 'text') editor.insertText(pick(['x\ny\nz', '가나다\n\n라마바', '긴 문단 '.repeat(30) + '\n다음']));
          else if (act === 'break') editor.splitParagraph({ pageBreak: true });
          else if (act === 'range') {
            const e = { ...pos, para: Math.min(para + Math.floor(rnd() * 4), l.paragraphs.length - 1) };
            e.off = M.canonical(l.paragraphs[e.para], Math.floor(rnd() * (M.paraLen(l.paragraphs[e.para]) + 1)));
            editor.setSel(pos, e);
            editor.backspace();
          } else if (act === 'undo') editor.undo();
          else editor.redo();
        } catch (err) {
          bad.push(`step ${step} ${act}: exception ${err.message}`);
          break;
        }
        if (editor.layout !== before) incremental++;
        if (verbose) log.push(`${step} ${act} ${pos.list}#${pos.para}`);
        check(`step ${step} (${act} at ${pos.list}#${pos.para}:${pos.off})`);
      }
      return { bad, log, incremental, pages: editor.layout.pages.length };
    },
  };
})()
