/** Validate renderer requests before a task-bound CLI read. */
const FORBIDDEN = new Set(['dataset_id', 'path', 'url', 'file', 'allowedRoot', 'preview_path', 'origin']);
/** A fact id, a run id, or a column name. CJK is allowed because columns are named in Chinese. */
const IDENT = /^[A-Za-z0-9_.:\-\u4e00-\u9fff]{1,128}$/;
const MAX_ROW = 1_000_000;
/** Keys that never reach the renderer, whatever they hold. */
const STRIPPED_KEYS = new Set(['path', 'url', 'file', 'allowedRoot', 'origin', 'preview_path']);
/** A string that is a location rather than a value: a URL, or an absolute path on any platform. */
const LOCATION = /^(?:(?:file|https?|wss?):\/\/|\/|[A-Za-z]:[\\/]|\\\\)/i;
const PASSAGE_LIMIT = 500;

/** The four ways a locator open can fail, as the renderer is allowed to see them. */
export type LocatorErrorCode = 'locator_forbidden' | 'locator_unavailable' | 'preview_unavailable' | 'locator_error';

export class LocatorError extends Error {
  constructor(readonly code: LocatorErrorCode) {
    super(code);
    this.name = 'LocatorError';
  }
}

function ident(value: unknown, what: string): string {
  if (typeof value !== 'string' || !IDENT.test(value)) throw new Error(`invalid ${what}`);
  return value;
}

export function locatorArgs(spec: unknown): { fact_id: string } | { run_id: string; row: number; column?: string } {
  if (!spec || typeof spec !== 'object' || Array.isArray(spec)) {
    throw new Error('open_source_locator arguments must be fact_id or run_id,row,column');
  }
  const record = spec as Record<string, unknown>;
  const keys = Object.keys(record);
  if (keys.some((key) => FORBIDDEN.has(key))) {
    throw new Error('open_source_locator arguments must be fact_id or run_id,row,column');
  }
  if (keys.length === 1 && keys[0] === 'fact_id') {
    return { fact_id: ident(record.fact_id, 'fact id') };
  }
  const extra = keys.filter((key) => !['run_id', 'row', 'column'].includes(key));
  if ('run_id' in record && 'row' in record && extra.length === 0) {
    const runId = ident(record.run_id, 'run id');
    const row = record.row;
    if (typeof row !== 'number' || !Number.isInteger(row) || row < 0 || row > MAX_ROW) throw new Error('invalid row');
    if (record.column === undefined || record.column === null) return { run_id: runId, row };
    return { run_id: runId, row, column: ident(record.column, 'column') };
  }
  throw new Error('open_source_locator arguments must be fact_id or run_id,row,column');
}

export function pageArgs(value: unknown) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('invalid page');
  const { sheet, start_row, start_col, focus_range, ...rest } = value as Record<string, unknown>;
  if (Object.keys(rest).length || typeof sheet !== 'string' || sheet.length > 31 || !sheet || /[\\/]/.test(sheet)) {
    throw new Error('invalid sheet');
  }
  function index(v: unknown, maximum: number) {
    if (v === undefined) return undefined;
    if (typeof v !== 'number' || !Number.isInteger(v) || v < 1 || v > maximum) throw new Error('invalid index');
    return v;
  }
  if (focus_range !== undefined && (typeof focus_range !== 'string' ||
      !/^\$?[a-z]{1,3}\$?\d{1,7}(:\$?[a-z]{1,3}\$?\d{1,7})?$/i.test(focus_range))) throw new Error('invalid range');
  return { sheet, start_row: index(start_row, 1048576), start_col: index(start_col, 16384), focus_range };
}

export function pathFreePayload(value: unknown): Record<string, unknown> {
  return stripPaths(value) as Record<string, unknown>;
}

const CELL_KEYS: Record<string, 'string' | 'number' | 'boolean' | 'nullableString'> = {
  address: 'string',
  row: 'number',
  column: 'number',
  column_letter: 'string',
  kind: 'string',
  display: 'string',
  exact: 'nullableString',
  formula: 'nullableString',
  cached_value_available: 'boolean',
  cached_value: 'nullableString',
  number_format: 'string',
  merged: 'boolean',
};

function recordOf(value: unknown): Record<string, unknown> | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined;
  return value as Record<string, unknown>;
}

function pickNumbers(value: unknown, keys: readonly string[]) {
  const rec = recordOf(value);
  if (!rec) return undefined;
  const out: Record<string, number> = {};
  for (const key of keys) {
    const item = rec[key];
    if (typeof item !== 'number' || !Number.isFinite(item)) return undefined;
    out[key] = item;
  }
  return out;
}

