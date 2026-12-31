import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { RiAlertLine, RiArrowDownSLine, RiArrowUpSLine, RiSearchLine } from '@remixicon/react';
import type { AnalysisRun } from '../../bridge.js';
import { RunAsk } from '../../web/BusinessAsk.js';
import { Drawer, DrawerBody, DrawerFooter, DrawerHeader } from '../../components/boardui/base/drawer/drawer.js';
import { SegmentedControl, SegmentedControlItem } from '../../components/boardui/base/segmented-control/segmented-control.js';
import { Button } from '../../components/ui/button.js';
import { Input } from '../../components/ui/input.js';
import { NativeSelect } from '../../components/ui/native-select.js';
import { DisclosureSummary } from '../../components/Disclosure.js';
import { Figure } from '../../components/Figure.js';
import { decimalToFixed, formatAmount } from '../../lib/figures.js';
import { TechnicalInfo, type TechnicalRow } from './TechnicalInfo.js';

/**
 * 合同到收款: one project per row, four stage totals, chain gaps and excluded contracts
 * (foundry/contract_to_cash.py).
 *
 * Every comparison is a screening difference (差异待核), never a finding of missed billing:
 * unmatched amounts and project coverage stay visible above the table rather than inside a fold.
 */

export type ContractToCashRow = {
  row_type: 'project' | 'chain_gap' | 'city' | 'stage_total';
  project_id: string | null;
  project: string | null;
  city: string | null;
  c2c_stage: string | null;
  c2c_accrued_full_amount: string | null;
  c2c_vacancy_adjustment_amount: string | null;
  c2c_accrued_amount: string | null;
  c2c_billed_gross_amount: string | null;
  c2c_relief_amount: string | null;
  c2c_billed_net_amount: string | null;
  c2c_under_billed_amount: string | null;
  c2c_over_billed_amount: string | null;
  c2c_billing_gap_net_amount: string | null;
  c2c_billing_coverage_rate: string | null;
  c2c_collected_amount: string | null;
  c2c_bill_uncollected_amount: string | null;
  c2c_bill_collection_rate: string | null;
  c2c_collection_basis: string | null;
  c2c_billed_ex_tax_amount: string | null;
  c2c_recognized_income_amount: string | null;
  c2c_income_gap_amount: string | null;
  c2c_expected_commission_amount: string | null;
  c2c_budget_amount: string | null;
  c2c_budget_gap_amount: string | null;
  c2c_budget_completion_rate: string | null;
  c2c_time_progress_rate: string | null;
  c2c_contract_count: number | null;
  c2c_covered_projects: number | null;
  c2c_total_projects: number | null;
  c2c_fee_mode: string | null;
  c2c_notes: string | null;
  comparison_status: string | null;
  currency: string | null;
  unit: string | null;
  c2c_estimated_columns?: string[];
};

export type ContractToCashResult = {
  scenario_kind?: string;
  rows: ContractToCashRow[];
  detail_rows?: Record<string, unknown>[];
  excluded_detail_rows?: Record<string, unknown>[];
  diagnostics?: { severity?: string; code?: string; message?: string }[];
  unmatched_amount?: string;
  rule_sources?: Record<string, string>;
  period?: { start: string; end: string };
  as_of?: string;
  unit?: string;
  map_version_id?: string;
};

const PAGE_SIZE = 100;

export function isContractToCashRun(run: AnalysisRun): boolean {
  const result = run.result as (ContractToCashResult & { columns?: unknown }) | undefined;
  return run.engine === 'finance' && result?.scenario_kind === 'contract_to_cash' && Array.isArray(result.rows);
}

const pct = (rate: string | null | undefined) => (rate == null ? '—' : `${decimalToFixed(rate, 2, 100)}%`);
const money = (value: string | null | undefined) => (value == null ? '—' : formatAmount(value));

