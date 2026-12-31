import type { Coverage, Review } from './GovernanceReview.js';

export async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(url, {credentials: 'same-origin', cache: 'no-store', ...options});
  if (!res.ok) {
    const error = await res.json().catch(() => null);
    const message = typeof error?.detail === 'string' ? error.detail : error?.detail?.message;
    if (res.status === 409) throw new Error(message?.includes('刷新') ? message : (message || '记录已变化') + '，请刷新后重试。');
    throw new Error(message || '请求失败，请稍后重试');
  }
  return res.json() as Promise<T>;
}

export const statuses = ['待分派', '整改中', '待复核', '已退回', '需重查', '已核销', '本版已接受', '已消失'] as const;
export type Action = 'assign' | 'submit' | 'return' | 'close';
type Measure = {amount?:string | null; unit?:string | null};
export type Observation = Measure & {
  period: string | null; version: string | null; count: number | null; level: string; checked: boolean; blocker?: string;
};
export type GovernanceEvent = {
  action: Action; actor: string; at: string; note: string; owner: string; department: string; due: string;
  version: string | null; count: number | null;
};
export type Group = Measure & {
  id: string; table: string; rule: string; level: string; impact: string; status: typeof statuses[number];
  department: string; owner: string; due: string; overdue: boolean; recurring: boolean; reopened: boolean;
  occurrences: number; accepted: number; count: number | null; baseline_count: number | null;
  version: string | null; token: string; can_close: boolean; blocker: string; issue_ids: string[];
  positions?: {target_count:number; targets:string[]; unverified_count:number|null; unverified:string[]}|null;
  months: Observation[]; checks: Observation[]; events: GovernanceEvent[];
};
export type Governance = {as_of: string; period: string | null; periods: string[]; groups: Group[]; review?: Review; coverage?: Coverage[]};
