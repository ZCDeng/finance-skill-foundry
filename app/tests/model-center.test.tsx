// @vitest-environment jsdom
import { useState } from 'react';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ModelCenter from '../src/views/ModelCenter.js';
import { webSession } from '../src/lib/webBridge.js';
import type { Catalogue, Model, Page, Provider } from '../src/views/model-center/catalogue.js';

vi.mock('../src/lib/webBridge.js', () => ({ webSession: vi.fn() }));

const base = '/api/admin/model-center';
const session = { workspaceId: 'demo', csrfToken: 'fixture', user: { id: 'a', role: 'admin' as const } };
const model: Model = {
  modelId: 'demo/chat', label: '分析模型', contextWindow: 8192, capabilities: ['文本'],
  reasoningEffort: null, supportsThinking: false, inputPrice: 0, outputPrice: null,
};
const provider: Provider = {
  id: 'p', label: '内部服务', type: 'openai_compatible', baseUrl: 'https://example.invalid/v1',
  authMode: 'api_key', hasKey: true, models: [model],
};
const config: Catalogue = { revision: 'v1', providers: [provider], selected: null, policy: {}, keyStoreReady: true };
const api = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();
const response = (body: unknown, status = 200) => Promise.resolve(Response.json(body, { status }));
const button = (name: string) => screen.getByRole('button', { name });
const click = (name: string) => fireEvent.click(button(name));
const change = (input: HTMLElement, value: string) => fireEvent.change(input, { target: { value } });
const select = (name: string) => screen.getByRole('combobox', { name }) as HTMLSelectElement;
const lastBody = () => JSON.parse(String(api.mock.lastCall?.[1]?.body));

