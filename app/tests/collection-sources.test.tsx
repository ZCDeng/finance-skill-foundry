// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import CollectionToolkit from '../src/views/CollectionToolkit.js';
import { CollectionBudgetMapping } from '../src/views/CollectionBudgetMapping.js';

beforeEach(()=>{
  Object.defineProperty(HTMLDialogElement.prototype,'showModal',{configurable:true,value(){
    this.setAttribute('open','');
  }});
});
afterEach(()=>{cleanup();vi.unstubAllGlobals();});

const setup=(tool:string,result:object,ask?:import('../src/web/api.js').Ask,readOnly=false)=>{
  const calls:URLSearchParams[]=[];
  const path='/api/tasks/task/collection/'+tool;
  vi.stubGlobal('fetch',async (url:string)=>{
    if(url==='/api/session')return Response.json({user:{role:'manager'},csrfToken:'ok',workspaceId:'test'});
    if(url===path)return Response.json({last:{id:'version',drill_available:true,inputs:{},result},caliber:{fee_classes:{}},
      thresholds:[],budget:{confirmed:true},bands:[],stages:[],scenarios:{}});
    const query=new URL(url,'https://local').searchParams;
    calls.push(query);
    const page=Number(query.get('page'));
    return Response.json({columns:['原始列'],rows:[{file:'台账.csv',line:page*50,bill_id:'N'+page,original:['原值'+page]}],
      total:137,page,page_size:50});
  });
  render(<CollectionToolkit taskId="task" tool={tool} ask={ask} readOnly={readOnly}/>);
  return calls;
};

it('drills the selected group and bridge segment through the last source page',async()=>{
  const calls=setup('advance',{current:{cash:'12',advance:'9'},groups:[
    {level:'城市公司',segment:'广州',advance:'9'}, {level:'业态',segment:'住宅',advance:'7'}]});
  fireEvent.click(await screen.findByRole('button',{name:/住宅 · 新增预收/}));
  expect(await screen.findByText('N1')).toBeTruthy();
  expect(Object.fromEntries(calls[0])).toEqual({run_id:'version',index:'2',part:'advance',page:'1'});
  fireEvent.click(screen.getByRole('button',{name:'末页'}));
  expect(await screen.findByText('N3')).toBeTruthy();
  expect(screen.getByText(/原值3/)).toBeTruthy();
  expect(calls[1].get('page')).toBe('3');
  fireEvent.click(screen.getByRole('button',{name:'关闭'}));
  expect(screen.queryByRole('dialog')).toBeNull();
});

it('opens only the chosen exclusion reason',async()=>{
  const calls=setup('quality',{fees:[],exclusions:[{exclusion:'争议',count:88},{exclusion:'核销',count:3}]});
  fireEvent.click(await screen.findByText('已剔除账单'));
  fireEvent.click(screen.getByRole('button',{name:/核销 · 已剔除账单/}));
  expect(await screen.findByText('台账.csv')).toBeTruthy();
  expect(calls[0].get('index')).toBe('1');
});

it('opens a history rate variance in yuan for its own detail',async()=>{
  const calls=setup('gap',{details:[{project:'华南',stage:'当期',rate:80},{project:'华南',stage:'历史欠费',rate:-45}]});
  fireEvent.click(await screen.findByRole('button',{name:/华南 · 历史欠费 · 率差 · 实际账单 -45.00/}));
  expect(await screen.findByText('台账.csv')).toBeTruthy();
  expect(calls[0].get('index')).toBe('1');
});

it('sends the original workbook id and entered column letters for a manager check',()=>{
  const save=vi.fn();
  render(<CollectionBudgetMapping manager pending={false} save={save} base="/templates" budget={{
    dataset_id:'new',kind:'absent',skipped:false,confirmed:false,year:'2026',message:'未识别',sheets:['公司计划']}}/>);
  fireEvent.click(screen.getByText('这张表里有，我来指定'));
  fireEvent.change(screen.getByLabelText('区域'),{target:{value:'B'}});
  fireEvent.change(screen.getByLabelText('收缴率目标'),{target:{value:'G'}});
  fireEvent.click(screen.getByRole('button',{name:'检查映射'}));
  expect(save).toHaveBeenCalledWith(expect.objectContaining({action:'map',dataset_id:'new',sheet:'公司计划',
    header:1,mapping:{区域:'B',收缴率目标:'G'}}),expect.any(String));
});

