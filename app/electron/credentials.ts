import { execFile } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, renameSync, unlinkSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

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
export type ProviderInput = Omit<Provider, 'hasKey' | 'hasHeaders'> & {
  apiKey?: string; searchKey?: string; headers?: Record<string, string>; defaultModel?: string;
};
export interface Catalogue {
  migrationPending?: boolean;
  providers: Provider[];
  selected?: { provider: string; model: string };
}
export interface Capabilities {
  contextWindow: number | null;
  totalSlots?: number | null;
  models: string[];
}

interface Vault {
  isAsyncEncryptionAvailable(): Promise<boolean>;
  encryptStringAsync(value: string): Promise<Buffer>;
  decryptStringAsync(value: Buffer): Promise<{result: string}>;
}
async function keychain<T>(operation: Promise<T>): Promise<T> {
  let timer: NodeJS.Timeout | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error('钥匙串响应超时，原配置未更改。请解锁后重试。')), 12000);
  });
  try { return await Promise.race([operation, timeout]); }
  finally { clearTimeout(timer); }
}

interface Stored extends Provider { sealed?: string }
type Database = { providers: Stored[]; selected?: Catalogue['selected']; migrationPending?: boolean };
type ImportResult = { providers: ProviderInput[]; selected?: Catalogue['selected'] };

function string(value: unknown, limit = 512): string {
  if (typeof value !== 'string' || !value.trim() || value.length > limit || /[\0\r\n]/.test(value))
    throw new Error('模型配置字段无效。');
  return value.trim();
}

function validate(input: ProviderInput, previous?: Stored): Provider {
  const type = input.type;
  if (!providerTypes.includes(type) || !['none', 'api_key'].includes(input.authMode))
    throw new Error('模型协议或认证方式无效。');
  const baseUrl = input.baseUrl ? string(input.baseUrl, 2048).replace(/\/+$/, '') : '';
  if (baseUrl) {
    const url = new URL(baseUrl);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash)
      throw new Error('服务地址只能包含 HTTP(S) 主机和路径。');
  } else if (['openai_compatible', 'polystrata_local'].includes(type)) {
    throw new Error('请输入兼容服务地址。');
  }
  if (!Array.isArray(input.models) || !input.models.length) throw new Error('请添加模型。');
  const models = input.models.map(m => {
    if (!Number.isSafeInteger(m.contextWindow) || m.contextWindow < 1)
      throw new Error('上下文窗口必须为正整数。');
    return { modelId: string(m.modelId), label: string(m.label || m.modelId),
      contextWindow: m.contextWindow, supportsThinking: m.supportsThinking === true };
  });
  if (new Set(models.map(m => m.modelId)).size !== models.length) throw new Error('模型 ID 重复。');
  const compat = Object.fromEntries(Object.entries(input.compat ?? {}).map(([key, value]) => {
    const ok = key === 'maxTokensField' ? ['max_tokens','max_completion_tokens'].includes(String(value))
      : key === 'maxTokens' ? typeof value === 'number' && Number.isSafeInteger(value) && value > 0
      : /^[a-zA-Z_]{1,48}$/.test(key) && typeof value === 'boolean';
    if (!ok) throw new Error('兼容设置无效。');
    return [key, value];
  }));
  const searchUrl = input.searchUrl ? string(input.searchUrl, 2048) : undefined;
  if (searchUrl) {
    const url = new URL(searchUrl);
    if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash)
      throw new Error('搜索服务需要 HTTPS 地址，密钥请单独填写。');
  }
  return { searchUrl, id: previous?.id ?? (input.id ? string(input.id) : randomUUID()), type, baseUrl,
    label: string(input.label), authMode: input.authMode, models, compat, hasKey: false, hasHeaders: false };
}

function publicView(db: Database): Catalogue {
  return { migrationPending: db.migrationPending, providers: db.providers.map(({ sealed: _, ...rest }) => rest), selected: db.selected };
}

export class ProviderStore {
  private readonly path: string;
  private initialized?: Promise<void>;
  private writes: Promise<void> = Promise.resolve();

  private update(operation: (db: Database) => Promise<Catalogue>) {
    const next = this.writes.then(async () => operation(await this.read()));
    this.writes = next.then(() => undefined, () => undefined);
    return next;
  }

  constructor(private readonly folder: string, private readonly vault: Vault,
              private readonly importLegacy: () => Promise<ImportResult>) {
    this.path = join(folder, 'providers.json');
  }

  private async open(row: Stored): Promise<{apiKey?: string; searchKey?: string; headers?: Record<string, string>}> {
    if (!row.sealed) return {};
    const {result} = await keychain(this.vault.decryptStringAsync(Buffer.from(row.sealed, 'base64')));
    return JSON.parse(result);
  }

