/**
 * What a timed wait was doing. A fixed list: the timing log names one of these
 * and never a task, a file or anything a person typed.
 */
export const WAIT_KINDS = [
  'finance.save', 'finance.pnl', 'finance.bridge', 'finance.scenario',
  'analysis.run', 'materials.import', 'source.refresh', 'billing.import', 'billing.run',
] as const;
export type WaitKind = (typeof WAIT_KINDS)[number];
export type WaitOutcome = 'ok' | 'error' | 'cancelled';

export interface WorkbookBounds {
  min_row: number;
  min_col: number;
  max_row: number;
  max_col: number;
}

export interface WorkbookPage {
  sheets: string[];
  sheet: string;
  range: string;
  bounds: WorkbookBounds;
  sheet_bounds: WorkbookBounds;
  focus_bounds: WorkbookBounds | null;
  merged_spans: { min_row: number; min_col: number; row_span: number; col_span: number }[];
  page_rows: number;
  page_columns: number;
  cells: {
    address: string; row: number; column: number; column_letter: string;
    kind: string; display: string; exact: string | null; formula: string | null;
    cached_value_available: boolean; cached_value: string | null; number_format: string; merged: boolean;
  }[];
}

export interface WaitEntry { kind: WaitKind; outcome: WaitOutcome; waitMs: number; engineMs: number | null }
