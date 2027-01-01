// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { switchRole, webSession, webWrite } from '../src/lib/webBridge.js';
import { AdminAssistant } from '../src/web/AdminAssistant.js';
import type { Session } from '../src/web/api.js';
import { GuideContext, type GuidePlan, type GuideTarget } from '../src/web/guidance/contract.js';
import { modelPages, modelTab } from '../src/web/menu.js';
import ModelCenter from '../src/views/ModelCenter.js';
import { Members, type Member } from '../src/views/Members.js';
import { basePath, type Catalogue, type Provider } from '../src/views/model-center/catalogue.js';

vi.mock('../src/lib/webBridge.js', () => ({ webSession: vi.fn(), webWrite: vi.fn(), switchRole: vi.fn() }));
const session: Session = { user: { id: 'alice', role: 'admin' }, workspaceId: 'one', csrfToken: 'fixture' };
const status = { revision: 'v1', model: 'chat', enabledModels: 2, status: 'configured', message: '已配置' };
const provider: Provider = {
  id: 'chosen', label: '默认服务', type: 'openai', authMode: 'none', hasKey: false, baseUrl: '',
  models: [{ modelId: 'chat', label: '聊天', contextWindow: 8000, supportsThinking: false, capabilities: [],
    reasoningEffort: null, inputPrice: null, outputPrice: null }],
};
const config: Catalogue = {
  revision: 'v1', selected: { provider: provider.id, model: 'chat' }, policy: {}, keyStoreReady: true,
  providers: [{ ...provider, id: 'other', label: '同名模型服务' }, provider],
};
const self: Member = { id: 'alice', role: 'admin', organizations: [] };
const start = vi.fn<(plan: GuidePlan) => void>();
const reject = vi.fn();
const open = vi.fn();
const api = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();
const targets = () => document.querySelectorAll('[data-guide-target]');
const step = (target: GuideTarget) => ({ ...target, id: 'check-' + target.page, params: target.params ?? {} });
const guide = (target: GuideTarget) => ({ start, reject, step: step(target) });
const model = { kind: 'admin', page: modelPages.models, params: { revision: 'v1' }, label: '核对模型' } as const;
const member = { kind: 'admin', page: 'admin', label: '本人授权' } as const;
const center = (target: GuideTarget, page = modelTab(target.page)!) =>
  <GuideContext.Provider value={guide(target)}><ModelCenter page={page} onPage={open} /></GuideContext.Provider>;
const membersPage = (members: Member[], target: GuideTarget = member, user = session.user) =>
  <GuideContext.Provider value={guide(target)}>
    <Members members={members} session={{ ...session, user }} refresh={vi.fn()} />
  </GuideContext.Provider>;

beforeEach(() => {
  vi.stubGlobal('fetch', api);
  vi.mocked(webSession).mockResolvedValue(session);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); vi.unstubAllGlobals(); });

async function assistant(data: unknown = status) {
  api.mockResolvedValueOnce(Response.json(data));
  const view = render(<GuideContext.Provider value={{ start, reject }}>
    <AdminAssistant session={session} open={open} />
  </GuideContext.Provider>);
  await screen.findByRole('button', { name: '带我检查' });
  return view;
}

