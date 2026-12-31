import type { AnalysisDraft } from '../../bridge.js';
import type { FinanceIntent, FinanceRef } from '../../types/financeContext.js';

// seq is assigned once at commit. A filtered list position changes across readers.
export function draftRef(draft: Pick<AnalysisDraft, 'id'>): Extract<FinanceRef, { kind: 'draft' }> {
  const seq = 'seq' in draft ? draft.seq : undefined;
  return { kind: 'draft', draftId: draft.id,
    ...(typeof seq === 'number' && Number.isSafeInteger(seq) ? { revision: seq } : {}) };
}

export function draftNumber(draft: AnalysisDraft, visible: AnalysisDraft[]) {
  return draftRef(draft).revision ?? (visible.findIndex(item => item.id === draft.id) + 1);
}

export type AskSource = (prompt: string, source: FinanceRef) => Promise<void>;

export function reportIntent(draft?: Pick<AnalysisDraft, 'id'>, source?: FinanceRef): FinanceIntent {
  return { scene: 'report', refs: [...(draft ? [draftRef(draft)] : []), ...(source ? [source] : [])] };
}
