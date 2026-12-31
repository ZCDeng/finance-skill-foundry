import type { ModelOption, Provider as PublicProvider } from '@/types/credentials.js';

export const basePath = '/api/admin/model-center';
export const pages = {
  providers: '服务商管理',
  models: '模型目录',
  policy: '调用策略',
  usage: '使用情况',
};
export type Page = keyof typeof pages;
export type Model = ModelOption & {
  enabled?: boolean;
  reasoningEffort: 'low' | 'medium' | 'high' | null;
  capabilities: string[];
  inputPrice: number | null;
  outputPrice: number | null;
};
export type Provider = Pick<PublicProvider, 'id' | 'label' | 'baseUrl' | 'authMode' | 'hasKey'> & {
  type: string;
  enabled?: boolean;
  models: Model[];
};
export type Choice = { provider: string; model: string };
export type Policy = {
  analysis: Choice | null;
  draft: Choice | null;
  fallback: Choice | null;
  monthlyTokenLimit: number | null;
  monthlyCostLimit: number | null;
};
export type Catalogue = {
  revision: string;
  providers: Provider[];
  selected: Choice | null;
  policy: Partial<Policy>;
  keyStoreReady: boolean;
};

type ProviderInput = Omit<Provider, 'id' | 'hasKey' | 'models'> & { id?: string; apiKey?: string };
type Change =
  | { action: 'saveProvider'; provider: ProviderInput }
  | { action: 'deleteProvider'; providerId: string }
  | { action: 'saveModel'; providerId: string; model: ReturnType<typeof modelFields> }
  | { action: 'deleteModel'; providerId: string; modelId: string }
  | { action: 'savePolicy'; selected: Choice | null; policy: Policy };

export type Center = {
  config: Catalogue;
  save: (change: Change) => Promise<void>;
  discover: (providerId: string) => Promise<{ models: string[]; latencyMs: number }>;
  test: (providerId: string, modelId: string) => Promise<{ ok: true; latencyMs: number }>;
  onPage: (page: Page) => void;
  refresh: () => void;
};

export function providerFields({ id, label, type, baseUrl, authMode, enabled }: Provider): ProviderInput {
  return { id, label, type, baseUrl, authMode, enabled: enabled !== false };
}

export const presets = [
  { type: 'openai', label: 'OpenAI', url: 'https://api.openai.com/v1' },
  { type: 'anthropic', label: 'Anthropic', url: 'https://api.anthropic.com' },
  { type: 'deepseek', label: 'DeepSeek', url: 'https://api.deepseek.com' },
  { type: 'dashscope', label: '通义千问', url: 'https://dashscope.aliyuncs.com/compatible-mode/v1' },
  { type: 'openai_compatible', label: 'OpenAI 兼容', url: '' },
];

export const routes = {
  selected: '默认模型',
  analysis: '财务分析',
  draft: '文稿生成',
  fallback: '备用模型',
};
export type Route = keyof typeof routes;
export const routeKeys = Object.keys(routes) as Route[];

export function configured(config: Catalogue, key: Route) {
  return key === 'selected' ? config.selected : config.policy[key];
}

export function assignments(config: Catalogue, provider: string, model?: string) {
  return routeKeys.filter(key => {
    const choice = configured(config, key);
    return choice?.provider === provider && (model === undefined || choice.model === model);
  }).map(key => routes[key]);
}

export function number(value: number) {
  return value.toLocaleString('zh-CN', { maximumFractionDigits: 6 });
}

export function money(value: number | null) {
  if (value == null) return '—';
  if (value > 0 && value < 0.000001) return '< ¥0.000001';
  return '¥' + value.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 6 });
}

export function optionalNumber(data: FormData, key: string) {
  const raw = data.get(key);
  if (!raw) return null;
  const value = Number(raw);
  if (!Number.isFinite(value)) throw new Error('请填写有效数字。');
  return value;
}

export const effortTypes = new Set(['openai', 'openai_compatible', 'anthropic', 'deepseek', 'polystrata_local']);

export function modelFields(provider: Provider, model: Model) {
  const { reasoningEffort, ...fields } = model;
  return effortTypes.has(provider.type) ? { ...fields, reasoningEffort } : fields;
}
