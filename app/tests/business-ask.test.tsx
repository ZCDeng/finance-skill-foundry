// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { AnalysisRun } from '../src/bridge.js';
import { ContractToCashView } from '../src/views/analysis/ContractToCashView.js';
import { RunPanel } from '../src/views/analysis/RunPanel.js';
import { AgingPage, ProvisionPage } from '../src/web/Aging.js';
import { BusinessAskProvider } from '../src/web/BusinessAsk.js';
import { BusinessPage } from '../src/web/BusinessResults.js';
import { FinanceOverview, Scale } from '../src/web/Finance.js';
import { ProvisionJournals } from '../src/web/ProvisionJournals.js';
import type { Workspace } from '../src/web/api.js';
import { pages, type PageId } from '../src/web/menu.js';

afterEach(()=>{cleanup();vi.unstubAllGlobals();sessionStorage.clear();});
const result=(kind:string,rows:Record<string,unknown>[],id='run'):AnalysisRun=>({
  id,task_id:'monthly',analysis_id:'a',created_at:'2026-09-01T00:00:00Z',engine:'finance',output_hash:'hash',
  bindings:{statement:'book'},input_hashes:{statement:'abc'},execution_status:'succeeded',review_status:'unreviewed',
  result:{scenario_kind:kind,rows,row_count:rows.length,truncated:false,
    columns:Object.keys(rows[0]).map(name=>({name,type:'DECIMAL'}))},
} as unknown as AnalysisRun);

function workspace(id:PageId,runs:AnalysisRun[]=[]) {
  const period={id:'v2',version:2,task_id:'monthly',period:'2026-08',as_of:'2026-08-31'};
  return {
    page:pages.find(p=>p.id===id),period,periods:{windows:[period],tasks:[]},task:{id:'monthly'},
    session:{user:{id:'u',role:'analyst'},workspaceId:'east',csrfToken:'token'},
    basis:{id:'basis',status:'confirmed',fields:{},items:{},pending:[]},
    api:{},mobile:false,readOnly:false,ask:vi.fn().mockResolvedValue(undefined),go:vi.fn(),openSource:vi.fn(),
    state:{runs,analyses:[{id:'a',engine:'finance',task_id:'monthly',question:'核对',bindings:{},parameters:[],assumptions:[]}],
      datasets:[{id:'book',data_hash:'abc',name:'八月表',source_name:'八月.xlsx',task_id:'monthly'}],drafts:[]},
  } as unknown as Workspace;
}
function panel(w:Workspace) {
  const {analyses,runs,datasets}=w.state!;
  return <BusinessAskProvider w={w}><RunPanel analysis={analyses[0]} {...{analyses,runs,datasets}} busy={false}
    onPick={vi.fn()} onOpen={vi.fn()} onSource={vi.fn()} onSaveMethod={vi.fn()} onChat={vi.fn()} onDrilldown={vi.fn()}/></BusinessAskProvider>;
}
const response=(body:unknown)=>new Response(JSON.stringify(body));
const button=(name:string)=>screen.getByRole('button',{name});
const click=(name:string)=>fireEvent.click(button(name));

it('合同按项目过滤后带原始结果行，抽屉位置与下钻明细不作为行号',async()=>{
  const run=result('contract_to_cash',[
    {row_type:'city',city:'华东'},{row_type:'project',project:'甲',city:'华东'},
    {row_type:'project',project:'乙',city:'华南',c2c_under_billed_amount:'12'},
  ]);
  const w=workspace('ops/contracts',[run]);
  render(<BusinessAskProvider w={w}><ContractToCashView run={run} actions={null} technical={[]}/></BusinessAskProvider>);
  fireEvent.change(screen.getByLabelText('按城市公司筛选'),{target:{value:'华南'}});
  click('乙');
  fireEvent.click(await screen.findByRole('button',{name:'核对这个项目'}));
  expect(w.ask).toHaveBeenCalledExactlyOnceWith(expect.stringMatching(/重复合同.*一对多.*未匹配/),undefined,
    {context:{scene:'contract',refs:[{kind:'run',runId:'run',row:2}]}});
});

