// @vitest-environment jsdom
import { StrictMode, type ReactNode } from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { installWebBridge } from '../src/bridge.js';
import { createWebBridge } from '../src/lib/webBridge.js';
import { WebApp } from '../src/web/WebApp.js';
import type { Ask, Workspace } from '../src/web/api.js';
import type { FinanceIntent, TurnContext } from '../src/types/financeContext.js';

let ask: Ask;
vi.mock('../src/web/Pages.js', () => ({
  PageContent: ({w}:{w:Workspace}) => {
    ask = w.ask;
    return <output>{w.task?.id} · {w.period?.id}</output>;
  },
}));
vi.mock('../src/web/Navigation.js', () => ({
  Navigation: ({children,onAssistant}:{children:ReactNode; onAssistant:()=>void}) =>
    <><button id="assistant-trigger" onClick={onAssistant}>助手</button>{children}</>,
}));

const session = {workspaceId:'north', user:{id:'owner',role:'manager' as const},csrfToken:'local-csrf'};
const tasks = [{id:'month',kind:'monthly',period:'2026-08'}, {id:'topic',kind:'topic'}];
const windows = [2,1].map(version => ({id:'p'+version,task_id:'month',period:'2026-08',version}));
const route = (version=2) => '/w/north/p/2026-08/fin?version='+version;
const selection: FinanceIntent = {scene:'variance',refs:[{kind:'run',runId:'profit',row:0,column:'delta',label:'本地提示'}]};
const shortcuts = [{id:'readiness',prompt:'核对资料',label:'资料体检',keywords:[],section:'分析'}];
const state = {drafts:[{id:'older',seq:6,title:'复核稿'},{id:'newer',seq:9,title:'定稿'}],task_id:'month'};
const button = (name:string) => screen.getByRole('button',{name});
const editor = () => screen.findByRole<HTMLTextAreaElement>('textbox',{name:'消息'});
const json = (data:unknown,status=200) => Response.json(data,{status});
function deferred() {
  let release!:(value:Response) => void;
  const response = new Promise<Response>(resolve => {release=resolve;});
  return {response,release};
}

function setup({topic=false, bound=false, noModel=false, version=2, viewer=false}={}) {
  const id = topic ? 'topic' : 'month';
  const periodResultId = topic && !bound ? undefined : 'p' + version;
  const thread = {taskId:id,sessionId:'mine',preset:viewer ? 'viewer' : 'analysis',periodResultId,title:'我的对话'};
  const shared = {...thread,sessionId:'team',shared:true,title:'共享对话'};
  const calls: {url:string; body:Record<string,unknown>; headers?:HeadersInit}[] = [];
  const handlers: Record<string,() => Response | Promise<Response>> = {};
  const sent = (name:string) => calls.filter(c => c.url.endsWith(name));
  const rpc = (name:string) => sent('/bridge/'+name).map(c => c.body.args as [string,TurnContext & {context?:TurnContext;text?:string}, {context:TurnContext}]);
  const received = (sid='mine') => ({...thread,sessionId:sid,seat:thread.preset,shortcuts,events:[],
    memberId:'owner',pending:0,running:false,shared:sid==='team'});
  const preview = (input:TurnContext) => ({fingerprint:'fp-'+(input.refs?.map(ref=>ref.kind).join('-') || 'empty'),
    scene:input.shortcutId ? 'intake' : input.scene ?? 'custom',periodResultId,contextRevision:1,
    labels:input.refs?.map(ref=>'核定 · '+ref.kind) ?? [],warnings:['尚未核实现金流']});
  vi.stubGlobal('fetch',async(url:string,init?:RequestInit) => {
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : {};
    calls.push({url,body,headers:init?.headers});
    const method = url.split('/').at(-1)!.split('?')[0];
    if (handlers[method]) return handlers[method]();
    switch(method) {
      case 'session': return json(session);
      case 'tasks': return json(tasks);
      case 'period-results': return json({windows,tasks});
      case 'basis': return json({status:'confirmed'});
      case 'publications': return json({publications:[]});
      case 'view': return json({state,dashboard:null,reports:[]});
      case 'financeCall': return json({dashboard:null});
      case 'analysisState': return json({...state,task_id:id});
      case 'agentResume': return json(thread);
      case 'harnessOpen': return json({...thread,draft:body.args[2]?.verbatim,submitted:body.args[2]?.submit});
      case 'providersList': return json({providers:noModel ? [] : [{id:'p',label:'本地',models:[{modelId:'m'}]}]});
      case 'agentHistory': return json(received(body.args[0]));
      case 'threads': return json(init?.method==='POST' ? shared : [thread,shared,{...thread,sessionId:'bad',periodResultId:'wrong',title:'不可见'}]);
      case 'assistant-context': return json(preview(body));
      case 'agentSend': return json({submitted:true});
      case 'files': return json({path:'upload'});
      case 'agentAttach': return json(['attached']);
      default: throw new Error('Unexpected request '+url);
    }
  });
  const api=createWebBridge();
  api.onAgentEvent=() => () => {};
  installWebBridge(api);
  history.replaceState(null,'',topic ? '/w/north/topics/topic' : route(version));
  render(<StrictMode><WebApp session={viewer ? {...session,user:{id:'viewer',role:'viewer'}} : session}/></StrictMode>);
  return {rpc,sent,handlers,received,preview};
}

