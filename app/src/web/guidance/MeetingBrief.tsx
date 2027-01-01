import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button.js';
import { DisclosureSummary } from '@/components/Disclosure.js';
import type { FinanceRef } from '../../types/financeContext.js';
import { useAction, type Workspace } from '../api.js';
import { canEdit, menuPath, type PageId } from '../menu.js';
import { useGuidance, type GuideStep } from './contract.js';
import { factStatus, meetingEvidence } from './meetingEvidence.js';
import './meeting-brief.css';

function unavailable(w:Workspace, step:GuideStep) {
  const {user}=w.session;
  const p=w.period;
  if (step.page!=='reports' || w.page.id!=='reports' || Object.keys(step.params ?? {}).length)
    return '请从「准备经营汇报」重新进入草稿。';
  if (!canEdit(user.role) || user.organizations?.length || w.mobile || w.readOnly ||
      (w.task?.lifecycle_status && w.task.lifecycle_status!=='active'))
    return '请使用有编辑权限的财务账号，在电脑上打开当前版本。';
  if (!p || !w.task || p.task_id!==w.task.id || (w.task.period && w.task.period!==p.period) ||
      (w.state && w.state.task_id!==p.task_id) ||
      !w.periods.windows.some(v=>v.id===p.id && v.period===p.period && v.version===p.version && v.task_id===p.task_id))
    return '月度任务与所选期间不符，请重新选择资料。';
  if (!p.sample && w.periods.windows.some(v=>v.period===p.period && v.version>p.version))
    return '本期已有新版本，请切换版本后重新准备。';
  const basis=w.basis as {task_id?:string; window_id?:string; period?:string}|undefined;
  if ((basis?.task_id && basis.task_id!==p.task_id) || (basis?.window_id && basis.window_id!==p.id) ||
      (basis?.period && basis.period!==p.period)) return '财务基数与本版不符，请重新读取。';
  if (w.basisError) return '财务基数读取失败，请刷新后重新准备。';
}

export default function MeetingBrief({w}:{w:Workspace}) {
  const guide=useGuidance();
  const step=guide?.step?.kind==='brief' ? guide.step : undefined;
  const reason=step && unavailable(w,step);
  const reject=guide?.reject;
  useEffect(()=>{
    if (step && reason) reject?.(step.id,reason);
  },[step,reason,reject]);
  if (!step || reason) return null;
  if (!w.state || !w.basis) return <p role="status">正在核对本版运行和签发记录…</p>;
  const brief=meetingEvidence(w);
  // A local edit is valid only for the same recipient, version and evidence, even on an in-place refresh.
  const scope=JSON.stringify([step.id,w.session.workspaceId,w.session.user.id,w.session.user.role,
    w.period!.id,w.task!.id,w.basis.id,w.basis.status,brief.text,brief.topics,brief.reports.map(r=>[r.id,r.content_hash])]);
  return <Editor key={scope} w={w} brief={brief} target={step.id}/>;
}

function Editor({w,brief,target}:{w:Workspace;brief:ReturnType<typeof meetingEvidence>;target:string}) {
  const [draft,setDraft]=useState(brief.text);
  const [edited,setEdited]=useState(false);
  const {pending,error,notice,perform}=useAction();
  const p=w.period!;
  const link=(page:PageId)=>menuPath(page,{ws:w.session.workspaceId,period:p.period,version:String(p.version)});
  const disabled=pending || !draft.trim();
  function handoff() {
    const refs:FinanceRef[]=brief.topics.flatMap(t=>t.facts.map(f=>({
      kind:'run' as const,runId:f.run_id,row:f.row,column:f.column,
    })));
    if (brief.reports.length) refs.push({kind:'draft',draftId:brief.reports[0].id});
    const prompt='请根据所附来源复核下列经营会草稿。区分已认可数字、待核结果与预测，保留缺项和待决事项。只起草，不保存、不签发。\n\n'+draft;
    return w.ask(prompt,undefined,{submit:false,requireAck:true,targetTaskId:p.task_id,context:{scene:'report',refs}});
  }
  async function copy() {
    try { await navigator.clipboard.writeText(draft); }
    catch { throw new Error('复制失败，请在草稿中全选并手动复制。'); }
  }
  return <section className="wa-card wa-stack meeting-brief" aria-label="经营会汇报草稿" data-guide-target={target}>
    <div className="wa-split"><h2>准备经营汇报</h2><span>{p.sample && '示例 · '}{p.period} · v{p.version}</span></div>
    <div className="meeting-brief-grid">
      <div className="meeting-brief-sources">
        {brief.topics.map(t=><section key={t.title}>
          <div className="wa-split"><h3>{t.title}</h3>
            <a href={link(t.page)} target="_blank" rel="noreferrer">{t.page==='fin/basis'?'查看财务基数':'查看'+t.title+'依据'} ↗</a>
          </div>
          {!t.facts.length && <p>{t.gap}</p>}
          {t.facts.map(f=><details key={f.run_id+':'+f.row}>
            <DisclosureSummary>{f.label} <strong>{f.value}</strong> · {factStatus(f)}</DisclosureSummary>
            <p>{f.detail}</p>
            <p>运行 {f.run_id.slice(0,8)} · 第 {f.row+1} 行 · {f.column}</p>
            {!f.forecast && <Button type="button" variant="link" onClick={()=>w.openSource({run_id:f.run_id,row:f.row,column:f.column})}>查看{t.title}原始来源</Button>}
          </details>)}
          {t.page==='ops/health' && <a href={link('ops/gap')} target="_blank" rel="noreferrer">对照收缴偏差与预算 ↗</a>}
        </section>)}
        <section><div className="wa-split"><h3>待决事项</h3>
          <a href={link('close/exceptions')} target="_blank" rel="noreferrer">查看差异处置 ↗</a>
        </div>
          {brief.pending.map((v,i)=><p key={i}>{v}</p>)}
        </section>
        {!!brief.reports.length && <section><h3>本版已签发文稿</h3>
          {brief.reports.map(r=><p key={r.id}><a href={link('reports/drafts')+'&report='+encodeURIComponent(r.id)}
            target="_blank" rel="noreferrer">{r.title} · {r.published_at.slice(0,10)} ↗</a></p>)}
        </section>}
      </div>
      <div className="meeting-brief-editor">
        <label htmlFor="meeting-draft">经营会汇报草稿</label>
        <textarea id="meeting-draft" value={draft} rows={13} readOnly={pending} onChange={e=>{setDraft(e.target.value);setEdited(true);}}/>
        <p>草稿仅保留在本页。离开或依据更新前请复制。预填后由你确认发送，不会自动签发。</p>
        <div className="wa-actions">
          <Button type="button" disabled={disabled || !w.ask} onClick={()=>{setEdited(false);void perform(handoff,'已预填到文稿助手，尚未发送。');}}>预填到文稿助手</Button>
          <Button type="button" variant="outline" disabled={disabled} onClick={()=>{setEdited(false);void perform(copy,'已复制草稿。');}}>复制草稿</Button>
        </div>
        {!edited && error && <p role="alert">{error}</p>}
        {!edited && notice && <p role="status">{notice}</p>}
      </div>
    </div>
  </section>;
}
