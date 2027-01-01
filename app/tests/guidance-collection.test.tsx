// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import CollectionToolkit from '../src/views/CollectionToolkit.js';
import type { Workspace } from '../src/web/api.js';
import { pages } from '../src/web/menu.js';
import { GuidedWorkspace, GuideProgress } from '../src/web/guidance/Flow.js';
import { GuidePanel } from '../src/web/guidance/Panel.js';
import { GuideContext, type GuideTarget } from '../src/web/guidance/contract.js';
import { collectionTargets, type GapRun } from '../src/web/guidance/collection.js';

afterEach(()=>{ cleanup(); vi.unstubAllGlobals(); });

const w = {task:{id:'task'},period:{id:'w1',task_id:'task',as_of:'2026-08-31'},
  basis:{id:'b1',status:'confirmed'},session:{user:{role:'analyst'}}} as Workspace;
const path='/api/tasks/task/collection/gap';
const row={level:'项目',project:'云庭',city:'杭州',segment:'住宅',stage:'当期',difference:'-95.00',rate:'-30',volume:'-65',
  due:'200',paid:'105',budget_cells:{预算应收:['K7'],预算已收:['K8']}};
const run={id:'saved',tool:'gap',task_id:'task',period_result_id:'w1',as_of:'2026-08-31',finance_basis_id:'b1',
  drill_available:true,basis_outdated:false,inputs:{comparison:'budget'},result:{
    budget_source:{sheet:'收缴预算表',dataset_id:'ds',year:'2026'},
    details:[{...row,project:'云庭二期',difference:'560'}, {...row,stage:'历史欠费',difference:'-22'},row,
      {...row,project:'南山',difference:null,rate:'-150'}, {...row,project:'西园',difference:'-95'}],
  }};
const bill={total:1,page:1,page_size:50,columns:['原单号'],rows:[{file:'应收.csv',line:67,bill_id:'B-67',original:['B-67']}]};
function serve(last?:GapRun,drill:()=>Promise<Response>=async()=>Response.json(bill)) {
  const get=vi.fn(async(url:string,init?:RequestInit)=>{
    if (url==='/api/guidance/verify' && init?.method==='POST')
      return Response.json({kind:'collection',page:'ops/gap',proof:'verified'});
    if (init?.method && init.method!=='GET') throw new Error('read-only');
    if (url==='/api/session') return Response.json(w.session);
    if (url===path+'?window_id=w1') return Response.json({last,thresholds:[],budget:{confirmed:true}});
    if (url.startsWith(path+'/drill?')) return drill();
    throw new Error('unexpected request '+url);
  });
  vi.stubGlobal('fetch',get);
  return get;
}

function guide(target:GuideTarget) {
  const ask=vi.fn(), reject=vi.fn();
  const ui=(id:string,t:GuideTarget)=><GuideContext.Provider value={{step:{...t,params:t.params!,id},start:vi.fn(),reject}}>
    <CollectionToolkit taskId="task" tool="gap" windowId="w1" basisId="b1" ask={ask}/>
  </GuideContext.Provider>;
  const rendered=render(ui('s1',target));
  return {ask,reject,next:(t:GuideTarget)=>rendered.rerender(ui('s2',t))};
}
const marker=()=>document.querySelector('[data-guide-target]');

it('does not use the largest monetary loss as the largest drop in percentage points',async()=>{
  const last={...run,result:{comparison:'year',details:[row,{...row,project:'新园',difference:'-25'}]}};
  vi.stubGlobal('fetch',vi.fn(async(url:string)=>{
    expect(url).toBe(path+'?window_id=w1&rate_changes=true');
    return Response.json({last,rateChanges:{0:{rank:1,declined:true,points:'-2.0000'},1:{rank:0,declined:true,points:'-25.0000'}}});
  }));
  const result=await collectionTargets(w,'打开收缴率同比下降最严重的项目');
  expect(result.map(r=>r.params?.project)).toEqual(['新园']);
  expect(result[0].label).toContain('-25.0000 个百分点');
  await expect(collectionTargets(w,'打开收缴率环比下降最严重的项目')).rejects.toThrow(/口径/);
});

it('uses only the authorized saved result, keeps ties and never ranks rate-only rows as total differences',async()=>{
  const get=serve(run);
  const choices=await collectionTargets(w,'哪个项目收缴负偏差最大');
  expect(choices.map(t=>t.params?.index)).toEqual(['2','4']);
  expect(choices[0]).toMatchObject({kind:'collection',page:'ops/gap',params:{tool:'gap',runId:'saved',index:'2',view:'row',
    project:'云庭',level:'项目',city:'杭州',segment:'住宅',stage:'当期',part:'difference'}});
  expect(get.mock.calls.map(([url])=>url)).toEqual([path+'?window_id=w1']);
  expect((await collectionTargets(w,'查看收缴偏差最大的项目及实际账单')).map(t=>t.params?.view)).toEqual(['bills','bills']);
  expect((await collectionTargets(w,'云庭当期收缴率差')).map(t=>t.params?.part)).toEqual(['rate']);
  expect((await collectionTargets(w,'云庭当期收缴偏差的量差和率差')).map(t=>t.params?.part)).toEqual(['rate','volume']);
  expect((await collectionTargets(w,'云庭当期收缴偏差的实际账单及预算来源')).map(t=>t.params?.view)).toEqual(['bills','budget']);
  expect((await collectionTargets(w,'云庭收缴偏差')).map(t=>t.params?.index)).toEqual(['1','2']);
  expect((await collectionTargets(w,'查看云庭二期当期收缴偏差'))[0].params?.index).toBe('0');
  expect((await collectionTargets(w,'云庭清欠实际账单'))[0].params).toMatchObject({view:'bills',index:'1'});
  expect((await collectionTargets(w,'率差最严重的项目'))[0].params).toMatchObject({part:'rate',project:'南山'});
  await expect(collectionTargets(w,'云庭二期最大负偏差')).rejects.toThrow(/没有可比较/);
  await expect(collectionTargets(w,'不存在项目最大负偏差')).rejects.toThrow(/未找到/);
});

