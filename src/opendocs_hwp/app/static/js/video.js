// Video objects (동영상) in the editor: drawing the poster with a play symbol, the 동영상 넣기 dialog (a local file or a web
// address, and a poster), and playing a video in a <video> overlay (double-click or Enter on the selected object).
//
// A video is an object item of `kind: 'ole'` with `video: {type: 'local' | 'web', file, poster, tag, url, format, mime}`
// and `src` = the poster (see app/video.py). Objects of this kind are laid out and selected like pictures, so moving,
// resizing and placing need no code here. `file` and `poster` are keys that GET /api/doc/<id>/bin/<key> serves (the
// video with its own media type and Range support); the page never fetches a web video, it only shows the address and
// an "open in browser" link.
//
// New videos follow the new-control protocol (app/common.py): `tmp`, `cs`, `kind: 'ole'`, `c: "~<tmp>"`, `inline`,
// `video: {type, file | tag, poster}`. The files are uploaded first (POST /api/doc/<id>/video and /bin).

import * as M from './model.js';
import { h, retireWithClose } from './dlgkit.js';

export const MAX_BYTES = 20 * 1024 * 1024; // the limit of every upload, the one of pictures
export const VIDEO_EXTS = ['mp4', 'webm', 'mov', 'avi', 'wmv'];
const IMAGE_EXTS = ['png', 'jpg', 'jpeg', 'gif', 'bmp'];
const DEFAULT_W = 24000; // 84.7 mm, 16:9
const DEFAULT_H = 13500;

