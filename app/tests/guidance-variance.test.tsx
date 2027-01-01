// @vitest-environment jsdom
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { AnalysisRun } from '../src/bridge.js';
import type { Workspace } from '../src/web/api.js';
import { VarianceResults } from '../src/web/BusinessResults.js';
import { GuideContext, type GuideTarget } from '../src/web/guidance/contract.js';
import { varianceTargets } from '../src/web/guidance/variance.js';

afterEach(cleanup);

const python=resolve('../.venv/bin/python');
const result=JSON.parse(execFileSync(existsSync(python)?python:'python3',['-c',`
import json
from foundry.finance_variance import explain_variance
facts = {"rows":[
    dict(ledger="L1", organization="华东", project=project, period="2026-08", currency="CNY", unit="万元",
         scenario=scenario, management_account=account, amount=str(amount),
         source=dict(dataset_id=scenario,row_index=i,source_locator=dict(kind="xlsx",preview_available=True,excel_range=f"{scenario}!B{i+1}")))
    for project in ("北园","北园二期")
    for scenario, amounts in [("actual",[120,70,20]),("budget",[100,60,15])]
    for i,(account,amount) in enumerate(zip(["revenue","cost","expense"],amounts),start=1)]}
print(json.dumps(explain_variance(facts,{"dimensions":["project"]})))
`],{cwd:resolve('..'),encoding:'utf8'})) as NonNullable<AnalysisRun['result']>;

function workspace() {
  const run={task_id:'month',period_result_id:'v2',id:'new',analysis_id:'v',execution_status:'succeeded',
    result:structuredClone(result),bindings:{actual:'actual',budget:'budget'},output_hash:'hash2'};
  const state={datasets:[],analyses:[{id:'v',operation:'variance'}],runs:[
    {...run,id:'old',output_hash:'hash1'},run,{...run,id:'failed',execution_status:'failed'},
  ]};
  return {session:{user:{role:'analyst'}},task:{id:'month'},page:{id:'fin/variance',section:'fin'},
    period:{task_id:'month',period:'2026-08',currency:'CNY',id:'v2',version:2},periods:{windows:[]},
    state,ask:vi.fn(),openSource:vi.fn(),api:{financeCall:vi.fn()}} as unknown as Workspace & {state:NonNullable<Workspace['state']>};
}

function guided(w:Workspace,target:GuideTarget,reject=vi.fn(),id='guided') {
  return <GuideContext.Provider value={{start:vi.fn(),reject,step:{...target,id,params:target.params!}}}>
    <VarianceResults w={w}/>
  </GuideContext.Provider>;
}

it('uses the complete budget bridge with distinct project and metric candidates, without a top-five cutoff',async()=>{
  const w=workspace();
  const all=await varianceTargets(w,'预算差异');
  expect(all).toHaveLength(8);
  expect(new Set(all.map(t=>t.label)).size).toBe(8);
  const choices=await varianceTargets(w,'帮我核对本期费用预实差异');
  expect(choices.map(t=>t.params?.row)).toEqual(['2','6']);
  const qualified=await varianceTargets(w,'带我看华东北园二期费用预算偏差');
  expect(qualified).toHaveLength(1);
  const [selected]=qualified;
  expect(await varianceTargets(w,'最大预算差异')).toHaveLength(2);
  expect(selected).toMatchObject({kind:'variance',page:'fin/variance',
    params:{runId:'new',row:'6',column:'amount_change',periodResultId:'v2',outputHash:'hash2'}});
  await expect(varianceTargets(w,'南区费用预算偏差')).rejects.toThrow('没有匹配');
  await expect(varianceTargets(w,'北园二期租金预算偏差')).rejects.toThrow('没有匹配');
  expect(w.api.financeCall).not.toHaveBeenCalled();
});

it('marks only the selected row and opens a user-requested draft with the exact cell',async()=>{
  const w=workspace();
  const [target]=await varianceTargets(w,'北园二期成本预实差异对利润的影响');
  const view=render(guided(w,target));
  const tr=view.container.querySelector('[data-guide-target="guided"]')!;
  expect(tr.tagName).toBe('TR');
  expect(tr.textContent).toContain('北园二期');
  expect(tr.textContent).toContain('营业成本');
  expect((screen.getByLabelText('核对金额') as HTMLSelectElement).value).toBe('profit_impact');
  expect(w.ask).not.toHaveBeenCalled();
  expect(w.api.financeCall).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'准备核对草稿'}));
  expect(w.ask).toHaveBeenCalledWith(expect.any(String),undefined,
    {context:{scene:'variance',refs:[{kind:'run',runId:'new',row:5,column:'profit_impact'}]}});
  fireEvent.change(screen.getByLabelText('差异行'),{target:{value:'new:1:hash2'}});
  expect(view.container.querySelector('[data-guide-target]')).toBeNull();
});