it('declines unauthorized or stale requests and gives an entry point when no result exists',async()=>{
  const get=serve();
  await expect(collectionTargets({...w,readOnly:true},'账单')).rejects.toThrow();
  await expect(collectionTargets({...w,session:{...w.session,user:{...w.session.user,organizations:['杭州']}}},'账单')).rejects.toThrow();
  await expect(collectionTargets({...w,basis:undefined},'账单')).rejects.toThrow(/财务基数/);
  expect(get).not.toHaveBeenCalled();
  await expect(collectionTargets(w,'账单')).rejects.toThrow(/经营分析.*收缴偏差/);
  for(const change of [{basis_outdated:true},{finance_basis_id:'b0'},{period_result_id:'w2'},{task_id:'other'},{as_of:'2026-07-31'}]){
    serve({...run,...change});
    await expect(collectionTargets(w,'账单')).rejects.toThrow(/期间|基数|统计日/);
  }
});

it('selects the exact metric beyond the visible slice and preserves the original index for the assistant and bills',async()=>{
  const many={...run,result:{...run.result,details:[...Array.from({length:34},(_,i)=>({...row,project:'其他'+i})),row]}};
  const get=serve(many);
  const [target]=await collectionTargets(w,'云庭当期率差');
  const {ask,reject,next}=guide(target);
  await waitFor(()=>expect(marker()?.textContent).toBe('-30.00'));
  expect(screen.queryByText('其他0')).toBeNull();
  expect(document.querySelectorAll('[data-guide-target]')).toHaveLength(1);
  fireEvent.click(screen.getByRole('button',{name:'解释偏差'}));
  const ref={kind:'collection_toolkit',tool:'gap',runId:'saved',index:34,part:'difference'};
  expect(ask).toHaveBeenCalledWith(expect.any(String),undefined,{context:{scene:'collection',refs:[ref]}});
  const [bills]=await collectionTargets(w,'云庭当期率差账单');
  next(bills);
  expect(marker()).toBeNull();
  await screen.findByText('B-67');
  expect(marker()?.getAttribute('data-guide-target')).toBe('s2');
  expect(marker()?.textContent).toContain('应收.csv');
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(get.mock.calls.filter(([url])=>url.includes('/drill?')).map(([url])=>url))
    .toEqual([path+'/drill?run_id=saved&index=34&part=rate&page=1']);
  fireEvent.click(screen.getByRole('button',{name:'核对这一分项'}));
  expect(ask).toHaveBeenLastCalledWith(expect.any(String),undefined,{context:{scene:'collection',refs:[{...ref,part:'rate'}]}});
  expect(reject).not.toHaveBeenCalled();
  expect(get.mock.calls.every(([,init])=>!init?.method || init.method==='GET')).toBe(true);
});

it('opens only the selected budget cells or source rows, including budgets without any matching actual bills',async()=>{
  const budgetOnly={project:'北苑',stage:'当期',level:'项目',budget_rows:[42],reason:'未匹配实际账单'};
  const get=serve({...run,drill_available:false,result:{...run.result,details:[...run.result.details,budgetOnly]}});
  const [budget]=await collectionTargets(w,'云庭当期预算来源');
  expect((await collectionTargets(w,'云庭当期收缴预算来自哪里'))[0].params).toEqual(budget.params);
  const {reject,next}=guide(budget);
  await waitFor(()=>expect(marker()?.querySelector('details')?.open).toBe(true));
  expect(marker()?.textContent).toContain('K7');
  expect(marker()?.textContent).toContain('K8');
  const [legacy]=await collectionTargets(w,'北苑预算来源');
  expect(legacy.params).not.toHaveProperty('part');
  next(legacy);
  await waitFor(()=>expect(marker()?.textContent).toContain('42'));
  expect(marker()?.querySelector('details')?.open).toBe(true);
  expect(screen.queryByText(/K7/)).toBeNull();
  await expect(collectionTargets(w,'北苑实际账单')).rejects.toThrow(/实际账单/);
  expect(get.mock.calls.some(([url])=>url.includes('/drill?'))).toBe(false);
  expect(reject).not.toHaveBeenCalled();
});

