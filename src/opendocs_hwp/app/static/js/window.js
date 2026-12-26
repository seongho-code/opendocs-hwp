// `opendocs-hwp app` (app/desktop.py) shows this page in a window of its own and ends when the last window is closed.
// The page tells it that the window is there by holding a WebSocket open; nothing is sent over it. A timer would not
// do: browsers slow down or stop the timers of a window that is minimized.

const KEY = 'opendocs-window';

export function holdWindow(params, token) {
  let own = params.get('w') === '1';
  try { // the address loses its query (app.js); a reloaded page still knows
    if (own) sessionStorage.setItem(KEY, '1');
    else own = sessionStorage.getItem(KEY) === '1';
  } catch (err) { /* storage may be unavailable */ }
  if (!own || !token) return;
  const connect = () => {
    const socket = new WebSocket(`ws://${location.host}/api/window?t=${encodeURIComponent(token)}`);
    socket.addEventListener('close', () => setTimeout(connect, 1000));
  };
  connect();
}
