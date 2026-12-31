import { NativeSelect } from '@/components/ui/native-select.js';
import { Button } from '@/components/ui/button.js';
import { DisclosureSummary } from '../components/Disclosure.js';
import { LegacyControls } from "./LegacyControls.js";
import { readCopy, writeCopy } from '../views/analysis/workingCopy.js';
import { useState } from 'react';
import { isWorkbook, type TaskRow } from '../bridge.js';
import { Deliverables, type OpenDeliverable } from '../views/Deliverables.js';
import { ReportReading, type ReportDraftDocument } from '../views/analysis/ReportEditor.js';
import { importedSources } from '../views/analysis/DraftEditor.js';
import { reportIntent } from '../views/analysis/reportIntent.js';
import { ReportReviewAction } from '../views/analysis/ReportReviewPanel.js';
import { TaskDetail } from '../views/TaskDetail.js';
import { targets } from './analysis.js';
import { periodPath, request, useAction, useRead, unwrap, type PeriodView, type SignedReport, type Workspace } from './api.js';
import { canEdit, type PageId } from './menu.js';

export function ReadReports({w}:{w:Workspace}) {
  const requested = new URLSearchParams(window.location.search).get('report');
  const internal = requested===null && !w.mobile && canEdit(w.session.user.role) && w.readOnly;
  const selected = internal ? readCopy<string>('faf.openDraft.'+w.task?.id) : undefined;
  const drafts = internal ? w.state?.drafts.filter(d=>!w.reports?.some(r=>r.id===d.id)) : [];
  const [showSigned, setShowSigned] = useState<string>();
  const selectedDraft = selected && drafts?.some(d => d.id === selected);
  const signedId = selectedDraft ? null : selected ?? requested;
  return <>
    {selectedDraft && showSigned !== selected
      ? !!w.reports?.length && <Button variant="link" onClick={() => setShowSigned(selected)}>查看本版已签发文稿</Button>
      : <PublishedDocuments key={JSON.stringify([w.task?.id,w.period?.id,signedId])} w={w} requested={signedId}/>}
    {!!drafts?.length && <section className="wa-card wa-stack"><h2>本版草稿 · 只读</h2>
      {drafts.map(d=><details key={d.id} open={selected===d.id}>
        <DisclosureSummary>{d.title}</DisclosureSummary>
        {d.document ? <ReportReading title={d.title} body={d.body} document={d.document} limitations=""/>
          : <p style={{whiteSpace:'pre-wrap'}}>{d.body}</p>}
      </details>)}
    </section>}
  </>;
}

function PublishedDocuments({w,requested}:{w:Workspace;requested:string|null}) {
  const [id,select] = useState(requested);
  const root = w.task && '/api/tasks/' + encodeURIComponent(w.task.id) + '/reports/';
  const key = root && [w.session.workspaceId, w.session.user.id, w.session.user.role, w.period?.id, root].join('/');
  const topic = w.task && w.period && w.task.id !== w.period.task_id;
  const signed = useRead(topic && requested ? key : undefined,
    () => request<{reports:SignedReport[]}>(root+'published'));
  const available = topic ? signed.data?.reports : w.reports;
  const reports = available ?? [];
  const draft = id === null ? reports[0] : reports.find(item => item.id === id);
  const result = useRead(draft && key ? key + draft.id : undefined, async () => {
    const data = await request<{publication: SignedReport; document: ReportDraftDocument}>(root + draft!.id + '/published');
    if (data.publication.id !== draft!.id || data.publication.content_hash !== draft!.content_hash) throw new Error('签发文稿与所选版本不符。');
    return data;
  });
  const error = result.error || signed.error;
  return <section className="wa-card wa-stack">
    <h2>已发布文稿</h2>
    {error && <p role="alert">{error}</p>}
    {draft && <NativeSelect aria-label="已发布版本" value={draft.id} onChange={e=>select(e.target.value)}>
      {reports.map(d=><option key={d.id} value={d.id}>{d.title} · {new Date(d.published_at).toLocaleString()}</option>)}
    </NativeSelect>}
    {!error && (!available || (draft && !result.data)) && <p role="status">正在读取已发布文稿…</p>}
    {available && !draft && (id !== null ? <p role="alert">所选期间版本没有这份已签发文稿。
      {reports.length > 0 && <Button variant="link" onClick={()=>select(null)}>查看本版已签发文稿</Button>}</p>
      : <p>本期还没有已发布的文稿。</p>)}
    {result.data && <>
      <p className="analysis-note">{result.data.publication.published_by} 签发 · {new Date(result.data.publication.published_at).toLocaleString()}</p>
      <ReportReading title={result.data.publication.title} body="" document={result.data.document} limitations="" />
    </>}
  </section>;
}