beforeEach(() => {
  vi.stubGlobal('matchMedia',() => ({matches:false,addEventListener:vi.fn(),removeEventListener:vi.fn()}));
});
afterEach(() => {cleanup(); window.localStorage.clear(); vi.unstubAllGlobals();});

it('previews only, acknowledges after editor receipt, then sends the authorized version and removable selection',async()=>{
  const {handlers,sent,rpc,received} = setup();
  await screen.findByText('month · p2');
  const gate=deferred();
  handlers.agentHistory=()=>gate.response;
  const accepted=vi.fn();
  const opening=ask('核对差额',undefined,{context:selection,requireAck:true}).then(accepted);
  await waitFor(()=>expect(rpc('agentHistory')).toHaveLength(1));
  const request=sent('/assistant-context')[0];
  expect(new Headers(request.headers).get('X-CSRF-Token')).toBe('local-csrf');
  expect(request.body).toEqual({...selection,periodResultId:'p2'});
  expect(rpc('harnessOpen')[0][2].context).toEqual({...request.body,fingerprint:'fp-run',expectedContextRevision:1});
  expect(accepted).not.toHaveBeenCalled();
  gate.release(json(received()));
  const field=await editor();
  await opening;
  expect(field.value).toBe('核对差额');
  expect(accepted).toHaveBeenCalledOnce();
  expect(rpc('agentSend')).toHaveLength(0);
  const overview=within(screen.getByRole('region',{name:'已选资料'}));
  expect(overview.getByText('核定 · run')).toBeTruthy();
  expect(overview.getByText(/对齐实际数和预算数/)).toBeTruthy();
  expect(screen.queryByText('想先核对什么？')).toBeNull();
  expect(screen.queryByText('本地提示')).toBeNull();
  expect(screen.getByText('尚未核实现金流')).toBeTruthy();
  fireEvent.change(field,{target:{value:'仅核对本月差额'}});
  fireEvent.click(button('发送'));
  await waitFor(()=>expect(field.value).toBe(''));
  expect(rpc('agentSend')[0][1]).toMatchObject({text:'仅核对本月差额',context:rpc('harnessOpen')[0][2].context});
  expect(screen.queryByText('核定 · run')).toBeNull();
});