it('keeps the entire set of changed bills reachable after the initial preview', async () => {
  const calls = setup('quality', {changes_count: 101, changes: Array.from({length:100}, (_,i)=>({bill_id:'B'+i})), checks:[], fees:[]});
  expect(await screen.findByText('B0')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'下一页'}));
  expect(await screen.findByText('N2')).toBeTruthy();
  expect(Object.fromEntries(calls[0])).toEqual({run_id:'version',index:'0',part:'changes',page:'2',page_size:'100'});
  fireEvent.click(screen.getByRole('button',{name:'上一页'}));
  expect(await screen.findByText('B0')).toBeTruthy();
});

it('keeps the bridge scope and chosen part when asking from a later page',async()=>{
  const ask=vi.fn();
  setup('advance',{current:{cash:'630'},groups:[
    {level:'城市公司',segment:'广州',released:'0'},{level:'项目',segment:'乙',released:'45'}]},ask);
  fireEvent.click(await screen.findByRole('button',{name:/乙 · 前期预收转入/}));
  await screen.findByText('N1');
  fireEvent.click(screen.getByRole('button',{name:'末页'}));
  await screen.findByText('N3');
  fireEvent.click(screen.getByRole('button',{name:'核对这一分项'}));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(ask).toHaveBeenCalledWith(expect.stringContaining('银行对账'),undefined,
    {context:{scene:'collection',refs:[{kind:'collection_toolkit',tool:'advance',runId:'version',index:2,part:'released'}]}});
});

it('keeps the original row index of a rate-only project after expanding the table',async()=>{
  const ask=vi.fn();
  setup('gap',{details:Array.from({length:31},(_,i)=>({project:'项目'+i,stage:'历史欠费',rate:-45}))},ask);
  fireEvent.click((await screen.findAllByRole('button',{name:/显示更多/}))[0]);
  fireEvent.click(screen.getAllByRole('button',{name:'解释偏差'})[30]);
  expect(ask).toHaveBeenCalledWith(expect.stringContaining('量差'),undefined,
    {context:{scene:'collection',refs:[{kind:'collection_toolkit',tool:'gap',runId:'version',index:30,part:'rate'}]}});
});

it.each([
  ['quality','核对检查项','governance','checks',{checks:[{rule:'日期异常'}]}],
  ['resources','复核分配','cash','allocation',{allocation:[{band:'未满1年',stage:'电话催收'}]}],
  ['migration','核对本档','aging','all',{all:[{party:'owner',band:'未满1年'}]}],
  ['stress','核对本周','cash','weekly',{weekly:[{week_end:'2026-09-07'}]}],
] as const)('references the saved %s run without client amounts or assumptions',async(tool,label,scene,part,result)=>{
  const ask=vi.fn();
  setup(tool,result,ask);
  fireEvent.click(await screen.findByRole('button',{name:label}));
  expect(ask).toHaveBeenCalledWith(expect.any(String),undefined,
    {context:{scene,refs:[{kind:'collection_toolkit',tool,runId:'version',index:0,part}]}});
});

it('asks for the first cash shortfall using the saved stress result only',async()=>{
  const ask=vi.fn();
  setup('stress',{first_shortfall:'2026-09-21',weekly:[{week_end:'2026-09-21',ending_cash:-100}]},ask);
  fireEvent.click(await screen.findByRole('button',{name:'核对资金缺口时点'}));
  expect(ask).toHaveBeenCalledWith(expect.stringContaining('最早出现资金缺口'),undefined,
    {context:{scene:'cash',refs:[{kind:'collection_toolkit',tool:'stress',runId:'version',part:'first_shortfall'}]}});
});

it('retains historical drill access without an assistant entry point',async()=>{
  const ask=vi.fn();
  setup('advance',{current:{cash:'630'}},ask,true);
  fireEvent.click(await screen.findByRole('button',{name:/合计 · 收到现金/}));
  await screen.findByText('N1');
  expect(screen.queryByRole('button',{name:/核对/})).toBeNull();
  expect(ask).not.toHaveBeenCalled();
});

it('shows only the workbook cells used by the selected budget stage',async()=>{
  setup('gap',{budget_source:{year:'2026',sheet:'收缴预算'},details:[
    {project:'乙',stage:'历史欠费',rate:'-25',target:0.5,budget_cells:{收缴率目标:['L8']}}]});
  const comparison = await screen.findByRole('combobox',{name:/下次测算对照/}) as HTMLSelectElement;
  expect(comparison.value).toBe('budget');
  fireEvent.change(comparison,{target:{value:'previous'}});
  expect(screen.getByText(/已保存结果对照.*年预算/)).toBeTruthy();
  fireEvent.click(await screen.findByText('查看单元格'));
  expect(screen.getByText(/收缴率目标.*L8/)).toBeTruthy();
});