const RULE_LABELS: Record<string, string> = {
  proration: '有效月数折算',
  vacancy: '空置口径',
  tax_rate: '税率',
  fee_ratio: '酬金比例',
  tolerance: '差异容差',
};
const SOURCE_LABELS: Record<string, string> = {
  manager: '经理确认',
  default: '默认口径',
  assistant: '助手填写（待确认）',
};

const STAGE_META: {
  key: string;
  title: string;
  rate: (row: ContractToCashRow) => string | null;
  lines: (row: ContractToCashRow, unit: string) => [string, string][];
}[] = [
  {
    key: 'accrued_to_billed',
    title: '合同应计 → 账单',
    rate: (r) => r.c2c_billing_coverage_rate,
    lines: (r, unit) => [
      [`合同应计费（${unit}）`, money(r.c2c_accrued_amount)],
      [`已开账单（${unit}）`, money(r.c2c_billed_gross_amount ?? r.c2c_billed_net_amount)],
      ['应计未开 · 差异待核', money(r.c2c_under_billed_amount)],
      ['超开 · 差异待核', money(r.c2c_over_billed_amount)],
    ],
  },
  {
    key: 'billed_to_collected',
    title: '账单 → 已收',
    rate: (r) => r.c2c_bill_collection_rate,
    lines: (r, unit) => [
      [`账单净额（${unit}）`, money(r.c2c_billed_net_amount)],
      [`已收（${unit}）`, money(r.c2c_collected_amount)],
      ['本期账单未收', money(r.c2c_bill_uncollected_amount)],
    ],
  },
  {
    key: 'billed_to_income',
    title: '账单 → 确认收入',
    rate: () => null,
    lines: (r, unit) => [
      [`账单不含税（${unit}）`, money(r.c2c_billed_ex_tax_amount)],
      [`确认收入（${unit}）`, money(r.c2c_recognized_income_amount)],
      ['收入差异待核', money(r.c2c_income_gap_amount)],
    ],
  },
  {
    key: 'income_to_budget',
    title: '收入 → 预算',
    rate: (r) => r.c2c_budget_completion_rate,
    lines: (r, unit) => [
      [`确认收入（${unit}）`, money(r.c2c_recognized_income_amount)],
      [`预算（${unit}）`, money(r.c2c_budget_amount)],
      ['预算差异', money(r.c2c_budget_gap_amount)],
    ],
  },
];

const DEFAULT_COLUMNS: { key: keyof ContractToCashRow; label: string; numeric?: boolean; rate?: boolean; secondary?: boolean }[] = [
  { key: 'project', label: '项目' },
  { key: 'city', label: '城市公司' },
  { key: 'c2c_accrued_amount', label: '合同应计费', numeric: true },
  { key: 'c2c_billed_gross_amount', label: '已开账单', numeric: true },
  { key: 'c2c_under_billed_amount', label: '应计未开（待核）', numeric: true },
  { key: 'c2c_over_billed_amount', label: '超开（待核）', numeric: true, secondary: true },
  { key: 'c2c_collected_amount', label: '已收', numeric: true },
  { key: 'c2c_bill_collection_rate', label: '收缴率', numeric: true, rate: true },
  { key: 'c2c_recognized_income_amount', label: '确认收入', numeric: true },
  { key: 'c2c_notes', label: '缺项与说明', secondary: true },
];

const NON_ZERO = /[1-9]/;
function hasScreeningGap(row: ContractToCashRow): boolean {
  return [row.c2c_under_billed_amount, row.c2c_over_billed_amount, row.c2c_income_gap_amount]
    .some((value) => Boolean(value && NON_ZERO.test(value)))
    || Boolean(row.c2c_notes?.trim());
}

/** Clamped visual bar width only; the displayed rate always comes straight from decimalToFixed. */
function rateBarPercent(rate: string | null | undefined): number | null {
  if (!rate) return null;
  const parsed = Number.parseFloat(rate);
  if (!Number.isFinite(parsed)) return null;
  return Math.max(0, Math.min(100, parsed * 100));
}

