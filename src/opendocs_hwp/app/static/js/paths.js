// File paths as the server gives them: '/' separated, or on Windows 'C:\folder\file.hwp' and '\\server\share\file.hwp'.

const WINDOWS = /^(?:[A-Za-z]:|\\\\)/;

export const isWindowsPath = p => WINDOWS.test(p || '');

function cut(p) { // where the file name starts
  return isWindowsPath(p) ? Math.max(p.lastIndexOf('\\'), p.lastIndexOf('/')) + 1 : p.lastIndexOf('/') + 1;
}

export const baseName = p => (p || '').slice(cut(p || ''));

// The folder of a file: without a separator at its end, except for a root ('/', 'C:\').
export function dirName(p) {
  const at = cut(p || '');
  if (!at) return '';
  const dir = p.slice(0, at - 1);
  return dir === '' || /^[A-Za-z]:$/.test(dir) ? p.slice(0, at) : dir;
}

export function joinPath(dir, name) {
  if (!dir) return name;
  const sep = isWindowsPath(dir) ? '\\' : '/';
  return dir.endsWith('/') || dir.endsWith(sep) ? dir + name : dir + sep + name;
}
