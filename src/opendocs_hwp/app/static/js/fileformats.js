// The formats of the file dialog (파일 > 열기, 다른 이름으로 저장). The server owns the list (GET /api/formats, app/formats.py), so a
// new format is one line there: the chooser, the extensions of the open dialog and the options of each exporter come from it.
//
//   save entry: {id, label, ext, exts, native, options?: [{id, label, type: 'bool' | 'choice', default, choices?: [[value, label]]}]}
//   Saving as a native format (hwpx, hwp) is a save; any other is an export that leaves the open document as it is.

const FALLBACK = {
  save: [
    { id: 'hwpx', label: '한글 문서 (.hwpx)', ext: '.hwpx', exts: ['.hwpx'], native: true },
    { id: 'hwp', label: '한글 97~ 문서 (.hwp)', ext: '.hwp', exts: ['.hwp'], native: true },
  ],
  open: { exts: ['.hwpx', '.hwp'], foreign: [] },
};

export class FileFormats {
  constructor(call) {
    this.call = call;
    this.data = FALLBACK;
    this.ready = this.load();
    this.values = {}; // option values of the exporter shown now: id -> value
    this.current = null;
  }

  async load() {
    try {
      const data = await this.call('GET', '/api/formats');
      if (data && Array.isArray(data.save) && data.open) this.data = data;
    } catch (err) { /* the two native formats stay */ }
    return this.data;
  }

  get list() { return this.data.save; }
  byId(id) { return this.list.find(f => f.id === id) || null; }
  openExts() { return this.data.open.exts.length ? this.data.open.exts : null; }
  allExts() { return this.list.flatMap(f => f.exts || [f.ext]); }

  // The file name without a known extension.
  stripExt(name) {
    const lower = name.toLowerCase();
    const ext = [...this.allExts(), ...this.data.open.foreign].sort((a, b) => b.length - a.length).find(e => lower.endsWith(e));
    return ext ? name.slice(0, name.length - ext.length) : name;
  }

  // The format and file name for what the person typed and the format chosen in the list: an extension that belongs to a
  // format wins over the list (typing "a.md" while HWPX is chosen exports Markdown); a name without one gets the chosen extension.
  resolve(typed, chosenId) {
    const lower = typed.toLowerCase();
    const hit = this.list.find(f => (f.exts || [f.ext]).some(e => lower.endsWith(e)));
    const format = hit || this.byId(chosenId) || this.list[0];
    return { format, file: hit ? typed : `${typed}${format.ext}` };
  }

  fillChooser(select, initialId) {
    select.textContent = '';
    for (const f of this.list) {
      const opt = document.createElement('option');
      opt.value = f.id;
      opt.textContent = f.native ? f.label : `${f.label} - 내보내기`;
      select.appendChild(opt);
    }
    select.value = this.byId(initialId) ? initialId : this.list[0].id;
  }

  // The option controls of the exporter and the note that says what saving in this format means.
  showOptions(box, note, formatId, docName) {
    const f = this.byId(formatId);
    this.current = f;
    this.values = {};
    box.textContent = '';
    for (const o of (f && f.options) || []) {
      this.values[o.id] = o.default;
      const label = document.createElement('label');
      label.className = 'fd-opt';
      let control;
      if (o.type === 'bool') {
        control = document.createElement('input');
        control.type = 'checkbox';
        control.checked = !!o.default;
        control.addEventListener('change', () => { this.values[o.id] = control.checked; });
        label.append(control, ' ', o.label);
      } else {
        control = document.createElement('select');
        for (const [value, text] of o.choices || []) {
          const opt = document.createElement('option');
          opt.value = value;
          opt.textContent = text;
          control.appendChild(opt);
        }
        control.value = o.default;
        control.addEventListener('change', () => { this.values[o.id] = control.value; });
        label.append(`${o.label} `, control);
      }
      control.dataset.option = o.id;
      box.appendChild(label);
    }
    box.hidden = !box.children.length;
    const foreign = f && !f.native;
    note.hidden = !foreign;
    note.textContent = foreign
      ? `${f.label.replace(/ \(.*\)$/, '')} 형식으로 내보냅니다. 지금 문서(${docName || '새 문서'})는 그대로이고, 파일 이름과 형식도 바뀌지 않습니다. `
        + '글자 모양·표·그림 같은 서식은 그 형식이 담을 수 있는 만큼만 옮겨집니다.'
      : '';
  }

  optionValues() { return { ...this.values }; }
}