it('从助手逐步定位默认模型、所属服务商、已保存策略和当月汇总，全程只读', async () => {
  const view = await assistant();
  fireEvent.click(screen.getByRole('button', { name: '带我检查' }));
  const { steps } = start.mock.calls[0][0];
  expect(steps.map(s => s.page)).toEqual([modelPages.models, modelPages.providers, modelPages.policy, modelPages.usage]);
  for (const s of steps) {
    expect(s.kind).toBe('admin');
    expect(s.params).toEqual({ revision: 'v1' });
    expect(s.instruction).toBeTruthy();
  }
  api.mockResolvedValueOnce(Response.json(config)).mockImplementationOnce(async url => Response.json({
    month: url.split('month=')[1], totals: { calls: 0, failures: 0, inputTokens: 0, outputTokens: 0, cost: 0, unpriced: 0 },
  }));
  const [catalogue, providers, policy, usage] = steps;
  view.rerender(center(catalogue));
  await screen.findByRole('article', { name: '聊天' });
  expect((screen.getByRole('combobox') as HTMLSelectElement).value).toBe('chosen');
  expect(targets()).toHaveLength(1);
  expect(targets()[0]).toBe(screen.getByRole('article', { name: '聊天' }));
  view.rerender(center(providers));
  expect(targets()).toHaveLength(1);
  expect(targets()[0]).toBe(screen.getByRole('article', { name: '默认服务' }));
  view.rerender(center(policy));
  expect(targets()[0]).toBe(screen.getByRole('combobox', { name: '默认模型' }));
  view.rerender(center(usage));
  expect(targets()).toHaveLength(0);
  const summary = await screen.findByRole('region', { name: '月度汇总' });
  expect(targets()[0]).toBe(summary);
  expect(summary.getAttribute('data-guide-target')).toBe(step(usage).id);
  expect(api.mock.calls.map(([url]) => url)).toEqual(['/api/admin/assistant', basePath, expect.stringContaining(basePath + '/usage?month=')]);
  expect(api.mock.calls.every(([, init]) => !init?.method)).toBe(true);
  expect(open).not.toHaveBeenCalled();
  expect(reject).not.toHaveBeenCalled();
});

it('无模型时从新增服务商入口开始，不打开表单或尝试发现模型', async () => {
  const view = await assistant({ ...status, model: null, enabledModels: 0, status: 'unconfigured' });
  fireEvent.click(screen.getByRole('button', { name: '带我检查' }));
  const { steps } = start.mock.calls[0][0];
  expect(steps[0].page).toBe(modelPages.providers);
  api.mockResolvedValueOnce(Response.json({ ...config, providers: [], selected: null }));
  view.rerender(center(steps[0]));
  const add = await screen.findByRole('button', { name: '新增服务商' });
  expect(targets()[0]).toBe(add);
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(api).toHaveBeenCalledTimes(2);
});

it('从最近的诊断回复发起本地检查，无额外模型请求', async () => {
  await assistant();
  api.mockResolvedValueOnce(Response.json({ topic: 'usage', answer: '本月暂无失败。', actions: [], sources: [] }));
  fireEvent.click(screen.getByRole('button', { name: '模型调用诊断' }));
  const log = within(await screen.findByRole('log'));
  fireEvent.click(await log.findByRole('button', { name: '带我检查' }));
  expect(start.mock.calls[0][0].steps[0]).toMatchObject({ page: modelPages.models, params: { revision: 'v1' } });
  expect(api.mock.calls.map(([url]) => url)).toEqual(['/api/admin/assistant', '/api/admin/assistant/ask']);
});

it('无服务商且密钥存储未就绪时不会引导点击已禁用的新增按钮', async () => {
  api.mockResolvedValueOnce(Response.json({ ...config, providers: [], selected: null, keyStoreReady: false }));
  const target = { ...model, page: modelPages.providers };
  render(center(target));
  await waitFor(() => expect(reject).toHaveBeenCalledWith(step(target).id, expect.stringContaining('密钥存储')));
  expect(targets()).toHaveLength(0);
});

it('有模型但未指定默认时从策略开始，保留本地修改并拒绝把未保存的值当作默认值', async () => {
  const view = await assistant({ ...status, model: null, status: 'unconfigured' });
  fireEvent.click(screen.getByRole('button', { name: '带我检查' }));
  const { steps } = start.mock.calls[0][0];
  expect(steps[0].page).toBe(modelPages.policy);
  api.mockResolvedValueOnce(Response.json({ ...config, selected: null }));
  view.rerender(center(steps[0]));
  const select = await screen.findByRole('combobox', { name: '默认模型' }) as HTMLSelectElement;
  expect(targets()[0]).toBe(select);
  fireEvent.change(select, { target: { value: select.options[1].value } });
  expect(targets()).toHaveLength(0);
  expect(reject).toHaveBeenCalledWith(step(steps[0]).id, expect.stringContaining('未保存'));
  expect(select.value).toBe(select.options[1].value);
  expect(api).toHaveBeenCalledTimes(2);
});