it('never acknowledges a refused preview, missing history or rejected automatic submission', async()=>{
  const {handlers,rpc}=setup();
  await screen.findByText('month · p2');
  handlers['assistant-context']=()=>json({detail:'资料失效'},409);
  await expect(ask('原始问题',undefined,{context:selection,requireAck:true})).rejects.toThrow('资料失效');
  expect(rpc('harnessOpen')).toHaveLength(0);
  expect((await screen.findByLabelText<HTMLTextAreaElement>('未转交的问题')).value).toBe('原始问题');
  await expect(ask('原始问题',undefined,{context:selection})).resolves.toBeUndefined();
  delete handlers['assistant-context'];
  handlers.agentHistory=()=>json({detail:'无权读取对话'},403);
  await expect(ask('原始问题',undefined,{context:selection,requireAck:true})).rejects.toThrow('无权读取对话');
  handlers.harnessOpen=()=>json({sessionId:'mine',taskId:'month',periodResultId:'p2',submitted:false,blockedReason:'模型未配置'});
  await expect(ask('原始问题',undefined,{context:selection,submit:true,requireAck:true})).rejects.toThrow('模型未配置');
  expect(rpc('harnessOpen').at(-1)?.[2].context.fingerprint).toBe('fp-run');
  expect(rpc('agentSend')).toHaveLength(0);
});

it('rejects a late preview and a stale callback after switching the same task to a read-only version',async()=>{
  const {handlers,sent,rpc,preview}=setup();
  const gate=deferred();
  await screen.findByText('month · p2');
  handlers['assistant-context']=()=>gate.response;
  const oldAsk=ask;
  const result=oldAsk('新版本问题',undefined,{requireAck:true,context:selection}).catch(error=>error);
  await waitFor(()=>expect(sent('/assistant-context')).toHaveLength(1));
  act(()=>{history.pushState(null,'',route(1)); window.dispatchEvent(new PopStateEvent('popstate'));});
  await screen.findByText('month · p1');
  gate.release(json(preview(selection)));
  expect(await result).toBeInstanceOf(Error);
  await expect(oldAsk('迟到',undefined,{requireAck:true})).rejects.toThrow();
  await expect(ask('旧版',undefined,{requireAck:true})).rejects.toThrow();
  expect(rpc('harnessOpen')).toHaveLength(0);
  expect(await screen.findByText('当前为只读模式')).toBeTruthy();
  expect(screen.queryByDisplayValue('新版本问题')).toBeNull();
});

it('isolates private and shared drafts, filters older threads and binds creation and resume to the monthly version',async()=>{
  const {sent,rpc}=setup();
  await screen.findByText('month · p2');
  fireEvent.click(button('助手'));
  fireEvent.change(await editor(),{target:{value:'私有草稿'}});
  expect(rpc('agentResume')[0]).toEqual(['month',{periodResultId:'p2'}]);
  expect(sent('/threads?periodResultId=p2').length).toBeGreaterThan(0);
  expect(screen.queryByText(/不可见/)).toBeNull();
  fireEvent.click(button('新建对话'));
  fireEvent.change(screen.getByLabelText('对话名称'),{target:{value:'团队草稿'}});
  fireEvent.click(screen.getByRole('checkbox',{name:'与团队共享'}));
  fireEvent.click(button('创建共享对话'));
  await waitFor(()=>expect(sent('/threads')[0]?.body).toEqual({title:'团队草稿',shared:true,periodResultId:'p2'}));
  expect((await editor()).value).toBe('');
  fireEvent.change(screen.getByLabelText('切换对话'),{target:{value:'mine'}});
  expect((await editor()).value).toBe('私有草稿');
});

it.each([false,true])('omits the monthly selection for a topic even if the server binds it to its own window (%s)',async bound=>{
  const {sent,rpc}=setup({topic:true,bound});
  await screen.findByText('topic · p2');
  fireEvent.click(button('助手'));
  await editor();
  expect(rpc('agentResume')[0]).toEqual(['topic']);
  expect(sent('/threads').length).toBeGreaterThan(0);
  fireEvent.click(button('资料体检'));
  await screen.findByText('尚未核实现金流');
  expect(sent('/assistant-context')[0].body).toEqual({shortcutId:'readiness'});
  fireEvent.click(button('发送'));
  await waitFor(()=>expect(rpc('agentSend')).toHaveLength(1));
  expect(rpc('agentSend')[0][1].context).toEqual({shortcutId:'readiness',fingerprint:'fp-empty',expectedContextRevision:1});
});

