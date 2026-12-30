// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { ChatRequest } from '../src/types/agent.js';

const csrf = 'browser-session';
const responses: Response[] = [];
const request = vi.fn(async (url: string, _init?: RequestInit) => {
  if (url === '/api/session') return Response.json({ csrfToken: csrf, workspaceId: 'default', user: { id: 'u', role: 'manager' } });
  const response = responses.shift();
  if (!response) throw new Error('unexpected request ' + url);
  return response;
});
const client = async () => (await import('../src/lib/webBridge.js')).createWebBridge();
const body = (index: number) => JSON.parse(String(request.mock.calls[index][1]?.body));
const reply = (value: unknown, status = 200) => responses.push(Response.json(value, { status }));
function pick(...names: string[]) {
  vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(function (this: HTMLInputElement) {
    Object.defineProperty(this, 'files', { value: names.map(name => new File(['test'], name)) });
    this.dispatchEvent(new Event(names.length ? 'change' : 'cancel'));
  });
}

beforeEach(() => {
  vi.resetModules();
  request.mockClear();
  responses.length = 0;
  vi.stubGlobal('fetch', request);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  delete document.documentElement.dataset.theme;
});

it('shares one authenticated session across boot requests and preserves finance arguments and refusal details', async () => {
  const api = await client();
  reply([]); reply({ detail: '未确认口径' }, 422); reply({ detail: '暂不可用' }, 503);
  const [tasks, check] = await Promise.all([api.tasks(), api.financeCall('task', 'finance-controls-run', { date: '2026-08' })]);
  expect(tasks).toEqual({ ok: true, value: [] });
  expect(check).toEqual({ ok: false, refused: true, message: '未确认口径' });
  expect(request.mock.calls.map(([url]) => url)).toEqual(['/api/session', '/api/bridge/tasks', '/api/bridge/financeCall']);
  expect(body(2)).toEqual({ args: ['task', 'finance-controls-run', { date: '2026-08' }] });
  expect(request.mock.calls[2][1]).toMatchObject({
    method: 'POST', credentials: 'same-origin', headers: { 'X-CSRF-Token': csrf, 'Content-Type': 'application/json' },
  });
  expect(await api.task('task')).toEqual({ ok: false, refused: false, message: '暂不可用' });
});

it('does not replay a rejected write and refreshes the session on the next explicit request', async () => {
  const api = await client();
  reply({ detail: '会话失效' }, 401);
  expect((await api.taskNew('测试', '2026-09')).ok).toBe(false);
  expect(request).toHaveBeenCalledTimes(2);
  reply([]);
  await api.tasks();
  expect(request.mock.calls.filter(([url]) => url === '/api/session')).toHaveLength(2);
});

it('uploads files as ordered multipart transfers then sends handles, never client paths', async () => {
  const api = await client();
  pick('a.csv', 'b.csv');
  reply({ path: 'one' }); reply({ path: 'two' }); reply({ id: 'details' });
  expect(await api.billingAdd('task', 'receipt')).toEqual({ ok: true, value: { id: 'details' } });
  expect(request.mock.calls.map(([url]) => url)).toEqual(['/api/session', '/api/files', '/api/files', '/api/bridge/billingAdd']);
  const init = request.mock.calls[1][1]!;
  expect(init.headers).toEqual({ 'X-CSRF-Token': csrf });
  expect(((init.body as FormData).get('file') as File).name).toBe('a.csv');
  expect(body(3)).toEqual({ args: ['task', 'receipt', ['one', 'two']] });
  expect(document.querySelector('input[type=file]')).toBeNull();
});

it('sends new reports directly to multipart import and rereads existing sources without a picker', async () => {
  const api = await client();
  pick('收入.xlsx');
  reply({ warnings: [], sheets: ['明细'] }); reply({ warnings: [] });
  await api.reportImport('task', { sheet: '明细', ocr: false });
  expect(request.mock.calls[1][0]).toBe('/api/tasks/task/reports/import');
  const form = request.mock.calls[1][1]?.body as FormData;
  expect((form.get('file') as File).name).toBe('收入.xlsx');
  expect(form.get('sheet')).toBe('明细');
  expect(form.get('ocr')).toBe('false');
  await api.reportImport('task', { sourceId: 'src' });
  expect(body(2)).toEqual({ args: ['task', { sourceId: 'src' }] });
  expect(HTMLInputElement.prototype.click).toHaveBeenCalledOnce();
});

