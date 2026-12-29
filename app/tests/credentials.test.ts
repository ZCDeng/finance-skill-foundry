import { mkdtempSync, readFileSync, rmSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ProviderStore, type ProviderInput } from '../electron/credentials.js';

const folders: string[] = [];
function folder() {
  const path = mkdtempSync(join(tmpdir(), 'foundry-providers-'));
  folders.push(path);
  return path;
}
afterEach(() => { for (const dir of folders.splice(0)) rmSync(dir, { recursive: true, force: true }); });

const vault = {
  isAsyncEncryptionAvailable: async () => true,
  encryptStringAsync: async (text: string) => Buffer.from(text.split('').reverse().join('')),
  decryptStringAsync: async (bytes: Buffer) => ({result: bytes.toString().split('').reverse().join('')}),
};
const row: ProviderInput = {
  id: 'local', label: '模型', baseUrl: 'http://127.0.0.1:8080/v1', authMode: 'api_key',
  type: 'openai_compatible', apiKey: 'private-key', headers: { 'X-Key': 'private-header' },
  models: ['m1', 'm2'].map(modelId => ({modelId, label:modelId, contextWindow: 32768, supportsThinking: true})),
  compat: {streamOptions: false},
};

describe('模型凭证', () => {
  it('imports once, keeps secrets out of IPC and disk, and preserves the default across restarts', async () => {
    const dir = folder();
    const load = vi.fn(async () => ({ providers: [row], selected: {provider: 'local', model: 'm2'} }));
    const store = new ProviderStore(dir, vault, load);
    const [list] = await Promise.all([store.list(), store.list()]);
    expect(JSON.stringify(list)).not.toContain('private-');
    const path = join(dir, 'providers.json');
    expect(readFileSync(path, 'utf8')).not.toContain('private-');
    expect(statSync(path).mode & 0o777).toBe(0o600);
    const other = new ProviderStore(dir, vault, load);
    expect(await other.resolve()).toMatchObject({modelId: 'm2', apiKey: row.apiKey, headers: row.headers});
    expect(load).toHaveBeenCalledTimes(1);
    await other.save({...list.providers[0], baseUrl: 'https://new.example/v1'});
    await expect(other.resolve()).rejects.toThrow('密钥');
    expect((await other.list()).providers[0].hasHeaders).toBe(false);
    await other.delete('local');
    expect((await store.list()).providers).toHaveLength(0);
  });

  it('allows keyless local use without the vault and fails closed for secrets', async () => {
    const store = new ProviderStore(folder(), {...vault, isAsyncEncryptionAvailable: async () => false}, async () => ({providers: []}));
    await expect(store.save(row)).rejects.toThrow('钥匙串');
    await store.save({...row, authMode: 'none', headers: {}, defaultModel: 'm1'});
    expect(await store.resolve()).not.toHaveProperty('apiKey');
    await expect(store.save({...row, baseUrl: 'file:///tmp/xx'})).rejects.toThrow();
    await expect(store.save({...row, baseUrl: 'https://token@test.invalid'})).rejects.toThrow();
    await expect(store.save({...row, headers: {host: 'other'}})).rejects.toThrow();
  });
});

it('keeps a separately configured search key bound to its original service', async () => {
  const dir = folder();
  const store = new ProviderStore(dir, vault, async () => ({providers: []}));
  const list = await store.save({...row, searchUrl: 'https://search.test', searchKey: 'secret-search'});
  expect(JSON.stringify(list)).not.toContain('secret-search');
  expect(readFileSync(join(dir, 'providers.json'), 'utf8')).not.toContain('secret-search');
  expect((await store.resolve()).searchKey).toBe('secret-search');
  await expect(store.save({...list.providers[0], searchUrl: 'https://other.test'})).rejects.toThrow('搜索服务密钥');
  await store.save({...list.providers[0], searchUrl: ''});
  expect((await store.resolve()).searchKey).toBeUndefined();
});

it('times out without late writes and serializes concurrent edits', async () => {
  const dir = folder();
  const delayed = new ProviderStore(dir, {...vault, isAsyncEncryptionAvailable: () => new Promise<boolean>(() => {})},
    async () => ({providers: []}));
  await delayed.list();
  vi.useFakeTimers();
  try {
    const failed = expect(delayed.save(row)).rejects.toThrow('超时');
    await vi.advanceTimersByTimeAsync(12001);
    await failed;
  } finally { vi.useRealTimers(); }
  expect((await delayed.list()).providers).toEqual([]);
  const store = new ProviderStore(dir, vault, async () => ({providers: []}));
  await Promise.all([store.save(row), store.save({...row, id: 'other'})]);
  expect((await store.list()).providers.map(p => p.id)).toEqual(['local', 'other']);
});

it('allows keyless work during a failed import and retries without replacing new choices', async () => {
  const dir = folder();
  const load = async () => ({providers: [row], selected: {provider: row.id, model: 'm2'}});
  const locked = new ProviderStore(dir, {...vault, isAsyncEncryptionAvailable: async () => false}, load);
  expect((await locked.list()).migrationPending).toBe(true);
  await locked.save({...row, id: 'offline', authMode: 'none', headers: {}, defaultModel: 'm1'});
  expect(await locked.resolve()).toMatchObject({modelId: 'm1', authMode: 'none'});
  expect(readFileSync(join(dir, 'providers.json'), 'utf8')).not.toContain('private-');
  const resumed = new ProviderStore(dir, vault, load);
  const list = await resumed.list();
  expect(list.migrationPending).toBeFalsy();
  expect(list.selected).toEqual({provider: 'offline', model: 'm1'});
  expect(list.providers.map(item => item.id)).toEqual(['offline', row.id]);
  expect((await resumed.resolve(row.id, 'm2')).apiKey).toBe(row.apiKey);
});