it('现金表的行列、资料和整理成文稿都绑定当前运行，不发起推理',()=>{
  const w=workspace('ops/cash',[result('cash_13_weeks',[
    {week:1,closing_cash:'42'},{week:2,closing_cash:'0',source_rows:[{row_index:3}]},
  ],'week-run')]);
  render(panel(w));
  expect(w.ask).not.toHaveBeenCalled();
  click('核对资金时点');
  expect(w.ask).toHaveBeenCalledWith(expect.stringMatching(/刚性付款.*最早.*经理/),undefined,
    {context:{scene:'cash',refs:[{kind:'run',runId:'week-run'}]}});
  fireEvent.change(screen.getByLabelText('结果行来源'),{target:{value:'1'}});
  fireEvent.change(screen.getByLabelText('来源列（可选）'),{target:{value:'closing_cash'}});
  click('核对所选来源');
  expect(w.ask).toHaveBeenLastCalledWith(expect.any(String),undefined,
    {context:{scene:'cash',refs:[{kind:'run',runId:'week-run',row:1,column:'closing_cash'}]}});
  click('查看本次计算依据');
  click('核对这份资料');
  expect(w.ask).toHaveBeenLastCalledWith(expect.any(String),undefined,
    {context:{scene:'cash',refs:[{kind:'run',runId:'week-run'},{kind:'dataset',snapshotId:'book'}]}});
  click('整理成文稿');
  expect(w.ask).toHaveBeenLastCalledWith(expect.any(String),undefined,
    {context:{scene:'report',refs:[{kind:'run',runId:'week-run'}]}});
});

it('预实表中文列名指向真实列，点来源时仅展示，点追问才预填',async()=>{
  const run=result('variance',[
    {metric:'revenue',actual:'40',baseline:'50',contribution:'-10',ratio:'-0.2'},
    {metric:'profit',actual:'8',baseline:'10',contribution:'-2',ratio:'-0.2'},
  ]);
  Object.assign(run.result!,{method:'revenue_minus_cost_minus_expense'});
  const w=workspace('fin/variance',[run]);
  render(panel(w));
  fireEvent.click(screen.getByRole('button',{name:/利润差异贡献.*查看来源/}));
  const card=await screen.findByLabelText('利润差异贡献的来源');
  expect(w.ask).not.toHaveBeenCalled();
  fireEvent.click(within(card).getByRole('button',{name:'问助手解释'}));
  expect(w.ask).toHaveBeenCalledExactlyOnceWith(expect.stringMatching(/闭合.*残差/),undefined,
    {context:{scene:'variance',refs:[{kind:'run',runId:'run',row:1,column:'contribution'}]}});
});

it('经营规模过滤保留原行，下拉切换运行后核对正确的驱动假设',()=>{
  const health=result('collection_health',[
    {metric_key:'irrelevant',value:'4'},{metric_key:'area',value:'12'},
  ]);
  const w=workspace('ops/scale',[health]);
  const view=render(<Scale w={w}/>);
  click('核对口径');
  expect(w.ask).toHaveBeenCalledWith(expect.any(String),undefined,
    {context:{scene:'custom',refs:[{kind:'run',runId:'run',row:1,column:'value'}]}});
  const drivers=workspace('ops/drivers',['first','second'].map(id=>result('driver_model',[{driver:'volume',value:'8'}],id)));
  drivers.readOnly=true;
  view.rerender(<BusinessPage w={drivers}/>);
  expect(screen.queryByText('核对假设')).toBeNull();
  view.rerender(<BusinessPage w={{...drivers,readOnly:false}}/>);
  fireEvent.change(screen.getByLabelText('查看运行'),{target:{value:'first'}});
  click('核对假设');
  expect(drivers.ask).toHaveBeenCalledWith(expect.stringMatching(/经理已保存.*未保存/),undefined,
    {context:{scene:'cash',refs:[{kind:'run',runId:'first',row:0,column:'value'}]}});
});

it('不论模型是否配置，数值可手工打开。只读、受限身份、待确认基数和旧运行不附送来源',()=>{
  const run=result('collection_health',[{metric_key:'area',value:'12'}]);
  const w=workspace('ops/scale',[run]);
  const view=render(<Scale w={w}/>);
  click('12');
  expect(w.openSource).toHaveBeenCalledWith({run_id:'run',row:0,column:'value'});
  expect(w.ask).not.toHaveBeenCalled();
  click('核对口径');
  expect(w.ask).toHaveBeenCalledExactlyOnceWith(expect.any(String),undefined,{context:expect.anything()});
  for(const patch of [{readOnly:true},{mobile:true},{basis:{...w.basis,status:'proposed'}},
    {session:{user:{role:'admin'}}},{session:{user:{role:'viewer'}}},{session:{user:{role:'analyst',organizations:['east']}}},
    {state:{...w.state,superseded_datasets:['book']}},{state:{...w.state,runs:[{...run,basis_outdated:true}]}}]){
    view.rerender(<Scale w={{...w,...patch} as Workspace}/>);
    expect(screen.queryByText('核对口径')).toBeNull();
  }
});