it('selects a specific immutable draft revision and keeps the question when the fingerprint changes',async()=>{
  const {handlers,sent,rpc,preview}=setup();
  await screen.findByText('month · p2');
  fireEvent.click(button('助手'));
  const field=await editor();
  fireEvent.change(field,{target:{value:'核对§'}});
  const menu=await screen.findByRole('dialog',{name:'选择文稿修订'});
  fireEvent.click(within(menu).getByText(/修订 6/));
  await screen.findByLabelText('移除修订引用');
  await screen.findByText('核对要点');
  expect(sent('/assistant-context')[0].body).toEqual({scene:'report',periodResultId:'p2',refs:[{kind:'draft',draftId:'older',revision:6}]});
  handlers.agentSend=()=>json({detail:'资料已变化'},409);
  handlers['assistant-context']=()=>json({...preview({}),fingerprint:'changed'});
  fireEvent.click(button('发送'));
  await screen.findByText(/资料版本已变化/);
  expect(field.value).toBe('核对');
  expect(rpc('agentSend')[0][1]).toMatchObject({text:'核对',context:{fingerprint:'fp-draft'}});
  fireEvent.click(button('移除修订引用'));
  await waitFor(()=>expect(sent('/assistant-context').at(-1)?.body).toEqual({scene:'report',periodResultId:'p2'}));
});

it('retains selected evidence without a model and does not expose it to the viewer path',async()=>{
  const {rpc}=setup({noModel:true});
  await screen.findByText('month · p2');
  await ask('核对原表',undefined,{context:selection,requireAck:true});
  const field=await editor();
  await screen.findByText(/暂无可用模型/);
  fireEvent.keyDown(field,{key:'Enter'});
  expect(field.value).toBe('核对原表');
  expect(rpc('agentSend')).toHaveLength(0);
  cleanup();
  const viewer=setup({viewer:true});
  await screen.findByText('month · p2');
  fireEvent.click(button('助手'));
  await editor();
  expect(screen.queryByLabelText('添加附件')).toBeNull();
  expect(screen.queryByText('核定 · run')).toBeNull();
  expect(viewer.sent('/assistant-context')).toHaveLength(0);
});

function dropFile() {
  fireEvent.drop(document.querySelector('.fa-chat-composer')!,{
    dataTransfer:{files:[new File(['amount\n10'],'收入.csv')]},
  });
}

it('attaches to the selected session, ignores a removed preview and clears a bound file only on admission',async()=>{
  const {rpc,sent,handlers,preview}=setup();
  await screen.findByText('month · p2');
  fireEvent.click(button('助手'));
  const field=await editor();
  fireEvent.change(field,{target:{value:'读取表头'}});
  const gate=deferred();
  handlers['assistant-context']=()=>gate.response;
  dropFile();
  fireEvent.click(await screen.findByLabelText('移除引用 · 收入.csv'));
  expect(rpc('agentAttach')[0]).toEqual(['month',['upload'],'mine']);
  const first=sent('/assistant-context')[0].body;
  expect(first).toMatchObject({periodResultId:'p2',refs:[{kind:'attachment',path:'attached'}]});
  await act(async()=>gate.release(json(preview(first))));
  expect(screen.queryByText('核定 · attachment')).toBeNull();
  delete handlers['assistant-context'];
  dropFile();
  await screen.findByLabelText('移除引用 · 核定 · attachment');
  handlers.agentSend=()=>json({submitted:false,blockedReason:'暂时无法接收'});
  fireEvent.click(button('发送'));
  await screen.findByText('暂时无法接收');
  await screen.findByLabelText('移除引用 · 核定 · attachment');
  expect(field.value).toBe('读取表头');
  delete handlers.agentSend;
  fireEvent.click(button('发送'));
  await waitFor(()=>expect(field.value).toBe(''));
  expect(rpc('agentSend')[1][1].context).toMatchObject({...first,fingerprint:'fp-attachment'});
  expect(screen.queryByText('核定 · attachment')).toBeNull();
});

