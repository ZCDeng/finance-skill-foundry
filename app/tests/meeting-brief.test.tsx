// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { Workspace } from '../src/web/api.js';
import { GuideContext, type GuideStep } from '../src/web/guidance/contract.js';
import MeetingBrief from '../src/web/guidance/MeetingBrief.js';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});
const step:GuideStep={kind:'brief',page:'reports',id:'final',params:{},label:'经营会汇报草稿'};
const scope={period:'2026-08',organization:'华宸物业',currency:'CNY',unit:'万元'};
const source_rows=[{dataset_id:'book',row_index:18,source_locator:{excel_range:'01·核心指标看板!C25'}}];
function workspace() {
  const period={id:'v2',period:scope.period,version:2,as_of:'2026-08-31',currency:'CNY',task_id:'month'};
  const base={task_id:'month',period_result_id:'v2',finance_basis_id:'basis',execution_status:'succeeded',
    bindings:{kpi:'book'},input_hashes:{kpi:'hash'},finance_scope:{kpi:scope},engine:'finance',output_hash:'out'};
  // The reference pack stores collection rates as fractions and distinguishes estimates even on accepted cards.
  const rate={entity:'华宸物业',entity_origin:'declared',metric_key:'collection_rate_current',scenario:'本期',
    value:'0.879185',unit:'ratio',estimate:false,manual_inputs:[],source_rows};
  const health={...base,id:'health',result:{scenario_kind:'collection_health',rows:[
    {...rate,scenario:'上年同期',value:'0.736'},rate,{...rate,metric_key:'collection_gap',value:'-3.224',unit:'百分点',estimate:true},
  ]}};
  const cash={...base,id:'cash',result:{scenario_kind:'cash_13_weeks',evidence:{scope,actual_cutoff:'2026-08-01'},rows:[
    {week_start:'2026-08-03',week_end:'2026-08-09',opening_cash:'20',receipts:'5',payments:'34',closing_cash:'-9'},
    {week_start:'2026-08-31',week_end:'2026-09-06',opening_cash:'20',receipts:'5',payments:'123',closing_cash:'-98'},
  ]}};
  const variance={...base,finance_basis_id:undefined,id:'variance',analysis_id:'budget',result:{method:'revenue_minus_cost_minus_expense',rows:[
    {...scope,metric:'profit',actual_scope:scope,baseline_scope:scope,comparison_status:'complete',
      actual_scenario:'actual',baseline_scenario:'budget',actual:'937.01',baseline:'1000.20',amount_change:'-63.19',source_rows},
  ]}};
  return {
    task:{id:'month',period:scope.period},page:{section:'reports',id:'reports'},
    session:{workspaceId:'east',user:{id:'staff',role:'analyst'}},readOnly:false,mobile:false,period,periods:{windows:[period]},
    state:{task_id:'month',analyses:[{id:'budget',operation:'variance'}],runs:[health,cash,variance],
      datasets:[{id:'book',task_id:'month',data_hash:'hash'}]},
    board:{cards:[{kind:'figure',state:'accepted',run_id:'health',accepted:{run_id:'health'},
      select:{column:'value',match:{entity:'华宸物业',metric_key:'collection_rate_current',scenario:'本期'}}}]},
    progress:{task:{id:'month',period:scope.period},todo:[{kind:'exceptions',text:'应收滚动：待外部确认，差额 1200'}]},
    basis:{status:'confirmed',id:'basis'},reports:[{task_id:'month',id:'signed',title:'已核对说明',content_hash:'abc',published_at:'2026-09-02'}],
    ask:vi.fn().mockResolvedValue(undefined),openSource:vi.fn(),
  } as unknown as Workspace;
}
const show=(w:Workspace,reject=vi.fn(),active:GuideStep=step)=>
  <GuideContext.Provider value={{step:active,start:vi.fn(),reject}}><MeetingBrief w={w}/></GuideContext.Provider>;
const editor=()=>screen.getByRole<HTMLTextAreaElement>('textbox',{name:'经营会汇报草稿'});
const click=(name:string)=>fireEvent.click(screen.getByRole('button',{name}));

