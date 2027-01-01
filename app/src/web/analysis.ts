import type { AnalysisRevision, AnalysisRun, AnalysisState } from '../bridge.js';
import type { PeriodProgress } from './api.js';
import type { DashboardCard } from '../views/analysis/dashboardModel.js';
import type { PageId } from './menu.js';

export const operationKinds = new Set(['receivables_aging','cash_13_weeks','driver_model','collection_health','contract_to_cash',
  'collection_rate','sensitivity','goal_seek','what_if','linked_statements','prepayment_health','collection_forecast','three_statement','advance_health','collection_variance','industry_stress','collection_resources','owner_aging','related_aging']);

export const linkedTemplate = 'linked_three_statement_management_v1';
export function kindOf(a?: AnalysisRevision, run?: AnalysisRun) {
  const result = run?.result as Record<string, unknown> | undefined;
  const metric = a?.finance_spec?.metric as {kind?: string} | undefined;
  // Saved scenario revisions carry a scenario_id only. Older finance results
  // identify their calculation by its output shape instead of scenario_kind.
  if (result?.template_id === linkedTemplate || a?.finance_spec?.template_id === linkedTemplate) return 'linked_statements';
  if (result?.driver_model) return 'driver_model';
  if (result?.expected_entries) return 'transaction_review';
  if (a?.operation === 'scenario' || result?.scenario_id) {
    const row = run?.result?.rows?.[0];
    if (row?.week_start && row.week_end && row.closing_cash != null) return 'cash_13_weeks';
    if (result?.detail_rows && (row?.bucket != null || result.excluded_detail_rows)) return 'receivables_aging';
  }
  if (result?.method === 'revenue_minus_cost_minus_expense') return 'variance';
  if (['volume_mix_price','quantity_then_price','base_weights_with_interaction','price_then_quantity'].includes(String(result?.method))) return 'price_quantity';
  return String(result?.scenario_kind ?? a?.finance_spec?.kind ?? result?.metric_kind ?? metric?.kind ?? result?.metric_id ?? a?.topic ?? a?.operation ?? '');
}
export function themeOf(a?: AnalysisRevision, run?: AnalysisRun) {
  const kind = kindOf(a,run);
  if (kind === 'transaction_review') return 'close';
  if (operationKinds.has(kind)) return 'operations';
  if (a?.operation === 'metric' || a?.operation === 'variance' || kind === 'provision_matrix') return 'finance';
  return ((a as {theme?:string})?.theme ?? (run as {theme?:string})?.theme) === 'operations' ? 'operations' : 'finance';
}
export const succeeded = (run: AnalysisRun) => ['succeeded','success'].includes(run.execution_status);

export function themeOrder(cards: DashboardCard[], runs: AnalysisRun[], analyses: AnalysisRevision[]) {
  const themes = new Map(analyses.map(a => [a.id, a]));
  const operational = new Set(runs.filter(r => themeOf(themes.get(r.analysis_id), r) === 'operations').map(r => r.id));
  return [cards.filter(c => !operational.has(c.run_id)), cards.filter(c => operational.has(c.run_id))] as const;
}

export function matchesPage(id: PageId, a?: AnalysisRevision, run?: AnalysisRun) {
  const kind = kindOf(a,run);
  const ops = themeOf(a,run) === 'operations';
  if (id.endsWith('/custom')) return (a?.engine ?? run?.engine) !== 'finance' && ops === id.startsWith('ops/');
  if (id === 'close/journal') return kind === 'transaction_review';
  if (id.startsWith('fin/') && (ops || kind === 'transaction_review')) return false;
  switch (id) {
    case 'fin/variance': case 'fin/waterfall': return kind === 'variance' || (a?.operation === 'variance' && kind !== 'price_quantity');
    case 'fin/volume': return kind === 'price_quantity' || kind === 'volume_mix_price';
    case 'fin/provision': return kind === 'provision_matrix';
    case 'fin/pnl': return kind === 'management_pnl' || kind === 'metric';
    case 'fin/statements': return /statement|comparison/.test(kind);
    case 'fin/ratios': return /ratio/.test(kind);
    case 'ops/cash': return kind === 'cash_13_weeks';
    case 'ops/aging': return kind === 'receivables_aging';
    case 'ops/drivers': return kind === 'driver_model' || kind === 'collection_forecast';
    case 'ops/statements': return kind === 'three_statement' || kind === 'linked_statements';
    case 'ops/scenarios': return kind === 'what_if';
    case 'ops/targets': return kind === 'goal_seek' || kind === 'sensitivity';
    case 'ops/collection': return kind === 'collection_rate';
    case 'ops/advance': return kind === 'prepayment_health' || kind === 'advance_health';
    case 'ops/gap': return kind === 'collection_variance';
    case 'ops/stress': return kind === 'industry_stress';
    case 'ops/resources': return kind === 'collection_resources';
    case 'ops/health': case 'ops/scale': case 'ops': return kind === 'collection_health';
    case 'ops/contracts': case 'ops/projects': return kind === 'contract_to_cash';
    case 'topics/:id/fin': return !ops && kind !== 'transaction_review';
    case 'topics/:id/ops': return ops;
    default: return false;
  }
}

