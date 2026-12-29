import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  handlers: new Map<string, (...args: any[]) => Promise<any>>(),
  run: vi.fn(),
  openPath: vi.fn(),
  chooser: vi.fn(),
  workspace: vi.fn(),
  reportExport: vi.fn(),
}));
vi.mock('electron', () => ({
  ipcMain: { handle: (name: string, handler: any) => mocks.handlers.set(name, handler) },
  shell: { openPath: mocks.openPath },
  dialog: { showOpenDialog: mocks.chooser },
}));
vi.mock('../electron/foundry.js', async (original) => ({
  ...await original<typeof import('../electron/foundry.js')>(),
  runFoundry: mocks.run,
  runFoundryJson: async (...args: unknown[]) => JSON.parse(await mocks.run(...args)),
}));
vi.mock('../electron/harness/workspace.js', () => ({ ensureTaskWorkspace: mocks.workspace }));
vi.mock('../electron/reports/host.js', () => ({ ReportHost: class { export = mocks.reportExport; } }));
import { registerIpc } from '../electron/ipc/register.js';
import { CHANNELS } from '../electron/ipc/contract.js';
import { FoundryFailure, FoundryRefusal } from '../electron/foundry.js';

const task = 'a'.repeat(32);
const hash = 'c'.repeat(64);
const invoke = (name: string, ...args: unknown[]) => mocks.handlers.get(name)!({}, ...args);

beforeEach(() => {
  mocks.handlers.clear();
  vi.clearAllMocks();
  mocks.workspace.mockReturnValue('/workspace/task-a');
  mocks.run.mockResolvedValue('{}');
  mocks.openPath.mockResolvedValue('');
});