it('利润摘要可核对未确认基数前的正式运行，旧版保留查看来源',()=>{
  const w=workspace('fin',[result('management_pnl',[{scenario:'actual',profit:'-8'}])]);
  w.basis!.status='unconfirmed';
  const view=render(<FinanceOverview w={w}/>);
  click('核对利润');
  expect(w.ask).toHaveBeenCalledWith(expect.any(String),undefined,
    {context:{scene:'variance',refs:[{kind:'run',runId:'run',row:0,column:'profit'}]}});
  view.rerender(<FinanceOverview w={{...w,readOnly:true}}/>);
  expect(screen.queryByText('核对利润')).toBeNull();
  click('-8');
  expect(w.openSource).toHaveBeenCalledWith({run_id:'run',row:0,column:'profit'});
});

it('账龄按实际应用的筛选、层级及底表引用，房产下钻不能转交，旧版也隐藏',async()=>{
  const w=workspace('ops/aging');
  const data={id:'aging',window_id:'v2',finance_basis_id:'basis',as_of:'2026-08-31',summary:{balance:'5'},buckets:{},top:[]};
  vi.stubGlobal('fetch',vi.fn(async(url:string)=>{
    const level=new URL(url,'http://localhost').searchParams.get('level');
    return response({...data,rows:level==='city'?[{city:'东区',balance:'5'}]:level==='project'?
      [{city:'东区',project:'甲',balance:'3'},{city:'东区',project:'乙',balance:'2'}]:[{property_id:'private',balance:'2'}]});
  }));
  const view=render(<AgingPage w={w} engine={null}/>);
  await screen.findByText('东区');
  fireEvent.change(screen.getByLabelText('收费项目'),{target:{value:'物业费'}});
  click('筛选');
  await screen.findByText('东区');
  click('下钻');
  await screen.findByText('乙');
  fireEvent.change(screen.getByLabelText('收费项目'),{target:{value:'未应用'}});
  const row=within(screen.getByRole('row',{name:/乙/}));
  fireEvent.click(row.getByText('核对本行'));
  expect(w.ask).toHaveBeenCalledExactlyOnceWith(expect.stringMatching(/可比性.*调账/),undefined,
    {context:{scene:'aging',refs:[{kind:'aging',agingId:'aging',group:'owner',level:'project',filters:{city:'东区',fee_item:'物业费'},row:1}]}});
  fireEvent.click(row.getByText('下钻'));
  await screen.findByText('private');
  expect(screen.queryByText('核对本行')).toBeNull();
  expect(screen.queryByText('核对账龄可比性')).toBeNull();
  view.rerender(<AgingPage w={{...w,readOnly:true}} engine={null}/>);
  click('城市公司');
  await screen.findByText('东区');
  expect(screen.queryByText('核对本行')).toBeNull();
});

it('测算完成前不附送准备。按档和分录都只引用实际测算，不拿分录 ID 充当文稿或运行',async()=>{
  const w=workspace('fin/provision');
  const send=vi.fn(async(url:string)=>response(url.endsWith('/aging/base')?{id:'base',as_of:'2026-08-31'}:
    url.endsWith('provision-policy')?{policies:[{id:'confirmed',status:'confirmed',effective_period:'2026-08',version:1}]}:
    url.endsWith('provision-journals')?{drafts:[{id:'journal',revision:2,status:'pending',amount:'10',source_run_id:'estimate'}]}:
    {id:'estimate',window_id:'v2',aging_id:'base',book_ref:{basis_id:'basis'},policy_id:'confirmed',total:'10',
      rows:[{group:'owner',balance:'100',provision:'10'}]}));
  vi.stubGlobal('fetch',send);
  const view=render(<ProvisionPage w={w}/>);
  expect(screen.queryByText('复核准备测算')).toBeNull();
  fireEvent.click(await screen.findByText('测算坏账准备'));
  fireEvent.click(await screen.findByText('核对分档'));
  expect(w.ask).toHaveBeenCalledWith(expect.stringMatching(/经理确认.*不代填/),undefined,
    {context:{scene:'aging',refs:[{kind:'run',runId:'estimate',row:0,column:'provision'}]}});
  view.rerender(<ProvisionJournals w={w}/>);
  fireEvent.click(await screen.findByText('核对分录来源'));
  expect(w.ask).toHaveBeenLastCalledWith(expect.stringContaining('未附分录草稿'),undefined,
    {context:{scene:'aging',refs:[{kind:'run',runId:'estimate'}]}});
  fireEvent.change(screen.getByLabelText('金额（元）'),{target:{value:'15'}});
  await waitFor(()=>expect(screen.queryByText('核对分录来源')).toBeNull());
  expect(send).toHaveBeenCalledTimes(4);
});

