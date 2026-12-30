// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { watchTask } from '../src/web/taskEvents.js';
import { webRead } from '../src/lib/webBridge.js';

vi.mock('../src/lib/webBridge.js', () => ({webRead: vi.fn(async () => ({}))}));
class Source {
  static all: Source[] = [];
  close = vi.fn();
  onerror?: () => void;
  onopen?: () => void;
  onmessage?: (message: {data:string}) => void;
  constructor(public url: string) { Source.all.push(this); }
  emit(event:string) { this.onmessage?.({data: JSON.stringify({event})}); }
}
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
  Source.all = [];
});
it('reconciles after a terminal disconnect and drops events and retries from the old task', () => {
  vi.useFakeTimers();
  vi.stubGlobal('EventSource',Source);
  const board = vi.fn(), reload = vi.fn();
  const stop = watchTask('a/b',board,reload);
  const first = Source.all[0];
  expect(first.url).toBe('/api/tasks/a%2Fb/events');
  first.onopen?.();
  first.emit('board');
  expect(board).toHaveBeenCalledTimes(1);
  expect(reload).not.toHaveBeenCalled();
  first.onerror?.();
  expect(first.close).toHaveBeenCalled();
  vi.advanceTimersByTime(500);
  const second = Source.all[1];
  second.onerror?.();
  vi.advanceTimersByTime(1000);
  const third = Source.all[2];
  third.onopen?.();
  first.emit('refresh');
  expect(reload).toHaveBeenCalledTimes(1);
  third.onerror?.();
  stop();
  vi.advanceTimersByTime(10000);
  expect(Source.all).toHaveLength(3);
});
it('stops subscriptions and verifies the session on revocation', () => {
  vi.useFakeTimers();
  vi.stubGlobal('EventSource', Source);
  const stop = watchTask('task', vi.fn(), vi.fn());
  Source.all[0].emit('expired');
  expect(webRead).toHaveBeenCalledWith('/api/session');
  window.dispatchEvent(new Event('online'));
  vi.advanceTimersByTime(10000);
  expect(Source.all).toHaveLength(1);
  stop();
});