function sanitizeCell(value: unknown): Record<string, unknown> | undefined {
  const rec = recordOf(value);
  if (!rec) return undefined;
  const out: Record<string, unknown> = {};
  for (const [key, kind] of Object.entries(CELL_KEYS)) {
    const item = rec[key];
    if (item === undefined) continue;
    if (kind === 'string' && typeof item === 'string') out[key] = item;
    else if (kind === 'number' && typeof item === 'number' && Number.isFinite(item)) out[key] = item;
    else if (kind === 'boolean' && typeof item === 'boolean') out[key] = item;
    else if (kind === 'nullableString' && (item === null || typeof item === 'string')) out[key] = item;
  }
  return out;
}

export function workbookPagePayload(value: unknown): Record<string, unknown> {
  const rec = recordOf(value);
  if (!rec) throw new Error('invalid workbook page');
  const out: Record<string, unknown> = {};
  if (Array.isArray(rec.sheets)) out.sheets = rec.sheets.filter((item): item is string => typeof item === 'string');
  if (typeof rec.sheet === 'string') out.sheet = rec.sheet;
  if (typeof rec.range === 'string') out.range = rec.range;
  const bounds = pickNumbers(rec.bounds, ['min_row', 'min_col', 'max_row', 'max_col']);
  if (bounds) out.bounds = bounds;
  const sheetBounds = pickNumbers(rec.sheet_bounds, ['min_row', 'min_col', 'max_row', 'max_col']);
  if (sheetBounds) out.sheet_bounds = sheetBounds;
  if (rec.focus_bounds === null) out.focus_bounds = null;
  else {
    const focusBounds = pickNumbers(rec.focus_bounds, ['min_row', 'min_col', 'max_row', 'max_col']);
    if (focusBounds) out.focus_bounds = focusBounds;
  }
  if (Array.isArray(rec.merged_spans)) {
    out.merged_spans = rec.merged_spans
      .map((span) => pickNumbers(span, ['min_row', 'min_col', 'row_span', 'col_span']))
      .filter((span): span is Record<string, number> => span !== undefined);
  }
  if (typeof rec.page_rows === 'number' && Number.isFinite(rec.page_rows)) out.page_rows = rec.page_rows;
  if (typeof rec.page_columns === 'number' && Number.isFinite(rec.page_columns)) out.page_columns = rec.page_columns;
  if (Array.isArray(rec.cells)) {
    out.cells = rec.cells
      .map(sanitizeCell)
      .filter((cell): cell is Record<string, unknown> => cell !== undefined);
  }
  return out;
}

export function workbookPreviewPayload(value: unknown): Record<string, unknown> {
  const rec = recordOf(value);
  if (!rec) throw new Error('invalid workbook preview');
  if ('page' in rec) {
    const out: Record<string, unknown> = { page: workbookPagePayload(rec.page) };
    if (typeof rec.task === 'string') out.task = rec.task;
    if (typeof rec.sha256 === 'string') out.sha256 = rec.sha256;
    if (typeof rec.excel_range === 'string') out.excel_range = rec.excel_range;
    return out;
  }
  return workbookPagePayload(rec);
}

function stripPaths(value: unknown, key?: string): unknown {
  if (Array.isArray(value)) return value.map((item) => stripPaths(item)).filter((item) => item !== undefined);
  if (!value || typeof value !== 'object') {
    if (typeof value === 'string') {
      if (LOCATION.test(value)) return undefined;
      if (key === 'passage' && value.length > PASSAGE_LIMIT) return value.slice(0, PASSAGE_LIMIT);
    }
    return value;
  }
  const out: Record<string, unknown> = {};
  for (const [name, item] of Object.entries(value as Record<string, unknown>)) {
    if (STRIPPED_KEYS.has(name)) continue;
    const clean = stripPaths(item, name);
    if (clean !== undefined) out[name] = clean;
  }
  return out;
}

/**
 * What the viewer should put in front for one locator.
 *
 * `excel_range` comes as Excel writes it, `费用!D18` or `'Sheet 1'!A1:B2`;
 * the sheet part wins over `sheet` only when `sheet` is absent, and the range is passed separately.
 */
export function locatorHighlight(locator: Record<string, unknown>): { sheet?: string; range?: string } {
  const excelRange = typeof locator.excel_range === 'string' ? locator.excel_range.trim() : '';
  const named = typeof locator.sheet === 'string' ? locator.sheet.trim() : '';
  const bang = excelRange.lastIndexOf('!');
  let sheet = named;
  let range = excelRange;
  if (bang > 0) {
    const prefix = excelRange.slice(0, bang);
    range = excelRange.slice(bang + 1);
    if (!sheet) sheet = prefix.startsWith("'") && prefix.endsWith("'") ? prefix.slice(1, -1).replace(/''/g, "'") : prefix;
  }
  const out: { sheet?: string; range?: string } = {};
  if (sheet) out.sheet = sheet;
  if (range) out.range = range;
  return out;
}