it.each([{id:'new'},{period_result_id:'w2'},{basis_outdated:true},{finance_basis_id:'b2'},{drill_available:false},
  {result:{...run.result,details:run.result.details.map(r=>({...r,city:'南京'}))}},
  {result:{...run.result,details:run.result.details.map(r=>({...r,rate:null}))}}])(
  'rejects a changed run, row or part before drilling (%#)',async(change)=>{
    serve(run);
    const [target]=await collectionTargets(w,'云庭当期率差账单');
    const get=serve({...run,...change});
    const {reject}=guide(target);
    await waitFor(()=>expect(reject).toHaveBeenCalledWith('s1',expect.any(String)));
    expect(marker()).toBeNull();
    expect(get.mock.calls.some(([url])=>url.includes('/drill?'))).toBe(false);
  });

it.each([()=>Response.json({detail:'账单已过期'},{status:409}),()=>Response.json({...bill,total:0,rows:[]})])(
  'does not mark failed or empty bill evidence as reached (%#)',async(response)=>{
    serve(run,async()=>response());
    const [target]=await collectionTargets(w,'云庭当期账单');
    const {reject}=guide(target);
    await waitFor(()=>expect(reject).toHaveBeenCalledWith('s1',expect.stringContaining('账单')));
    expect(marker()).toBeNull();
  });


it('keeps the selected bill table visible while waiting for another page of the same scope',async()=>{
  const page1={...bill,total:2,page_size:1};
  let finish!:(res:Response)=>void;
  const nextPage=new Promise<Response>(ok=>{finish=ok;});
  const drill=vi.fn().mockResolvedValueOnce(Response.json(page1)).mockReturnValueOnce(nextPage);
  serve(run,drill);
  const [target]=await collectionTargets(w,'云庭当期收缴偏差的实际账单');
  const {reject}=guide(target);
  await screen.findByText('B-67');
  const table=marker();
  fireEvent.click(screen.getByRole('button',{name:'下一页'}));
  await waitFor(()=>expect(drill).toHaveBeenCalledTimes(2));
  expect(marker()).toBe(table);
  expect(table?.getAttribute('aria-busy')).toBe('true');
  finish(Response.json({...page1,page:2,rows:[{...bill.rows[0],bill_id:'B-68',line:68}]}));
  await screen.findByText('B-68');
  expect(marker()).toBe(table);
  expect(screen.queryByText('B-67')).toBeNull();
  expect(reject).not.toHaveBeenCalled();
});

it('does not let a slow drill mark a later guided step or reject it on a late failure',async()=>{
  let finish!:(res:Response)=>void;
  const drill=vi.fn(()=>new Promise<Response>(ok=>{finish=ok;}));
  serve(run,drill);
  const [bills]=await collectionTargets(w,'云庭当期收缴偏差的实际账单');
  const [budget]=await collectionTargets(w,'南山收缴预算来源');
  const {reject,next}=guide(bills);
  await waitFor(()=>expect(drill).toHaveBeenCalledTimes(1));
  expect(marker()).toBeNull();
  next(budget);
  finish(Response.json({detail:'旧账单获取失败'},{status:409}));
  await waitFor(()=>expect(marker()?.getAttribute('data-guide-target')).toBe('s2'));
  expect(marker()?.textContent).toContain('K7');
  expect(reject).not.toHaveBeenCalled();
});

it('binds the suggested bill lookup to the chosen tied project and verifies it before and after locating its table',async()=>{
  const calls=serve(run);
  const go=vi.fn(), ask=vi.fn();
  const workspace:Workspace={...w,go,ask,page:pages.find(p=>p.id==='ops/gap')!};
  render(<GuidedWorkspace w={workspace} launch={vi.fn()} close={vi.fn()}>
    <GuidePanel w={workspace} initial=""/>
    <GuideProgress/>
    <main className="wa-page" data-guide-page="ops/gap">
      <CollectionToolkit taskId="task" tool="gap" windowId="w1" basisId="b1" ask={ask}/>
    </main>
  </GuidedWorkspace>);
  fireEvent.click(screen.getByRole('button',{name:'查看收缴偏差最大的项目及实际账单'}));
  const choices=await screen.findAllByText('定位到这里');
  expect(choices).toHaveLength(2);
  expect(go).not.toHaveBeenCalled();
  fireEvent.click(choices[1]);
  await screen.findByText('完成引导',{},{timeout:5000});
  expect(go).toHaveBeenCalledWith('ops/gap');
  expect(screen.getByText('B-67').closest('[data-guide-target].wa-guided-focus')).toBeTruthy();
  const posts=calls.mock.calls.filter(([,opts])=>opts?.method==='POST');
  expect(posts.map(([url])=>url)).toEqual(['/api/guidance/verify','/api/guidance/verify']);
  const [before,after]=posts.map(([,opts])=>JSON.parse(String(opts!.body)));
  expect(before).toMatchObject({kind:'collection',page:'ops/gap',taskId:'task',periodResultId:'w1',
    params:{view:'bills',project:'西园',runId:'saved',index:'4',part:'difference'}});
  expect(after).toEqual({...before,proof:'verified'});
  expect(ask).not.toHaveBeenCalled();
});
