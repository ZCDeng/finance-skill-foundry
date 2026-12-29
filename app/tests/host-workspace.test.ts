import { existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, statSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { ensureTaskWorkspace, taskWorkspace } from '../electron/agent/workspace.js';

const a = 'a'.repeat(32);
const b = 'b'.repeat(32);
let userData: string;

beforeEach(() => { userData = mkdtempSync(join(tmpdir(), 'fa workspace-')); });
afterEach(() => { rmSync(userData, { recursive: true, force: true }); });

describe('agent task directories', () => {
  it('creates a private directory per task and reopens it without replacing files', () => {
    const dir = taskWorkspace(userData, a);
    expect(dir).toBe(join(userData, 'workspace', a));
    expect(existsSync(dir)).toBe(false);
    expect(ensureTaskWorkspace(userData, a)).toBe(dir);
    expect(statSync(dir).isDirectory()).toBe(true);
    expect(statSync(dir).mode & 0o777).toBe(0o700);
    writeFileSync(join(dir, '预算.csv'), '本月');
    expect(readdirSync(ensureTaskWorkspace(userData, b))).toEqual([]);
    expect(readdirSync(ensureTaskWorkspace(userData, a))).toEqual(['预算.csv']);
    expect(existsSync(join(userData, 'var'))).toBe(false);
  });

  it('rejects path components and malformed ids before creating anything', () => {
    for (const invalid of ['', '..', '../' + a, b + '/' + a, a.toUpperCase(), a.slice(1), a + 'a', 'g'.repeat(32)]) {
      expect(() => ensureTaskWorkspace(userData, invalid)).toThrow('任务编号无效');
    }
    expect(readdirSync(userData)).toEqual([]);
  });

  it('refuses aliases to a different task or a redirected workspace parent', () => {
    const other = ensureTaskWorkspace(userData, b);
    symlinkSync(other, taskWorkspace(userData, a));
    expect(() => ensureTaskWorkspace(userData, a)).toThrow('工作目录不在当前任务内');
    const guest = join(userData, 'guest');
    mkdirSync(guest);
    symlinkSync(join(userData, 'workspace'), join(guest, 'workspace'));
    expect(() => ensureTaskWorkspace(guest, b)).toThrow('工作目录不在当前任务内');
  });

  it('does not swallow a directory creation failure', () => {
    writeFileSync(join(userData, 'workspace'), 'occupied');
    expect(() => ensureTaskWorkspace(userData, a)).toThrow(/ENOTDIR/);
  });
});
