import { EventEmitter } from 'node:events';
import { readFileSync } from 'node:fs';
import type { BrowserWindow } from 'electron';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const native = vi.hoisted(() => ({
  construct: vi.fn(), add: vi.fn(), remove: vi.fn(), bounds: vi.fn(), visible: vi.fn(),
  isFocused: vi.fn(), mainFocus: vi.fn(), size: vi.fn(), load: vi.fn(),
  isDestroyed: vi.fn(), close: vi.fn(), open: vi.fn(),
}));
vi.mock('electron', () => ({
  WebContentsView: class {
    setBounds = native.bounds;
    setVisible = native.visible;
    webContents = Object.assign(new EventEmitter(), {
      setWindowOpenHandler: native.open, isFocused: native.isFocused, loadURL: native.load,
      isDestroyed: native.isDestroyed, close: native.close,
    });
    constructor(options: unknown) { native.construct(options); }
  },
}));
import { Pane } from '../electron/formulator-pane.js';

const window = {
  contentView: { addChildView: native.add, removeChildView: native.remove },
  webContents: { focus: native.mainFocus },
  getContentSize: native.size,
} as unknown as BrowserWindow;
const origin = 'http://127.0.0.1:5567';
const hidden = { x: 0, y: 0, width: 0, height: 0 };

beforeEach(() => {
  vi.clearAllMocks();
  native.isFocused.mockReturnValue(false);
  native.isDestroyed.mockReturnValue(false);
  native.size.mockReturnValue([1000, 800]);
});

describe('Formulator native view', () => {
  it('mounts hidden, returns focus before hiding for an overlay, and restores the same page', async () => {
    const pane = new Pane();
    await pane.attach(window, origin);
    expect(native.visible).toHaveBeenLastCalledWith(false);
    expect(native.visible.mock.invocationCallOrder[0]).toBeLessThan(native.add.mock.invocationCallOrder[0]);
    expect(native.bounds).toHaveBeenLastCalledWith(hidden);
    pane.place(window, true);
    expect(native.visible).toHaveBeenLastCalledWith(true);
    native.isFocused.mockReturnValue(true);
    pane.place(window, false);
    expect(native.mainFocus).toHaveBeenCalledOnce();
    expect(native.mainFocus.mock.invocationCallOrder[0]).toBeLessThan(native.visible.mock.invocationCallOrder.at(-1)!);
    expect(native.visible).toHaveBeenLastCalledWith(false);
    expect(native.visible.mock.invocationCallOrder.at(-1)).toBeLessThan(native.bounds.mock.invocationCallOrder.at(-1)!);
    expect(native.bounds).toHaveBeenLastCalledWith(hidden);
    await pane.attach(window, origin);
    pane.place(window, true);
    expect(native.visible).toHaveBeenLastCalledWith(true);
    expect(native.add).toHaveBeenCalledOnce();
    expect(native.load).toHaveBeenCalledExactlyOnceWith(origin);
    expect(native.remove).not.toHaveBeenCalled();
  });

  it('keeps both CSS strips clear on resize and never draws an empty rectangle', async () => {
    const css = readFileSync(new URL('../src/components/components.css', import.meta.url), 'utf8');
    const tokens = readFileSync(new URL('../src/styles/tokens.css', import.meta.url), 'utf8');
    expect(tokens).toContain('--fnd-header-height: 56px;');
    expect(css).toMatch(/\.fnd-head \{[^}]*height: var\(--fnd-header-height\);/);
    expect(css).toMatch(/\.fnd-taskbar \{[^}]*height: 44px;/);
    const pane = new Pane();
    await pane.attach(window, origin);
    pane.place(window, true);
    expect(native.bounds).toHaveBeenLastCalledWith({ x: 0, y: 100, width: 1000, height: 700 });
    for (const size of [[400, 10], [0, 800], [400, 100]]) {
      native.size.mockReturnValue(size);
      pane.place(window, true);
      expect(native.visible).toHaveBeenLastCalledWith(false);
      expect(native.bounds).toHaveBeenLastCalledWith(hidden);
    }
    native.size.mockReturnValue([1280, 860]);
    pane.place(window, true);
    expect(native.bounds).toHaveBeenLastCalledWith({ x: 0, y: 100, width: 1280, height: 760 });
    expect(native.visible).toHaveBeenLastCalledWith(true);
    expect(native.mainFocus).not.toHaveBeenCalled();
  });

  it('isolates the page and confines navigation and redirects to the current lease', async () => {
    const pane = new Pane();
    await pane.attach(window, origin);
    expect(native.construct).toHaveBeenCalledExactlyOnceWith({
      webPreferences: { nodeIntegration: false, contextIsolation: true, sandbox: true },
    });
    expect(native.open.mock.calls[0][0]()).toEqual({ action: 'deny' });
    const page: EventEmitter = native.add.mock.calls[0][0].webContents;
    const next = 'http://127.0.0.1:5568';
    for (const event of ['will-navigate', 'will-redirect']) {
      for (const url of [origin, origin + '/data?q=1']) {
        const preventDefault = vi.fn();
        page.emit(event, { url, preventDefault });
        expect(preventDefault).not.toHaveBeenCalled();
      }
      for (const url of [next, origin + '0/', origin + '@example.org/', 'file:///tmp/x', 'javascript:void(0)']) {
        const preventDefault = vi.fn();
        page.emit(event, { url, preventDefault });
        expect(preventDefault).toHaveBeenCalledOnce();
      }
    }
    await pane.attach(window, next);
    expect(native.load).toHaveBeenLastCalledWith(next);
    expect(native.construct).toHaveBeenCalledOnce();
    const preventDefault = vi.fn();
    page.emit('will-navigate', { url: origin + '/', preventDefault });
    expect(preventDefault).toHaveBeenCalledOnce();
    page.emit('will-navigate', { url: next + '/', preventDefault });
    expect(preventDefault).toHaveBeenCalledOnce();
  });

  it('refuses a non-loopback or credential-bearing launch before creating a view', async () => {
    const pane = new Pane();
    for (const url of ['https://example.org', 'http://127.0.0.1:5567@example.org', 'http://x@127.0.0.1:5567',
      'http://127.0.0.1:0', 'http://127.0.0.1:65536', 'file:///tmp/x']) {
      await expect(pane.attach(window, url)).rejects.toThrow();
    }
    expect(native.construct).not.toHaveBeenCalled();
    expect(native.load).not.toHaveBeenCalled();
  });

  it('closes the renderer exactly once, including on load failure, and permits a fresh launch', async () => {
    const pane = new Pane();
    native.load.mockRejectedValueOnce(new Error('load failed'));
    await expect(pane.attach(window, origin)).rejects.toThrow('load failed');
    expect(native.remove).toHaveBeenCalledExactlyOnceWith(native.add.mock.calls[0][0]);
    expect(native.close).toHaveBeenCalledOnce();
    await pane.attach(window, origin);
    expect(native.construct).toHaveBeenCalledTimes(2);
    pane.detach(window);
    pane.detach(window);
    expect(native.remove).toHaveBeenCalledTimes(2);
    expect(native.close).toHaveBeenCalledTimes(2);
    await pane.attach(window, origin);
    native.isDestroyed.mockReturnValue(true);
    pane.detach(window);
    expect(native.remove).toHaveBeenCalledTimes(3);
    expect(native.close).toHaveBeenCalledTimes(2);
  });
});
