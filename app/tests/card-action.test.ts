import { afterEach, describe, expect, it, vi } from 'vitest';
import { AgentClient } from '../electron/agent/client.js';

afterEach(() => { vi.unstubAllGlobals(); });

describe('native conversation card events', () => {
  it('keeps assistant text inert and preserves structured cards, filed versions and locators across split UTF-8 frames', async () => {
    const run = 'c'.repeat(32);
    const source = 'd'.repeat(64);
    const card = { kind: 'figure', title: '集团距生死线', run_id: run, select: { match: { entity: '集团' }, column: 'value' } };
    const result = {
      type: 'result', index: 1, state: 'success', cards: [card],
      filed: [{ sha256: source, ext: '.xlsx', seq: 3 }],
      locator: { run_id: run, row: 0, column: 'value' },
    };
    const events = [
      { type: 'text', text: JSON.stringify({ action: 'pin', card }) },
      { type: 'tool', index: 1, name: 'answer_cards' }, result,
      { type: 'child', sessionId: 'child', event: result },
      { type: 'end', pending: 0 },
    ];
    const bytes = new TextEncoder().encode(events.map(event => 'data: ' + JSON.stringify(event) + '\n\n').join(''));
    const stream = new ReadableStream({
      start(controller) {
        for (let i = 0; i < bytes.length; i += 5) controller.enqueue(bytes.slice(i, i + 5));
        controller.close();
      },
    });
    const request = vi.fn().mockResolvedValue(new Response(stream, { headers: { 'content-type': 'text/event-stream; charset=utf-8' } }));
    vi.stubGlobal('fetch', request);
    const publish = vi.fn();
    await new AgentClient(41000, 'x'.repeat(32)).stream('sessions/root/turn', { text: '看数据' }, publish);
    expect(publish.mock.calls).toEqual(events.map(event => [event]));
    expect(request).toHaveBeenCalledOnce();
  });

  it.each([
    ['application/json', 'data: {"type":"end","pending":0}\n\n'],
    ['text/event-stream', 'data: {"type":"result"'],
    ['text/event-stream', 'data: invalid\n\n'],
  ])('does not publish an invalid or incomplete card frame (%s)', async (type, body) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, { headers: { 'content-type': type } })));
    const publish = vi.fn();
    await expect(new AgentClient(41000, 'x'.repeat(32)).stream('sessions/root/turn', {}, publish)).rejects.toThrow();
    expect(publish).not.toHaveBeenCalled();
  });
});