export function Review({w}:{w:Workspace}) {
  const drafts=w.state?.drafts.filter(d=>importedSources(d).length) ?? [];
  return <section className="wa-card wa-stack"><h2>外部报告复核</h2>
    {!drafts.length && <p>请先在文稿中导入外部报告并保存。<Button variant="link" onClick={()=>w.go('reports/drafts')}>打开文稿</Button></p>}
    {drafts.map(d=><ReportReviewAction key={d.id} taskId={w.task!.id} spec={{draft_id:d.id}} label={d.title}
      intro="核对文稿数字与套表、资料和计算结果，不改变原稿或审核状态。" disabled={w.readOnly}
      onAskSource={!w.readOnly && canEdit(w.session.user.role) && !w.session.user.organizations?.length ? (prompt, source) => w.ask(prompt, d.id, {
        requireAck: true, context: reportIntent(d, source),
      }) : undefined}/>)}
  </section>;
}

export function Archive({w}:{w:Workspace}) {
  const {api,period,periods,go} = w;
  const [open,setOpen]=useState<OpenDeliverable|null>(null);
  const [stamp,setStamp]=useState(0);
  const rows=useRead(period?.id ?? 'all',async()=>unwrap(await api.gallery()),stamp);
  const {perform,pending,error}=useAction();
  async function openDraft(task:TaskRow,draftId:string) {
    const windows = periods.windows.filter(p=>p.task_id===task.id);
    if (!windows.length) {
      writeCopy('faf.openDraft.'+task.id,draftId);
      go('topics/:id/drafts',{topic:task.id});
      return;
    }
    for (const target of windows) {
      const state = target.id === period?.id && w.state ? w.state
        : (await request<PeriodView>(periodPath(target,'view'))).state;
      if (!state.drafts.some(d=>d.id===draftId)) continue;
      writeCopy('faf.openDraft.'+task.id,draftId);
      go('reports/drafts',{period:target.period,version:String(target.version)});
      return;
    }
    throw new Error('找不到此文稿所属的期间版本。');
  }
  function openPage(task:TaskRow,id:PageId) {
    const p = periods.windows.find(p=>p.task_id===task.id);
    if (p) go(id,{period:p.period,version:String(p.version)});
    else go(id==='reports/drafts'?'topics/:id/drafts':'topics/:id',{topic:task.id});
  }
  return <>{(rows.error || error) && <p role="alert">{rows.error || error}</p>}
    <Deliverables rows={rows.data ?? []} open={open} onBack={()=>setOpen(null)} busy={pending?'busy':null}
      onOpen={(task,row)=>void perform(async()=>setOpen({task,row,text:isWorkbook(row)?null:unwrap(await api.deliverableText(task.id,row.sha256))}))}
      onOpenDraft={(task,draft)=>void perform(()=>openDraft(task,draft.draft_id))}
      onOpenExport={(t,e)=>void perform(async()=>unwrap(await api.analysisExportOpen!(t.id,e.sha256,e.format)))}
      onOpenWorkbook={()=>{if(open) void perform(async()=>unwrap(await api.deliverableOpen(open.task.id,open.row.sha256,open.row.ext ?? '.xlsx')));}}
      onPreview={(t,r)=>void perform(async()=>w.preview(unwrap(await api.previewOpen!(t.id,r.sha256,r.ext ?? '.xlsx'))))}
      onExport={(t,id)=>void perform(async()=>{unwrap(await api.exportWorkbook(t.id,id));setStamp(n=>n+1);})}
      onDetail={async(t,id)=>unwrap(await api.libraryDetail!(t.id,id))}
      onFile={(t,f,a)=>void perform(async()=>unwrap(await api.libraryFile!(t.id,f,a)))}
      onOpenTask={(t,target)=>openPage(t,targets[target]??'reports')}/>
  </>;
}

export function LegacyPeriod({w}:{w:Workspace}) {
  const [selected,select]=useState(w.task?.id ?? '');
  const [reading,show]=useState<{sha:string;text:string}|null>(null);
  const [revision,change]=useState(0);
  const {pending,perform,error}=useAction();
  const {api,tasks}=w;
  const {data,error:readError}=useRead(selected,async()=>unwrap(await api.task(selected)),revision);
  return <section className="wa-card wa-stack">
    <h2>旧版期间流程</h2>
    <NativeSelect aria-label="任务记录" value={selected} onChange={e=>{select(e.target.value);show(null);}}>
      <option value="">选择任务记录</option>{tasks.map(t=><option key={t.id} value={t.id}>{t.title}</option>)}</NativeSelect>
    {readError || error ? <p role="alert">{readError || error}</p>:null}
    {data && !w.readOnly && <LegacyControls key={selected} w={w} task={selected} windows={data.windows} changed={()=>change(n=>n+1)}/>}
    {data && <TaskDetail detail={data} reading={reading} onBack={()=>select('')} busy={pending?'busy':null}
      onRead={sha=>void perform(async()=>show({sha,text:unwrap(await api.deliverableText(selected,sha))}))}
      onExport={id=>void perform(async()=>{unwrap(await api.exportWorkbook(selected,id));change(n=>n+1);})}
      onOpenWorkbook={(sha,ext)=>void perform(async()=>unwrap(await api.deliverableOpen(selected,sha,ext)))}
      onPreview={(sha,ext)=>void perform(async()=>w.preview(unwrap(await api.previewOpen!(selected,sha,ext))))}/>}
  </section>;
}
