import { mkdtempSync, readFileSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AgentClient } from '../electron/agent/client.js';
import { AgentHost } from '../electron/agent/host.js';
import { CHANNELS } from '../electron/ipc/contract.js';
import { registerIpc } from '../electron/ipc/register.js';

const mocks = vi.hoisted(() => ({
  handlers: new Map<string, (...args: unknown[]) => Promise<any>>(),
  run: vi.fn(), remember: vi.fn(), place: vi.fn(),
}));
vi.mock('electron', () => ({ ipcMain: { handle: mocks.handlers.set.bind(mocks.handlers) } }));
vi.mock('../electron/foundry.js', async (load) => ({
  ...await load<typeof import('../electron/foundry.js')>(),
  runFoundry: mocks.run,
  runFoundryJson: async (...args: unknown[]) => JSON.parse(await mocks.run(...args)),
}));

const task = 'b'.repeat(32);
const windowId = 'a'.repeat(32);
const window = {};
const invoke = (channel: string, ...args: unknown[]) => mocks.handlers.get(channel)!({}, ...args);
const open = (...args: unknown[]) => invoke(CHANNELS.harnessOpen, ...args);
let userData: string;
let host: AgentHost;
let client: AgentClient;
let shutdown: () => void;

beforeEach(() => {
  mocks.handlers.clear();
  vi.clearAllMocks();
  userData = mkdtempSync(join(tmpdir(), 'fa-agent-'));
  host = new AgentHost({ varRoot: '/store', userData, providers: {} as never, publish: vi.fn(), onExit: vi.fn() });
  client = new AgentClient(41000, 'a'.repeat(32));
  vi.spyOn(client, 'json').mockResolvedValue({ events: [], running: false });
  vi.spyOn(host, 'connect').mockResolvedValue(client);
  mocks.run.mockImplementation(async (_binding, command) => command === 'create' ? windowId + '\n' : '{}');
  ({ shutdown } = registerIpc({ varRoot: '/store' }, {
    host, formulator: { place: mocks.place } as never, wiring: () => ({ state: 'ready' }),
    window: () => window as never, remember: mocks.remember, userData: () => userData,
  }));
});

afterEach(() => {
  shutdown();
  rmSync(userData, { recursive: true, force: true });
});

