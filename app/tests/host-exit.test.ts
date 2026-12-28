import { EventEmitter } from 'node:events';
import { PassThrough } from 'node:stream';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AgentHost } from '../electron/agent/host.js';

const spawn = vi.hoisted(() => vi.fn());
vi.mock('node:child_process', () => ({ spawn }));

function child() {
  const process = Object.assign(new EventEmitter(), { stdout: new PassThrough(), kill: vi.fn() });
  spawn.mockReturnValueOnce(process);
  return process;
}

function fixture() {
  const onExit = vi.fn();
  const publish = vi.fn();
  const host = new AgentHost({
    varRoot: '/app/store', userData: '/app', providers: {} as never, publish, onExit,
  });
  return { host, onExit, publish };
}

function handshake(port: number) {
  return JSON.stringify({ port, token: 'a'.repeat(32) }) + '\n';
}

beforeEach(() => {
  // The live service also opens a child activity stream after the handshake.
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 204 })));
});
afterEach(() => {
  spawn.mockReset();
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe('the private agent-serve process', () => {
  it('uses the app store, local ephemeral port and an allowlist without ambient tasks, secrets or loader overrides', async () => {
    const approved = {
      FOUNDRY_BIN: '/A B/foundry', FOUNDRY_FORMULATOR_BIN: '/A B/data_formulator',
      PATH: '/bin', HOME: '/home', LANG: 'zh_CN.UTF-8', LC_ALL: 'C', TMPDIR: '/tmp',
    };
    for (const [key, value] of Object.entries(approved)) vi.stubEnv(key, value);
    for (const key of ['FOUNDRY_VAR', 'FOUNDRY_TASK', 'FOUNDRY_SESSION', 'OPENAI_API_KEY', 'AWS_SECRET_ACCESS_KEY',
      'ANTHROPIC_API_KEY', 'HTTP_PROXY', 'PYTHONPATH', 'NODE_OPTIONS']) vi.stubEnv(key, 'ambient');
    const { host } = fixture();
    const first = child();
    const pending = host.connect();
    expect(spawn).toHaveBeenCalledExactlyOnceWith('/A B/foundry',
      ['agent-serve', '--var', '/app/store', '--host', '127.0.0.1', '--port', '0'],
      { env: approved, stdio: ['ignore', 'pipe', 'ignore'] });
    first.stdout.write(handshake(41000));
    await pending;
    host.stop();
    first.emit('close', 0);
  });

  it('shares one startup and skips diagnostics, invalid handshakes and partial lines until the real banner arrives', async () => {
    vi.stubEnv('FOUNDRY_BIN', undefined);
    const { host } = fixture();
    const first = child();
    const pending = host.connect();
    expect(host.connect()).toBe(pending);
    expect(spawn).toHaveBeenCalledOnce();
    expect(spawn.mock.calls[0][0]).toBe('foundry');
    const ready = vi.fn();
    void pending.then(ready);
    first.stdout.write('starting...\n' + handshake(0) + handshake(65536) + handshake(1.5));
    first.stdout.write('{"token":"short","port":40000}\n');
    const line = handshake(41000);
    first.stdout.write(line.slice(0, -1));
    await Promise.resolve();
    expect(ready).not.toHaveBeenCalled();
    first.stdout.write('\n');
    await pending;
    expect(ready).toHaveBeenCalledOnce();
    host.stop();
    first.emit('close', 0);
  });

  it('only forwards child activity under an opened parent session', async () => {
    const { host, publish } = fixture();
    const record = { type: 'child', sessionId: 'child', event: { type: 'thinking' } };
    const frames = ['foreign', 'root'].map(parent => 'data: ' + JSON.stringify({ parent, record }) + '\n\n');
    vi.mocked(fetch).mockResolvedValueOnce(new Response(frames.join(''), { headers: { 'content-type': 'text/event-stream' } }));
    await host.show('root');
    const first = child();
    const pending = host.connect();
    first.stdout.write(handshake(42000));
    await pending;
    expect(fetch).toHaveBeenCalledExactlyOnceWith('http://127.0.0.1:42000/api/children', expect.objectContaining({
      method: 'GET', redirect: 'error', headers: expect.objectContaining({ Authorization: 'Bearer ' + 'a'.repeat(32) }),
    }));
    await vi.waitFor(() => expect(publish).toHaveBeenCalledExactlyOnceWith('root', record));
    await expect(host.history('child')).rejects.toThrow('请先打开当前任务');
    host.stop();
    first.emit('close', 0);
  });

  it('reports a live service exit once and negotiates a new connection on retry', async () => {
    const { host, onExit } = fixture();
    const first = child();
    const pending = host.connect();
    first.stdout.write(handshake(41000));
    const initial = await pending;
    first.emit('close', 1);
    expect(onExit).toHaveBeenCalledOnce();
    const second = child();
    const retry = host.connect();
    second.stdout.write(handshake(42000));
    expect(await retry).not.toBe(initial);
    expect(spawn).toHaveBeenCalledTimes(2);
    host.stop();
    second.emit('close', 0);
    expect(onExit).toHaveBeenCalledOnce();
  });

  it('ignores a late close from a stopped process without dropping its replacement', async () => {
    const { host, onExit } = fixture();
    const first = child();
    const pending = host.connect();
    first.stdout.write(handshake(41000));
    await pending;
    host.stop();
    host.stop();
    expect(first.kill).toHaveBeenCalledOnce();
    const second = child();
    const retry = host.connect();
    first.emit('close', 0);
    second.stdout.write(handshake(42000));
    await retry;
    expect(host.connect()).toBe(retry);
    host.stop();
    second.emit('close', 0);
    expect(onExit).not.toHaveBeenCalled();
  });

  it('rejects startup through the waiting caller without announcing a live service crash', async () => {
    const { host, onExit } = fixture();
    const first = child();
    const pending = host.connect();
    first.emit('close', 1);
    await expect(pending).rejects.toThrow('本地对话服务已退出');
    expect(onExit).not.toHaveBeenCalled();
  });

  it('kills an unresponsive service and lets a later launch recover', async () => {
    vi.useFakeTimers();
    const { host } = fixture();
    const first = child();
    const timedOut = expect(host.connect()).rejects.toThrow('启动超时');
    await vi.advanceTimersByTimeAsync(15_000);
    await timedOut;
    expect(first.kill).toHaveBeenCalledOnce();
    first.emit('close', 1);
    const second = child();
    const pending = host.connect();
    second.stdout.write(handshake(42000));
    await pending;
    host.stop();
    second.emit('close', 0);
    expect(vi.getTimerCount()).toBe(0);
  });
});