it('仅摘录本版结果，保留认可、预测和外部待核状态，并可回到原行和已签发版本',()=>{
  const w=workspace();
  const {container}=render(show(w));
  expect(container.querySelector('[data-guide-target="final"]')).toBeTruthy();
  const text=editor().value;
  expect(text).toContain('2026-08 · v2');
  expect(text).toContain('本年账单收缴率 87.92%（看板已认可）');
  expect(text).toContain('2026-08-09 预计周末余额 -9 万元 CNY（预测，运行结果待复核）');
  expect(text).toContain('实际减预算） -63.19 万元 CNY');
  expect(text).toContain('应收滚动');
  expect(text).not.toMatch(/73.60%|-3.22|-98|1200/);
  expect(screen.getByRole('link',{name:/已核对说明/}).getAttribute('href')).toBe('/w/east/p/2026-08/reports/drafts?version=2&report=signed');
  fireEvent.click(screen.getByText(/华宸物业 · 本年账单收缴率/,{selector:"summary"}));
  click('查看收缴原始来源');
  expect(w.openSource).toHaveBeenCalledWith({run_id:'health',row:1,column:'value'});
  expect(w.ask).not.toHaveBeenCalled();
});

it('预实重跑失败仍保留最近成功的差额、来源和未发送编辑',async()=>{
  const w=workspace();
  const {rerender}=render(show(w));
  const run=w.state!.runs[2];
  const failed={...run,id:'failed',execution_status:'failed',result:undefined,output_hash:undefined};
  const text=editor().value;
  expect(text).toContain('-63.19 万元');
  fireEvent.change(editor(),{target:{value:text+'\n待补充说明'}});
  w.state!.runs.push(failed);
  rerender(show(w));
  expect(editor().value).toBe(text+'\n待补充说明');
  click('预填到文稿助手');
  await screen.findByText('已预填到文稿助手，尚未发送。');
  expect(vi.mocked(w.ask).mock.calls[0][2]?.context?.refs).toContainEqual(
    {kind:'run',runId:'variance',row:0,column:'amount_change'});

  // A newer *successful* result with invalid sources still blocks the older figures.
  w.state!.runs.push({...run,id:'replaced',execution_status:'success',input_hashes:{kpi:'old'}});
  rerender(show(w));
  expect(editor().value).not.toContain('-63.19');
  expect(editor().value).toContain('运行或来源与本版不符');
});

it('只在点击时复制或预填，带当前任务和可复核引用，失败保留编辑',async()=>{
  const w=workspace();
  const writeText=vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal('navigator',{clipboard:{writeText}});
  render(show(w));
  fireEvent.change(editor(),{target:{value:'请核对收缴。'}});
  expect(writeText).not.toHaveBeenCalled();
  expect(w.ask).not.toHaveBeenCalled();
  click('复制草稿');
  await screen.findByText('已复制草稿。');
  expect(writeText).toHaveBeenCalledWith('请核对收缴。');
  vi.mocked(w.ask).mockRejectedValueOnce(new Error('来源已失效'));
  click('预填到文稿助手');
  await screen.findByText('来源已失效');
  expect(editor().value).toBe('请核对收缴。');
  expect(w.ask).toHaveBeenCalledWith(expect.stringContaining('请核对收缴。'),undefined,{
    submit:false,targetTaskId:'month',requireAck:true,context:{scene:'report',refs:[
      {kind:'run',runId:'health',row:1,column:'value'},{kind:'run',runId:'cash',row:0,column:'closing_cash'},
      {kind:'run',runId:'variance',row:0,column:'amount_change'},{kind:'draft',draftId:'signed'},
    ]},
  });
  click('预填到文稿助手');
  await screen.findByText('已预填到文稿助手，尚未发送。');
});