describe('desktop session registration', () => {
  it('reports readiness without starting the service or exposing its loopback origin', async () => {
    expect(await invoke(CHANNELS.harnessStatus)).toEqual({
      ok: true, value: { wiring: { state: 'ready' }, consequence: null, origin: null },
    });
    expect(host.connect).not.toHaveBeenCalled();
  });

  it.each([
    ['analysis', 'analysis'], ['author', 'author'], ['period', 'period'], ['followup', 'f3'],
  ])('registers the %s role and workspace before exposing the session', async (intent, preset) => {
    const show = vi.spyOn(host, 'show');
    const seed = intent === 'followup' ? { windowId, briefSha: 'e'.repeat(64), verbatim: '为什么？' } : {};
    const reply = await open(intent, task, seed);
    expect(reply).toMatchObject({ ok: true, value: { sessionId: expect.stringMatching(/^[0-9a-f]{32}$/), preset, submitted: false } });
    const { sessionId } = reply.value;
    const workspace = join(userData, 'workspace', task);
    expect(statSync(workspace).isDirectory()).toBe(true);
    const record = mocks.run.mock.calls.findIndex(([, command]) => command === 'record-session');
    expect(record).toBeGreaterThanOrEqual(0);
    const [binding, , args] = mocks.run.mock.calls[record];
    expect(binding).toMatchObject({ task, session: sessionId, varRoot: '/store', actor: 'manager' });
    expect(args).toEqual(['--role', intent, '--workspace', workspace,
      ...(['period', 'followup'].includes(intent) ? ['--window', windowId] : []),
      ...(intent === 'followup' ? ['--verbatim', seed.verbatim] : []),
    ]);
    expect(mocks.run.mock.invocationCallOrder[record]).toBeLessThan(show.mock.invocationCallOrder[0]);
    expect(host.connect).not.toHaveBeenCalled();
    const { seats } = JSON.parse(readFileSync(new URL('../../foundry/resources/tool_contracts/seat_rosters.json', import.meta.url), 'utf8'));
    expect(seats[preset].length).toBeGreaterThan(0);
    if (intent === 'period') {
      expect(mocks.run.mock.calls[0]).toEqual([expect.objectContaining({ task }), 'create']);
    }
    if (intent === 'followup') {
      expect(seats[preset]).toEqual(['query-locked']);
      const { draft } = await host.history(sessionId);
      expect(draft).toContain(windowId);
      expect(draft).toContain(seed.briefSha);
      expect(draft).toContain('query-locked');
    }
  });

  it('does not grant access when registration is refused', async () => {
    const show = vi.spyOn(host, 'show');
    mocks.run.mockRejectedValueOnce(new Error('registration refused'));
    expect(await open('author', task)).toMatchObject({ ok: false, message: 'registration refused' });
    const [{ session }] = mocks.run.mock.calls[0];
    expect(session).toMatch(/^[a-f0-9]{32}$/);
    expect(show).not.toHaveBeenCalled();
    expect(await invoke(CHANNELS.agentHistory, session)).toMatchObject({ ok: false });
    expect(host.connect).not.toHaveBeenCalled();
  });

  it('rejects forged roles, paths, window ids and unsolicited submissions before recording a session', async () => {
    for (const args of [
      ['f3', task], ['__proto__', task], ['analysis', '../x'], ['followup', task, { windowId: '../x' }],
      ['followup', task, { submit: true, requestId: 'id', verbatim: '直接发送' }],
      ['analysis', task, { submit: true, verbatim: '没有操作编号' }],
      ['analysis', task, { verbatim: 'x\0y' }],
    ]) expect(await open(...args)).toMatchObject({ ok: false });
    expect(mocks.run).not.toHaveBeenCalled();
    expect(host.connect).not.toHaveBeenCalled();
  });

  it('resumes the latest root after refreshing it, never its child or a different role', async () => {
    mocks.run.mockResolvedValueOnce(JSON.stringify({ sessions: [
      { role: 'analysis', session_id: 'old' }, { role: 'analysis', session_id: 'root' },
      { role: 'analysis', session_id: 'child', parent_session_id: 'root' }, { role: 'period', session_id: 'period' },
    ] }));
    const show = vi.spyOn(host, 'show');
    expect(await open('analysis', task, { verbatim: '继续分析' })).toMatchObject({ ok: true, value: { sessionId: 'root', submitted: false } });
    expect(mocks.run.mock.calls.map(([, command]) => command)).toEqual(['task-show', 'analysis-refresh']);
    expect(mocks.run.mock.calls[1][0]).toMatchObject({ task, session: 'root' });
    expect(mocks.run.mock.invocationCallOrder[1]).toBeLessThan(show.mock.invocationCallOrder[0]);
    await expect(host.history('child')).rejects.toThrow('请先打开当前任务');
    expect((await host.history('root')).draft).toBe('继续分析');
  });

  it('switches tasks through agent-serve and only opens the root returned by a successful resume', async () => {
    const resume = (id: string) => invoke('agent:resume', id);
    expect(await resume('../other')).toMatchObject({ ok: false });
    expect(host.connect).not.toHaveBeenCalled();
    const json = vi.mocked(client.json);
    json.mockRejectedValueOnce(new Error('inactive task'))
      .mockResolvedValueOnce({ sessionId: '../other' })
      .mockResolvedValueOnce({ sessionId: 'root' });
    expect(await resume(task)).toMatchObject({ ok: false });
    expect(await resume(task)).toMatchObject({ ok: false });
    await expect(host.history('root')).rejects.toThrow('请先打开当前任务');
    expect(await resume(task)).toMatchObject({ ok: true, value: { sessionId: 'root', preset: 'analysis', submitted: false } });
    expect(json.mock.calls).toEqual(Array(3).fill(['resume', { taskId: task }]));
    await host.history('root');
    expect(json).toHaveBeenLastCalledWith('sessions/root');
    expect(mocks.run).not.toHaveBeenCalled();
  });

  it('reserves the native layer for Formulator across screen changes', async () => {
    const screens = ['formulator', 'workbench', 'analysis', 'preview', 'formulator', ''];
    for (const screen of screens) expect(await invoke(CHANNELS.paneVisible, screen)).toEqual({ ok: true, value: { screen } });
    expect(mocks.remember.mock.calls).toEqual(screens.map(screen => [screen]));
    expect(mocks.place.mock.calls).toEqual(screens.map(screen => [window, screen === 'formulator']));
    expect(host.connect).not.toHaveBeenCalled();
  });
});