function Harness({ start }: { start: Page }) {
  const [page, setPage] = useState(start);
  return <ModelCenter page={page} onPage={setPage} />;
}
function open(start: Page, initial = config) {
  api.mockImplementationOnce(() => response(initial));
  render(<Harness start={start} />);
}
beforeEach(() => {
  vi.mocked(webSession).mockResolvedValue(session);
  vi.stubGlobal('fetch', api);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

describe('模型中心权限和服务商', () => {
  it('不向非管理员请求配置，密钥存储不可用时禁止新增', async () => {
    vi.mocked(webSession).mockResolvedValueOnce({ ...session, user: { id: 'user', role: 'viewer' } });
    open('providers');
    expect((await screen.findByRole('alert')).textContent).toContain('管理员权限');
    expect(api).not.toHaveBeenCalled();
    api.mockReset();
    api.mockImplementationOnce(() => response({ ...config, providers: [], keyStoreReady: false }));
    click('重新加载');
    expect((await screen.findByRole('button', { name: '新增服务商' })).hasAttribute('disabled')).toBe(true);
    expect(screen.getByRole('alert').textContent).toContain('密钥存储未就绪');
  });

  it('空状态引导接入五种服务，新增时只写入密钥并使用最新配置版本', async () => {
    open('providers', { ...config, providers: [] });
    await screen.findByText('接入第一个模型服务商');
    click('新增服务商');
    const type = select('服务类型');
    expect([...type.options].map(o => o.text)).toEqual(['OpenAI', 'Anthropic', 'DeepSeek', '通义千问', 'OpenAI 兼容']);
    change(type, 'dashscope');
    expect((screen.getByLabelText('接口地址') as HTMLInputElement).value).toBe('https://dashscope.aliyuncs.com/compatible-mode/v1');
    change(type, 'openai_compatible');
    change(screen.getByLabelText('服务商名称'), provider.label);
    change(screen.getByLabelText('接口地址'), provider.baseUrl);
    const key = screen.getByLabelText('API 密钥') as HTMLInputElement;
    expect(key.type).toBe('password');
    change(key, 'fake-only');
    api.mockImplementationOnce(() => response({ ...config, revision: 'v2' }));
    click('保存服务商');
    await screen.findByRole('article', { name: provider.label });
    expect(api.mock.lastCall?.[0]).toBe(base);
    expect(api.mock.lastCall?.[1]).toMatchObject({ method: 'POST', headers: { 'X-CSRF-Token': 'fixture' } });
    expect(lastBody()).toEqual({ revision: 'v1', action: 'saveProvider', provider: {
      type: provider.type, label: provider.label, baseUrl: provider.baseUrl, authMode: 'api_key',
      enabled: true, apiKey: 'fake-only',
    } });
    expect(document.body.innerHTML).not.toContain('fake-only');
    api.mockImplementationOnce(() => response({ models: [model.modelId], latencyMs: 43 }));
    click('测试连接');
    await screen.findByText(/连接成功 · 43 ms/);
    expect(api.mock.lastCall?.[0]).toBe(base + '/discover');
    expect(lastBody()).toEqual({ revision: 'v2', providerId: 'p' });
  });

  it('编辑不回显密钥，地址变化时要求新密钥，保存失败时避免泄露', async () => {
    open('providers');
    await screen.findByText(provider.label);
    click('编辑');
    const key = screen.getByLabelText('API 密钥') as HTMLInputElement;
    expect([key.value, key.placeholder, key.required]).toEqual(['', '••••••••', false]);
    change(key, 'before-change');
    change(screen.getByLabelText('接口地址'), 'https://changed.invalid/v1');
    expect(key.value).toBe('');
    expect(key.required).toBe(true);
    click('保存服务商');
    expect(api).toHaveBeenCalledTimes(1);
    change(key, 'fake-only');
    api.mockImplementationOnce(() => response({ detail: '无效密钥 fake-only' }, 422));
    click('保存服务商');
    expect((await screen.findByRole('alert')).textContent).toContain('无效密钥 ••••••••');
    expect(document.body.textContent).not.toContain('fake-only');
    click('取消');
    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    change(screen.getByLabelText('服务商名称'), '新名称');
    api.mockImplementationOnce(() => response({ ...config, providers: [{ ...provider, label: '新名称' }] }));
    click('保存服务商');
    await screen.findByText('新名称');
    expect(lastBody().provider).toEqual({ id: 'p', label: '新名称', baseUrl: provider.baseUrl,
      type: provider.type, authMode: 'api_key', enabled: true });
  });

  it('沿用旧服务的类型，启停时不发送密钥，删除前需确认', async () => {
    const legacy = { ...provider, type: 'ollama', baseUrl: '', authMode: 'none' as const, hasKey: false };
    open('providers', { ...config, providers: [legacy] });
    await screen.findByText(provider.label);
    click('编辑');
    expect(select('服务类型').value).toBe('ollama');
    expect((screen.getByLabelText('接口地址') as HTMLInputElement).required).toBe(false);
    expect(screen.queryByLabelText('API 密钥')).toBeNull();
    click('取消');
    api.mockImplementationOnce(() => response({ ...config, revision: 'v2', providers: [{ ...legacy, enabled: false }] }));
    fireEvent.click(await screen.findByRole('button', { name: '停用' }));
    await screen.findByText('已停用');
    expect(lastBody().provider).toMatchObject({ id: 'p', enabled: false, type: 'ollama' });
    expect(lastBody().provider).not.toHaveProperty('apiKey');
    click('删除内部服务');
    expect(api).toHaveBeenCalledTimes(2);
    expect(screen.getByRole('alertdialog').textContent).toContain('全部模型');
    api.mockImplementationOnce(() => response({ ...config, revision: 'v3', providers: [] }));
    click('确认删除');
    await screen.findByText('接入第一个模型服务商');
    expect(lastBody()).toEqual({ revision: 'v2', action: 'deleteProvider', providerId: 'p' });
  });
});

describe('模型目录', () => {
  it('发现后按 ID 筛选并添加，保留已知零价，未知价格为 null', async () => {
    open('models');
    await screen.findByText('分析模型');
    api.mockImplementationOnce(() => response({ models: ['demo/chat', 'demo/think', 'demo/think'], latencyMs: 10 }));
    click('发现模型');
    await screen.findByText('发现 2 个模型');
    expect(lastBody()).toEqual({ providerId: 'p', revision: 'v1' });
    expect(screen.getByText('已添加')).toBeTruthy();
    change(screen.getByRole('searchbox'), 'THINK');
    expect(screen.queryByText('已添加')).toBeNull();
    click('添加 demo/think');
    expect((screen.getByLabelText('模型 ID') as HTMLInputElement).value).toBe('demo/think');
    change(screen.getByLabelText('上下文窗口（Token）'), '65536');
    change(screen.getByLabelText('能力标签'), '文本，视觉, 文本');
    change(select('推理强度'), 'high');
    fireEvent.click(screen.getByRole('checkbox', { name: '支持深度思考' }));
    change(screen.getByLabelText('输入单价'), '0');
    const next = { ...model, modelId: 'demo/think', label: 'demo/think', enabled: true,
      contextWindow: 65536, capabilities: ['文本', '视觉'], reasoningEffort: 'high', supportsThinking: true };
    api.mockImplementationOnce(() => response({ ...config, providers: [{ ...provider, models: [model, next] }] }));
    click('保存模型');
    await screen.findByRole('article', { name: 'demo/think' });
    expect(lastBody()).toEqual({ action: 'saveModel', revision: 'v1', providerId: 'p', model: next });
    expect(screen.getByText('已添加')).toBeTruthy();
  });

  it('切换服务商不串用发现结果，手动新增阻止覆盖已有模型，不发送不支持的推理参数', async () => {
    const other = { ...provider, id: 'q', type: 'dashscope', label: '通义千问' };
    open('providers', { ...config, providers: [provider, other] });
    const row = await screen.findByRole('article', { name: '通义千问' });
    fireEvent.click(within(row).getByRole('button', { name: '模型目录 · 1' }));
    expect(select('服务商').value).toBe('q');
    api.mockImplementationOnce(() => response({ models: ['demo/q'], latencyMs: 1 }));
    click('发现模型');
    await screen.findByText('demo/q');
    change(select('服务商'), 'p');
    expect(screen.queryByText('demo/q')).toBeNull();
    change(select('服务商'), 'q');
    click('手动添加');
    expect(screen.queryByRole('combobox', { name: '推理强度' })).toBeNull();
    change(screen.getByLabelText('模型 ID'), model.modelId);
    change(screen.getByLabelText('上下文窗口（Token）'), '4096');
    click('保存模型');
    expect((await screen.findByRole('alert')).textContent).toContain('已在目录');
    expect(api).toHaveBeenCalledTimes(2);
    change(screen.getByLabelText('模型 ID'), 'qwen');
    api.mockImplementationOnce(() => response(config));
    click('保存模型');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(lastBody()).toMatchObject({ providerId: 'q', model: { modelId: 'qwen', contextWindow: 4096 } });
    expect(lastBody().model).not.toHaveProperty('reasoningEffort');
  });

  it.each(['openai', 'openai_compatible', 'anthropic', 'deepseek', 'polystrata_local'])(
    '%s 允许编辑推理强度，模型 ID 不可更改', async type => {
      open('models', { ...config, providers: [{ ...provider, type }] });
      await screen.findByText('分析模型');
      click('编辑');
      expect((screen.getByLabelText('模型 ID') as HTMLInputElement).readOnly).toBe(true);
      expect([...select('推理强度').options].map(o => o.value)).toEqual(['', 'low', 'medium', 'high']);
      change(select('推理强度'), 'medium');
      change(screen.getByLabelText('输出单价'), '1.25');
      api.mockImplementationOnce(() => response(config));
      click('保存模型');
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
      expect(lastBody().model).toEqual({ ...model, enabled: true, reasoningEffort: 'medium', outputPrice: 1.25 });
    });

  it('仅在确认费用后调用，失败提供诊断，重试成功显示延迟', async () => {
    open('models');
    await screen.findByText('分析模型');
    click('调用测试');
    expect(screen.getByRole('alertdialog').textContent).toContain('可能产生费用');
    expect(api).toHaveBeenCalledTimes(1);
    click('取消');
    expect(api).toHaveBeenCalledTimes(1);
    fireEvent.click(await screen.findByRole('button', { name: '调用测试' }));
    api.mockImplementationOnce(() => response({ detail: '访问权限不足' }, 422));
    click('确认调用');
    expect((await screen.findByRole('alert')).textContent).toContain('访问权限不足');
    expect(api.mock.lastCall?.[0]).toBe(base + '/test');
    expect(lastBody()).toEqual({ providerId: 'p', modelId: model.modelId, revision: 'v1' });
    api.mockImplementationOnce(() => response({ ok: true, latencyMs: 20 }));
    click('确认调用');
    await screen.findByText('调用成功 · 20 ms');
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('启停和删除均指向当前服务商的模型，停用后不能测试', async () => {
    open('models');
    await screen.findByText('分析模型');
    api.mockImplementationOnce(() => response({ ...config, revision: 'v2',
      providers: [{ ...provider, models: [{ ...model, enabled: false }] }] }));
    click('停用');
    await screen.findByText('已停用');
    expect(lastBody()).toEqual({ action: 'saveModel', revision: 'v1', providerId: 'p', model: { ...model, enabled: false } });
    expect(button('调用测试').hasAttribute('disabled')).toBe(true);
    click('删除分析模型');
    api.mockImplementationOnce(() => response({ ...config, providers: [{ ...provider, models: [] }] }));
    click('确认删除');
    await screen.findByText('尚未添加模型');
    expect(lastBody()).toEqual({ action: 'deleteModel', providerId: 'p', modelId: 'demo/chat', revision: 'v2' });
  });
});

describe('调用策略', () => {
  const choice = { provider: 'p', model: model.modelId };
  it('阻止停用或删除在用条目，提供清除策略的入口，保存完整额度与分配', async () => {
    const initial = { ...config, selected: choice, policy: { analysis: choice, monthlyCostLimit: 50 },
      providers: [provider, { ...provider, id: 'hidden', label: '已关闭服务', enabled: false }] };
    open('providers', initial);
    const row = await screen.findByRole('article', { name: provider.label });
    expect(within(row).getByRole('button', { name: '停用' }).hasAttribute('disabled')).toBe(true);
    expect(within(row).getByRole('button', { name: '删除内部服务' }).hasAttribute('disabled')).toBe(true);
    fireEvent.click(within(row).getByRole('button', { name: '模型目录 · 1' }));
    expect(button('删除分析模型').hasAttribute('disabled')).toBe(true);
    click('调整策略');
    expect(select('默认模型').options.length).toBe(2);
    expect(select('默认模型').title).toBe('内部服务 / 分析模型 · demo/chat');
    const value = select('默认模型').value;
    expect(select('财务分析').value).toBe(value);
    change(select('默认模型'), '');
    change(select('财务分析'), '');
    change(select('文稿生成'), value);
    expect(select('文稿生成').title).toBe('内部服务 / 分析模型 · demo/chat');
    expect(select('默认模型').title).toBe('未设置');
    change(select('备用模型'), value);
    change(screen.getByLabelText('Token 上限'), '1500000');
    change(screen.getByLabelText('费用上限（元）'), '');
    const next = { selected: null, policy: { analysis: null, draft: choice, fallback: choice,
      monthlyTokenLimit: 1500000, monthlyCostLimit: null } };
    api.mockImplementationOnce(() => response({ ...config, ...next, revision: 'v2' }));
    click('保存策略');
    await screen.findByText('调用策略已保存');
    expect(lastBody()).toEqual({ action: 'savePolicy', revision: 'v1', ...next });
    change(select('文稿生成'), '');
    change(select('备用模型'), '');
    api.mockImplementationOnce(() => response({ ...config, revision: 'v3' }));
    click('保存策略');
    await screen.findByText('调用策略已保存');
    expect(lastBody().revision).toBe('v2');
    click('模型目录');
    expect(button('停用').hasAttribute('disabled')).toBe(false);
  });

  it('版本冲突时保留表单，主动重新加载取回新版本', async () => {
    open('policy');
    await screen.findByText('模型分配');
    change(screen.getByLabelText('费用上限（元）'), '200');
    api.mockImplementationOnce(() => response({ detail: '配置已变更，请刷新' }, 409));
    click('保存策略');
    expect((await screen.findByRole('alert')).textContent).toContain('配置已变更');
    expect((screen.getByLabelText('费用上限（元）') as HTMLInputElement).value).toBe('200');
    api.mockImplementationOnce(() => response({ ...config, revision: 'v2', policy: { monthlyCostLimit: 150 } }));
    click('重新加载');
    await screen.findByText('模型分配');
    expect((screen.getByLabelText('费用上限（元）') as HTMLInputElement).value).toBe('150');
  });
});

describe('月度用量', () => {
  const totals = { calls: 2, failures: 1, inputTokens: 1200, outputTokens: 400, cost: 0.00004, unpriced: 1, avgLatencyMs: 37 };
  const usage = { month: '2026-12', totals, rows: [{ ...totals, provider: 'p', model: model.modelId }], recent: [
    { at: '2026-12-31T15:59:59.000Z', provider: 'p', model: model.modelId, purpose: 'test', ok: false,
      error: 'rate_limit', inputTokens: null, outputTokens: null, cost: null, latencyMs: 44 },
    { at: '2026-12-30T12:00:00.000Z', provider: 'old', model: 'older-id', purpose: 'draft', ok: true,
      error: null, inputTokens: 1200, outputTokens: 400, cost: 0.00004, latencyMs: 30 },
  ] };

  it('按上海自然月请求，准确显示微小金额、失败诊断和未计价原因', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    try {
      vi.setSystemTime(new Date('2026-11-30T16:01:00Z'));
      open('usage', { ...config, policy: { monthlyTokenLimit: 5000, monthlyCostLimit: 100 } });
      api.mockImplementationOnce(() => response(usage));
      await screen.findByText('近期调用');
      expect(api.mock.lastCall?.[0]).toBe(base + '/usage?month=2026-12');
      const summary = within(screen.getByRole('region', { name: '月度汇总' }));
      for (const value of ['失败 1 次', '1,600', '未计价 1 次', '¥0.00004', '37 ms', '上限 5,000', '上限 ¥100.00']) {
        expect(summary.getByText(value)).toBeTruthy();
      }
      expect(summary.getByText(/缺少单价或 Token 用量/)).toBeTruthy();
      const recent = within(screen.getByRole('table', { name: '近期调用' }));
      for (const value of ['调用测试', '请求限流', '文稿生成', '未计价', '内部服务', 'old']) {
        expect(recent.getByText(value)).toBeTruthy();
      }
      expect(recent.getByText(/23:59:59/)).toBeTruthy();
      api.mockImplementationOnce(() => response({ ...usage, month: '2026-11',
        totals: { ...totals, cost: 0, unpriced: 2 }, rows: [], recent: [] }));
      change(screen.getByLabelText('统计月份'), '2026-11');
      await screen.findByText('未计价 2 次');
      expect(screen.queryByText('¥0.00')).toBeNull();
      expect(screen.queryByText('上限 ¥100.00')).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('切换月份后忽略旧请求，失败可以重试并显示空月', async () => {
    open('usage');
    let late!: (value: Response) => void;
    api.mockImplementationOnce(() => new Promise(resolve => { late = resolve; }));
    const picker = await screen.findByLabelText('统计月份');
    await waitFor(() => expect(api).toHaveBeenCalledTimes(2));
    api.mockImplementationOnce(() => response({ detail: '用量暂不可用' }, 503));
    change(picker, '2020-04');
    expect((await screen.findByRole('alert')).textContent).toContain('用量暂不可用');
    late(Response.json(usage));
    const empty = { calls: 0, failures: 0, inputTokens: 0, outputTokens: 0, cost: 0, unpriced: 0, avgLatencyMs: 0 };
    api.mockImplementationOnce(() => response({ month: '2020-04', totals: empty, rows: [], recent: [] }));
    click('重新加载');
    await screen.findByText('所选月份暂无调用记录。');
    expect(api.mock.lastCall?.[0]).toBe(base + '/usage?month=2020-04');
    expect(screen.queryByText('请求限流')).toBeNull();
    expect(screen.getByText('¥0.00')).toBeTruthy();
  });
});
