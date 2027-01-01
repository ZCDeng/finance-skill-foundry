import type { FinanceIntent } from '../types/financeContext.js';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { AnalysisState, Answer, Bridge, FinanceContext, OverviewTask, PreviewSpec, TaskRow } from '../bridge.js';
import type { Dashboard } from '../views/analysis/dashboardModel.js';
import type { Go, Page, Role } from './menu.js';

export type Session = {
  csrfToken: string; workspaceId: string; user: { id: string; role: Role; roles?: Role[]; organizations?: string[] };
  mustChangePassword?: boolean; passwordEnabled?: boolean;
};
export type WindowResult = {
  id: string; period: string; version: number; sample?: boolean; previous_id?: string; as_of: string; currency: string;
  unit: string; close_status: string; source_system: string; imported_by: string; task_id: string;
  warnings?: (string | { message: string; blocking?: boolean; code?: string })[];
};
export type Periods = {
  windows: WindowResult[];
  tasks: { id: string; kind: 'monthly' | 'topic'; title: string; period: string; period_result_id?: string }[];
};
export type BasisItem = { value?: string; run_id: string; row: number; column: string; references?: string[] };
export type Basis = {
  status: 'unconfirmed' | 'proposed' | 'confirmed' | 'reconfirm'; id?: string;
  proposal?: Basis; history?: Basis[];
  items: Record<string,BasisItem>; pending: string[]; fields: Record<string,string>;
  proposed_by?: string; confirmed_by?: string; manager?: string;
  references?: Record<string,string[]>;
};
export type SignedReport = { id: string; title: string; content_hash: string; published_by: string; published_at: string };
export type PeriodProgress = OverviewTask & { reconciliation?: {differences:number;decisions:number} };
export type CalculationOptions = {
  contexts: Pick<FinanceContext,'id'|'name'|'bindings'|'scopes'>[];
  scenarios: {id:string; context_id:string; kind:string; label:string; created_at:string; template_id?:string|null}[];
};
export type PeriodView = {
  calculation_options?: CalculationOptions;
  state: AnalysisState;
  dashboard: Dashboard | null;
  reports: SignedReport[];
  progress?: PeriodProgress;
  collection?: boolean;
};
export type Publication = { task_id: string; kind: 'run' | 'chart' | 'card'; source_id: string; title: string;
  theme: string; published_at: string; published_by: string; accepted?: boolean; basis_outdated?: boolean;
  projection?: import('./publishedBoard.js').ProjectedCard };
export type Source = { run_id: string; row: number; column?: string } | { fact_id: string };
export type Ask = (question?: string, draftId?: string, options?: { submit?: boolean; requestId?: string; targetTaskId?: string; context?: FinanceIntent; requireAck?: boolean }) => Promise<void>;
export interface Workspace {
  api: Bridge;
  session: Session;
  page: Page;
  period?: WindowResult;
  periods: Periods;
  basis?: Basis;
  basisError?: string;
  tasks: TaskRow[];
  task?: TaskRow;
  state?: AnalysisState;
  calculationOptions?: CalculationOptions;
  board?: Dashboard | null;
  progress?: PeriodProgress;
  reports?: SignedReport[];
  collection?: boolean;
  publications?: Publication[];
  go: Go;
  ask: Ask;
  refresh(): void;
  openSource(source: Source): void;
  preview(spec: PreviewSpec): void;
  readOnly: boolean;
  mobile: boolean;
  sample(): Promise<void>;
}

export function unwrap<T>(answer: Answer<T>): T {
  if (!answer.ok) throw new Error(answer.message);
  return answer.value;
}
export function message(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

// A role switch always opens a fresh document. Cancel both API and bridge work from this one.
export const workspaceRequests = new AbortController();

export async function request<T>(url: string, session?: Session, body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  const { signal } = workspaceRequests;
  signal.throwIfAborted();
  const response = await fetch(url, body === undefined ? { cache: 'no-store', signal } : {
    method: 'POST', signal, headers: { 'X-CSRF-Token': session!.csrfToken, ...(!form ? { 'Content-Type': 'application/json' } : {}) },
    body: form ? body : JSON.stringify(body),
  });
  const data = await response.json().catch(() => null);
  signal.throwIfAborted();
  if (!response.ok || data === null) {
    const detail = data?.detail ?? data;
    throw new Error((typeof detail === 'string' ? detail : detail?.message) || `请求失败（${response.status}）`);
  }
  return data as T;
}

export const periodPath = (p: WindowResult, resource: string) => '/api/period-results/' + encodeURIComponent(p.id) + '/' + resource;
export const closeStatus: Record<string,string> = { external_closed: '正式结账', post_close_adjusted: '审后调整', preliminary_closed: '快报' };
export const periodTitle = (p: WindowResult) => p.sample ? `示例 · ${p.period}` : `${p.period} · v${p.version} ${closeStatus[p.close_status] ?? p.close_status}`;

// A result belongs only to the key it was loaded for. Discard late answers after a period, role or task switch.
export function useRead<T>(key: string | undefined, read: () => Promise<T>, revision = 0) {
  const reader = useRef(read);
  reader.current = read;
  const [state, set] = useState<{ key: string; data?: T; error?: string }>();
  useEffect(() => {
    if (!key) return;
    let live = true;
    reader.current().then(data => { if (live) set({ key, data }); },
      error => { if (live) set({ key, error: message(error) }); });
    return () => { live = false; };
  }, [key,revision]);
  return state && state.key === key ? state : { data: undefined, error: undefined };
}
export function useAction() {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const busy = useRef(false);
  const perform = useCallback(async (action: () => Promise<unknown>, success = '') => {
    if (busy.current) return;
    busy.current = true;
    setPending(true); setError(''); setNotice('');
    try { await action(); setNotice(success); }
    catch (error) { setError(message(error)); }
    finally { busy.current = false; setPending(false); }
  }, []);
  return { pending, error, notice, perform };
}
