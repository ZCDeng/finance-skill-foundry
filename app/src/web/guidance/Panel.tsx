import { useEffect, useRef, useState } from 'react';
import { RiArrowRightLine, RiCompass3Line } from '@remixicon/react';
import { Button } from '@/components/boardui/base/buttons/button.js';
import { Textarea } from '@/components/ui/textarea.js';
import { ThinkingLoader } from '@/components/affectui/thinking-loader-clean.js';
import { message, periodTitle, type Workspace } from '../api.js';
import { useGuidance, type GuidePlan } from './contract.js';
import { findPlans, fallbackPage, shortcuts, single, view } from './plans.js';

export function GuidePanel({w, initial}:{w:Workspace;initial:string}) {
  const guide=useGuidance();
  const [query,type]=useState(initial);
  const [results,show]=useState<GuidePlan[]>();
  const [pending,wait]=useState(false);
  const [problem,report]=useState('');
  const [limit,more]=useState(12);
  const serial=useRef(0);
  const box=useRef<HTMLTextAreaElement>(null);
  function reset(value:string) {
    serial.current++;
    type(value);report('');show(undefined);wait(false);more(12);
  }
  async function search(q:string) {
    if (!q.trim()) return;
    reset(q);wait(true);
    const ticket=serial.current;
    try {
      const choices=await findPlans(w,q);
      if (serial.current===ticket) {
        show(choices);
        if (!choices.length) report('没有找到匹配项。请尝试具体的页面名、异常规则或项目名称。');
      }
    } catch(e) {
      if (serial.current===ticket) report(message(e));
    } finally {if (serial.current===ticket) wait(false);}
  }
  useEffect(()=>{
    box.current?.focus();
    if (initial) void search(initial);
    return ()=>{serial.current++;};
  },[initial]);
  const fallback=!w.period ? view('data') :
    fallbackPage(query)?.page==='ops/gap' && w.basis?.status!=='confirmed' ? view('fin/basis') : fallbackPage(query);
  return <section className="wa-guide-panel" aria-label="操作助手">
    <div className="wa-guide-body">
      <div className="wa-guide-title"><RiCompass3Line size={20} aria-hidden/><h3>带我核对</h3></div>
      <p>{w.period ? periodTitle(w.period) : '尚未选择期间'} · 仅查找当前身份可见的资料</p>
      <form onSubmit={e=>{e.preventDefault();void search(query);}}>
        <Textarea ref={box} aria-label="查找页面或业务记录" rows={3} maxLength={220} value={query}
          onChange={e=>reset(e.target.value)} placeholder="如：查看账单无对应房产，或查看营业收入预算差异的来源"
          onKeyDown={e=>{if(e.key==='Enter' && !e.shiftKey && !e.nativeEvent.isComposing){e.preventDefault();void search(query);}}}/>
        <div className="wa-split">
          <small>在本站查找，不发送给模型</small>
          <Button type="submit" size="small" disabled={pending || !query.trim()}>查找</Button>
        </div>
      </form>
      <div className="wa-actions">{shortcuts.map(s=><Button size="small" variant="secondary" key={s}
        onClick={()=>void search(s)}>{s}</Button>)}</div>
      {pending && <ThinkingLoader label="正在处理"/>}
      {problem && <div className="wa-guide-note"><p role="alert">{problem}</p>
        {fallback && <Button variant="secondary" size="small" onClick={()=>guide?.start(single(fallback))}>打开{fallback.label}</Button>}
      </div>}
      {results && results.length>0 && <div className="wa-guide-options">
        <small role="status">{results.length>1 ? '找到 '+results.length+' 个匹配项，请选择目标。' : '请核对目标，再开始操作。'}</small>
        {results.slice(0,limit).map((plan,i)=><div className="wa-guide-option" key={i}>
          <strong>{plan.title}</strong>
          {plan.steps.length>1 ? <ol>{plan.steps.map((s,j)=><li key={j}>{j+1}. {s.label}</li>)}</ol> :
            <p>{plan.steps[0].instruction}</p>}
          <Button size="small" trailingIcon={RiArrowRightLine} onClick={()=>guide?.start(plan)}>
            {plan.steps.length>1?'开始引导':'定位到这里'}</Button>
        </div>)}
        {results.length>limit && <Button variant="ghost" size="small" onClick={()=>more(limit+12)}>显示更多</Button>}
      </div>}
      {!pending && !problem && !results && <div className="wa-guide-note">
        <strong>可以这样问</strong>
        {['打开财务基数','查看账单无对应房产','查看收缴偏差最大的项目及实际账单','查看营业收入预算差异的来源'].map(s=>
          <button key={s} type="button" onClick={()=>void search(s)}>{s}<RiArrowRightLine size={15} aria-hidden/></button>)}
      </div>}
    </div>
  </section>;
}
