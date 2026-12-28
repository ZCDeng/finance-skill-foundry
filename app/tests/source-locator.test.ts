import { describe, expect, it } from 'vitest';

import { locatorArgs, locatorHighlight, pathFreePayload, pageArgs, workbookPreviewPayload } from '../electron/source-locator.js';

describe('source locator IPC arguments', () => {
  it('accepts a fact id or a run cell and rejects paths', () => {
    expect(locatorArgs({ fact_id: 'fact-expense' })).toEqual({ fact_id: 'fact-expense' });
    expect(locatorArgs({ run_id: 'run-a', row: 0, column: 'expense' })).toEqual({
      run_id: 'run-a',
      row: 0,
      column: 'expense',
    });
    expect(() => locatorArgs({ fact_id: 'fact-expense', dataset_id: 'ds' })).toThrow(/fact_id or run_id/);
    expect(() => locatorArgs({ path: '/tmp/secret.xlsx' })).toThrow(/fact_id or run_id/);
    expect(() => locatorArgs({ url: 'file:///tmp/secret.xlsx' })).toThrow(/fact_id or run_id/);
    expect(() => locatorArgs({ fact_id: 'x', origin: 'http://127.0.0.1:9081' })).toThrow(/fact_id or run_id/);
  });

  it('bounds identifiers and rows, and keeps Chinese column names', () => {
    expect(locatorArgs({ run_id: 'run-a', row: 3, column: '费用.本期:合计' })).toEqual({ run_id: 'run-a', row: 3, column: '费用.本期:合计' });
    expect(locatorArgs({ run_id: 'run-a', row: 1_000_000 })).toEqual({ run_id: 'run-a', row: 1_000_000 });
    expect(() => locatorArgs({ run_id: 'run-a', row: 1_000_001 })).toThrow(/invalid row/);
    expect(() => locatorArgs({ run_id: 'run-a', row: -1 })).toThrow(/invalid row/);
    expect(() => locatorArgs({ run_id: 'run-a', row: 1.5 })).toThrow(/invalid row/);
    expect(() => locatorArgs({ run_id: 'run-a', row: '0' })).toThrow(/invalid row/);
    expect(() => locatorArgs({ fact_id: { toString: () => 'fact' } })).toThrow(/invalid fact id/);
    expect(() => locatorArgs({ fact_id: 'fact/../secret' })).toThrow(/invalid fact id/);
    expect(() => locatorArgs({ fact_id: 'fact expense' })).toThrow(/invalid fact id/);
    expect(() => locatorArgs({ fact_id: 'f'.repeat(129) })).toThrow(/invalid fact id/);
    expect(() => locatorArgs({ fact_id: '' })).toThrow(/invalid fact id/);
    expect(() => locatorArgs({ run_id: 'run-a', row: 0, column: ['expense'] })).toThrow(/invalid column/);
    expect(() => locatorArgs({ run_id: 'run-a', row: 0, column: 'a\nb' })).toThrow(/invalid column/);
    expect(() => locatorArgs({ run_id: { id: 'run-a' }, row: 0 })).toThrow(/invalid run id/);
  });

  it('strips filesystem paths from locator payloads returned to the renderer', () => {
    const clean = pathFreePayload({
      status: 'ok',
      locator: { dataset_id: 'ds', source_hash: 'c'.repeat(64), kind: 'xlsx', excel_range: '费用!D18' },
      preview: { available: true, handle: 'h'.repeat(64), file: '/store/secret.xlsx' },
      path: '/store/secret.xlsx',
    });
    expect(JSON.stringify(clean)).not.toContain('/');
    expect(clean).toEqual({
      status: 'ok',
      locator: { dataset_id: 'ds', source_hash: 'c'.repeat(64), kind: 'xlsx', excel_range: '费用!D18' },
      preview: { available: true, handle: 'h'.repeat(64) },
    });
  });

  it('drops every location shape and the origin key, keeps ordinary strings, and caps the passage', () => {
    const clean = pathFreePayload({
      status: 'ok',
      origin: 'http://127.0.0.1:9081',
      file: '/store/tasks/a/artifacts/preview/c.xlsx',
      allowedRoot: '/store/tasks/a/artifacts/preview',
      locator: {
        excel_range: '费用!D18',
        sheet: '费用/成本',
        label: 'A/B 对比',
        note: 'http://example.com/x',
        win: 'C:\\Users\\x\\secret.xlsx',
        winFwd: 'c:/Users/x/secret.xlsx',
        unc: '\\\\server\\share\\secret.xlsx',
        fileUrl: 'file:///Users/x/secret.xlsx',
        wss: 'wss://127.0.0.1:9081/socket',
        posix: '/Users/x/secret.xlsx',
        passage: 'x'.repeat(800),
        list: ['/Users/x/secret.xlsx', 'D18', 'https://example.com'],
      },
    });
    const encoded = JSON.stringify(clean);
    expect(encoded).not.toContain('127.0.0.1');
    expect(encoded).not.toContain('/store/');
    expect(encoded).not.toContain('C:\\\\');
    expect(encoded).not.toContain('c:/');
    expect(encoded).not.toContain('\\\\\\\\server');
    expect(encoded).not.toContain('file://');
    expect(encoded).not.toContain('http://');
    expect(encoded).not.toContain('https://');
    expect(encoded).not.toContain('wss://');
    expect(encoded).not.toContain('/Users/');
    expect(clean).not.toHaveProperty('origin');
    expect(clean).not.toHaveProperty('file');
    expect(clean).not.toHaveProperty('allowedRoot');
    const locator = clean.locator as Record<string, unknown>;
    expect(locator.excel_range).toBe('费用!D18');
    expect(locator.sheet).toBe('费用/成本');
    expect(locator.label).toBe('A/B 对比');
    expect(locator.list).toEqual(['D18']);
    expect((locator.passage as string).length).toBe(500);
    for (const key of ['note', 'win', 'winFwd', 'unc', 'fileUrl', 'wss', 'posix']) expect(locator).not.toHaveProperty(key);
  });
});

