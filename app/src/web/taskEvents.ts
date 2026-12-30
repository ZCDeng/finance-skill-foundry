import { webRead } from '../lib/webBridge.js';

/** Notifications only invalidate local views. Every read goes back through the current session. */
export function watchTask(taskId: string, boardChanged: () => void, reconcile: () => void) {
  let active = true;
  let stream: EventSource | undefined;
  let timer: number | undefined;
  let delay = 500;
  let interrupted = false;
  function close() {
    stream?.close();
    stream = undefined;
    window.clearTimeout(timer);
  }
  function connect() {
    if (!active || stream) return;
    const events = new EventSource('/api/tasks/' + encodeURIComponent(taskId) + '/events');
    stream = events;
    events.onerror = () => {
      if (stream !== events) return;
      close();
      interrupted = true;
      // A proxy can return a terminal HTTP error while the upstream restarts.
      // Do not depend on native EventSource retrying a CLOSED connection.
      void webRead('/api/session').catch(() => {});
      timer = window.setTimeout(connect, delay);
      delay = Math.min(delay * 2, 8000);
    };
    events.onopen = () => {
      if (stream !== events) return;
      delay = 500;
      if (interrupted) reconcile();
      interrupted = false;
    };
    events.onmessage = event => {
      if (stream !== events) return;
      const kind = JSON.parse(event.data).event;
      if (kind === 'expired') {
        close();
        active = false;
        void webRead('/api/session').catch(() => {});
      } else if (kind === 'board') boardChanged();
      else reconcile();
    };
  }
  function online() {
    if (!stream) {
      window.clearTimeout(timer);
      connect();
    }
  }
  connect();
  window.addEventListener('online', online);
  return () => {
    active = false;
    close();
    window.removeEventListener('online', online);
  };
}