const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = s => String(s).replace(/[&<>"']/g, c => ESC[c]);
const r1 = v => Math.round(v * 10) / 10;
const extOf = name => (String(name).split('.').pop() || '').toLowerCase();
const mb = n => `${(n / 1048576).toFixed(1)} MB`;

// A web address safe to link to: http(s) only.
export function safeUrl(url) {
  try {
    const u = new URL(url);
    return u.protocol === 'http:' || u.protocol === 'https:' ? u.href : '';
  } catch (err) { return ''; }
}

// ---------------------------------------------------------------- drawing --

export function renderVideoEntry(e, ctx) {
  const v = e.item?.video;
  if (!v) return null;
  const id = `${ctx.prefix}vid${ctx.n++}`;
  const [x, y, w, hh] = [e.x, e.y, e.w, e.h];
  ctx.defs += `<clipPath id="${id}"><rect x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(hh)}"/></clipPath>`;
  const poster = v.poster || e.item.src;
  let s = `<g class="video" data-video="${esc(v.type)}" clip-path="url(#${id})">` +
    `<rect x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(hh)}" fill="#202024"/>`;
  if (poster) {
    s += `<image href="${esc(ctx.binUrl(poster))}" x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(hh)}" preserveAspectRatio="xMidYMid slice"/>`;
  }
  const cx = x + w / 2;
  const cy = y + hh / 2;
  const r = Math.min(w, hh) * 0.17;
  s += `<circle cx="${r1(cx)}" cy="${r1(cy)}" r="${r1(r)}" fill="#000" fill-opacity="0.55" stroke="#fff" stroke-width="${r1(r * 0.08)}"/>` +
    `<path d="M ${r1(cx - r * 0.3)} ${r1(cy - r * 0.45)} L ${r1(cx - r * 0.3)} ${r1(cy + r * 0.45)} L ${r1(cx + r * 0.5)} ${r1(cy)} Z" fill="#fff"/>`;
  if (v.type === 'web') {
    const size = Math.max(Math.min(hh * 0.09, w * 0.06), 1);
    s += `<text x="${r1(x + size * 0.6)}" y="${r1(y + hh - size * 0.6)}" font-size="${r1(size)}" fill="#fff" ` +
      `style="font-family:sans-serif;paint-order:stroke" stroke="#000" stroke-width="${r1(size * 0.12)}">웹 동영상</text>`;
  }
  return s + '</g>';
}

// ------------------------------------------------------------------ player --

export function openVideoPlayer(editor, item) {
  document.getElementById('video-player-dialog')?.remove();
  const v = item.video;
  const body = h('div', { class: 'grid' });
  const err = h('div', { class: 'dlg-error', id: 'video-player-error', role: 'alert' });
  let player = null;
  if (v.type === 'local' && v.file) {
    player = h('video', { id: 'video-player', controls: true, preload: 'metadata', class: 'video-player',
      src: editor.binUrl(v.file) });
    if (v.poster) player.setAttribute('poster', editor.binUrl(v.poster));
    if (player.canPlayType && !player.canPlayType(v.mime || `video/${v.format}`)) {
      err.textContent = `이 브라우저는 ${v.format || ''} 동영상을 재생하지 못할 수 있습니다. 한글에서는 재생됩니다.`;
    }
    player.addEventListener('error', () => {
      err.textContent = `이 브라우저가 이 동영상(${v.format || v.mime || '알 수 없는 형식'})을 재생하지 못합니다.`;
    });
    body.append(player, h('div', { id: 'video-player-info', class: 'video-info', text: `${(v.format || '').toUpperCase()} · ${v.mime || ''}` }));
  } else if (v.type === 'web') {
    const link = safeUrl(v.url || v.tag);
    body.append(h('p', { text: '웹 동영상입니다. 문서가 직접 내려받지 않습니다.' }),
      h('code', { id: 'video-player-url', class: 'video-url', text: v.url || v.tag }),
      link ? h('a', { id: 'video-player-open', href: link, target: '_blank', rel: 'noopener noreferrer', text: '브라우저에서 열기' })
        : h('p', { text: 'http:// 또는 https:// 주소가 아니어서 열 수 없습니다.' }));
  } else {
    body.append(h('p', { text: '이 동영상 파일은 문서에 들어 있지 않아 재생할 수 없습니다.' }));
  }
  const dlg = h('dialog', { id: 'video-player-dialog', class: 'fmt-dialog video-dialog' });
  const form = h('form', { method: 'dialog' }, h('h2', { text: '동영상' }), body, err,
    h('div', { class: 'buttons' }, h('button', { type: 'submit', id: 'video-player-close', class: 'primary', text: '닫기' })));
  dlg.append(form);
  document.body.append(dlg);
  retireWithClose(dlg, editor);
  dlg.addEventListener('close', () => { try { player?.pause(); } catch (e) { /* gone */ } });
  dlg.showModal();
  if (player) { try { const p = player.play(); if (p && p.catch) p.catch(() => { /* needs a click */ }); } catch (e) { /* idem */ } }
  return dlg;
}

// ------------------------------------------------------------------ dialog --

// The 동영상 넣기 dialog. `editor.uploadVideo(file)` and `editor.uploadImage(file)` post the bytes and resolve the infos.
export function openVideoDialog(editor) {
  document.getElementById('video-dialog')?.remove();
  const kindLocal = h('input', { type: 'radio', name: 'vid-kind', id: 'vid-kind-local', value: 'local', checked: true });
  const kindWeb = h('input', { type: 'radio', name: 'vid-kind', id: 'vid-kind-web', value: 'web' });
  const file = h('input', { type: 'file', id: 'vid-file', accept: VIDEO_EXTS.map(e => `.${e}`).join(',') + ',video/*' });
  const url = h('input', { type: 'text', id: 'vid-url', placeholder: 'https://… 또는 퍼가기(embed) 코드', disabled: true });
  const poster = h('input', { type: 'file', id: 'vid-poster', accept: IMAGE_EXTS.map(e => `.${e}`).join(',') + ',image/*' });
  const inline = h('input', { type: 'checkbox', id: 'vid-inline', checked: true });
  const err = h('div', { class: 'dlg-error', id: 'vid-error', role: 'alert' });
  const note = h('p', { class: 'video-note', id: 'vid-note',
    text: `mp4, webm, mov, avi, wmv 파일 하나, 그림과 같이 ${mb(MAX_BYTES)}까지 넣을 수 있고 문서 안에 그대로 담깁니다. 웹 동영상은 주소만 적어 둡니다.` });
  const sync = () => { file.disabled = !kindLocal.checked; url.disabled = !kindWeb.checked; };
  kindLocal.addEventListener('change', sync);
  kindWeb.addEventListener('change', sync);
  const row = (label, ...controls) => h('label', { class: 'row' }, h('span', { class: 'lbl', text: label }), ...controls);
  const dlg = h('dialog', { id: 'video-dialog', class: 'fmt-dialog video-dialog' });
  const ok = h('button', { type: 'submit', id: 'video-dialog-ok', class: 'primary', text: '넣기' });
  const form = h('form', { method: 'dialog' }, h('h2', { text: '동영상 넣기' }),
    h('div', { class: 'grid' },
      h('div', { class: 'row' }, h('span', { class: 'lbl', text: '종류' }),
        h('label', { class: 'inline' }, kindLocal, ' 내 컴퓨터의 파일'), h('label', { class: 'inline' }, kindWeb, ' 웹 동영상')),
      row('동영상 파일', file), row('웹 주소', url), row('미리보기 그림', poster),
      row('', h('label', { class: 'inline' }, inline, ' 글자처럼 취급'))),
    note, err,
    h('div', { class: 'buttons' }, h('button', { type: 'button', id: 'video-dialog-cancel', text: '취소' }), ok));
  dlg.append(form);
  document.body.append(dlg);
  let busy = false;
  form.addEventListener('submit', async ev => {
    ev.preventDefault();
    if (busy) return;
    err.textContent = '';
    const web = kindWeb.checked;
    const video = file.files?.[0];
    const image = poster.files?.[0];
    if (!web) {
      if (!video) { err.textContent = '동영상 파일을 고르세요.'; return; }
      if (!VIDEO_EXTS.includes(extOf(video.name))) { err.textContent = 'mp4, webm, mov, avi, wmv 파일만 넣을 수 있습니다.'; return; }
      if (video.size > MAX_BYTES) { err.textContent = `파일이 ${mb(video.size)}입니다. ${mb(MAX_BYTES)}까지만 넣을 수 있습니다.`; return; }
    } else if (!/https?:\/\//i.test(url.value)) {
      err.textContent = 'http:// 또는 https:// 주소를 적으세요.';
      return;
    }
    if (image && !IMAGE_EXTS.includes(extOf(image.name))) { err.textContent = '미리보기 그림은 PNG, JPEG, GIF, BMP만 됩니다.'; return; }
    if (image && image.size > MAX_BYTES) { err.textContent = `그림이 ${mb(image.size)}입니다. ${mb(MAX_BYTES)}까지만 됩니다.`; return; }
    busy = true;
    ok.disabled = true;
    try {
      const spec = web ? { type: 'web', tag: url.value.trim(), poster: null } : { type: 'local', file: null, poster: null };
      if (!web) spec.file = (await editor.uploadVideo(video)).id;
      if (image) spec.poster = (await editor.uploadImage(image)).id;
      editor.insertVideo(spec, { inline: inline.checked });
      dlg.close();
    } catch (e) {
      err.textContent = e.message;
      busy = false;
      ok.disabled = false;
    }
  });
  dlg.querySelector('#video-dialog-cancel').addEventListener('click', () => dlg.close());
  retireWithClose(dlg, editor);
  dlg.showModal();
  file.focus();
  return dlg;
}

// ------------------------------------------------------------------ editor --

export function newVideoItem(cs, spec, { inline = true, width = DEFAULT_W, height = DEFAULT_H } = {}) {
  const tmp = M.newTmp();
  return {
    tmp, c: `~${tmp}`, cs, kind: 'ole', inline, width, height, zOrder: 0, outMargin: [0, 0, 0, 0], className: '동영상',
    src: spec.poster || null,
    pos: { vertRelTo: 'PARA', vertAlign: 'TOP', horzRelTo: 'COLUMN', horzAlign: 'LEFT', vertOffset: 0, horzOffset: 0,
      flowWithText: true, textWrap: 'TOP_AND_BOTTOM', textFlow: 'BOTH_SIDES' },
    video: { type: spec.type, file: spec.file || null, poster: spec.poster || null, tag: spec.tag || '',
      url: spec.type === 'web' ? (/https?:\/\/[^\s"'<>\\]+/i.exec(spec.tag || '') || [''])[0] : '', format: '', mime: '' },
  };
}

const methods = {
  // {item, list, para, off, index} when the selection is exactly one video.
  selectedVideo() {
    const sel = this.selectedObject?.();
    return sel && sel.item.kind === 'ole' && sel.item.video ? sel : null;
  },

  // Insert a new video at the caret (replacing the selection); it ends up selected.
  insertVideo(spec, opts = {}) {
    const { doc, pos } = this.withoutSelection();
    const item = newVideoItem(this.typingShape(doc, pos), spec, opts);
    const r = M.insertChunks(doc, pos, [[item]]);
    const start = { list: pos.list, para: pos.para, off: pos.off };
    this.commit(r.doc, { anchor: start, focus: { ...start, off: start.off + 1 } });
    return item;
  },

  openVideoDialog() {
    return openVideoDialog(this);
  },

  // Play the selected video (a <video> in an overlay; a web video shows its address).
  playVideo() {
    const sel = this.selectedVideo();
    return sel ? openVideoPlayer(this, sel.item) : null;
  },
};

export function installVideo(Editor) {
  const proto = Editor.prototype;
  Object.assign(proto, methods);

  // double-click on a video plays it (other objects keep the properties dialog)
  const props = proto.openObjectDialog;
  proto.openObjectDialog = function (...args) {
    if (this.selectedVideo() && this.videoPlayWanted) { this.videoPlayWanted = false; this.playVideo(); return true; }
    return props.call(this, ...args);
  };
  const mouse = proto.pictureMouseDown;
  proto.pictureMouseDown = function (e) {
    this.videoPlayWanted = e.detail >= 2;
    try { return mouse.call(this, e); } finally { this.videoPlayWanted = false; }
  };

  const objectKey = proto.objectKey;
  proto.objectKey = function (e) {
    if (this.selectedVideo() && e.key === 'Enter' && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      this.playVideo();
      return true;
    }
    return objectKey.call(this, e);
  };
}
