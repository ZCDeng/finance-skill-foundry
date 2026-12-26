import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import '../../src/styles/base.css';
import '../../src/components/components.css';
import '../../src/views/analysis.css';
import '../../src/components/workspace.css';
import { Analysis } from '../../src/views/Analysis.js';
import type { AnalysisRevision, AnalysisRun, DatasetSnapshot, TaskRow } from '../../src/bridge.js';

const TASK_ID = 'a'.repeat(32);
const DS_CONTRACT = '1'.repeat(32);
const DS_ROLLUP = '2'.repeat(32);
const ANALYSIS_C2C = '3'.repeat(32);
const RUN_C2C = '4'.repeat(32);
const TPL_ID = '5'.repeat(32);

const task: TaskRow = {
  id: TASK_ID,
  title: '华宸物业 · 2026年8月经营分析',
  period: '2026-08',
  skill_id: null,
  created_at: '2026-09-01T08:00:00Z',
  windows: 0,
};

const datasets: DatasetSnapshot[] = [
  {
    id: DS_CONTRACT, task_id: TASK_ID, name: '11·物业服务合同台账', kind: 'table',
    source_file: '华宸物业_2026年度_全面预算与合同台账.xlsx', source_hash: 'h1', data_hash: 'd1',
    row_count: 600, columns: ['合同编号', '项目名称', '城市公司', '在管建筑面积（㎡）', '物业费单价（元/㎡/月）'],
    created_at: '2026-09-01T08:01:00Z',
  } as unknown as DatasetSnapshot,
];

const c2cAnalysis = {
  id: ANALYSIS_C2C, task_id: TASK_ID, question: '2026年1-8月合同到收款', engine: 'finance',
  operation: 'scenario', finance_spec: { kind: 'contract_to_cash' },
  bindings: { contracts: DS_CONTRACT, billing_rollup: DS_ROLLUP },
  assumptions: ['合同应计费 = 面积 × 单价 × 有效月数', '空置照收：空置在账单减免里体现'],
  created_at: '2026-09-01T08:30:00Z',
} as unknown as AnalysisRevision;