export const targets: Record<string, PageId> = {
  scope: 'fin/scope', materials: 'data/details', datasets: 'data/details', source: 'data',
  structure: 'data/structure', close: 'close', controls: 'close/controls', exceptions: 'close/exceptions',
  results: 'fin/pnl', operations: 'ops/health', billing: 'ops/collection', methods: 'library', dashboard: 'reports',
  report: 'reports', drafts: 'reports/drafts', workbook: 'reports/export',
};
export function destination(run: AnalysisRun, state?: AnalysisState): PageId {
  const a = state?.analyses.find(a => a.id === run.analysis_id);
  const ids: PageId[] = ['fin/volume','fin/variance','fin/statements','fin/ratios','fin/pnl','ops/health','ops/contracts','ops/cash','ops/aging','ops/drivers','ops/statements','ops/targets','ops/scenarios','close/journal'];
  return ids.find(id => matchesPage(id,a,run)) || (themeOf(a,run) === 'operations' ? 'ops/custom' : 'fin/custom');
}

export function reconciliation(row?: PeriodProgress) {
  const controls = row?.blocks?.find(b => b.key === 'controls');
  const differences = row?.blocks?.find(b => b.key === 'exceptions');
  if (!controls || controls.state === 'not_started') return '未运行核对';
  const entries = differences?.items?.filter(i => i.attention || i.blocking) ?? [];
  const count = row?.reconciliation?.differences ?? entries.length;
  const decisions = row?.reconciliation?.decisions ?? entries.filter(i=>!i.blocking).length;
  if (count) return `核对有 ${count} 处差异` + (decisions ? `，已处置 ${decisions} 处` : '');
  return controls.state === 'done' ? '已运行核对' : '核对待处理';
}

export function progressFor(state: AnalysisState | undefined, cards: DashboardCard[], imported: boolean, confirmed: boolean, collection: boolean) {
  const done = state?.runs.filter(run => succeeded(run) && !('basis_outdated' in run && run.basis_outdated)) ?? [];
  const has = (id: PageId) => done.some(run => {
    const a = state?.analyses.find(a => a.id === run.analysis_id);
    return a && matchesPage(id,a,run);
  });
  return [
    { step: 'import', label: '导入', done: imported, to: 'data' },
    { step: 'finance', label: '财务分析', done: confirmed && has('fin/pnl') && has('fin/variance'), to: 'fin' },
    { step: 'operations', label: '经营分析', done: confirmed && (has('ops/health') || collection), to: 'ops' },
    { step: 'report', label: '汇报', done: cards.some(c => c.state === 'accepted') || !!state?.drafts.some(d => d.publication_status === 'published'), to: 'reports' },
  ] as const;
}

// Rank decimal strings without rounding values or subtracting across different units.
function decimal(value: unknown) {
  const raw = String(value ?? '').trim();
  if (!/^[+-]?\d+(\.\d+)?$/.test(raw)) return;
  const [whole, fraction = ''] = raw.replace(/^[+-]/,'').split('.');
  return [whole.replace(/^0+(?=\d)/,''), fraction.replace(/0+$/,'')];
}
// Runs arrive in ascending sequence order. A rerun replaces its own analysis,
// even when the new result is empty. Failed attempts never replace a good result.
export function budgetVariances(state?: AnalysisState, currency?: string) {
  if (!state) return [];
  const specs = new Map(state.analyses.filter(a => a.operation === 'variance').map(a => [a.id,a.finance_spec]));
  const latest = new Map<string,AnalysisRun>();
  for (const run of state.runs) {
    if (succeeded(run) && specs.has(run.analysis_id)) latest.set(run.analysis_id,run);
  }
  // Running the same saved calculation through the workbench may create a
  // second revision. Its output hash includes the method, comparison and sources.
  const outputs = new Map<string,AnalysisRun>();
  for (const run of state.runs) {
    if (run.output_hash && latest.get(run.analysis_id)===run) outputs.set(run.output_hash,run);
  }
  return [...latest.values()].flatMap(run => {
    if (run.output_hash && outputs.get(run.output_hash)!==run) return [];
    const spec = specs.get(run.analysis_id);
    const comparison = (run.result as {comparison?:Record<string,unknown>})?.comparison;
    return (run.result?.rows ?? []).flatMap((row,index) => {
      const baseline = row.baseline_scenario ?? comparison?.baseline_scenario ?? spec?.baseline_scenario;
      if (baseline && !/budget|预算/i.test(String(baseline)) && baseline !== run.finance_scope?.budget?.scenario) return [];
      if (currency && row.currency && row.currency !== currency) return [];
      const column = ['profit_impact','total_variance','variance','difference','contribution','delta','amount_change'].find(key => decimal(row[key]));
      const value = column && decimal(row[column]);
      if (!column || !value) return [];
      // Compare common monetary scales without converting money to a JS number.
      const places = ({'千元':3,'万元':4,'百万元':6,'亿元':8} as Record<string,number>)[String(row.unit)] ?? 0;
      if (places) {
        value[0] = (value[0] + value[1].padEnd(places,'0').slice(0,places)).replace(/^0+(?=\d)/,'');
        value[1] = value[1].slice(places);
      }
      return [{row,index,column,run,value}];
    });
  }).sort((a,b) => b.value[0].length - a.value[0].length || b.value[0].localeCompare(a.value[0]) || b.value[1].localeCompare(a.value[1]));
}

export function topVariances(state?: AnalysisState, currency?: string) {
  return budgetVariances(state,currency).slice(0,5);
}
