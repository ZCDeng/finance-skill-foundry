// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { DatasetSnapshot } from '../src/bridge.js';
import DataIssues from '../src/views/DataIssues.js';
import { ContractToCashPanel } from '../src/views/analysis/ContractToCashPanel.js';
import { FinanceWorkbench } from '../src/views/analysis/FinanceWorkbench.js';
import { editableScope, type AnalysisScope } from '../src/views/analysis/scope.js';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const dataset = (id: string, name: string, metadata = {}) =>
  ({ id, name, kind: 'table', metadata, schema: [], task_id: 'task', source_name: name }) as unknown as DatasetSnapshot;
const answer = (value: unknown) => ({ ok: true, value });

it.each([false, true])('binds the manager default unless manually overridden (manual=%s)', async manual => {
  const actual = dataset('actual', '月结');
  const budget = dataset('adjusted', '年中调整', { budget_version: '年中调整' });
  const original = dataset('original', '年初批复', { budget_version: '年初批复' });
  const scope = editableScope({ period: '2026-08', unit: '元', currency: 'CNY', organization: '集团', scenario: 'actual' });
  const model = { scope, conflicts: [], candidates: {}, save: async () => ({scope}) } as unknown as AnalysisScope;
  const financeCall = vi.fn(async (_task: string, command: string, body?: Record<string, unknown>) => {
    if (command === 'list-finance-context') return answer({ datasets: [actual, budget, original], contexts: [],
      account_maps: [], scenarios: [], metric_definitions: [], budget_selection: { budget: '年中调整', dataset_id: budget.id } });
    if (command === 'finance-context-save') return answer({ ...body, id: 'new' });
    return answer({id:'run'});
  });
  vi.stubGlobal('foundry', { financeCall });
  render(<FinanceWorkbench page="fin/variance" taskId="task" datasets={[budget, actual, original]} runs={[]} busy={false}
    scope={model} onRunning={vi.fn()} onOutcome={vi.fn()} onRefresh={vi.fn()} />);
  await screen.findByText(/新范围默认使用经理选定的「年中调整」/);
  if (manual) {
    fireEvent.click(screen.getByRole('button', {name:'预算资料（可选）'}));
    fireEvent.click(screen.getByRole('option', {name:/年初批复/}));
  }
  fireEvent.click(screen.getByRole('button', {name:'计算预算差异'}));
  await waitFor(() => expect(financeCall).toHaveBeenCalledWith('task', 'finance-context-save', expect.objectContaining({
    bindings: { actual: actual.id, budget: manual ? original.id : budget.id },
  })));
  const saved = financeCall.mock.calls.find(([, command]) => command === 'finance-context-save')?.[2];
  expect(saved?.selected_budget_id).toBe(manual ? undefined : budget.id);
  expect(financeCall).toHaveBeenCalledWith('task', 'explain-variance', expect.objectContaining({context_id:'new',baseline_scenario:'budget'}));
});

it('uses checked T3 columns and the source unit without treating reconciliation data as billings', async () => {
  const financeCall = vi.fn(async (_task: string, command: string) =>
    answer(command === 'master-map-state' ? null : { execution_status: 'succeeded', project_count: 1 }));
  vi.stubGlobal('foundry', {financeCall, billingCall: vi.fn(async () => answer([]))});
  const columns = {project:'项目', start:'合同起始日', end:'合同到期日', annual_amount:'年化合同额', annual_amount_unit:'元', fee_mode:'计费方式'};
  const datasets = [dataset('raw', '合同台账.xlsx'), dataset('checked', '已校验', {kind:'contract_ledger', contract_columns:columns, unit:'元'})];
  render(<ContractToCashPanel taskId="task" period="2026-08" datasets={datasets} onCalculated={vi.fn()} />);
  await screen.findByText(/已按 T3 合同台账匹配列/);
  fireEvent.click(screen.getByRole('button', {name:'开始计算合同到收款'}));
  await waitFor(() => expect(financeCall).toHaveBeenCalledWith('task', 'contract-to-cash-run', expect.objectContaining({
    contracts: { dataset_id:'checked', columns }, measures: {}, output_unit:'万元',
  })));
});

it('sends the selected comparison month to the issues API and filtered export', async () => {
  const issue = {id:'1',rule:'实际执行与月结不符',table:'实际执行',level:'提醒',impact:'预实差异',message:'按月结结果分析',
    rows:[6],amount:'3',count:1,unit:'元',change:'仍存在',previous_period:'2026-07', previous_count:2, previous_unit:'元',previous_amount:'9'};
  const request = vi.fn(async (url: string) => ({ok:true, json: async () =>
    url === '/api/session' ? {user:{role:'manager'},workspaceId:'w'} :
    url.endsWith('/import-templates') ? [] : {comparison_periods:['2026-07'],issues:[issue]},
  }));
  vi.stubGlobal('fetch', request);
  render(<DataIssues taskId="task"/>);
  fireEvent.change(await screen.findByLabelText('对比基准'), {target:{value:'2026-07'}});
  expect(await screen.findByText('9.00 元')).toBeTruthy();
  expect(request.mock.calls.some(([url]) => url.endsWith('/data-issues?compare_period=2026-07'))).toBe(true);
  fireEvent.change(screen.getByLabelText('级别'), {target:{value:'提醒'}});
  const exportURL = new URL((screen.getByText('导出 Excel') as HTMLAnchorElement).href);
  expect(exportURL.searchParams.get('compare_period')).toBe('2026-07');
  expect(exportURL.searchParams.get('level')).toBe('提醒');
});

it('summarizes unresolved dates and shows exact cell addresses even beyond the first page', async () => {
  const date = {rule:'无效日期',table:'月结分录',level:'影响结果',impact:'期间归属',message:'请回查原始凭证',
    rows:['B2','D60'],amount:null,count:2,unit:'元',change:'新出现'};
  const issues = [
    ...Array.from({length:45},(_,i)=>({...date,rule:'其他',id:String(i)})),
    {...date,id:'active'}, {...date,id:'resolved',change:'已消失'}, {...date,id:'accepted',reason:'已复核'},
  ];
  vi.stubGlobal('fetch',vi.fn(async (url:string)=>({ok:true,json:async()=>
    url==='/api/session'?{user:{role:'manager'},workspaceId:'w'}:url.endsWith('/import-templates')?[]:{issues}})));
  render(<DataIssues taskId="task"/>);
  fireEvent.click(await screen.findByRole('button',{name:'无效日期（2 处）'}));
  expect(screen.getByLabelText('问题处理').textContent).toContain('B2、D60');
  fireEvent.change(screen.getByLabelText('版本对比'),{target:{value:'已消失'}});
  expect(screen.queryByLabelText('待核查异常')).toBeNull();
});