  private async seal(input: ProviderInput, previous?: Stored): Promise<Stored> {
    const row = validate(input, previous);
    // A changed destination must never inherit a credential from another service.
    const old = previous && previous.baseUrl === row.baseUrl && previous.type === row.type
      ? await this.open(previous) : {};
    const apiKey = row.authMode === 'api_key' ? input.apiKey ?? old.apiKey : undefined;
    const searchKey = row.searchUrl ? input.searchKey || (previous?.searchUrl === row.searchUrl ? old.searchKey : undefined) : undefined;
    if (row.searchUrl && !searchKey) throw new Error('请填写搜索服务密钥或清空搜索地址。');
    const headers = input.headers ?? old.headers ?? {};
    if (typeof headers !== 'object' || Array.isArray(headers)) throw new Error('请求头应为 JSON 对象。');
    for (const [name, value] of Object.entries(headers)) {
      if (!/^[a-zA-Z0-9_-]+$/.test(name) || /^(host|content-length|connection|transfer-encoding)$/i.test(name))
        throw new Error('请求头名称无效。');
      string(value, 8192);
    }
    row.hasKey = !!apiKey;
    row.hasHeaders = Object.keys(headers).length > 0;
    if (!row.hasKey && !row.hasHeaders && !searchKey) return row;
    if (!await keychain(this.vault.isAsyncEncryptionAvailable())) throw new Error('系统钥匙串不可用，凭证未保存。');
    const plain = JSON.stringify({ searchKey: searchKey ? string(searchKey, 8192) : undefined, apiKey: apiKey ? string(apiKey, 16384) : undefined, headers });
    return { ...row, sealed: (await keychain(this.vault.encryptStringAsync(plain))).toString('base64') };
  }

  private write(db: Database) {
    mkdirSync(this.folder, {recursive: true, mode: 0o700});
    const tmp = this.path + '.' + randomUUID();
    writeFileSync(tmp, JSON.stringify(db), {mode: 0o600, flag: 'wx'});
    try { renameSync(tmp, this.path); } finally { if (existsSync(tmp)) unlinkSync(tmp); }
    return publicView(db);
  }

  private snapshot(): Database {
    if (!existsSync(this.path)) return {providers: [], migrationPending: true};
    return JSON.parse(readFileSync(this.path, 'utf8'));
  }

  private async initialize() {
    if (!this.snapshot().migrationPending) return;
    try {
      const legacy = await this.importLegacy();
      const providers = await Promise.all(legacy.providers.map(row => this.seal(row)));
      const current = this.snapshot();
      if (!current.migrationPending) return;
      const ids = new Set(current.providers.map(row => row.id));
      this.write({
        providers: [...current.providers, ...providers.filter(row => !ids.has(row.id))],
        selected: current.selected ?? legacy.selected,
      });
    } catch {
      // Preserve the original profile for the next launch. A user may still
      // add a keyless endpoint while the system vault is unavailable.
    }
  }

  private async read(): Promise<Database> {
    this.initialized ??= this.initialize();
    await this.initialized;
    return this.snapshot();
  }

  async list() { return publicView(await this.read()); }

  save(input: ProviderInput) {
    return this.update(async db => {
      const index = db.providers.findIndex(row => row.id === input.id);
      const row = await this.seal(input, db.providers[index]);
      if (index < 0) db.providers.push(row);
      else db.providers[index] = row;
      if (input.defaultModel || !db.selected || db.selected.provider === row.id) {
        const requested = input.defaultModel ?? db.selected?.model;
        db.selected = {provider: row.id, model: row.models.find(m => m.modelId === requested)?.modelId ?? row.models[0].modelId};
      }
      return this.write(db);
    });
  }

  delete(id: string) {
    return this.update(async db => {
      db.providers = db.providers.filter(row => row.id !== string(id));
      if (db.selected?.provider === id) db.selected = undefined;
      return this.write(db);
    });
  }

  async preview(input: ProviderInput, modelId: string) {
    const db = await this.read();
    const row = await this.seal({...input, models: input.models.map(m => ({...m, modelId: m.modelId || 'discovery'}))},
      db.providers.find(p => p.id === input.id));
    const {type, baseUrl, authMode, compat} = row;
    const model = row.models.find(m => m.modelId === modelId);
    return {type, baseUrl, authMode, compat, ...model, modelId, ...await this.open(row)};
  }

  async resolve(id?: string, modelId?: string) {
    const db = await this.read();
    const row = db.providers.find(p => p.id === (id ?? db.selected?.provider));
    const model = row?.models.find(m => m.modelId === (modelId ?? db.selected?.model));
    if (!row || !model) throw new Error('请先在设置中选择模型。');
    if (row.authMode === 'api_key' && !row.hasKey) throw new Error('请先填写服务密钥。');
    const {type, baseUrl, authMode, compat} = row;
    return {providerId:row.id, searchUrl: row.searchUrl, type, baseUrl, authMode, compat, ...model, ...await this.open(row)};
  }
}

// The frozen Python runtime already includes a safe YAML loader. Pass secrets
// through anonymous pipes only, never through argv, environment or log output.
function importProfile(folder: string, data: {settings: string; credentials: string}): Promise<ImportResult> {
  return new Promise((resolve, reject) => {
    const child = execFile(process.env.FOUNDRY_BIN ?? 'foundry',
      ['agent-serve', '--var', join(folder, 'var'), '--provider-operation', 'import'],
      {timeout: 15000, maxBuffer: 2 ** 20}, (error, stdout) => {
        if (!error) {
          try { resolve(JSON.parse(stdout)); return; } catch { /* reject without child output */ }
        }
        reject(new Error('旧模型配置导入失败。'));
      });
    child.stdin?.on('error', () => reject(new Error('未能连接模型服务。')));
    child.stdin?.end(JSON.stringify(data));
  });
}

export function providerStore(folder: string, vault: Vault) {
  return new ProviderStore(folder, vault, () => existsSync(join(folder, 'harness', 'settings.yaml'))
    ? importProfile(folder, {
      settings: readFileSync(join(folder, 'harness', 'settings.yaml'), 'utf8'),
      credentials: existsSync(join(folder, 'harness', '.credentials.yaml'))
        ? readFileSync(join(folder, 'harness', '.credentials.yaml'), 'utf8') : '',
    }) : Promise.resolve({providers: []}));
}
