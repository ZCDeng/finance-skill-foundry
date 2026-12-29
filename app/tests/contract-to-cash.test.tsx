// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AnalysisRevision, AnalysisRun, DatasetSnapshot, OverviewTask } from '../src/bridge.js';
import { ContractToCashPanel, type MasterMapState } from '../src/views/analysis/ContractToCashPanel.js';
import { ContractToCashView, isContractToCashRun, type ContractToCashRow } from '../src/views/analysis/ContractToCashView.js';
import { isContractToCashAnalysis, isOperationsAnalysis, overviewResults, resultStep, stepStates } from '../src/views/analysis/steps.js';
afterEach(() => { cleanup(); delete (globalThis as Record<string, unknown>).foundry; });

function c2cRow(overrides: Partial<ContractToCashRow> = {}): ContractToCashRow {
  return {
    row_type: 'project', project_id: 'P0001', project: '海口·云海苑', city: '海口城市公司', c2c_stage: null,
    c2c_accrued_full_amount: '16000', c2c_vacancy_adjustment_amount: '0', c2c_accrued_amount: '16000',
    c2c_billed_gross_amount: '15000', c2c_relief_amount: '0', c2c_billed_net_amount: '15000',
    c2c_under_billed_amount: '1000', c2c_over_billed_amount: '0', c2c_billing_gap_net_amount: '1000',
    c2c_billing_coverage_rate: '0.9375', c2c_collected_amount: '13000', c2c_bill_uncollected_amount: '2000',
    c2c_bill_collection_rate: '0.8667', c2c_collection_basis: 'bill',
    c2c_billed_ex_tax_amount: '14150.94', c2c_recognized_income_amount: '14000', c2c_income_gap_amount: '-150.94',
    c2c_expected_commission_amount: null, c2c_budget_amount: '15000', c2c_budget_gap_amount: '-1000',
    c2c_budget_completion_rate: '0.9333', c2c_time_progress_rate: null,
    c2c_contract_count: 1, c2c_covered_projects: null, c2c_total_projects: null,
    c2c_fee_mode: '包干制', c2c_notes: null, comparison_status: null, currency: 'CNY', unit: '元',
    ...overrides,
  };
}

function makeRun(rows: ContractToCashRow[], extra: Record<string, unknown> = {}): AnalysisRun {
  return {
    id: 'r'.repeat(32), task_id: 't'.repeat(32), analysis_id: 'a'.repeat(32),
    engine: 'finance', execution_status: 'succeeded', output_hash: 'h',
    result: {
      scenario_kind: 'contract_to_cash',
      columns: [{ name: 'project', type: 'VARCHAR' }, { name: 'c2c_accrued_amount', type: 'DECIMAL' }],
      rows, row_count: rows.length, truncated: false,
      period: { start: '2026-01-01', end: '2026-08-31' }, as_of: '2026-08-31', unit: '元',
      unmatched_amount: '500', rule_sources: { proration: 'manager', tax_rate: 'default' },
      detail_rows: [{ contract_id: 'HT-1', project_key: '海口·云海苑', start: '2026-01-01', end: '2027-12-31', area: '1000', price: '2', effective_months: '8', accrued_amount: '16000', flags: [] }],
      excluded_detail_rows: [{ source: 'billing', source_key: '海口·无名', amount: '500', reason: '来源 key 没有对应到标准项目' }],
      diagnostics: [{ severity: 'warning', code: 'unmatched_amount', message: '未对应到标准项目的金额合计 500.00 元' }],
      ...extra,
    },
  } as unknown as AnalysisRun;
}

describe('steps routing for contract_to_cash', () => {
  it('routes contract_to_cash into step 5 operations and separates it from finance results', () => {
    const c2cRevision = { id: 'a'.repeat(32), engine: 'finance', finance_spec: { kind: 'contract_to_cash' } } as unknown as AnalysisRevision;
    const pnlRevision = { id: 'b'.repeat(32), engine: 'finance', finance_spec: { kind: 'management_pnl' } } as unknown as AnalysisRevision;
    const run = makeRun([c2cRow()]);

    expect(isContractToCashRun(run)).toBe(true);
    expect(isOperationsAnalysis(c2cRevision, [run])).toBe(true);
    expect(isContractToCashAnalysis(c2cRevision, [run])).toBe(true);
    expect(isOperationsAnalysis(pnlRevision, [run])).toBe(false);
    expect(resultStep(run, [c2cRevision, pnlRevision], [run])).toBe('operations');

    const states = stepStates({
      view: { datasets: [{ id: 'd1' }], runs: [run], analyses: [c2cRevision], drafts: [] } as never,
      board: null, scopeSaved: true,
    });
    expect(states.operations).toBe('done');
    expect(states.results).toBe('not_started');

    const overview = overviewResults({
      work: {
        runs: [
          { execution_status: 'succeeded', engine: 'finance', role: 'business', columns: ['c2c_accrued_amount'], rows: true, outputs: false, scenario_kind: 'contract_to_cash' },
          { execution_status: 'succeeded', engine: 'finance', role: 'business', columns: ['revenue'], rows: true, outputs: false },
        ],
      },
    } as unknown as OverviewTask);
    expect(overview.operations).toHaveLength(1);
    expect(overview.results).toHaveLength(1);
  });
});