describe('source locator highlight', () => {
  it('names the sheet and the bare cell from an Excel range', () => {
    expect(locatorHighlight({ sheet: '费用', excel_range: '费用!D18' })).toEqual({ sheet: '费用', range: 'D18' });
    expect(locatorHighlight({ excel_range: "'My Sheet'!A1:B2" })).toEqual({ sheet: 'My Sheet', range: 'A1:B2' });
    expect(locatorHighlight({ sheet: '费用' })).toEqual({ sheet: '费用' });
    expect(locatorHighlight({ excel_range: 'D18' })).toEqual({ range: 'D18' });
    expect(locatorHighlight({})).toEqual({});
  });

  it('allows only bounded sheet requests, not paths or other locators', () => {
    expect(pageArgs({sheet: '费用', focus_range: '$A$2:B3'})).toMatchObject({ sheet: '费用', focus_range: '$A$2:B3' });
    for (const bad of [{path: '/tmp/x'}, {sheet: '../x'}, {start_row: 0}, {start_col: 16385},
      {start_col: '1'}, {focus_range: 'B1,3'}, {dataset_id: 'x'}]) {
      expect(() => pageArgs({sheet: '费用', ...bad})).toThrow();
    }
  });

  it('preserves literal slash and URL cell values while excluding host metadata from workbook previews', () => {
    const clean = workbookPreviewPayload({
      task: 'a'.repeat(32),
      sha256: 'c'.repeat(64),
      excel_range: '费用!D18',
      path: '/store/secret.xlsx',
      origin: 'http://127.0.0.1:9081',
      page: {
        sheet: '费用',
        sheets: ['费用', '总表'],
        file: '/store/secret.xlsx',
        prefetched: [{ sheet: '总表', cells: [] }],
        cells: [
          { address: 'D18', row: 18, column: 4, kind: 'text', display: '/', cached_value: null, path: '/store/secret.xlsx' },
          { address: 'E18', row: 18, column: 5, kind: 'text', display: 'https://example.com', formula: 'HYPERLINK("https://example.com")', cached_value: 'https://example.com' },
        ],
      },
    });
    expect(JSON.stringify(clean)).not.toContain('/store');
    expect(JSON.stringify(clean)).not.toContain('127.0.0.1');
    const page = clean.page as Record<string, unknown>;
    expect(page).not.toHaveProperty('file');
    expect(page).not.toHaveProperty('prefetched');
    expect(page.cells).toEqual([
      { address: 'D18', row: 18, column: 4, kind: 'text', display: '/', cached_value: null },
      { address: 'E18', row: 18, column: 5, kind: 'text', display: 'https://example.com', formula: 'HYPERLINK("https://example.com")', cached_value: 'https://example.com' },
    ]);
  });
});
