import { once } from 'node:events';
import { createServer } from 'node:http';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AgentClient } from '../electron/agent/client.js';
import { AgentHost } from '../electron/agent/host.js';

const token = 'private-'.repeat(5);
const model = { providerId: 'configured', modelId: 'configured-model' };

function fixture() {
  const resolve = vi.fn().mockResolvedValue(model);
  const publish = vi.fn();
  const host = new AgentHost({
    varRoot: '/store', userData: '/app', providers: { resolve } as never, publish, onExit: vi.fn(),
  });
  const connect = vi.spyOn(host, 'connect').mockResolvedValue(new AgentClient(41000, token));
  const request = vi.fn();
  vi.stubGlobal('fetch', request);
  return { host, connect, resolve, request, publish };
}

afterEach(() => { vi.unstubAllGlobals(); });

describe('desktop agent permissions', () => {
  it('requires registration and explicit opening before any history, prompt, answer or control request', async () => {
    const { host, connect, resolve, request } = fixture();
    const { sessionId } = await host.open('analysis');
    for (const id of [sessionId, 'unknown', 'child', '../other']) {
      await expect(host.history(id)).rejects.toThrow('请先打开当前任务');
      await expect(host.send(id, { text: '继续' })).rejects.toThrow('请先打开当前任务');
      await expect(host.send(id, { answers: [] })).rejects.toThrow('请先打开当前任务');
      await expect(host.control(id, 'stop')).rejects.toThrow('请先打开当前任务');
    }
    expect(connect).not.toHaveBeenCalled();
    expect(resolve).not.toHaveBeenCalled();
    expect(request).not.toHaveBeenCalled();
  });

  it('rejects path substitution, session creation, forking and role changes locally', async () => {
    const { host, connect } = fixture();
    for (const id of ['', '..', 'a/b', 'a%2Fb', 'a?x=1', 'a#x', 'a\n', 'http://localhost']) {
      await expect(host.show(id)).rejects.toThrow('会话编号无效');
    }
    await host.show('a-b_1');
    for (const action of ['create', 'fork', 'select', 'turn', 'stop/../turn', 'steer?seat=author']) {
      await expect(host.control('a-b_1', action as never)).rejects.toThrow('不支持此操作');
    }
    expect(connect).not.toHaveBeenCalled();
  });

  it('only forwards the resolved model and message to the active session, never renderer-supplied authority', async () => {
    const { host, request, resolve, publish } = fixture();
    const id = 'active';
    await host.show(id);
    const end = { type: 'end', pending: 0 };
    const turn = () => new Response('data: ' + JSON.stringify(end) + '\n\n', {
      headers: { 'content-type': 'text/event-stream' },
    });
    request.mockResolvedValueOnce(turn()).mockResolvedValueOnce(turn())
      .mockResolvedValueOnce(Response.json({ ok: true })).mockResolvedValueOnce(Response.json({ ok: true }));
    const extra = {
      taskId: 'foreign', sessionId: 'other', seat: 'author', cwd: '/other', token: 'forged',
      baseUrl: 'http://other', apiKey: 'injected', provider: 'p', model: 'm',
    };
    await host.send(id, { ...extra, text: '检查' });
    await vi.waitFor(() => expect(publish).toHaveBeenCalledTimes(1));
    await host.send(id, { ...extra, answers: ['是'] });
    await vi.waitFor(() => expect(publish).toHaveBeenCalledTimes(2));
    expect(resolve.mock.calls).toEqual([['p', 'm'], ['p', 'm']]);
    expect(publish.mock.calls).toEqual([[id, end], [id, end]]);
    await host.control(id, 'steer', '补充');
    await host.control(id, 'stop');
    expect(request.mock.calls.map(([url, init]) => [url, init.method, JSON.parse(init.body)])).toEqual([
      ['http://127.0.0.1:41000/api/sessions/active/turn', 'POST', { model, text: '检查' }],
      ['http://127.0.0.1:41000/api/sessions/active/answer', 'POST', { model, answers: ['是'] }],
      ['http://127.0.0.1:41000/api/sessions/active/steer', 'POST', { text: '补充' }],
      ['http://127.0.0.1:41000/api/sessions/active/stop', 'POST', {}],
    ]);
    for (const [, init] of request.mock.calls) {
      expect(init.redirect).toBe('error');
      expect(init.headers.Authorization).toBe('Bearer ' + token);
    }
  });

  it('sends the token only in the main-process authorization header and refuses even a same-origin redirect', async () => {
    const received: unknown[] = [];
    const server = createServer((request, response) => {
      received.push([request.method, request.url, request.headers.authorization, request.headers.origin]);
      if (request.url === '/api/sessions/active') response.writeHead(307, { Location: '/redirected' });
      response.end('{}');
    });
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
    try {
      const address = server.address();
      if (!address || typeof address === 'string') throw new Error('missing TCP address');
      const client = new AgentClient(address.port, token);
      await expect(client.json('sessions/active')).rejects.toThrow();
      expect(received).toEqual([['GET', '/api/sessions/active', 'Bearer ' + token, undefined]]);
    } finally {
      server.closeAllConnections();
      await new Promise<void>(resolve => server.close(() => resolve()));
    }
  });

  it.each([[401, '无法访问'], [403, '无法访问'], [409, '状态已变化']])(
    'does not echo private server responses on HTTP %i', async (status, message) => {
      const { host, request } = fixture();
      await host.show('active');
      request.mockResolvedValueOnce(new Response('/private/path ' + token, { status: Number(status) }));
      const history = host.history('active');
      await expect(history).rejects.toThrow(String(message));
      await expect(history).rejects.not.toThrow(/private/);
    },
  );
});