describe('ContractToCashView', () => {
  it('shows unmatched amount above the fold, four stage KPI cards, screening wording and pagination', async () => {
    const many = Array.from({ length: 105 }, (_, i) => c2cRow({
      project_id: `P${String(i + 1).padStart(4, '0')}`,
      project: `项目-${i + 1}`,
      c2c_estimated_columns: i === 0 ? ['c2c_income_gap_amount'] : undefined,
    }));
    const stage = c2cRow({
      row_type: 'stage_total', project_id: null, c2c_stage: 'accrued_to_billed',
      project: '合同应计 → 账单（已覆盖 105/106 个项目）',
      c2c_covered_projects: 105, c2c_total_projects: 106, comparison_status: 'partial',
    });
    const gap = c2cRow({ row_type: 'chain_gap', project_id: 'P9999', project: '续签断档项目', c2c_notes: '账单隐含 7.73 个月' });
    const run = makeRun([...many, gap, stage]);

    render(<ContractToCashView run={run} actions={<div>actions</div>} technical={[['计算编号', 'r1']]} />);

    // Unmatched amount is visible without expanding any fold.
    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('未匹配金额');
    expect(alert.textContent).toContain('500');
    expect(screen.getByText(/差异待核（筛查差异，不代表漏收或多收）/)).toBeTruthy();
    expect(screen.getByText(/已覆盖 105\/106 个项目/)).toBeTruthy();

    // Pagination caps the table at 100 rows per page.
    expect(screen.getByText('项目-1')).toBeTruthy();
    expect(screen.queryByText('项目-101')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '下一页' }));
    expect(screen.getByText('项目-101')).toBeTruthy();

    // Full columns toggle shows extra columns such as 满收应计费.
    fireEvent.click(screen.getByRole('button', { name: '完整明细' }));
    expect(screen.getByText('满收应计费')).toBeTruthy();

    // Chain gap, contract detail and excluded lists live in folds.
    expect(screen.getByText(/合同链断档组（1 个项目/)).toBeTruthy();
    expect(screen.getByText(/合同级计算明细（1 份合同）/)).toBeTruthy();
    expect(screen.getByText(/未纳入合同与未匹配来源（1 项）/)).toBeTruthy();

    // Filter projects by search query and open the slide-over inspector drawer.
    fireEvent.change(screen.getByLabelText('搜索项目或城市公司'), { target: { value: '项目-1' } });
    expect(screen.getByText('项目-1')).toBeTruthy();
    expect(screen.queryByText('项目-2')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '项目-1' }));
    const drawer = await screen.findByRole('dialog', { name: '项目合同到收款详情' });
    expect(drawer.textContent).toContain('合同应计费');
    fireEvent.click(screen.getByRole('button', { name: /下一项/ }));
    expect(drawer.textContent).toContain('项目-10');
  });
});

describe('ContractToCashPanel', () => {
  it('shows 不需要 for single-table mode, and supports filtering, batch candidate accept and confirm notice in multi-table mode', async () => {
    const mapState: MasterMapState = {
      status: 'proposed',
      current_version: { id: 'v'.repeat(32), version: 1, status: 'proposed', content_hash: 'h'.repeat(64) },
      confirmed_version: null,
      snapshot_dataset_id: null,
      standard_projects: [{ code: 'P0001', name: '海口·云海苑', city: '海口城市公司' }],
      template: null,
      templates: [],
      by_source: [
        { source: 'billing', label: '收费', key_column: 'project', key_count: 2, mapped_count: 0, pending_count: 2, candidate_count: 1, conflict_count: 0, unmatched_amount: '12000.00' },
      ],
      counts: { total: 2, mapped: 0, pending: 2, candidate: 1, conflict: 0, needs_allocation: 0, unmatched: 1, excluded: 0, absent: 0, project_count: 1, unmatched_amount: '12000.00' },
      filter: 'pending', offset: 0, limit: 100, total: 2, has_more: false,
      items: [
        { source: 'billing', key: '云海苑服务中心', treatment: 'unmatched', status: 'candidate', amount: '9000', candidates: [{ project_code: 'P0001', project_name: '海口·云海苑', score: 0.85 }] },
        { source: 'billing', key: '无名案场', treatment: 'unmatched', status: 'unmatched', amount: '3000', candidates: [] },
      ],
    };
    const financeCall = vi.fn(async (_task: string, command: string) => {
      if (command === 'master-map-state') return { ok: true, value: mapState };
      return { ok: true, value: { id: 'v'.repeat(32), content_hash: 'h'.repeat(64) } };
    });
    (globalThis as Record<string, unknown>).foundry = {
      financeCall,
      billingCall: vi.fn(async () => ({ ok: true, value: [] })),
    };
    const datasets = [{ id: 'd'.repeat(32), name: '合同台账.xlsx' }] as unknown as DatasetSnapshot[];

    render(<ContractToCashPanel taskId={'t'.repeat(32)} period="2026-08" datasets={datasets} onCalculated={vi.fn()} />);

    // Default single-table mode says 不需要 instead of 没有.
    expect(await screen.findByText(/不需要（四类金额都在合同台账同一行）/)).toBeTruthy();

    // Switch to multi-table billing source -> shows pending warning, filter chips, candidate row and batch accept.
    fireEvent.change(screen.getByLabelText('账单与已收来源'), { target: { value: 'rollup' } });
    expect(await screen.findByText(/还有 2 个没对应，确认后计为未匹配/)).toBeTruthy();
    expect(screen.getByText('云海苑服务中心')).toBeTruthy();

    fireEvent.click(screen.getByLabelText('选择 云海苑服务中心'));
    fireEvent.click(screen.getByRole('button', { name: '接受所选的首选候选（1 条）' }));
    expect(await screen.findByText(/已预选 1 条首选候选/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '冲突' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith('t'.repeat(32), 'master-map-state', expect.objectContaining({ filter: 'conflict' })));
  });
});