const c2cRun = {
  id: RUN_C2C, task_id: TASK_ID, analysis_id: ANALYSIS_C2C, engine: 'finance',
  execution_status: 'succeeded', output_hash: 'out1', created_at: '2026-09-01T08:31:00Z',
  bindings: { contracts: DS_CONTRACT, billing_rollup: DS_ROLLUP },
  result: {
    scenario_kind: 'contract_to_cash',
    columns: [
      { name: 'project', type: 'VARCHAR' },
      { name: 'c2c_accrued_amount', type: 'DECIMAL' },
      { name: 'c2c_billed_gross_amount', type: 'DECIMAL' },
    ],
    rows: [
      {
        row_type: 'project', project_id: 'P0001', project: '海口·云海苑', city: '海口城市公司', c2c_stage: null,
        c2c_accrued_full_amount: '1245.60', c2c_vacancy_adjustment_amount: '0', c2c_accrued_amount: '1245.60',
        c2c_billed_gross_amount: '1210.40', c2c_relief_amount: '24.10', c2c_billed_net_amount: '1186.30',
        c2c_under_billed_amount: '35.20', c2c_over_billed_amount: '0', c2c_billing_gap_net_amount: '35.20',
        c2c_billing_coverage_rate: '0.9717', c2c_collected_amount: '1048.50', c2c_bill_uncollected_amount: '137.80',
        c2c_bill_collection_rate: '0.8838', c2c_collection_basis: 'bill',
        c2c_billed_ex_tax_amount: '1119.15', c2c_recognized_income_amount: '1115.20', c2c_income_gap_amount: '-3.95',
        c2c_expected_commission_amount: null, c2c_budget_amount: '1180.00', c2c_budget_gap_amount: '-64.80',
        c2c_budget_completion_rate: '0.9451', c2c_time_progress_rate: null,
        c2c_contract_count: 2, c2c_covered_projects: null, c2c_total_projects: null,
        c2c_fee_mode: '包干制', c2c_notes: '单价可能期间内变动', comparison_status: null, currency: 'CNY', unit: '万元',
      },
      {
        row_type: 'project', project_id: 'P0002', project: '三亚·椰林湾', city: '海南城市公司', c2c_stage: null,
        c2c_accrued_full_amount: '820.00', c2c_vacancy_adjustment_amount: '0', c2c_accrued_amount: '820.00',
        c2c_billed_gross_amount: '842.50', c2c_relief_amount: '12.50', c2c_billed_net_amount: '830.00',
        c2c_under_billed_amount: '0', c2c_over_billed_amount: '22.50', c2c_billing_gap_net_amount: '-22.50',
        c2c_billing_coverage_rate: '1.0274', c2c_collected_amount: '755.30', c2c_bill_uncollected_amount: '74.70',
        c2c_bill_collection_rate: '0.9100', c2c_collection_basis: 'bill',
        c2c_billed_ex_tax_amount: '783.02', c2c_recognized_income_amount: '780.10', c2c_income_gap_amount: '-2.92',
        c2c_expected_commission_amount: null, c2c_budget_amount: '800.00', c2c_budget_gap_amount: '-19.90',
        c2c_budget_completion_rate: '0.9751', c2c_time_progress_rate: null,
        c2c_contract_count: 1, c2c_covered_projects: null, c2c_total_projects: null,
        c2c_fee_mode: '包干制', c2c_notes: null, comparison_status: null, currency: 'CNY', unit: '万元',
      },
      {
        row_type: 'chain_gap', project_id: 'P0003', project: '遵义·和风云邸', city: '遵义城市公司', c2c_stage: null,
        c2c_accrued_full_amount: '93.64', c2c_vacancy_adjustment_amount: '0', c2c_accrued_amount: '93.64',
        c2c_billed_gross_amount: '735.01', c2c_relief_amount: '0', c2c_billed_net_amount: '735.01',
        c2c_under_billed_amount: '0', c2c_over_billed_amount: '641.37', c2c_billing_gap_net_amount: '-641.37',
        c2c_billing_coverage_rate: '7.8493', c2c_collected_amount: '575.76', c2c_bill_uncollected_amount: null,
        c2c_bill_collection_rate: '0.7833', c2c_collection_basis: 'unconfirmed',
        c2c_billed_ex_tax_amount: null, c2c_recognized_income_amount: '701.34', c2c_income_gap_amount: null,
        c2c_expected_commission_amount: null, c2c_budget_amount: null, c2c_budget_gap_amount: null,
        c2c_budget_completion_rate: null, c2c_time_progress_rate: null,
        c2c_contract_count: 1, c2c_covered_projects: null, c2c_total_projects: null,
        c2c_fee_mode: '酬金制', c2c_notes: '账单隐含 7.85 个月，合同只覆盖 1.00 个月，可能缺少前一份合同',
        comparison_status: null, currency: 'CNY', unit: '万元',
      },
      {
        row_type: 'stage_total', project_id: null, project: '合同应计 → 账单（已覆盖 2/3 个项目）', city: null,
        c2c_stage: 'accrued_to_billed',
        c2c_accrued_full_amount: '2065.60', c2c_vacancy_adjustment_amount: '0', c2c_accrued_amount: '2065.60',
        c2c_billed_gross_amount: '2052.90', c2c_relief_amount: '36.60', c2c_billed_net_amount: '2016.30',
        c2c_under_billed_amount: '35.20', c2c_over_billed_amount: '22.50', c2c_billing_gap_net_amount: '12.70',
        c2c_billing_coverage_rate: '0.9939', c2c_collected_amount: null, c2c_bill_uncollected_amount: null,
        c2c_bill_collection_rate: null, c2c_collection_basis: null, c2c_billed_ex_tax_amount: null,
        c2c_recognized_income_amount: null, c2c_income_gap_amount: null, c2c_expected_commission_amount: null,
        c2c_budget_amount: null, c2c_budget_gap_amount: null, c2c_budget_completion_rate: null, c2c_time_progress_rate: null,
        c2c_contract_count: 3, c2c_covered_projects: 2, c2c_total_projects: 3,
        c2c_fee_mode: null, c2c_notes: '只加总两边都有数的项目；项目行是依据', comparison_status: 'partial', currency: 'CNY', unit: '万元',
      },
      {
        row_type: 'stage_total', project_id: null, project: '账单 → 已收（已覆盖 3/3 个项目）', city: null,
        c2c_stage: 'billed_to_collected',
        c2c_accrued_full_amount: null, c2c_vacancy_adjustment_amount: null, c2c_accrued_amount: null,
        c2c_billed_gross_amount: null, c2c_relief_amount: null, c2c_billed_net_amount: '2751.31',
        c2c_under_billed_amount: null, c2c_over_billed_amount: null, c2c_billing_gap_net_amount: null,
        c2c_billing_coverage_rate: null, c2c_collected_amount: '2379.56', c2c_bill_uncollected_amount: '212.50',
        c2c_bill_collection_rate: '0.8649', c2c_collection_basis: null, c2c_billed_ex_tax_amount: null,
        c2c_recognized_income_amount: null, c2c_income_gap_amount: null, c2c_expected_commission_amount: null,
        c2c_budget_amount: null, c2c_budget_gap_amount: null, c2c_budget_completion_rate: null, c2c_time_progress_rate: null,
        c2c_contract_count: 4, c2c_covered_projects: 3, c2c_total_projects: 3,
        c2c_fee_mode: null, c2c_notes: null, comparison_status: 'complete', currency: 'CNY', unit: '万元',
      },
      {
        row_type: 'stage_total', project_id: null, project: '账单 → 收入（已覆盖 2/3 个项目）', city: null,
        c2c_stage: 'billed_to_income',
        c2c_accrued_full_amount: null, c2c_vacancy_adjustment_amount: null, c2c_accrued_amount: null,
        c2c_billed_gross_amount: null, c2c_relief_amount: null, c2c_billed_net_amount: null,
        c2c_under_billed_amount: null, c2c_over_billed_amount: null, c2c_billing_gap_net_amount: null,
        c2c_billing_coverage_rate: null, c2c_collected_amount: null, c2c_bill_uncollected_amount: null,
        c2c_bill_collection_rate: null, c2c_collection_basis: null, c2c_billed_ex_tax_amount: '1902.17',
        c2c_recognized_income_amount: '1895.30', c2c_income_gap_amount: '-6.87', c2c_expected_commission_amount: null,
        c2c_budget_amount: null, c2c_budget_gap_amount: null, c2c_budget_completion_rate: null, c2c_time_progress_rate: null,
        c2c_contract_count: 3, c2c_covered_projects: 2, c2c_total_projects: 3,
        c2c_fee_mode: null, c2c_notes: null, comparison_status: 'partial', currency: 'CNY', unit: '万元',
      },
      {
        row_type: 'stage_total', project_id: null, project: '收入 → 预算（已覆盖 2/3 个项目）', city: null,
        c2c_stage: 'income_to_budget',
        c2c_accrued_full_amount: null, c2c_vacancy_adjustment_amount: null, c2c_accrued_amount: null,
        c2c_billed_gross_amount: null, c2c_relief_amount: null, c2c_billed_net_amount: null,
        c2c_under_billed_amount: null, c2c_over_billed_amount: null, c2c_billing_gap_net_amount: null,
        c2c_billing_coverage_rate: null, c2c_collected_amount: null, c2c_bill_uncollected_amount: null,
        c2c_bill_collection_rate: null, c2c_collection_basis: null, c2c_billed_ex_tax_amount: null,
        c2c_recognized_income_amount: '1895.30', c2c_income_gap_amount: null, c2c_expected_commission_amount: null,
        c2c_budget_amount: '1980.00', c2c_budget_gap_amount: '-84.70', c2c_budget_completion_rate: '0.9572', c2c_time_progress_rate: null,
        c2c_contract_count: 3, c2c_covered_projects: 2, c2c_total_projects: 3,
        c2c_fee_mode: null, c2c_notes: null, comparison_status: 'partial', currency: 'CNY', unit: '万元',
      },
    ],
    row_count: 7, truncated: false,
    period: { start: '2026-01-01', end: '2026-08-31' }, as_of: '2026-08-31', unit: '万元',
    unmatched_amount: '48.20',
    rule_sources: { proration: 'manager', vacancy: 'manager', tax_rate: 'manager', fee_ratio: 'default', tolerance: 'manager' },
    detail_rows: [
      { contract_id: 'WY-2026-海南-0001', project_key: '海口·云海苑', start: '2026-01-01', end: '2027-12-31', area: '56000', price: '2.78', effective_months: '8', accrued_amount: '1245.60', flags: ['单价可能期间内变动'] },
    ],
    excluded_detail_rows: [
      { source: 'billing', source_key: '海口·锦绣园', amount: '48.20', reason: '来源 key 没有对应到标准项目' },
    ],
    diagnostics: [{ severity: 'warning', code: 'unmatched_amount', message: '未对应到标准项目的金额合计 48.20 万元，不在任何项目行和合计里' }],
  },
} as unknown as AnalysisRun;