it.each([true,false])('applies a late acknowledgement to its own thread only (submitted=%s)',async submitted=>{
  const {rpc,handlers}=setup();
  await screen.findByText('month · p2');
  await ask('未收到回执',undefined,{context:selection,requireAck:true});
  const gate=deferred();
  handlers.agentSend=()=>gate.response;
  fireEvent.click(button('发送'));
  await waitFor(()=>expect(rpc('agentSend')).toHaveLength(1));
  fireEvent.change(screen.getByLabelText('切换对话'),{target:{value:'team'}});
  const team=await editor();
  expect(team.value).toBe('');
  fireEvent.change(team,{target:{value:'共享讨论'}});
  await act(async()=>gate.release(json({submitted})));
  expect(team.value).toBe('共享讨论');
  expect(screen.queryByText('核定 · run')).toBeNull();
  fireEvent.change(screen.getByLabelText('切换对话'),{target:{value:'mine'}});
  expect((await editor()).value).toBe(submitted ? '' : '未收到回执');
  if (submitted) expect(screen.queryByLabelText('移除引用 · 核定 · run')).toBeNull();
  else await screen.findByLabelText('移除引用 · 核定 · run');
  expect(rpc('agentSend')).toHaveLength(1);
});

it('removes only the admitted selection when a closed conversation holds multiple drafts',async()=>{
  const {rpc,handlers}=setup();
  await screen.findByText('month · p2');
  await ask('先保留',undefined,{context:selection,requireAck:true});
  const context:FinanceIntent={scene:'report',refs:[{kind:'draft',draftId:'older',revision:6}]};
  await ask('提交这份',undefined,{context,requireAck:true});
  const gate=deferred();
  handlers.agentSend=()=>gate.response;
  fireEvent.click(button('发送'));
  await waitFor(()=>expect(rpc('agentSend')).toHaveLength(1));
  fireEvent.click(button('关闭助手'));
  await act(async()=>gate.release(json({submitted:true})));
  fireEvent.click(button('助手'));
  expect((await editor()).value).toBe('先保留');
  await screen.findByLabelText('移除引用 · 核定 · run');
  expect(screen.queryByRole('button',{name:/切换草稿/})).toBeNull();
});

it('keeps an edited draft when the prior send is admitted after reopening',async()=>{
  const {rpc,handlers}=setup();
  await screen.findByText('month · p2');
  await ask('第一稿',undefined,{context:selection,requireAck:true});
  const gate=deferred();
  handlers.agentSend=()=>gate.response;
  fireEvent.click(button('发送'));
  await waitFor(()=>expect(rpc('agentSend')).toHaveLength(1));
  fireEvent.click(button('关闭助手'));
  fireEvent.click(button('助手'));
  const field=await editor();
  fireEvent.change(field,{target:{value:'已更新的问题'}});
  await act(async()=>gate.release(json({submitted:true})));
  fireEvent.click(button('关闭助手'));
  fireEvent.click(button('助手'));
  expect((await editor()).value).toBe('已更新的问题');
  await screen.findByLabelText('移除引用 · 核定 · run');
});

it('rejects on close without waiting for late history and keeps the question available for recovery',async()=>{
  const {rpc,handlers,received}=setup();
  await screen.findByText('month · p2');
  const gate=deferred();
  handlers.agentHistory=()=>gate.response;
  const ack=ask('保留原始问题',undefined,{context:selection,requireAck:true}).catch(error=>error);
  await waitFor(()=>expect(rpc('agentHistory')).toHaveLength(1));
  fireEvent.click(button('关闭助手'));
  expect(await ack).toBeInstanceOf(Error);
  await act(async()=>gate.release(json(received())));
  fireEvent.click(button('助手'));
  expect((await screen.findByLabelText<HTMLTextAreaElement>('未转交的问题')).value).toBe('保留原始问题');
  expect(rpc('agentSend')).toHaveLength(0);
});

it('does not mix two different selections returned for the same session',async()=>{
  setup();
  await screen.findByText('month · p2');
  await ask('第一份草稿',undefined,{context:selection,requireAck:true});
  const second: FinanceIntent = {scene:'report',refs:[{kind:'draft',draftId:'older',revision:6}]};
  await ask('第二份草稿',undefined,{context:second,requireAck:true});
  expect((await editor()).value).toBe('第二份草稿');
  expect(screen.queryByText('核定 · run')).toBeNull();
  fireEvent.click(button('切换草稿 · 2'));
  expect((await editor()).value).toBe('第一份草稿');
  await screen.findByLabelText('移除引用 · 核定 · run');
  expect(screen.queryByText('核定 · draft')).toBeNull();
});