it('已浏览另一服务商时仅定位默认模型，用户手动切走后拒绝原步骤', async () => {
  api.mockResolvedValueOnce(Response.json(config));
  const view = render(center({ ...model, kind: 'page' }));
  const select = await screen.findByRole('combobox') as HTMLSelectElement;
  fireEvent.change(select, { target: { value: 'other' } });
  expect(targets()).toHaveLength(0);
  view.rerender(center(model));
  expect(select.value).toBe('chosen');
  expect(targets()).toHaveLength(1);
  fireEvent.change(select, { target: { value: 'other' } });
  expect(targets()).toHaveLength(0);
  expect(reject).toHaveBeenCalledWith(step(model).id, expect.stringContaining('切换服务商'));
});

it.each([
  ['版本过期', { ...config, revision: 'v2' }],
  ['缺失默认服务商', { ...config, providers: [config.providers[0]] }],
  ['停用默认服务商', { ...config, providers: [{ ...provider, enabled: false }] }],
  ['无默认模型', { ...config, selected: null }],
  ['重复模型', { ...config, providers: [{ ...provider, models: [...provider.models, ...provider.models] }] }],
] as const)('%s时不定位任何模型', async (_, data) => {
  api.mockResolvedValueOnce(Response.json(data));
  render(center(model));
  await waitFor(() => expect(reject).toHaveBeenCalledWith(step(model).id, expect.any(String)));
  expect(targets()).toHaveLength(0);
});

it('成员引导仅指向本人兼任角色，不保存、重置或切换身份', async () => {
  const view = await assistant();
  fireEvent.click(screen.getByRole('button', { name: '设置兼任身份' }));
  const { steps } = start.mock.calls[0][0];
  expect(steps).toHaveLength(1);
  expect(steps[0]).toMatchObject({ kind: 'admin', page: 'admin' });
  expect(steps[0].params).toBeUndefined();
  view.rerender(membersPage([{ ...self, id: 'bob' }, self], steps[0]));
  const alice = within(screen.getByRole('region', { name: 'alice' }));
  expect(targets()).toHaveLength(1);
  expect(targets()[0]).toBe(alice.getByRole('group', { name: /兼任角色/ }));
  expect(alice.queryAllByRole('checkbox', { checked: true })).toHaveLength(0);
  expect(api).toHaveBeenCalledOnce();
  expect(open).not.toHaveBeenCalled();
  expect(webWrite).not.toHaveBeenCalled();
  expect(switchRole).not.toHaveBeenCalled();
});

it('本人缺失、已禁用、权限受限或夹带其他成员参数均拒绝定位', () => {
  const view = render(membersPage([{ ...self, id: 'other' }]));
  expect(reject).toHaveBeenLastCalledWith(step(member).id, expect.stringContaining('唯一'));
  view.rerender(membersPage([{ ...self, disabled: true }]));
  expect(reject).toHaveBeenLastCalledWith(step(member).id, expect.stringContaining('变更'));
  view.rerender(membersPage([self], member, { ...session.user, organizations: ['org'] }));
  expect(reject).toHaveBeenLastCalledWith(step(member).id, expect.stringContaining('管理员权限'));
  view.rerender(membersPage([self], { ...member, params: { id: 'other' } }));
  expect(reject).toHaveBeenLastCalledWith(step(member).id, expect.stringContaining('仅支持'));
  expect(targets()).toHaveLength(0);
});

it('非管理员无法发起引导或读取模型配置', async () => {
  const viewer: Session = { ...session, user: { id: 'guest', role: 'viewer' } };
  vi.mocked(webSession).mockResolvedValue(viewer);
  const view = render(<GuideContext.Provider value={{ start, reject }}>
    <AdminAssistant session={viewer} open={open} />
  </GuideContext.Provider>);
  expect(screen.queryByRole('button')).toBeNull();
  view.rerender(center(model));
  await waitFor(() => expect(reject).toHaveBeenCalledWith(step(model).id, expect.stringContaining('管理权限')));
  expect(targets()).toHaveLength(0);
  expect(api).not.toHaveBeenCalled();
});