(globalThis as Record<string, unknown>).foundry = {
  analysisState: async () => ({
    ok: true,
    value: { task_id: TASK_ID, task, datasets, analyses: [c2cAnalysis], runs: [c2cRun], drafts: [], methods: [], superseded_datasets: [] },
  }),
  financeCall: async (_t: string, command: string) => {
    if (command === 'master-map-state') {
      return {
        ok: true,
        value: {
          status: 'proposed',
          current_version: { id: 'v'.repeat(32), version: 2, status: 'proposed', content_hash: 'h'.repeat(64), template_id: TPL_ID },
          confirmed_version: { id: 'c'.repeat(32), version: 1, content_hash: 'k'.repeat(64) },
          snapshot_dataset_id: 's'.repeat(32),
          standard_projects: [
            { code: 'P0001', name: '海口·云海苑', city: '海口城市公司' },
            { code: 'P0002', name: '三亚·椰林湾', city: '海南城市公司' },
          ],
          template: { id: TPL_ID, name: '华宸物业·海口', scope: '海口城市公司', disabled: false, has_settings: true, settings: { output_unit: '万元' }, version_count: 1, latest: { version: 1 } },
          templates: [{ id: TPL_ID, name: '华宸物业·海口', scope: '海口城市公司', disabled: false, has_settings: true, version_count: 1, latest: { version: 1 } }],
          by_source: [
            { source: 'contract', label: '合同', key_column: '项目名称', key_count: 3, mapped_count: 3, pending_count: 0, conflict_count: 0, unmatched_amount: '0.00' },
            { source: 'billing', label: '收费', key_column: 'project', key_count: 4, mapped_count: 2, pending_count: 2, conflict_count: 1, unmatched_amount: '482000.00' },
          ],
          counts: { total: 7, mapped: 5, pending: 2, candidate: 1, conflict: 1, needs_allocation: 0, unmatched: 0, excluded: 0, absent: 0, project_count: 2, unmatched_amount: '482000.00' },
          filter: 'pending', offset: 0, limit: 100, total: 2, has_more: false,
          items: [
            { source: 'billing', key: '云海苑服务中心', display_name: '云海苑服务中心', treatment: 'unmatched', status: 'candidate', amount: '312000', candidates: [{ project_code: 'P0001', project_name: '海口·云海苑', score: 0.88 }] },
            { source: 'billing', key: '海口·锦绣园', display_name: '海口·锦绣园', treatment: 'conflict', status: 'conflict', amount: '170000', candidates: [] },
          ],
        },
      };
    }
    if (command === 'dashboard-read') return { ok: true, value: { version: 1, cards: [] } };
    if (command === 'month-brief') return { ok: true, value: { signature: 's', lines: [] } };
    return { ok: true, value: {} };
  },
  billingCall: async (_t: string, command: string) => {
    if (command === 'collection-state') return { ok: true, value: { details: [], caliber: { defaults: { year_start_month: 1, total_method: 'bounded', related_owners: [], exclude_related: false, excluded_fee_items: [] }, confirmed: null, proposed: null, effective: { year_start_month: 1, total_method: 'bounded', related_owners: [], exclude_related: false, excluded_fee_items: [] }, versions: [] }, runs: [] } };
    if (command === 'collection-rollup-list') return { ok: true, value: [{ id: 'r1', dataset_id: DS_ROLLUP, as_of: '2026-08-31', year_start: '2026-01', fee_items: ['住宅物业服务费', '商办物业服务费'], row_count: 48, totals: { billed_net: '20163000.00', collected_as_of: '18038000.00', uncollected: '2125000.00', projects: 6, bill_count: 4820 }, staleness: { stale: false, reasons: [] } }] };
    return { ok: true, value: [] };
  },
};

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Analysis embedded section="operations" task={task} tasks={[task]} onPick={() => {}} onNew={() => {}} onChat={() => {}} />
  </StrictMode>,
);