it('links the two input cells separately, loads details only on demand and rejects a mismatched response',async()=>{
  const w=workspace();
  const [target]=await varianceTargets(w,'查看北园二期成本预实差异来源');
  expect(target.kind).toBe('source');
  const view=render(guided(w,target));
  const source=screen.getByRole('region',{name:'差异来源'});
  expect(source.getAttribute('data-guide-target')).toBe('guided');
  expect(view.container.querySelectorAll('[data-guide-target]')).toHaveLength(1);
  expect(w.api.financeCall).not.toHaveBeenCalled();
  expect(w.openSource).not.toHaveBeenCalled();
  for (const [column,label,sheet] of [['actual','实际','actual'],['baseline','预算','budget']]) {
    fireEvent.click(within(source).getByRole('button',{name:`查看${label}原格 ${sheet}!B3`}));
    expect(w.openSource).toHaveBeenLastCalledWith({run_id:'new',row:5,column});
  }
  vi.mocked(w.api.financeCall!).mockResolvedValueOnce({ok:true,value:{run_id:'other',row:5,column:'amount_change',offset:0}});
  fireEvent.click(within(source).getByRole('button',{name:'查看来源行'}));
  expect(w.api.financeCall).toHaveBeenCalledWith('month','drilldown-fact',
    {run_id:'new',row:5,column:'amount_change',offset:0,limit:20});
  expect((await screen.findByRole('alert')).textContent).toContain('不符');
  expect(w.ask).not.toHaveBeenCalled();
});

it('rejects stale runs, periods, columns and lost evidence without leaving a marker',async()=>{
  const w=workspace();
  const [target]=await varianceTargets(w,'查看北园预实差异成本预算数来源');
  expect(target.params?.column).toBe('baseline');
  const reject=vi.fn();
  const view=render(guided(w,target,reject));
  expect(view.container.querySelector('[data-guide-target]')).not.toBeNull();
  for (const [key,value] of Object.entries({runId:'old',periodResultId:'v1',outputHash:'hash1',column:'ratio',row:'01'})) {
    reject.mockClear();
    view.rerender(guided(w,{...target,params:{...target.params,[key]:value}},reject));
    expect(reject).toHaveBeenCalledWith('guided',expect.stringContaining('变化'));
    expect(view.container.querySelector('[data-guide-target]')).toBeNull();
  }
  w.state.runs[1].result!.rows[1].evidence={baseline:[]};
  view.rerender(guided({...w,state:{...w.state}},target,reject,'lost'));
  expect(reject).toHaveBeenCalledWith('lost',expect.stringContaining('变化'));
  expect(view.container.querySelector('[data-guide-target]')).toBeNull();
  await expect(varianceTargets(w,'北园成本预实差异预算数来源')).rejects.toThrow('缺少');
});

it('keeps cross-period, forecast and unbound evidence out of the requested selection',async()=>{
  const w=workspace();
  const [revenue,cost,expense]=w.state.runs[1].result!.rows;
  revenue.actual_scope={period:'2026-07'};
  cost.actual_scenario='forecast';
  expense.source_rows=[{dataset_id:'foreign',row_index:1}];
  await expect(varianceTargets(w,'北园收入预算偏差')).rejects.toThrow('没有匹配');
  await expect(varianceTargets(w,'北园成本预算差异')).rejects.toThrow('没有匹配');
  await expect(varianceTargets(w,'北园费用预算差异来源')).rejects.toThrow('缺少');
});

it('excludes restricted, historical, superseded, failed and non-budget comparisons',async()=>{
  const w=workspace();
  for (const role of ['admin','viewer'] as const)
    await expect(varianceTargets({...w,session:{...w.session,user:{role,id:'a'}}},'预算差异')).rejects.toThrow('权限');
  await expect(varianceTargets({...w,readOnly:true},'预算差异')).rejects.toThrow('当前版本');
  await expect(varianceTargets({...w,state:{...w.state,superseded_datasets:['budget']}},'预算差异')).rejects.toThrow('没有可核对');
  for (const stamp of [{task_id:'foreign'},{period_result_id:'older'},{basis_outdated:true},{output_hash:''}]) {
    const state={...w.state,runs:[{...w.state.runs[1],...stamp}]};
    await expect(varianceTargets({...w,state},'预算差异')).rejects.toThrow('没有可核对');
  }
  for (const row of w.state.runs[1].result!.rows) row.baseline_scenario='prior';
  await expect(varianceTargets(w,'预算差异')).rejects.toThrow('没有可核对');
  render(<VarianceResults w={w}/>);
  expect(screen.getByText(/本期没有可核对/).textContent).toContain('利润为什么没达预算');
  expect(w.ask).not.toHaveBeenCalled();
});
