// Human-readable labels are local hints. Only the server may resolve evidence.
export type FinanceRef = { label?: string } & (
  | {kind:'fact';factId:string}
  | {kind:'run';runId:string;row?:number;column?:string}
  | {kind:'dataset';snapshotId:string;alias?:string}
  | {kind:'issue';issueId:string;revision?:string}
  | {kind:'governance';groupId:string;revision:string}
  | {kind:'collection_toolkit';tool:string;runId:string;index?:number;part?:string}
  | {kind:'collection';runId:string}
  | {kind:'basis_comparison';beforePeriodId:string}
  | {kind:'aging';agingId:string;group:string;level:string;filters:Record<string,string>;row?:number}
  | {kind:'draft';draftId:string;revision?:number}
  | {kind:'attachment';path:string}
);

export type FinanceIntent = {
  scene?: string;
  shortcutId?: string;
  refs?: FinanceRef[];
};

export type TurnContext = FinanceIntent & {
  periodResultId?: string;
  expectedContextRevision?: number;
  fingerprint?: string;
};

export type ContextReceipt = {
  fingerprint: string;
  labels: string[];
  warnings: string[];
  periodResultId?: string;
  contextRevision?: number;
  scene: string;
};
