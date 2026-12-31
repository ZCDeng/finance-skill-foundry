import type { ContextReceipt, TurnContext } from './financeContext.js';

export type AgentEvent =
  | {type: 'start' | 'thinking' | 'stopped'}
  | {type: 'user' | 'text'; text: string; author?: string; requestId?: string}
  | {type: 'tool'; index: number; name: string}
  | {type: 'result'; index: number; state: string; cards?: Record<string,unknown>[]; filed?: {sha256:string;ext:string;seq?:number}[]; locator?: Record<string,unknown>}
  | {type: 'question'; index: number; args: Record<string, unknown>}
  | {type: 'answer'; answers: unknown[]}
  | {type: 'delivery'; proof: Record<string, unknown>}
  | {type: 'end'; pending: number}
  | {type: 'error'; message: string; code?: string}
  | {type: 'child'; sessionId: string; turn?: number; event: AgentEvent};
export type History = {
  shared?: boolean; memberId?: string; turnAuthor?: string; canManage?: boolean;
  taskId: string; sessionId: string; seat: string; periodResultId?: string; contextRevision?: number;
  draftContext?: TurnContext; draftReceipt?: ContextReceipt;
  events: AgentEvent[]; running: boolean; pending: number;
};
export type ModelPurpose = 'default' | 'analysis' | 'draft';
export type ChatRequest = ({text: string} | {answers: unknown[]}) & {
  provider?: string; model?: string; purpose?: ModelPurpose; context?: TurnContext;
};