const EXTRA_COLUMNS: { key: keyof ContractToCashRow; label: string; numeric?: boolean; rate?: boolean }[] = [
  { key: 'c2c_accrued_full_amount', label: '满收应计费', numeric: true },
  { key: 'c2c_vacancy_adjustment_amount', label: '空置调整', numeric: true },
  { key: 'c2c_relief_amount', label: '减免', numeric: true },
  { key: 'c2c_billed_net_amount', label: '账单净额', numeric: true },
  { key: 'c2c_billing_gap_net_amount', label: '开账净差', numeric: true },
  { key: 'c2c_billing_coverage_rate', label: '开账率', numeric: true, rate: true },
  { key: 'c2c_bill_uncollected_amount', label: '本期账单未收', numeric: true },
  { key: 'c2c_billed_ex_tax_amount', label: '账单不含税', numeric: true },
  { key: 'c2c_income_gap_amount', label: '收入差异', numeric: true },
  { key: 'c2c_expected_commission_amount', label: '预期酬金', numeric: true },
  { key: 'c2c_budget_amount', label: '预算', numeric: true },
  { key: 'c2c_budget_gap_amount', label: '预算差异', numeric: true },
  { key: 'c2c_budget_completion_rate', label: '预算完成率', numeric: true, rate: true },
  { key: 'c2c_fee_mode', label: '计费方式' },
  { key: 'c2c_contract_count', label: '合同数', numeric: true },
];

