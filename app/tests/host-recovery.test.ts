import { describe, expect, it, vi } from 'vitest';
import { AgentClient, type AgentEvent } from '../electron/agent/client.js';
import { AgentHost } from '../electron/agent/host.js';

const draftReference = { draftId: 'd'.repeat(32), revision: 3 };
const model = { modelId: 'local' };
const saved = { type: 'user', text: '上一轮' };

function fixture() {
  const resolve = vi.fn().mockResolvedValue(model);
  const publish = vi.fn();
  const host = new AgentHost({
    varRoot: '/store', userData: '/app', providers: { resolve } as never, publish, onExit: vi.fn(),
  });
  const client = new AgentClient(41000, 'a'.repeat(32));
  const json = vi.spyOn(client, 'json').mockImplementation(async path => ({
    sessionId: path.slice('sessions/'.length), taskId: 'task', seat: 'analysis',
    events: [saved], running: false, pending: 0,
  }));
  const stream = vi.spyOn(client, 'stream').mockResolvedValue(undefined);
  const connect = vi.spyOn(host, 'connect').mockResolvedValue(client);
  return { host, connect, resolve, json, stream, publish };
}

describe('native session recovery', () => {
  it('keeps drafts and revision references separate by session through passive selection and a failed history read', async () => {
    const { host, connect, stream, json } = fixture();
    const text = '核对 "本期"\n</script>';
    await host.show('A', text, undefined, undefined, { draftReference });
    await host.show('B', '另一个任务');
    await host.show('A');
    expect(connect).not.toHaveBeenCalled();
    json.mockRejectedValueOnce(new Error('unavailable'));
    await expect(host.history('A')).rejects.toThrow('unavailable');
    const b = await host.history('B');
    expect(b).toMatchObject({ sessionId: 'B', draft: '另一个任务' });
    expect(b.draftReference).toBeUndefined();
    const a = await host.history('A');
    expect(a).toMatchObject({ sessionId: 'A', events: [saved], draft: text, draftReference });
    const resumed = await host.history('A');
    expect(resumed.draft).toBeUndefined();
    expect(resumed.draftReference).toBeUndefined();
    expect((await host.history('B')).draft).toBeUndefined();
    expect(stream).not.toHaveBeenCalled();
  });

  it('delivers a standalone revision anchor, then replaces an obsolete anchor when the draft changes', async () => {
    const { host, stream } = fixture();
    await host.show('A', undefined, undefined, undefined, { draftReference });
    expect((await host.history('A')).draftReference).toEqual(draftReference);
    await host.show('A', 'old', undefined, undefined, { draftReference });
    await host.show('A', 'new');
    const current = await host.history('A');
    expect(current.draft).toEqual('new');
    expect(current.draftReference).toBeUndefined();
    expect(stream).not.toHaveBeenCalled();
  });

  it('keeps a refused submission editable and clears it only after successful admission', async () => {
    const { host, resolve, stream } = fixture();
    const submit = () => host.show('A', '检查口径', undefined, undefined, { draftReference, submit: true });
    resolve.mockRejectedValueOnce(new Error('模型不可用'));
    await expect(submit()).rejects.toThrow('模型不可用');
    expect(stream).not.toHaveBeenCalled();
    expect(await host.history('A')).toMatchObject({ draft: '检查口径', draftReference });
    expect(await submit()).toEqual({ sessionId: 'A', submitted: true });
    expect(stream).toHaveBeenCalledExactlyOnceWith('sessions/A/turn', {
      model, text: '基于修订 3（' + draftReference.draftId + '）\n检查口径',
    }, expect.any(Function));
    await host.show('B');
    await host.show('A');
    const resumed = await host.history('A');
    expect(resumed.draft).toBeUndefined();
    expect(resumed.draftReference).toBeUndefined();
    expect(stream).toHaveBeenCalledOnce();
  });

  it('reattaches only the active session’s live events and refuses overlapping turns on that session', async () => {
    const { host, stream, publish } = fixture();
    const live: AgentEvent = { type: 'text', text: '正在核对' };
    const end: AgentEvent = { type: 'end', pending: 0 };
    let finish!: () => void;
    stream.mockImplementationOnce((_path, _body, emit) => new Promise<void>(resolve => {
      emit(live);
      finish = () => { emit(end); resolve(); };
    }));
    await host.show('A');
    await host.send('A', { text: '开始' });
    await host.show('B');
    expect(await host.history('B')).toMatchObject({ running: false, events: [saved] });
    await host.show('A');
    expect(await host.history('A')).toMatchObject({ running: true, events: [saved, live] });
    await expect(host.send('A', { text: '重复提交' })).rejects.toThrow('本轮尚未结束');
    await expect(host.send('B', { text: '独立问题' })).resolves.toEqual({ submitted: true });
    expect(stream).toHaveBeenCalledTimes(2);
    finish();
    expect(await host.history('A')).toMatchObject({ running: false, events: [saved] });
    expect(publish.mock.calls).toEqual([['A', live], ['A', end]]);
  });

  it('finishes an interrupted turn once without disclosing server details, then accepts a retry', async () => {
    const { host, stream, publish } = fixture();
    stream.mockRejectedValueOnce(new Error('private diagnostics'));
    await host.show('A');
    await host.send('A', { text: '继续' });
    expect(await host.history('A')).toMatchObject({ running: false, events: [saved] });
    expect(publish.mock.calls).toEqual([
      ['A', { type: 'error', message: '对话未完成，请重新打开当前任务。' }],
      ['A', { type: 'end', pending: 0 }],
    ]);
    await expect(host.send('A', { text: '重新开始' })).resolves.toEqual({ submitted: true });
    expect(stream).toHaveBeenCalledTimes(2);
  });
});