describe('source-locator dedicated IPC', () => {
  it('rejects path arguments before the CLI runs', async () => {
    registerIpc({ varRoot: '/store' });
    expect((await invoke(CHANNELS.sourceLocatorOpen, task, { path: '/tmp/secret.xlsx' })).ok).toBe(false);
    expect((await invoke(CHANNELS.sourceLocatorOpen, task, { fact_id: 'fact-a', dataset_id: 'ds' })).ok).toBe(false);
    expect(mocks.run).not.toHaveBeenCalled();
  });

  it('does not open a workbook when the locator is unavailable, forbidden, or has no archived page', async () => {
    registerIpc({ varRoot: '/store' });
    mocks.run.mockResolvedValueOnce(JSON.stringify({ status: 'locator_unavailable' }));
    expect(await invoke(CHANNELS.sourceLocatorOpen, task, { run_id: 'run-a', row: 0, column: 'expense' })).toEqual({
      ok: true,
      value: { status: 'locator_unavailable' },
    });
    mocks.run.mockResolvedValueOnce(JSON.stringify({ status: 'locator_forbidden' }));
    expect((await invoke(CHANNELS.sourceLocatorOpen, task, { fact_id: 'missing' })).value).toEqual({
      status: 'locator_forbidden',
    });
    mocks.run.mockResolvedValueOnce(JSON.stringify({
      status: 'ok',
      locator: { kind: 'pdf', preview_available: false, source_hash: hash },
      preview: { available: false, handle: 'e'.repeat(64) },
    }));
    const missing = await invoke(CHANNELS.sourceLocatorOpen, task, { fact_id: 'fact-pdf' });
    expect(missing.value.status).toBe('ok');
    expect(missing.value.preview.available).toBe(false);
    expect(mocks.run.mock.calls.some((call) => call[1] === 'deliverable-path')).toBe(false);
    expect(mocks.run.mock.calls.some((call) => call[1] === 'source-locator-preview-file')).toBe(false);
  });

  it('answers a failing CLI with a fixed code, never its stderr', async () => {
    registerIpc({ varRoot: '/store' });
    mocks.run.mockRejectedValueOnce(new FoundryFailure('foundry exited 1: cannot read /Users/x/secret.xlsx', 1));
    const failed = await invoke(CHANNELS.sourceLocatorOpen, task, { fact_id: 'fact-expense' });
    expect(failed).toEqual({ ok: false, refused: false, message: 'locator_unavailable' });
    expect(JSON.stringify(failed)).not.toContain('/');
    mocks.run.mockRejectedValueOnce(new FoundryRefusal('no such fact in /Users/x/secret', 3));
    expect(await invoke(CHANNELS.sourceLocatorOpen, task, { fact_id: 'fact-expense' })).toEqual({
      ok: false, refused: true, message: 'locator_forbidden',
    });
    mocks.run.mockResolvedValueOnce('not json at all');
    expect((await invoke(CHANNELS.sourceLocatorOpen, task, { fact_id: 'fact-expense' })).message).toBe('locator_unavailable');
    expect((await invoke(CHANNELS.sourceLocatorOpen, task, { fact_id: 'bad id/with/path' })).message).toBe('locator_error');
    expect((await invoke(CHANNELS.sourceLocatorOpen, 'not-a-task', { fact_id: 'fact-expense' })).message).toBe('locator_error');
  });

  const payload = (digest = hash) => JSON.stringify({
    source_hash: digest, sheet: '费用', sheets: ['费用', '总表'],
    cells: [{ display: '20' }, { address: 'E18', display: '/', cached_value: 'https://example.com', file: '/store/secret.xlsx' }],
    path: '/store/secret.xlsx', prefetched: [{ sheet: '总表', cells: [{ display: '/' }], file: '/store/secret.xlsx' }],
  });

  it('reads an authorized sheet without placing a file or opening a native pane', async () => {
    registerIpc({ varRoot: '/store' });
    const dataset_id = 'b'.repeat(32);
    mocks.run.mockResolvedValueOnce(JSON.stringify({ status: 'ok', locator: {
      dataset_id, source_hash: hash, kind: 'xlsx', excel_range: '费用!D18', preview_available: true,
      path: '/store/secret.xlsx',
    } })).mockResolvedValueOnce(payload());
    const result = await invoke(CHANNELS.sourceLocatorOpen, task, { fact_id: 'fact-a' });
    expect(result.value).toMatchObject({
      task, sha256: hash, viewer: 'workbook',
      page: { sheet: '费用', cells: [{ display: '20' }, { address: 'E18', display: '/', cached_value: 'https://example.com' }] },
    });
    expect(JSON.stringify(result)).not.toContain('/store');
    expect(result.value.page.prefetched).toBeUndefined();
    expect(mocks.run.mock.calls.map((call) => call[1])).toEqual(['open-source-locator', 'workbook-sheet-preview']);
    expect(JSON.parse(mocks.run.mock.calls[1][2][1])).toMatchObject({ sha256: hash, dataset_id, sheet: '费用', focus_range: 'D18' });
    const next = await invoke(CHANNELS.previewPage, task, hash, { sheet: '总表' });
    expect(next.value.sheet).toBe('总表');
    expect(next.value.cells).toEqual([{ display: '/' }]);
    expect(JSON.stringify(next)).not.toContain('/store');
    expect((await invoke(CHANNELS.previewPage, 'f'.repeat(32), hash, { sheet: '总表' })).ok).toBe(false);
    expect((await invoke(CHANNELS.previewPage, task, hash, { sheet: '总表', path: '/tmp/x' })).ok).toBe(false);
    await invoke(CHANNELS.previewClose);
    expect((await invoke(CHANNELS.previewPage, task, hash, { sheet: '总表' })).ok).toBe(false);
    expect(mocks.run).toHaveBeenCalledTimes(2);
  });

  it('refuses a forged workbook digest, path or task, and hides CLI errors', async () => {
    registerIpc({ varRoot: '/store' });
    for (const args of [[task, '/tmp/x', '.xlsx'], [task, hash, '../x'], ['bad', hash, '.xlsx'],
      [task, hash, '.xlsx', { run_id: 'r', sheet: '总表', dataset_id: 'ds' }]]) {
      expect((await invoke(CHANNELS.previewOpen, ...args)).ok).toBe(false);
    }
    expect(mocks.run).not.toHaveBeenCalled();
    mocks.run.mockResolvedValueOnce(payload('f'.repeat(64))).mockRejectedValueOnce(new FoundryRefusal('/tmp/x', 3));
    expect((await invoke(CHANNELS.previewOpen, task, hash, '.xlsx')).ok).toBe(false);
    const failure = await invoke(CHANNELS.previewOpen, task, hash, '.xlsx');
    expect(failure.refused).toBe(true);
    expect(JSON.stringify(failure)).not.toContain('/tmp/x');
  });

  it('keeps four LRU digests but reauthorizes every open, even across tasks', async () => {
    const { shutdown } = registerIpc({ varRoot: '/store' });
    const calls: boolean[] = [];
    mocks.run.mockImplementation(async (_binding, _command, args) => {
      const { sha256, prefetch } = JSON.parse(args[1]);
      calls.push(prefetch);
      return payload(sha256);
    });
    for (const key of '12341521') {
      expect((await invoke(CHANNELS.previewOpen, task, key.repeat(64), '.xlsx')).ok).toBe(true);
    }
    expect(calls).toEqual([true, true, true, true, false, true, true, false]);
    const other = 'f'.repeat(32);
    mocks.run.mockRejectedValueOnce(new FoundryRefusal('outside task', 3));
    expect((await invoke(CHANNELS.previewOpen, other, '1'.repeat(64), '.xlsx')).ok).toBe(false);
    expect((await invoke(CHANNELS.previewPage, other, '1'.repeat(64), { sheet: '总表' })).ok).toBe(false);
    shutdown();
  });
});
