import { createContext, useCallback, useContext, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { RiCompass3Line } from '@remixicon/react';
import { Button } from '@/components/boardui/base/buttons/button.js';
import { message, request, type Workspace } from '../api.js';
import type { PageId } from '../menu.js';
import { GuideContext, type GuidePlan, type GuideStep } from './contract.js';
import { available, validate } from './plans.js';
import './guide.css';

type State = {
  scope:string; plan:GuidePlan; origin:PageId; position:number; step:GuideStep;
  phase:'checking'|'locating'|'ready'|'failed'; proof?:string; error?:string;
};
const Progress = createContext<ReactNode>(null);
export function GuideProgress() { return useContext(Progress); }
type Verify = {kind:string; page:string; proof:string};
async function verify(w:Workspace, step:GuideStep, proof?:string) {
  validate(w, step);
  const business = step.kind !== 'admin' && w.period;
  const result = await request<Verify>('/api/guidance/verify',w.session,{
    kind:step.kind,page:step.page,params:step.params,proof,
    ...(business && {taskId:w.task?.id,periodResultId:w.period?.id}),
  });
  if (result.kind !== step.kind || result.page !== step.page || !result.proof || (proof && result.proof !== proof))
    throw new Error('目标与校验结果不匹配，请重新选择。');
  return result.proof;
}

// Only the destination component can mark its own verified business object.
// No selector, URL or executable action comes from user text or model output.
function locate(step:GuideStep) {
  const main = document.querySelector<HTMLElement>('main[data-guide-page]');
  if (!main || main.dataset.guidePage!==step.page || main.querySelector(':scope > .wa-error')) return null;
  if (step.kind==='page') {
    if (!main.childElementCount || main.querySelector(':scope > [role="status"],:scope > [role="alert"]')) return null;
    if (step.exercise==='issue') return main.querySelector<HTMLElement>('.di-review');
    if (step.exercise==='reconcile') return main.querySelector<HTMLElement>('[data-guide-reconciled]');
    return main.querySelector<HTMLElement>('h2, h3, .wa-card, table') ?? main;
  }
  return [...main.querySelectorAll<HTMLElement>('[data-guide-target]')].find(el=>
    el.dataset.guideTarget===step.id && !el.closest('[hidden],[inert]')) ?? null;
}

function highlight(node:HTMLElement) {
  node.scrollIntoView?.({block:node.clientHeight>400?'start':'center',inline:'nearest'});
  node.classList.add('wa-guided-focus');
}

export function GuidedWorkspace({w,launch,close,children}:{
  w:Workspace; launch:(query?:string)=>void; close:()=>void; children:ReactNode;
}) {
  const [state,set] = useState<State>();
  const scope = JSON.stringify([w.session.workspaceId,w.session.user.id,w.session.user.role,
    w.session.user.role==='admin' ? null : [w.period?.id,w.task?.id],w.readOnly,w.session.user.organizations]);
  const flow = state?.scope===scope ? state : undefined;
  const latest = useRef({w,close,scope});
  const sequence = useRef(0);
  const stop = useCallback(()=>{sequence.current++;set(undefined);},[]);
  useLayoutEffect(()=>{ latest.current={w,close,scope}; });
  useLayoutEffect(()=>{return ()=>{sequence.current++;};},[scope]);
  useLayoutEffect(()=>{ if(state && state.scope!==scope) stop(); },[scope,state,stop]);
  const reject = useCallback((id:string,reason:string)=>{
    set(prev=>prev?.step.id===id && prev.phase!=='failed' ? {...prev,phase:'failed',error:reason} : prev);
  },[]);
  const advance = useCallback(async (plan:GuidePlan, position:number, origin:PageId) => {
    const ticket=++sequence.current;
    const {w,scope,close}=latest.current;
    const from=w.page.id;
    const target=plan.steps[position];
    if (!target) return;
    const step:GuideStep = {...target,params:target.params ?? {},id:'guide-'+ticket};
    const base={scope,plan,origin,position,step};
    close();
    set({...base,phase:'checking'});
    try {
      const proof=await verify(w,step);
      if (sequence.current!==ticket) return;
      if (latest.current.w.page.id!==from) {stop();return;}
      set({...base,phase:'locating',proof});
      w.go(step.page);
    } catch(e) { reject(step.id,message(e)); }
  },[reject,stop]);
  const start = useCallback((plan:GuidePlan)=>{void advance(plan,0,latest.current.w.page.id);},[advance]);
  const step = flow && (flow.phase==='locating' || flow.phase==='ready') && flow.step.page===w.page.id
    ? flow.step : undefined;
  useLayoutEffect(()=>{
    if (!flow || flow.phase==='checking' || flow.phase==='failed') return;
    if (!step) {stop();return;}
    const {proof}=flow;
    let live=true, checking=false;
    let marked:HTMLElement|null=null;
    const fail=(text:string)=>{if(live)reject(step.id,text);};
    const mark=(node:HTMLElement)=>{
      if (marked!==node) {
        marked?.classList.remove('wa-guided-focus');
        marked=node;
        highlight(node);
      }
    };
    const inspect=() => {
      const node=locate(step);
      if (!node) {
        if (flow.phase==='ready') fail('已定位的内容发生变化，请重新定位。');
        return;
      }
      if (flow.phase==='ready') { mark(node);return; }
      if (checking) return;
      checking=true;
      void verify(latest.current.w,step,proof).then(()=>{
        if (!live) return;
        if (!locate(step)) {fail('目标已更新，请重新定位。');return;}
        set(old=>old===flow ? {...flow,phase:'ready'} : old);
      },e=>fail(message(e)));
    };
    const observer=new MutationObserver(inspect);
    const container=document.querySelector('.wa-page');
    if (container) observer.observe(container,{childList:true,subtree:true,attributes:true,
      attributeFilter:['data-guide-target','data-guide-reconciled','hidden','inert']});
    inspect();
    const timeout=flow.phase==='locating' && !step.exercise ? window.setTimeout(
      ()=>fail('未找到可核对的目标。请检查资料和筛选条件，再重试。'),20000) : undefined;
    return ()=>{live=false; observer.disconnect(); clearTimeout(timeout); marked?.classList.remove('wa-guided-focus');};
  },[flow,step,reject,stop]);
  const last=flow && flow.position===flow.plan.steps.length-1;
  const progress=flow && <section className="wa-guide-progress" aria-label="操作引导">
    <RiCompass3Line size={20} aria-hidden/>
    <div aria-live="polite">
      <small>{flow.plan.steps.length>1 && flow.plan.title+' · '}{flow.position+1} / {flow.plan.steps.length}
        {' · '}{flow.phase==='checking'?'校验中':flow.phase==='locating'?flow.step.exercise?'等你操作':'正在定位':
          flow.phase==='failed'?'引导暂停':'已定位'}</small>
      <strong>{flow.step.label}</strong>
      {flow.error ? <span role="alert">{flow.error}</span> : flow.step.instruction && <span>{flow.step.instruction}</span>}
    </div>
    <div className="wa-actions">
      {flow.position>0 && <Button variant="ghost" size="small" onClick={()=>void advance(flow.plan,flow.position-1,flow.origin)}>上一步</Button>}
      {flow.phase==='failed' && <Button size="small" variant="secondary" onClick={()=>void advance(flow.plan,flow.position,flow.origin)}>重新定位</Button>}
      {flow.phase==='ready' && <Button size="small" onClick={()=>last ? stop() : void advance(flow.plan,flow.position+1,flow.origin)}>{last?'完成引导':'下一步'}</Button>}
      {flow.origin!==w.page.id && <Button size="small" variant="ghost" onClick={()=>{stop();w.go(flow.origin);}}>返回起点</Button>}
      <Button size="small" variant="ghost" onClick={stop}>退出引导</Button>
    </div>
  </section>;
  return <GuideContext.Provider value={{step,start,reject,launch:available(w)?launch:undefined}}>
    <Progress.Provider value={progress}>{children}</Progress.Provider>
  </GuideContext.Provider>;
}
