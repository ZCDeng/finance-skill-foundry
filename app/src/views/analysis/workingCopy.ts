const PREFIX = 'foundry.analysis.working-copy.v1:';
let scope = '';

/** Web drafts follow the identity that opened the workspace. Menu layout is a tab preference. */
export function scopeWorkingCopies({ workspaceId, user }: Session) {
  scope = JSON.stringify([workspaceId, user.id, user.role, [...(user.organizations ?? [])].sort()]) + ':';
}

function storageKey(key: string) {
  return PREFIX + (key === 'faf.menu' ? '' : scope) + key;
}

/** Session-local recovery only. Immutable analysis and draft records still require an explicit save. */
export function readCopy<T>(key: string): T | undefined {
  try {
    const saved = sessionStorage.getItem(storageKey(key));
    return saved == null ? undefined : JSON.parse(saved) as T;
  } catch { return undefined; }
}

export function writeCopy(key: string, value: unknown): boolean {
  try { sessionStorage.setItem(storageKey(key), JSON.stringify(value)); return true; }
  catch { return false; }
}

export function removeCopy(key: string): void {
  try { sessionStorage.removeItem(storageKey(key)); } catch { /* The in-memory copy remains usable. */ }
}

import type { ChapterBlock } from './ReportEditor.js';
import { request, type Session } from '../../web/api.js';
import { webSession } from '../../lib/webBridge.js';

export type ChapterLease = { token: string; version: number; content: ChapterBlock[]; expires: number };

/** A chapter has one ordered stream of saves. A late response cannot overwrite newer typing. */
export class ChapterWriter {
  private pending?: ChapterBlock[];
  private flight?: Promise<void>;
  private version: number;
  constructor(private url: string, private hash: string, private lease: ChapterLease) {
    this.version = lease.version;
  }
  change(content: ChapterBlock[]) { this.pending = content; }
  async renew(release = false) {
    return request<ChapterLease>(this.url + '/lease', await webSession(), {
      content_hash: this.hash, token: this.lease.token, release,
    });
  }
  async flush(): Promise<void> {
    if (this.flight) return this.flight;
    this.flight = this.write();
    try { await this.flight; } finally { this.flight = undefined; }
  }
  private async write() {
    while (this.pending) {
      const content = this.pending;
      const saved = await request<{ version: number }>(this.url, await webSession(), {
        token: this.lease.token, version: this.version, content_hash: this.hash, content,
      });
      this.version = saved.version;
      if (this.pending === content) this.pending = undefined;
    }
  }
}
