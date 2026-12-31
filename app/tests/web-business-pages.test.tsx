// @vitest-environment jsdom
import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest';
import type { AnalysisRevision, AnalysisRun, FinanceContextState } from '../src/bridge.js';
import { BusinessPage, ViewerResults } from '../src/web/BusinessResults.js';
import { BasisChanges, FinanceBasis } from '../src/web/Finance.js';
import { matchesPage } from '../src/web/analysis.js';
import type { Basis, Workspace } from '../src/web/api.js';
import { pages, type PageId } from '../src/web/menu.js';

const root=mkdtempSync(join(tmpdir(),'web-business-'));
afterAll(()=>rmSync(root,{recursive:true,force:true}));
afterEach(cleanup);
vi.setConfig({testTimeout:20000});

function invoke(command:string, spec?:unknown) {
  const python=resolve('../.venv/bin/python');
  return JSON.parse(execFileSync(existsSync(python)?python:'python3',['app/tests/fixtures/web-finance-engine.py',root],{
    cwd:resolve('..'),env:{...process.env,PYTHONPATH:'.'},encoding:'utf8',input:JSON.stringify([command,spec]),
  }));
}
const initial=invoke('init') as FinanceContextState & {health:object;basis:Basis};
function workspace(page:PageId){
  const financeCall=vi.fn(async (_:string,command:string,spec:unknown)=>({
    ok:true,value:command==='list-finance-context'?initial:invoke(command,spec),
  }));
  const item={value:'1000',unit:'元',run_id:'pnl',row:0,column:'revenue'};
  const prior={id:'old',status:'confirmed',items:{revenue:{...item,value:'950.01'}}};
  return {page:pages.find(p=>p.id===page),api:{financeCall},session:{user:{role:'manager'}},go:vi.fn(),ask:vi.fn(),
    period:{id:'aug',period:'2026-08',currency:'CNY',unit:'元'},periods:{windows:[]},task:{id:initial.task_id},board:null,
    basis:{id:'new',status:'confirmed',fields:{revenue:'营业收入'},confirmed_by:'经理甲',items:{revenue:item},history:[prior]},
    state:{datasets:initial.datasets,analyses:[{id:'a',engine:'finance',operation:'scenario',finance_spec:{scenario_id:'s'}}],
      runs:[{id:'h',analysis_id:'a',engine:'finance',execution_status:'succeeded',result:initial.health,finance_basis_id:'new'}]},
    openSource:vi.fn(),refresh:vi.fn()} as unknown as Workspace;
}
function change(label:string,value:string){
  fireEvent.change(screen.getByLabelText(label),{target:{value}});
}
async function submit(label:string){
  const b=await screen.findByRole('button',{name:label});
  fireEvent.click(b);
  await waitFor(()=>expect(screen.queryByRole('alert')?.textContent).toBeUndefined());
}
describe('独立业务入口直接调用 FinanceStore',()=>{
  it('用期间已授权的范围立即展示计算表单，切换到空范围时不读取整个任务',()=>{
    const w=workspace('fin/statements');
    const ready={...w,calculationOptions:{contexts:initial.contexts,scenarios:[]}};
    const {rerender}=render(<BusinessPage w={ready}/>);
    expect(screen.getByLabelText('匹配列')).toBeTruthy();
    rerender(<BusinessPage w={{...w,calculationOptions:{contexts:[],scenarios:[]}}}/>);
    expect(screen.getByText(/请先为本版资料保存财务范围/)).toBeTruthy();
    expect(w.api.financeCall).not.toHaveBeenCalled();
  });
  it('使用本版方案摘要区分三表联动和普通驱动预测',()=>{
    const w=workspace('ops/statements');
    const common={kind:'driver_model',created_at:'2026-08-31',context_id:initial.contexts.at(-1)!.id};
    const calculationOptions={contexts:initial.contexts,scenarios:[
      {...common,id:'linked',label:'联动方案',template_id:'linked_three_statement_management_v1'},
      {...common,id:'other',label:'独立驱动',template_id:null},
    ]};
    render(<BusinessPage w={{...w,calculationOptions}}/>);
    expect(screen.getByRole('button',{name:/运行已保存方案 · 联动方案/})).toBeTruthy();
    expect(screen.queryByText(/独立驱动/)).toBeNull();
    expect(w.api.financeCall).not.toHaveBeenCalled();
  });
  it('按实际资料的匹配列和金额列生成比较，金额可以回查',async()=>{
    const w=workspace('fin/statements');
    render(<BusinessPage w={w}/>);
    await screen.findByLabelText('匹配列');
    change('匹配列','management_account');change('项目名称','revenue');change('本期列','amount');change('上年同期列','prior');
    await submit('比较报表');
    fireEvent.click(await screen.findByRole('button',{name:'103'}));
    expect(w.openSource).toHaveBeenCalledWith({run_id:expect.any(String),row:1,column:'value'});
    expect(screen.getByRole('button',{name:'120'})).toBeTruthy();
    expect(screen.getByText('+17')).toBeTruthy();
    expect(w.ask).not.toHaveBeenCalled();
    const [{run_id}]=vi.mocked(w.openSource).mock.calls[0] as [{run_id:string}];
    fireEvent.click(screen.getByRole('button',{name:'核对同比'}));
    expect(w.ask).toHaveBeenCalledExactlyOnceWith(expect.stringContaining('上年同期'),undefined,
      {context:{scene:'variance',refs:[0,1].map(row=>({kind:'run',runId:run_id,row,column:'value'}))}});
  });
  it('按管理科目算毛利率',async()=>{
    const w=workspace('fin/ratios');
    render(<BusinessPage w={w}/>);
    await submit('计算比率');
    expect(await screen.findByText('40.00%')).toBeTruthy();
    expect(w.refresh).toHaveBeenCalled();
    expect(w.ask).not.toHaveBeenCalled();
  });
  it('保存并运行驱动模型',async()=>{
    const w=workspace('ops/drivers');
    render(<BusinessPage w={w}/>);
    await screen.findByLabelText('预计销量');
    change('预计销量','12');change('预计单价','30');change('预计回款率（%）','80');
    await submit('运行驱动预测');
    expect(await screen.findByText('360')).toBeTruthy();
    expect(screen.getByText(/^288(?:\.0+)?$/)).toBeTruthy();
    expect(w.ask).not.toHaveBeenCalled();
  });
  it('以来源绑定运行登记三表模板，展示勾稽检查',async()=>{
    const w=workspace('ops/statements');
    render(<BusinessPage w={w}/>);
    await screen.findByLabelText('财务范围');
    change('财务范围',initial.contexts[0].id);
    await submit('运行三表联动');
    expect(await screen.findByText('净利润')).toBeTruthy();
    expect(screen.getAllByText('100').length).toBeGreaterThan(0);
    expect(screen.getByText(/模型勾稽/)).toBeTruthy();
    fireEvent.click(screen.getAllByRole('button',{name:'100'})[0]);
    const source=vi.mocked(w.openSource).mock.calls.at(-1)![0];
    expect(invoke('open-source',source).locator.source_column).toBe('amount');
    expect(w.ask).not.toHaveBeenCalled();
  });
  it('新建回款健康时财务数字只能引用已确认基数，收缴率来自指定资料行',async()=>{
    const w=workspace('ops/health');
    w.basis=initial.basis;
    w.state!.runs=[];
    render(<BusinessPage w={w}/>);
    await screen.findByLabelText('收缴率所在行');
    change('收缴率所在行','revenue');
    change('收缴率列','rate');
    await submit('计算回款健康');
    expect(await screen.findByText(/集团的全部指标/)).toBeTruthy();
    expect(w.api.financeCall).toHaveBeenCalledWith(initial.task_id,'finance-scenario-save',expect.objectContaining({
      kind:'collection_health',inputs:expect.objectContaining({entities:[expect.objectContaining({
        values:expect.objectContaining({revenue:{basis:'revenue'},cost:{basis:'cost'}}),
      })]}),
    }));
    expect(w.ask).not.toHaveBeenCalled();
  });
  it('实际回款健康结果可独立倒推和查看敏感性，也能调节回款情景',()=>{
    const w=workspace('ops/targets');
    const {unmount}=render(<BusinessPage w={w}/>);
    change('目标收缴率（%）','92');
    expect(screen.getByText(/4.68 个百分点/)).toBeTruthy();
    expect(screen.getByRole('table',{name:/毛利率.*收缴率/})).toBeTruthy();
    expect(w.ask).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button',{name:'核对所选主体的测算依据'}));
    const [prompt,,options]=vi.mocked(w.ask).mock.calls[0];
    expect(prompt).not.toContain('92');
    expect(options?.context?.scene).toBe('cash');
    const metrics=options?.context?.refs?.map(ref=>{
      if (ref.kind!=='run' || ref.row===undefined || ref.runId!=='h' || ref.column!=='value') throw Error('测算缺少运行行列');
      return w.state!.runs[0].result!.rows[ref.row].metric_key;
    });
    expect(metrics).toEqual(expect.arrayContaining(['break_even_collection','collection_gap']));
    unmount();
    render(<BusinessPage w={workspace('ops/scenarios')}/>);
    expect(screen.getByText(/这次计算的本年账单收缴率 87.32%/)).toBeTruthy();
    expect(w.api.financeCall).not.toHaveBeenCalled();
  });
  it('不同分析页互不混用，经营分析的计算基础可单独引用回款健康',()=>{
    const a=workspace('ops').state!.analyses[0];
    const run=(result:unknown)=>({engine:'finance',result} as AnalysisRun);
    const linked=run({driver_model:{},template_id:'linked_three_statement_management_v1'});
    expect(matchesPage('ops/statements',a,linked)).toBe(true);
    expect(matchesPage('ops/drivers',a,linked)).toBe(false);
    expect(matchesPage('ops/drivers',a,run({driver_model:{}}))).toBe(true);
    expect(matchesPage('ops/targets',a,run(initial.health))).toBe(false);
    expect(matchesPage('ops/cash',a,run({rows:[{week_start:'a',week_end:'b',closing_cash:'0'}]}))).toBe(true);
    expect(matchesPage('ops/aging',a,run({detail_rows:[],rows:[{bucket:'0'}]}))).toBe(true);
    const ratio={operation:'metric',finance_spec:{metric:{kind:'ratio'}}} as unknown as AnalysisRevision;
    expect(matchesPage('fin/pnl',ratio)).toBe(false);
    expect(matchesPage('fin/ratios',ratio)).toBe(true);
  });
  it('旧基数列明变化和差额，重算使用同一分析、当前基数，历史版只读',async()=>{
    const w=workspace('ops/health');
    const run={...w.state!.runs[0],finance_basis_id:'old'};
    w.api.analysisRun=vi.fn().mockResolvedValue({ok:true,value:w.state!.runs[0]});
    const {rerender}=render(<BasisChanges w={w} run={run}/>);
    expect(screen.getByText('营业收入')).toBeTruthy();
    expect(screen.getByText('+49.99')).toBeTruthy();
    await submit('按新财务基数重算');
    await waitFor(()=>expect(w.refresh).toHaveBeenCalled());
    expect(w.api.analysisRun).toHaveBeenCalledWith(initial.task_id,'a');
    rerender(<BasisChanges w={{...w,readOnly:true}} run={run}/>);
    expect(screen.queryByRole('button',{name:'按新财务基数重算'})).toBeNull();
  });
  it('复提时并列呈现生效版和新提议，确认提交新提议 id',async()=>{
    const w=workspace('fin/basis');
    w.basis!.proposal={...w.basis!,id:'pending',status:'proposed',proposed_by:'分析师乙',
      items:{revenue:{...w.basis!.items.revenue,value:'1080'}}};
    const fetch=vi.fn().mockResolvedValue({ok:true,json:async()=>w.basis});
    vi.stubGlobal('fetch',fetch);
    try{
      render(<FinanceBasis w={w}/>);
      expect(screen.getByText('1000')).toBeTruthy();
      expect(screen.getAllByText('1080').length).toBeGreaterThan(0);
      await submit('确认本期财务基数');
      expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({id:'pending'});
    } finally {vi.unstubAllGlobals();}
  });
  it('只读投影只有已认可单元格时仍按页呈现，不能泄露其他卡片',()=>{
    const w=workspace('fin/ratios');
    w.state!.analyses=[];
    w.state!.runs=['management_pnl','ratio'].map((metric_id,i)=>({id:'r'+i,engine:'finance',execution_status:'succeeded',
      result:{metric_id,rows:[{value:String(101+i)}],columns:[{name:'value',type:'DECIMAL'}]}} as unknown as AnalysisRun));
    w.board={cards:['甲损益','乙比率'].map((title,i)=>({id:String(i),run_id:'r'+i,title,kind:'figure',state:'accepted',select:{match:{},column:'value'}}))} as Workspace['board'];
    render(<ViewerResults w={{...w,readOnly:true}}/>);
    expect(screen.getByText('乙比率')).toBeTruthy();
    expect(screen.queryByText('甲损益')).toBeNull();
    expect(w.api.financeCall).not.toHaveBeenCalled();
  });
});