export function ContractToCashView({ run, actions, technical }: {
  run: AnalysisRun;
  actions: ReactNode;
  technical: TechnicalRow[];
}) {
  const result = run.result as unknown as ContractToCashResult;
  const [page, setPage] = useState(0);
  const [fullColumns, setFullColumns] = useState(false);
  const [query, setQuery] = useState('');
  const [cityFilter, setCityFilter] = useState('');
  const [gapFilter, setGapFilter] = useState<'all' | 'gap'>('all');
  const [selected, select] = useState<ContractToCashRow | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  const unit = result.unit || '元';
  const rows = result.rows ?? [];
  // Project names and even customer-provided IDs may repeat. Only the result row identifies this selection.
  const positions = useMemo(() => new Map(rows.map((row,index)=>[row,index])), [rows]);
  const projectRows = useMemo(() => rows.filter((r) => r.row_type === 'project'), [rows]);
  const chainGapRows = useMemo(() => rows.filter((r) => r.row_type === 'chain_gap'), [rows]);
  const cityRows = useMemo(() => rows.filter((r) => r.row_type === 'city'), [rows]);
  const cities = useMemo(
    () => Array.from(new Set(projectRows.map((row) => row.city).filter((value): value is string => Boolean(value)))).sort(),
    [projectRows],
  );
  const filteredProjects = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return projectRows.filter((row) => {
      if (cityFilter && row.city !== cityFilter) return false;
      if (gapFilter === 'gap' && !hasScreeningGap(row)) return false;
      if (!needle) return true;
      return `${row.project ?? ''} ${row.city ?? ''} ${row.project_id ?? ''}`.toLowerCase().includes(needle);
    });
  }, [projectRows, cityFilter, gapFilter, query]);
  const stageByKey = useMemo(() => {
    const map = new Map<string, ContractToCashRow>();
    for (const row of rows) {
      if (row.row_type === 'stage_total' && row.c2c_stage) map.set(row.c2c_stage, row);
    }
    return map;
  }, [rows]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable)) return;
      if (!searchRef.current) return;
      event.preventDefault();
      searchRef.current.focus();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const totalPages = Math.max(1, Math.ceil(filteredProjects.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages - 1);
  const pageRows = filteredProjects.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE);
  const columns: { key: keyof ContractToCashRow; label: string; numeric?: boolean; rate?: boolean; secondary?: boolean }[] = fullColumns
    ? [...DEFAULT_COLUMNS.slice(0, -1), ...EXTRA_COLUMNS, DEFAULT_COLUMNS[DEFAULT_COLUMNS.length - 1]]
    : DEFAULT_COLUMNS;
  const unmatched = result.unmatched_amount && result.unmatched_amount !== '0' ? result.unmatched_amount : null;
  const totalProjects = projectRows.length + chainGapRows.length;
  const details = result.detail_rows ?? [];
  const excluded = result.excluded_detail_rows ?? [];
  const diagnostics = result.diagnostics ?? [];
  const ruleSources = result.rule_sources ?? {};
  const inspectedIndex = selected ? filteredProjects.indexOf(selected) : -1;
  const inspected = inspectedIndex >= 0 ? filteredProjects[inspectedIndex] : null;
  const inspectedContracts = useMemo(() => {
    if (!inspected) return [];
    const name = inspected.project?.trim();
    const id = inspected.project_id?.trim();
    const uniqueName = name && !projectRows.some(row=>row!==inspected && row.project?.trim()===name);
    const uniqueId = id && !projectRows.some(row=>row!==inspected && row.project_id?.trim()===id);
    return details.filter((item) => {
      const key = String(item.project_key ?? '').trim();
      const itemId = String(item.project_id ?? '').trim();
      if (itemId) return uniqueId && itemId===id;
      return (uniqueId && key===id) || (uniqueName && key===name);
    });
  }, [inspected, details, projectRows]);
  const filtering = Boolean(query.trim() || cityFilter || gapFilter !== 'all');

  return <div className="analysis-c2c-view">
    <div className="analysis-c2c-banner" role="region" aria-label="覆盖与未匹配金额">
      <p className="analysis-note">
        期间 {result.period ? `${result.period.start} 至 ${result.period.end}` : '—'}
        {result.as_of ? ` · 统计日 ${result.as_of}` : ''}
        {` · 共 ${totalProjects} 个项目（其中 ${chainGapRows.length} 个合同链断档）`}
        {` · 单位：${unit}`}
        {' · 差异待核（筛查差异，不代表漏收或多收）'}
      </p>
      {unmatched ? <p className="analysis-step-flag" role="alert">
        <RiAlertLine size={14} aria-hidden />
        <b>未匹配金额</b>
        未对应到标准项目的金额合计 <Figure text={formatAmount(unmatched)} /> {unit}，不在任何项目行和合计里；请先在上方项目对照表补齐对应关系。
      </p> : <p className="analysis-note">未匹配金额：0 {unit}</p>}
    </div>

    <div className="analysis-kpi-grid" aria-label="合同到收款四环节合计">
      {STAGE_META.map((stage) => {
        const row = stageByKey.get(stage.key);
        const rate = row ? stage.rate(row) : null;
        return <article key={stage.key} className="analysis-kpi-card">
          <span className="analysis-kpi-title">{stage.title}</span>
          <strong aria-label={stage.title}>
            <Figure text={row ? (rate != null ? pct(rate) : money(row.c2c_income_gap_amount)) : '—'} />
          </strong>
          {row ? <>
            <dl className="analysis-kpi-list">
              {stage.lines(row, unit).map(([label, value]) => (
                <div key={label}><dt>{label}</dt><dd><Figure text={value} /></dd></div>
              ))}
            </dl>
            <span className="analysis-kpi-source">
              已覆盖 {row.c2c_covered_projects ?? 0}/{row.c2c_total_projects ?? totalProjects} 个项目
              {row.comparison_status === 'partial' ? ' · 部分覆盖' : ''}
            </span>
          </> : <span className="analysis-kpi-source">本期该环节两边数据未齐，未比较</span>}
        </article>;
      })}
    </div>

    <section className="analysis-c2c-table-section" aria-label="按项目明细">
      <div className="analysis-section-heading">
        <h4>
          {filtering
            ? `按项目对比（筛出 ${filteredProjects.length} / ${projectRows.length} 个项目，单位：${unit}）`
            : `按项目对比（${projectRows.length} 个项目，单位：${unit}）`}
        </h4>
        <Button variant="outline" size="sm" type="button" onClick={() => setFullColumns((v) => !v)}>
          {fullColumns ? '收起为常用 10 列' : '完整明细'}
        </Button>
      </div>
      {projectRows.length > 0 ? <div className="analysis-c2c-toolbar" role="group" aria-label="筛选项目明细">
        <label className="analysis-c2c-search-field">
          <RiSearchLine size={14} aria-hidden />
          <Input
            ref={searchRef}
            type="search"
            aria-label="搜索项目或城市公司"
            placeholder="搜索项目或城市（按 / 聚焦）"
            value={query}
            onChange={(event) => { setQuery(event.target.value); setPage(0); }}
          />
        </label>
        {cities.length > 1 ? (
          <NativeSelect
            aria-label="按城市公司筛选"
            value={cityFilter}
            onChange={(event) => { setCityFilter(event.target.value); setPage(0); }}
          >
            <option value="">全部城市公司</option>
            {cities.map((city) => <option key={city} value={city}>{city}</option>)}
          </NativeSelect>
        ) : null}
        <SegmentedControl
          aria-label="按差异状态筛选"
          selectedKeys={[gapFilter]}
          onSelectionChange={(keys) => {
            const first = keys.values().next().value;
            if (first === 'all' || first === 'gap') { setGapFilter(first); setPage(0); }
          }}
        >
          <SegmentedControlItem id="all">全部</SegmentedControlItem>
          <SegmentedControlItem id="gap">差异待核</SegmentedControlItem>
        </SegmentedControl>
        {filtering ? (
          <Button variant="ghost" size="sm" type="button" onClick={() => { setQuery(''); setCityFilter(''); setGapFilter('all'); setPage(0); }}>清除筛选</Button>
        ) : null}
      </div> : null}
      {pageRows.length ? <div className="fnd-table-scroll fnd-scroll-fade">
        <table className={`analysis-table${fullColumns ? '' : ' analysis-c2c-table--compact'}`}>
          <thead>
            <tr>{columns.map((col) => <th key={col.key} className={[col.numeric ? 'num' : '', !fullColumns && col.secondary ? 'analysis-c2c-col--secondary' : ''].filter(Boolean).join(' ') || undefined}>{col.label}</th>)}</tr>
          </thead>
          <tbody>
            {pageRows.map((row) => {
              return <tr key={positions.get(row)} className="fnd-table__open" data-selected={inspected === row || undefined}>
                {columns.map((col) => {
                  const raw = row[col.key];
                  const estimated = Boolean(row.c2c_estimated_columns?.includes(col.key));
                  const text = col.rate ? pct(raw as string | null)
                    : col.numeric && typeof raw === 'string' ? money(raw)
                    : raw == null || raw === '' ? '—' : String(raw);
                  const cls = [col.numeric ? 'num' : '', !fullColumns && col.secondary ? 'analysis-c2c-col--secondary' : ''].filter(Boolean).join(' ') || undefined;
                  return <td key={col.key} className={cls} title={estimated ? '依赖未确认口径，计为估算' : undefined}>
                    {col.key === 'project' ? (
                      <button type="button" className="fnd-linkish" onClick={() => select(row)}>{text}</button>
                    ) : col.numeric ? <Figure text={text} /> : text}
                    {estimated ? <span className="analysis-c2c-est">估</span> : null}
                  </td>;
                })}
              </tr>;
            })}
          </tbody>
        </table>
      </div> : <p className="analysis-note">{filtering ? '没有符合筛选条件的项目。' : '没有进入主合计的项目行。'}</p>}
      {totalPages > 1 ? <div className="analysis-c2c-pager">
        <Button variant="outline" size="sm" type="button" disabled={currentPage === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>上一页</Button>
        <span className="analysis-note">第 {currentPage + 1} / {totalPages} 页（每页 {PAGE_SIZE} 行）</span>
        <Button variant="outline" size="sm" type="button" disabled={currentPage >= totalPages - 1} onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}>下一页</Button>
      </div> : null}
    </section>

    <Drawer
      isOpen={Boolean(inspected)}
      onOpenChange={(open) => { if (!open) select(null); }}
      placement="end"
      size="lg"
      aria-label="项目合同到收款详情"
    >
      {inspected ? <>
        <DrawerHeader
          title={inspected.project ?? '未命名项目'}
          description={[inspected.city, inspected.c2c_fee_mode, inspected.c2c_contract_count != null ? `${inspected.c2c_contract_count} 份合同` : null].filter(Boolean).join(' · ') || undefined}
        />
        <DrawerBody className="analysis-c2c-drawer">
          <p className="analysis-note">单位：{unit} · 差异仅作核查提示，不代表漏收或多收。</p>
          <dl className="analysis-c2c-drawer__pairs">
            <div><dt>合同应计费</dt><dd><Figure text={money(inspected.c2c_accrued_amount)} /></dd></div>
            <div><dt>已开账单</dt><dd><Figure text={money(inspected.c2c_billed_gross_amount ?? inspected.c2c_billed_net_amount)} /></dd></div>
            <div><dt>应计未开（待核）</dt><dd><Figure text={money(inspected.c2c_under_billed_amount)} /></dd></div>
            <div><dt>超开（待核）</dt><dd><Figure text={money(inspected.c2c_over_billed_amount)} /></dd></div>
            <div><dt>账单净额</dt><dd><Figure text={money(inspected.c2c_billed_net_amount)} /></dd></div>
            <div><dt>已收</dt><dd><Figure text={money(inspected.c2c_collected_amount)} /></dd></div>
            <div><dt>本期账单未收</dt><dd><Figure text={money(inspected.c2c_bill_uncollected_amount)} /></dd></div>
            <div><dt>收缴率</dt><dd><Figure text={pct(inspected.c2c_bill_collection_rate)} /></dd></div>
            <div><dt>账单不含税</dt><dd><Figure text={money(inspected.c2c_billed_ex_tax_amount)} /></dd></div>
            <div><dt>确认收入</dt><dd><Figure text={money(inspected.c2c_recognized_income_amount)} /></dd></div>
            <div><dt>收入差异待核</dt><dd><Figure text={money(inspected.c2c_income_gap_amount)} /></dd></div>
            <div><dt>预算</dt><dd><Figure text={money(inspected.c2c_budget_amount)} /></dd></div>
            <div><dt>预算完成率</dt><dd><Figure text={pct(inspected.c2c_budget_completion_rate)} /></dd></div>
          </dl>
          {inspected.c2c_notes ? <p className="analysis-note">缺项与说明：{inspected.c2c_notes}</p> : null}
          {inspected.c2c_estimated_columns?.length ? (
            <p className="analysis-note">含估算项（依赖未确认口径）：{inspected.c2c_estimated_columns.length} 项。</p>
          ) : null}
          {inspectedContracts.length > 0 ? <section className="analysis-c2c-drawer__contracts" aria-label="关联份数合同">
            <h4>关联合同（{inspectedContracts.length} 份）</h4>
            <div className="fnd-table-scroll fnd-scroll-fade">
              <table className="analysis-table">
                <thead><tr><th>合同编号</th><th>起止日期</th><th className="num">有效月数</th><th className="num">应计费</th></tr></thead>
                <tbody>
                  {inspectedContracts.slice(0, 20).map((item, idx) => <tr key={`${String(item.contract_id ?? idx)}:${idx}`}>
                    <td>{String(item.contract_id ?? '—')}</td>
                    <td>{`${String(item.start ?? '—')} ~ ${String(item.end ?? '—')}`}</td>
                    <td className="num">{item.effective_months != null ? <Figure text={decimalToFixed(String(item.effective_months), 2, 1)} /> : '—'}</td>
                    <td className="num">{item.accrued_amount != null ? <Figure text={formatAmount(String(item.accrued_amount))} /> : '—'}</td>
                  </tr>)}
                </tbody>
              </table>
            </div>
          </section> : null}
        </DrawerBody>
        <DrawerFooter className="analysis-c2c-drawer__footer">
          <span className="analysis-note">{`${inspectedIndex + 1} / ${filteredProjects.length}`}</span>
          <div className="analysis-actions">
            <RunAsk run={run} row={positions.get(inspected)} topic="contract" variant="outline" size="sm" onOpen={()=>select(null)}>核对这个项目</RunAsk>
            <Button
              variant="outline"
              size="sm"
              type="button"
              disabled={inspectedIndex <= 0}
              onClick={() => {
                if (inspectedIndex > 0) select(filteredProjects[inspectedIndex - 1]);
              }}
            >
              <RiArrowUpSLine size={14} aria-hidden />上一项
            </Button>
            <Button
              variant="outline"
              size="sm"
              type="button"
              disabled={inspectedIndex < 0 || inspectedIndex >= filteredProjects.length - 1}
              onClick={() => {
                if (inspectedIndex >= 0 && inspectedIndex < filteredProjects.length - 1) {
                  select(filteredProjects[inspectedIndex + 1]);
                }
              }}
            >
              <RiArrowDownSLine size={14} aria-hidden />下一项
            </Button>
          </div>
        </DrawerFooter>
      </> : null}
    </Drawer>

    {cityRows.length ? <section className="analysis-c2c-table-section" aria-label="城市公司预算对比">
      <h4>城市公司预算对比（{cityRows.length} 个城市公司，单位：{unit}）</h4>
      <div className="fnd-table-scroll fnd-scroll-fade">
        <table className="analysis-table">
          <thead>
            <tr><th>城市公司</th><th className="num">确认收入</th><th className="num">预算</th><th className="num">完成率</th><th className="num">时间进度</th><th className="num">覆盖项目数</th><th>说明</th></tr>
          </thead>
          <tbody>
            {cityRows.map((row) => {
              const fill = rateBarPercent(row.c2c_budget_completion_rate);
              const pace = rateBarPercent(row.c2c_time_progress_rate);
              const behind = fill != null && pace != null && fill < pace;
              return <tr key={row.project_id ?? row.city ?? ''}>
                <td>{row.city ?? '—'}</td>
                <td className="num"><Figure text={money(row.c2c_recognized_income_amount)} /></td>
                <td className="num"><Figure text={money(row.c2c_budget_amount)} /></td>
                <td className="num">
                  <div className="analysis-c2c-progress">
                    <Figure text={pct(row.c2c_budget_completion_rate)} />
                    {fill != null ? (
                      <span className="analysis-c2c-progress__track" aria-hidden>
                        <span className={`analysis-c2c-progress__fill${behind ? ' analysis-c2c-progress__fill--behind' : ''}`} style={{ width: `${fill}%` }} />
                        {pace != null ? <span className="analysis-c2c-progress__pace" style={{ left: `${pace}%` }} /> : null}
                      </span>
                    ) : null}
                  </div>
                </td>
                <td className="num"><Figure text={pct(row.c2c_time_progress_rate)} /></td>
                <td className="num">{row.c2c_covered_projects ?? 0}</td>
                <td>{row.c2c_notes ?? '—'}</td>
              </tr>;
            })}
          </tbody>
        </table>
      </div>
    </section> : null}

    {chainGapRows.length ? <details className="analysis-details">
      <DisclosureSummary>合同链断档组（{chainGapRows.length} 个项目，不计入「应计→账单」主合计）</DisclosureSummary>
      <div className="fnd-table-scroll fnd-scroll-fade">
        <table className="analysis-table">
          <thead>
            <tr><th>项目</th><th>城市公司</th><th className="num">合同应计费</th><th className="num">已开账单</th><th>说明</th></tr>
          </thead>
          <tbody>
            {chainGapRows.slice(0, PAGE_SIZE).map((row) => <tr key={row.project_id ?? row.project ?? ''}>
              <td>{row.project ?? '—'}</td>
              <td>{row.city ?? '—'}</td>
              <td className="num"><Figure text={money(row.c2c_accrued_amount)} /></td>
              <td className="num"><Figure text={money(row.c2c_billed_gross_amount ?? row.c2c_billed_net_amount)} /></td>
              <td>{row.c2c_notes ?? '—'}</td>
            </tr>)}
          </tbody>
        </table>
        {chainGapRows.length > PAGE_SIZE ? <p className="analysis-note">仅显示前 {PAGE_SIZE} 个，共 {chainGapRows.length} 个。</p> : null}
      </div>
    </details> : null}

    {details.length ? <details className="analysis-details">
      <DisclosureSummary>合同级计算明细（{details.length} 份合同）</DisclosureSummary>
      <div className="fnd-table-scroll fnd-scroll-fade">
        <table className="analysis-table">
          <thead>
            <tr><th>合同编号</th><th>项目</th><th>起止日期</th><th className="num">面积</th><th className="num">单价</th><th className="num">有效月数</th><th className="num">应计费（{unit}）</th><th>提示</th></tr>
          </thead>
          <tbody>
            {details.slice(0, PAGE_SIZE).map((d, i) => <tr key={`${String(d.contract_id ?? i)}:${i}`}>
              <td>{String(d.contract_id ?? '—')}</td>
              <td>{String(d.project_key ?? '—')}</td>
              <td>{`${String(d.start ?? '—')} ~ ${String(d.end ?? '—')}`}</td>
              <td className="num">{d.area != null ? <Figure text={formatAmount(String(d.area))} /> : '—'}</td>
              <td className="num">{d.price != null ? <Figure text={String(d.price)} /> : '—'}</td>
              <td className="num">{d.effective_months != null ? <Figure text={decimalToFixed(String(d.effective_months), 2, 1)} /> : '—'}</td>
              <td className="num">{d.accrued_amount != null ? <Figure text={formatAmount(String(d.accrued_amount))} /> : '—'}</td>
              <td>{Array.isArray(d.flags) && d.flags.length ? d.flags.join('；') : '—'}</td>
            </tr>)}
          </tbody>
        </table>
        {details.length > PAGE_SIZE ? <p className="analysis-note">仅显示前 {PAGE_SIZE} 份，共 {details.length} 份。</p> : null}
      </div>
    </details> : null}

    {excluded.length ? <details className="analysis-details">
      <DisclosureSummary>未纳入合同与未匹配来源（{excluded.length} 项）</DisclosureSummary>
      <div className="fnd-table-scroll fnd-scroll-fade">
        <table className="analysis-table">
          <thead>
            <tr><th>来源 / 合同</th><th>来源 key</th><th className="num">金额（{unit}）</th><th>原因</th></tr>
          </thead>
          <tbody>
            {excluded.slice(0, PAGE_SIZE).map((item, i) => <tr key={i}>
              <td>{String(item.contract_id ?? item.source ?? '—')}</td>
              <td>{String(item.source_key ?? item.project_key ?? '—')}</td>
              <td className="num">{item.amount != null ? <Figure text={formatAmount(String(item.amount))} /> : '—'}</td>
              <td>{String(item.reason ?? '—')}</td>
            </tr>)}
          </tbody>
        </table>
        {excluded.length > PAGE_SIZE ? <p className="analysis-note">仅显示前 {PAGE_SIZE} 项，共 {excluded.length} 项。</p> : null}
      </div>
    </details> : null}

    {actions}
    <TechnicalInfo rows={[
      ...technical,
      ...Object.entries(ruleSources).map(([k, v]): TechnicalRow => [RULE_LABELS[k] ?? k, SOURCE_LABELS[v] ?? v]),
    ]}>
      {diagnostics.length ? <>
        <h4>计算提示 · {diagnostics.length} 项</h4>
        {diagnostics.map((d, idx) => <p key={idx}>{d.message ?? d.code}</p>)}
      </> : null}
    </TechnicalInfo>
  </div>;
}