it('preserves cancellation outcomes without creating uploads or jobs', async () => {
  const api = await client();
  pick();
  expect(await api.analysisAddFiles('task')).toEqual({ ok: true, value: [] });
  expect(await api.agentAttach('task', [])).toEqual({ ok: true, value: [] });
  expect(await api.reportImport('task')).toEqual({ ok: true, value: { cancelled: true, warnings: [] } });
  expect(await api.masterMapImport('task')).toEqual({ ok: true, value: { cancelled: true } });
  expect(request).not.toHaveBeenCalled();
});

it('prefers authenticated download_url, falls back to encoded handles and rejects cross-origin downloads', async () => {
  const api = await client();
  const links: string[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { links.push(this.href); });
  reply({ download_url: '/api/tasks/t/reports/download/sha/pdf', path: 'ignored' });
  reply({ path: 'token /+' }); reply({ method: 'GET', url: '/api/blobs/transfer?name=token%20%2F%2B' });
  reply({ download_url: '//example.org/path' });
  await api.analysisExport('t', 'draft', 'pdf');
  await api.templatesExport();
  expect((await api.deliverableOpen('t', 'sha', '.xlsx')).ok).toBe(false);
  expect(links).toEqual([location.origin + '/api/tasks/t/reports/download/sha/pdf', location.origin + '/api/blobs/transfer?name=token%20%2F%2B']);
  expect(request.mock.calls[3][0]).toBe('/api/blobs/presign?method=GET&name=token+%2F%2B');
  expect(document.querySelector('a[download]')).toBeNull();
});

it('scopes EventSource to the selected session, filters foreign events and closes on unsubscribe', async () => {
  class Source {
    static active: Source;
    close = vi.fn();
    onmessage?: (event: MessageEvent) => void;
    constructor(public url: string) { Source.active = this; }
    emit(sessionId: string) {
      this.onmessage?.(new MessageEvent('message', { data: JSON.stringify({ sessionId, event: { type: 'start' } }) }));
    }
  }
  vi.stubGlobal('EventSource', Source);
  const api = await client();
  const event = vi.fn();
  const stop = api.onAgentEvent(event, 's/a');
  await vi.waitFor(() => expect(Source.active.url).toBe('/api/children?sessionId=s%2Fa'));
  Source.active.emit('other'); Source.active.emit('s/a');
  stop();
  Source.active.emit('s/a');
  expect(event).toHaveBeenCalledExactlyOnceWith('s/a', { type: 'start' });
  expect(Source.active.close).toHaveBeenCalledOnce();
  reply({ submitted: true });
  await api.agentSend('s/a', { text: '收入', provider: 'profile', model: 'm', apiKey: 'discard' } as ChatRequest);
  expect(body(1)).toEqual({ args: ['s/a', { text: '收入', model_profile_id: 'profile', model: 'm', requestId: expect.any(String) }] });
});

it('keeps personal changes independent of task skip marks and reflects the stored appearance', async () => {
  const api = await client();
  reply({ appearance: 'dark' }); reply({ appearance: 'system' });
  await api.appearanceGet();
  expect(document.documentElement.dataset.theme).toBe('dark');
  await api.appearanceSet('system');
  expect(document.documentElement.dataset.theme).toBeUndefined();
  reply({ technical: false }); reply({ skipped_steps: { t: ['report'] } });
  await api.preferencesSet({ technical: false });
  await api.preferencesSet({ skipped_steps: { t: ['report'] } });
  expect(body(3).args).toEqual([{ technical: false }]);
  expect(body(4).args).toEqual([{ skipped_steps: { t: ['report'] } }]);
});

it('keeps one request id across an ambiguous retry and allocates a new one after success', async () => {
  const api = await client();
  reply({ detail: '网络中断' }, 502); reply({ submitted: true }); reply({ submitted: true });
  for (let i = 0; i < 3; i++) await api.agentSend('s', { text: '预算差异' });
  const ids = [1, 2, 3].map(i => body(i).args[1].requestId);
  expect(ids[0]).toMatch(/^[0-9a-f]{32}$/);
  expect(ids[1]).toEqual(ids[0]);
  expect(ids[2]).not.toEqual(ids[0]);
});

