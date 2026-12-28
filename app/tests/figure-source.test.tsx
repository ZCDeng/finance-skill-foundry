// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { BusinessResultView } from '../src/views/analysis/BusinessResultView.js';
import { askAboutFigure, figureSource, runIsStale, sourceText, type FigureSourceContext } from '../src/views/analysis/figureSourceInfo.js';
import { ASK_EVENT } from '../src/views/guide/ask.js';
import type { AnalysisRevision, AnalysisRun, DatasetSnapshot } from '../src/bridge.js';

const taskId = 't'.repeat(32);
const pack = { id: 'd'.repeat(32), name: '8月套表', kind: 'table', source_hash: 'h'.repeat(64), data_hash: 'e'.repeat(64), source_name: 'pack.xlsx', metadata: {}, task_id: taskId, schema_version: 1, created_at: '2026-09-01T00:00:00Z' } as DatasetSnapshot;

const row = {
  period: '2026-08', metric_key: 'revenue', metric: '收入', unit: '万元',
  actual: 1234.5, budget: 1300, variance: -65.5, attainment_rate: 0.9496,
  source: '01·核心指标看板!C5；01·核心指标看板!D5',
  source_note: '本月实际取看板 C 列',
};

function run(): AnalysisRun {
  return {
    id: 'r'.repeat(32), task_id: taskId, analysis_id: 'a'.repeat(32), schema_version: 1, created_at: '2026-10-09T06:20:00Z',
    execution_status: 'succeeded', reproducibility_status: 'verified', review_status: 'unreviewed', publication_status: 'draft',
    bindings: { pack: pack.id }, input_hashes: { pack: 'f'.repeat(64) }, engine: 'sql',
    result: {
      columns: Object.keys(row).map((name) => ({ name, type: typeof (row as Record<string, unknown>)[name] === 'number' ? 'DOUBLE' : 'VARCHAR' })),
      rows: [row], row_count: 1, truncated: false,
    },
  };
}

const analysis = { id: 'a'.repeat(32), task_id: taskId, schema_version: 1, created_at: '2026-10-09T06:00:00Z', question: '本月收入达成', sql: 'SELECT actual FROM pack', bindings: { pack: pack.id }, parameters: [], assumptions: [], grain: [], relationships: [], metrics: [] } as AnalysisRevision;

