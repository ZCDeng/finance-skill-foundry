import registry from '../../../foundry/resources/tool_contracts/scenes.json';
import { Button } from '@/components/ui/button.js';
import { UserGuide } from './UserGuide.js';
import { TEMPLATES } from '../views/analysis/dashboardTemplates.js';
import { useRead, unwrap, type Workspace } from './api.js';

export { lessons } from './guideLessons.js';

export function Guide({w}:{w:Workspace}) {
  const template = w.page.id==='library/projects'?'master-map-template-list':'report-template-list';
  const data = useRead(w.task && ['library/reports','library/projects'].includes(w.page.id) ? template+w.task.id : undefined, async()=>{
    const result = unwrap(await w.api.financeCall!(w.task!.id,template,{}));
    return (result.templates ?? []) as {label?:string;name?:string;template_id:string}[];
  });
  if (w.page.id==='library/skills') return <div className="wa-card">{registry.methods.map(([name,scene,shortcutId],i)=>
    <button className="wa-row" key={name} disabled={!w.task || w.readOnly} onClick={()=>void w.ask('请按财务方法 '+name+' 说明适用范围、所需资料和核对步骤。',undefined,
        {context:{scene,...(shortcutId && {shortcutId})}})}>F{String(i+1).padStart(2,'0')}　{name}</button>)}</div>;
  if (w.page.id==='library/boards') return <div className="wa-stack">{TEMPLATES.map(t=>
    <section key={t.id} className="wa-card"><h2>{t.title}</h2><p>{t.summary}</p><p>{t.needs}</p><Button variant="link" onClick={()=>w.go('reports')}>打开看板</Button></section>)}</div>;
  if (w.page.section==='library') return <section className="wa-card">
    {w.page.id==='library/reports' && <p>本月结论 → 财务结果 → 经营情况 → 风险与待决事项</p>}
    {data.error && <p role="alert">{data.error}</p>}
    {!data.data?.length && <p>当前没有可用的模板。</p>}
    {data.data?.map(t=><p key={t.template_id}>{t.label ?? t.name ?? t.template_id}</p>)}
    <Button variant="link" onClick={()=>w.go(w.page.id==='library/projects'?'ops/projects':'reports/drafts')}>打开模板管理</Button>
  </section>;
  const article = new URLSearchParams(window.location.search).get('article');
  return <UserGuide w={w} key={article} article={article}/>;
}