it('查看者的收缴率页面只显示本页获认可的收缴率，不显示同一次运行的其他指标',()=>{
  const w=workspace('ops/collection');
  w.state!.analyses=[];
  w.board={cards:['collection_gap','collection_rate_current'].map((metric_key,i)=>({
    id:String(i),run_id:'h',title:i?'本期收缴率':'距生死线',kind:'figure',state:'accepted',
    select:{match:{metric_key,entity:'集团',scenario:'本期'},column:'value'},
  }))} as unknown as Workspace['board'];
  render(<ViewerResults w={{...w,readOnly:true}}/>);
  expect(screen.getByText('本期收缴率')).toBeTruthy();
  expect(screen.queryByText('距生死线')).toBeNull();
});


it('历史版不读取可写范围，直接展示已归档的本页结果',()=>{
  const w=workspace('fin/ratios');
  w.state!.analyses=[{id:'a',operation:'metric',finance_spec:{metric:{kind:'ratio'}}} as unknown as AnalysisRevision];
  w.state!.runs=[{id:'snapshot',analysis_id:'a',execution_status:'succeeded',result:{
    rows:[{numerator:'30',denominator:'100',ratio:'0.30',ratio_display:'30.00%'}],
  }} as unknown as AnalysisRun];
  render(<BusinessPage w={{...w,readOnly:true}}/>);
  expect(screen.getByText('30.00%')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'计算比率'})).toBeNull();
  expect(w.api.financeCall).not.toHaveBeenCalled();
});