const routes = {
  providers:[{id:'p',label:'本地',models:[{modelId:'finance'},{modelId:'writing'}]}],
  routes:{analysis:{provider:'p',model:'finance'},draft:{provider:'p',model:'writing'}},
};

it('keeps the report route with a selected revision and still respects a manually selected model',async()=>{
  const {handlers,rpc}=setup();
  handlers.providersList=()=>json(routes);
  await screen.findByText('month · p2');
  const context:FinanceIntent={scene:'custom',refs:[{kind:'draft',draftId:'newer',revision:9}]};
  await ask('解释修订',undefined,{context,requireAck:true});
  expect(rpc('harnessOpen')[0][2]).toMatchObject({purpose:'draft'});
  const picker=await screen.findByRole<HTMLSelectElement>('combobox',{name:'对话模型'});
  expect(picker.selectedOptions[0].textContent).toContain('文稿生成 · 本地 · writing');
  fireEvent.change(picker,{target:{value:'0'}});
  fireEvent.click(button('发送'));
  await waitFor(()=>expect(rpc('agentSend')[0]?.[1]).toMatchObject({purpose:'draft',model_profile_id:'p',model:'finance'}));
});

it('does not change the model route of a financial selection when moving to the draft page',async()=>{
  const {handlers,rpc}=setup();
  handlers.providersList=()=>json(routes);
  await screen.findByText('month · p2');
  const context:FinanceIntent={scene:'variance',refs:[{kind:'basis_comparison',beforePeriodId:'p1'}]};
  await ask('核对两版',undefined,{context,requireAck:true});
  await screen.findByText(/对齐同月两版/);
  act(()=>{history.pushState(null,'','/w/north/p/2026-08/reports/drafts?version=2'); window.dispatchEvent(new PopStateEvent('popstate'));});
  const picker=await screen.findByRole<HTMLSelectElement>('combobox',{name:'对话模型'});
  expect(picker.selectedOptions[0].textContent).toContain('财务分析 · 本地 · finance');
  fireEvent.click(button('发送'));
  await waitFor(()=>expect(rpc('agentSend')[0]?.[1]).toMatchObject({purpose:'analysis',context:{...context,periodResultId:'p2'}}));
  expect(rpc('agentSend')[0][1]).not.toHaveProperty('model');
});

it('rejects a history response for another version before rendering or acknowledging the draft',async()=>{
  const {handlers,received,rpc}=setup();
  await screen.findByText('month · p2');
  handlers.agentHistory=()=>json({...received(),periodResultId:'p1',draft:'历史版本的草稿'});
  await expect(ask('新版草稿',undefined,{context:selection,requireAck:true})).rejects.toThrow(/版本/);
  await screen.findByLabelText('未转交的问题');
  expect(screen.queryByDisplayValue('历史版本的草稿')).toBeNull();
  expect(screen.queryByText('核定 · run')).toBeNull();
  expect(rpc('agentSend')).toHaveLength(0);
});

it('queues a selected shortcut in a running shared conversation without silently steering the current turn',async()=>{
  const {handlers,received,rpc}=setup();
  await screen.findByText('month · p2');
  fireEvent.click(button('助手'));
  await editor();
  handlers.agentHistory=()=>json({...received('team'),running:true,canManage:true});
  fireEvent.change(screen.getByLabelText('切换对话'),{target:{value:'team'}});
  const field=await editor();
  fireEvent.click(button('快捷指令'));
  fireEvent.click(await screen.findByRole('option',{name:/资料体检/}));
  await screen.findByText('尚未核实现金流');
  expect(screen.queryByRole('button',{name:'补充'})).toBeNull();
  fireEvent.keyDown(field,{key:'Enter'});
  await waitFor(()=>expect(rpc('agentSend')).toHaveLength(1));
  expect(rpc('agentSend')[0]).toMatchObject(['team',{context:{periodResultId:'p2',shortcutId:'readiness',fingerprint:'fp-empty'}}]);
  expect(rpc('agentControl')).toHaveLength(0);
});
