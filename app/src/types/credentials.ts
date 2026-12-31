export const providerTypes = [
  'dashscope', 'deepseek', 'openai', 'anthropic', 'gemini', 'zhipu', 'moonshot',
  'minimax', 'ollama', 'openai_compatible', 'polystrata_local',
] as const;

export interface ModelOption {
  modelId: string;
  label: string;
  contextWindow: number;
  supportsThinking: boolean;
}
export interface Provider {
  id: string;
  label: string;
  type: typeof providerTypes[number];
  baseUrl: string;
  authMode: 'none' | 'api_key';
  models: ModelOption[];
  compat: Record<string, boolean | string | number>;
  hasKey: boolean;
  hasHeaders: boolean;
  searchUrl?: string;
}
export interface Catalogue {
  migrationPending?: boolean;
  providers: Provider[];
  selected?: { provider: string; model: string };
  routes?: Partial<Record<'analysis' | 'draft', {provider: string; model: string}>>;
}
export interface Capabilities {
  contextWindow: number | null;
  totalSlots?: number | null;
  models: string[];
}