it('基数未确认时保留缺口，重读、身份或依据变化时清除上次编辑',()=>{
  const w=workspace();
  const {rerender}=render(show(w));
  fireEvent.change(editor(),{target:{value:'原稿'}});
  rerender(show({...w}));
  expect(editor().value).toBe('原稿');
  rerender(show({...w,session:{...w.session,workspaceId:'west'}}));
  expect(editor().value).not.toBe('原稿');
  fireEvent.change(editor(),{target:{value:'旧口径'}});
  rerender(show({...w,basis:{...w.basis!,status:'reconfirm'},reports:[]}));
  expect(editor().value).toContain('财务基数尚未确认');
  expect(editor().value).toContain('本版暂无已签发文稿');
  expect(editor().value).not.toMatch(/旧口径|87.92%|预计周末余额/);
});

it('排除旧基数、手填、跨月、缺项及来源已替换的数字，撤回认可后不沿用看板结论',()=>{
  const w=workspace();
  const [health,cash,variance]=w.state!.runs;
  const {rerender}=render(show(w));
  w.board!.cards[0].accepted=null;
  rerender(show(w));
  expect(editor().value).toContain('87.92%（运行结果待复核）');
  health.result!.rows[1].manual_inputs=['rate'];
  Object.assign(cash,{finance_basis_id:'old'});
  variance.result!.rows[0].baseline_scope={...scope,period:'2026-07'};
  rerender(show(w));
  expect(editor().value).not.toMatch(/87.92%|-9 万元|-63.19/);
  const v=workspace();
  Object.assign(v.state!.runs[0],{period_result_id:'v1'});
  Object.assign(v.state!.runs[1],{basis_outdated:true});
  v.state!.runs[2].result!.rows[0].comparison_status='assumed_zero';
  rerender(show(v));
  expect(editor().value).not.toMatch(/87.92%|-9 万元|-63.19/);
  const replaced=workspace();
  replaced.state!.superseded_datasets=['book'];
  rerender(show(replaced));
  expect(editor().value).not.toMatch(/87.92%|-9 万元|-63.19/);
});

it('定位只在可编辑、已加载、参数有效的本期末步出现，越权、过期或任务错配必须拒绝',()=>{
  const w=workspace(), reject=vi.fn();
  const {container,rerender}=render(show({...w,state:undefined},reject));
  expect(container.querySelector('[data-guide-target]')).toBeNull();
  rerender(show(w,reject,{...step,kind:'page'}));
  expect(reject).not.toHaveBeenCalled();
  expect(screen.queryByRole('textbox')).toBeNull();
  for (const blocked of [
    {...w,readOnly:true},{...w,mobile:true},{...w,session:{...w.session,user:{...w.session.user,organizations:['limited']}}},
    {...w,state:{...w.state!,task_id:'other'}},
    {...w,periods:{...w.periods,windows:[w.period!,{...w.period!,id:'new',version:3}]}},
  ]) {
    reject.mockClear();
    rerender(show(blocked,reject,{...step}));
    expect(reject).toHaveBeenCalledWith(step.id,expect.any(String));
    expect(container.querySelector('[data-guide-target]')).toBeNull();
  }
  reject.mockClear();
  rerender(show(w,reject,{...step,params:{runId:'invented'}}));
  expect(reject).toHaveBeenCalledWith(step.id,expect.any(String));
  expect(w.ask).not.toHaveBeenCalled();
});

it('金额不平、期间错配、来源哈希变化与缺少底稿的报告不能进入交接',async()=>{
  const w=workspace();
  const [health,cash,variance]=w.state!.runs;
  Object.assign(health,{source_hashes:{kpi:'replaced'}});
  cash.result!.rows[0].closing_cash='-109';
  variance.result!.rows[0].amount_change='-63.18';
  Object.assign(w.reports![0],{period_result_id:'v1'});
  render(show(w));
  expect(editor().value).not.toMatch(/87.92%|-109|-63.18|已核对说明/);
  click('预填到文稿助手');
  await screen.findByText('已预填到文稿助手，尚未发送。');
  expect(vi.mocked(w.ask).mock.calls[0][2]?.context?.refs).toEqual([]);
});