it('only sends changed task marks and clears removed marks with an empty array', async () => {
  const { changedSteps } = await import('../src/components/Preferences.js');
  expect(changedSteps({ archived: ['operations'], task: ['results'] }, { archived: ['operations'], extra: ['close'] }))
    .toEqual({ task: [], extra: ['close'] });
});

it('passes the initial question to the new thread once and never replays it in another thread', async () => {
  const api = await client();
  reply({ sessionId: 'own', draft: '利润差异', preset: 'analysis' });
  await api.harnessOpen('analysis', 'task', { verbatim: '利润差异' });
  for (const id of ['other', 'own', 'own']) reply({ sessionId: id, taskId: 'task' });
  expect(await api.agentHistory('other')).toEqual({ ok: true, value: { sessionId: 'other', taskId: 'task' } });
  expect(await api.agentHistory('own')).toMatchObject({ ok: true, value: { draft: '利润差异' } });
  expect(await api.agentHistory('own')).toEqual({ ok: true, value: { sessionId: 'own', taskId: 'task' } });
});

it('streams large attachments as raw files to a same-origin signed PUT and never sends the file to another host', async () => {
  const api = await client();
  const file = new File(['contents'], '合同.csv');
  Object.defineProperty(file, 'size', { value: 10 * 1024 * 1024 });
  reply({ method: 'PUT', url: '/api/blobs/transfer?signature=temporary' });
  reply({ path: 'handle' }); reply(['attached']);
  expect((await api.agentAttach('task', [file])).ok).toBe(true);
  expect(request.mock.calls[1][0]).toContain('/api/blobs/presign?method=PUT&name=');
  expect(request.mock.calls[2][1]).toMatchObject({ method: 'PUT', headers: { 'X-CSRF-Token': csrf } });
  expect(request.mock.calls[2][1]?.body).toBe(file);
  expect(body(3).args).toEqual(['task', ['handle']]);
  reply({ method: 'PUT', url: 'https://example.org/api/blobs/transfer' });
  expect((await api.agentAttach('task', [file])).ok).toBe(false);
  expect(request).toHaveBeenCalledTimes(5);
});

it('exports only permitted figure columns and preserves negative decimals without formula execution', async () => {
  const { certifiedCsv } = await import('../src/views/ScopedFigures.js');
  const figure = { period: '2026-07', version: 1, organization: '上海', metric: '=1+1', unit: '元',
    value: '-12.3400', confirmed_by: '经理', confirmed_at: '', evidence_label: '核算', source_id: 'token',
    source: { run_id: 'not-exported' }, link: 'not-exported' };
  const csv = certifiedCsv([figure]);
  expect(csv).toContain("'=1+1");
  expect(csv).toContain('"-12.3400"');
  expect(csv).not.toContain('not-exported');
});

it('shows the conflicting business field and both values instead of just the revision number', async () => {
  const api = await client();
  reply({detail: {message:'其他成员已更新，请刷新后核对差异',differences:[
    {label:'范围 / 实际 / 组织', current:'北京', submitted:'上海'},
  ]}}, 409);
  const answer = await api.financeCall('t', 'finance-context-save', {});
  expect(answer).toMatchObject({ok:false,refused:true,message:expect.stringContaining('范围 / 实际 / 组织（当前为北京，本次为上海）')});
});

it('looks up only the exact visible organization or metric and never substitutes an unlisted city', async () => {
  const { lookup, metricName } = await import('../src/views/ScopedLookup.js');
  const figure = { period: '2026-07', version: 1, organization: '上海', metric: 'revenue', unit: '元',
    value: '23.00', confirmed_by: '经理', confirmed_at: '', evidence_label: '财务基数', source_id: 'token' };
  const other = { ...figure, organization: '上海二部', value: '12.00', source_id: 'second' };
  const rows = [figure, other];
  expect(lookup(rows, '请问上海的营业收入是多少？')).toEqual([figure]);
  expect(lookup(rows, 'revenue')).toEqual(rows);
  expect(lookup(rows, '北京营业收入')).toEqual([]);
  expect(lookup(rows, '上海二部')).toEqual([other]);
  expect(lookup(rows, '上海和北京总收入')).toEqual([]);
  expect(lookup(rows, '')).toEqual([]);
  expect(metricName('constructor')).toBe('constructor');
});