const context = (superseded: string[] = []): FigureSourceContext => ({ run: run(), analysis, datasets: [pack], superseded: new Set(superseded) });

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe('a figure\'s source', () => {
  it('reads the row\'s own source lines, the files the run read and how it was calculated', () => {
    const info = figureSource(context(), row, { metric: '收入', part: '实际', value: '1,234.50', facts: [['期间', '2026 年 8 月'], ['单位', '万元'], ['口径', '']] });
    expect(info.facts).toEqual([['期间', '2026 年 8 月'], ['单位', '万元']]);
    expect(info.sources).toEqual([['取数', row.source], ['说明', row.source_note]]);
    // The digest the run read the file at, not the file's current one.
    expect(info.files).toEqual([{ name: '8月套表', digest: 'f'.repeat(12), replaced: false }]);
    expect(info.method).toEqual({ label: 'SQL', text: 'SELECT actual FROM pack' });
    expect(info.computed).toContain('未阅');
    expect(info.stale).toBe(false);
  });

  it('links recorded workbook cells to the correct task, original digest and run', () => {
    const book = { ...pack, source_hash: 'c'.repeat(64), source_file: 'source.xlsx',
      transformation: { sheet: '合并利润表', header_columns: { revenue: 'C' } } };
    const info = figureSource({ ...context(), datasets: [book] }, {
      source: '合并利润表!C8:E14', source_rows: [{ dataset_id: book.id, column: 'revenue', source_row: 15 }],
    }, { metric: '收入', part: '本期', value: '10' });
    const source = { task: taskId, run_id: run().id, sha256: book.source_hash, sheet: '合并利润表' };
    expect(info.references).toEqual([{ ...source, focus_range: 'C15' }, { ...source, focus_range: 'C8:E14' }]);
  });

  it('resolves scenario table ordinals to physical rows after headers and subtotals', () => {
    const book = { ...pack, source_hash: 'c'.repeat(64), source_file: 'source.xlsx',
      transformation: { sheet: '核心指标看板', header_columns: { amount: 'C' }, source_row_numbers: [6, 7, 10] } };
    const info = figureSource({ ...context(), datasets: [book] }, {
      source_rows: [{ dataset_id: book.id, column: 'amount', row_index: 3, source_row: 3 }],
    }, { metric: '收入', part: '本期', value: '10' });
    expect(info.references?.[0].focus_range).toBe('C10');
  });

  it('limits native links to the clicked column when the result has per-column evidence', () => {
    const book = { ...pack, source_hash: 'c'.repeat(64), source_file: 'source.xlsx' };
    const ref = (address: string) => ({ source_locator: {
      dataset_id: book.id, source_hash: book.source_hash, sheet: '费用', excel_range: `费用!${address}`,
    } });
    const result = { source_rows: [ref('D2'), ref('D3'), ref('D18')], source: '费用!D2',
      evidence: { revenue: [ref('D2')], expense: [ref('D18')], cost: [] } };
    const links = (part: string) => figureSource({ ...context(), datasets: [book] }, result,
      { metric: '华东', part, value: '20' }).references?.map((link) => link.focus_range);
    expect(links('费用')).toEqual(['D18']);
    expect(links('expense')).toEqual(['D18']);
    expect(links('成本')).toEqual([]);
  });

  it('says the figure waits to be recalculated once a file it read is replaced', () => {
    expect(runIsStale(context([pack.id]))).toBe(true);
    const info = figureSource(context([pack.id]), row, { metric: '收入', part: '实际', value: '1,234.50' });
    expect(info.files[0].replaced).toBe(true);
    expect(sourceText(info)).toContain('重新计算后才算数');
  });

  it('asks about the figure with its period and calculation, for the manager to edit', () => {
    const info = figureSource(context(), row, { metric: '收入', part: '实际', value: '1,234.50', facts: [['期间', '2026 年 8 月']] });
    expect(askAboutFigure(info)).toBe(`解释这个数：收入的实际（2026 年 8 月）是 1,234.50。它是怎么算出来的，取了哪些资料和单元格，用的什么口径？计算编号 ${'r'.repeat(32)}。`);
  });
});

describe('figures on a result', () => {
  it('ignores the pending scroll that brought a figure into view but closes on later scrolling', async () => {
    const {container} = render(<BusinessResultView run={run()} source={context()} />);
    const amount = within(screen.getByLabelText('关键指标')).getByRole('button', {name: /收入实际 .*查看来源/});
    container.scrollTop = 14;
    fireEvent.click(amount);
    fireEvent.scroll(container);
    await screen.findByLabelText('收入实际的来源');
    container.scrollTop = 60;
    fireEvent.scroll(container);
    await waitFor(() => expect(screen.queryByLabelText('收入实际的来源')).toBeNull());
  });

  it('open a source card from a KPI card and fill the conversation without sending', async () => {
    const asked = vi.fn();
    window.addEventListener(ASK_EVENT, asked);
    render(<BusinessResultView run={run()} source={context()} />);
    const cards = screen.getByLabelText('关键指标');
    fireEvent.click(within(cards).getByRole('button', { name: /收入实际 .*查看来源/ }));
    const card = await screen.findByLabelText('收入实际的来源');
    expect(within(card).getByText('8月套表')).toBeTruthy();
    expect(within(card).getByText(row.source)).toBeTruthy();
    fireEvent.click(within(card).getByRole('button', { name: /问助手解释/ }));
    expect(asked).toHaveBeenCalledTimes(1);
    expect(String((asked.mock.calls[0][0] as CustomEvent).detail)).toMatch(/^解释这个数：收入的实际/);
    window.removeEventListener(ASK_EVENT, asked);
  });

  it('stay plain figures when the page does not know the calculation', () => {
    render(<BusinessResultView run={run()} />);
    expect(screen.queryByRole('button', { name: /查看来源/ })).toBeNull();
  });

  it('mark every traced figure quieter when the run read a replaced file', () => {
    render(<BusinessResultView run={run()} source={context([pack.id])} />);
    const traced = screen.getAllByRole('button', { name: /查看来源/ });
    expect(traced.length).toBeGreaterThan(1);
    for (const button of traced) expect(button.getAttribute('data-stale')).toBe('true');
  });
});