it('不同城市同名项目不串行，点第二个项目仅附第二行',async()=>{
  const run=result('contract_to_cash',[
    {row_type:'project',project:'花园',city:'东区',c2c_under_billed_amount:'4'},
    {row_type:'project',project:'花园',city:'西区',c2c_under_billed_amount:'7'},
  ]);
  const w=workspace('ops/contracts',[run]);
  render(<BusinessAskProvider w={w}><ContractToCashView run={run} actions={null} technical={[]}/></BusinessAskProvider>);
  fireEvent.click(screen.getAllByRole('button',{name:'花园'})[1]);
  fireEvent.click(await screen.findByRole('button',{name:'核对这个项目'}));
  expect(w.ask).toHaveBeenCalledExactlyOnceWith(expect.any(String),undefined,
    {context:{scene:'contract',refs:[{kind:'run',runId:'run',row:1}]}});
});

it('三类应收对账同时引用三类底表汇总和现有账面基数，不挪用小业主金额作为合计',async()=>{
  const w=workspace('ops/aging');
  w.basis!.items.ar_gross={run_id:'book-run',row:4,column:'value',value:'8'};
  vi.stubGlobal('fetch',vi.fn(async()=>response({id:'aging',window_id:'v2',finance_basis_id:'basis',
    reconciliation:{ar_gross:{book_value:'8'},ar_over_1y:{}},summary:{balance:'3'},buckets:{},top:[],rows:[]})));
  render(<AgingPage w={w} engine={null}/>);
  click('与账面核对');
  fireEvent.click(await screen.findByText('核对账面差额'));
  expect(w.ask).toHaveBeenCalledExactlyOnceWith(expect.any(String),undefined,{context:{scene:'aging',refs:[
    ...['owner','related','institution'].map(group=>({kind:'aging',agingId:'aging',group,level:'city',filters:{}})),
    {kind:'run',runId:'book-run',row:4,column:'value'},
  ]}});
});

it('合同翻页后再切换抽屉项目，引用未分页的运行位置',async()=>{
  const run=result('contract_to_cash',[
    {row_type:'city',city:'东区'},
    ...Array.from({length:102},(_,i)=>({row_type:'project',project:'楼盘'+(i+1),city:'东区'})),
  ]);
  const w=workspace('ops/contracts',[run]);
  render(<BusinessAskProvider w={w}><ContractToCashView run={run} actions={null} technical={[]}/></BusinessAskProvider>);
  click('下一页');
  click('楼盘101');
  fireEvent.click(await screen.findByRole('button',{name:/下一项/}));
  click('核对这个项目');
  expect(w.ask).toHaveBeenCalledExactlyOnceWith(expect.any(String),undefined,
    {context:{scene:'contract',refs:[{kind:'run',runId:'run',row:102}]}});
});

it('未确认计提政策时可查看余额，不能把未完成的估算交给助手',async()=>{
  const w=workspace('fin/provision');
  vi.stubGlobal('fetch',vi.fn(async(url:string)=>response(url.endsWith('/aging/base')?{id:'base',as_of:'2026-08-31'}:
    url.endsWith('provision-policy')?{policies:[]}:
    {id:'partial',window_id:'v2',aging_id:'base',book_ref:{basis_id:'basis'},policy_id:null,
      total:null,reason:'计提政策尚未确认',rows:[{group:'owner',balance:'100',provision:null}]})));
  render(<ProvisionPage w={w}/>);
  await waitFor(()=>expect((button('查看分档余额') as HTMLButtonElement).disabled).toBe(false));
  click('查看分档余额');
  await screen.findByText('100');
  expect(screen.queryByText('核对分档')).toBeNull();
  expect(screen.queryByText('复核准备测算')).toBeNull();
  expect(w.ask).not.toHaveBeenCalled();
});
