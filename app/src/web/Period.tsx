import { NativeSelect } from '@/components/ui/native-select.js';
import { Input } from '@/components/ui/input.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { ChannelActivity } from './ChannelActivity.js';
import { DisclosureSummary } from '../components/Disclosure.js';
import { useState } from 'react';
import { SourceRefreshPanel } from '../views/analysis/SourceRefreshPanel.js';
import { archivedBars } from '../views/analysis/FinanceChartPanel.js';
import { currentBackgroundScope, externalReferencePayload } from '../views/analysis/DraftEditor.js';
import { FinanceBackgroundPanel, type FinanceBackground } from '../views/analysis/FinanceBackgroundPanel.js';
import { closeStatus, periodPath, periodTitle, request, unwrap, useAction, useRead, type Publication, type WindowResult, type Workspace } from './api.js';
import { RankBars } from '../components/charts/RankBars.js';
import { canEdit } from './menu.js';
import { succeeded,themeOf } from './analysis.js';
import { when, type AnalysisRun, type TaskRow } from '../bridge.js';
import { BusinessAsk, RunAsk } from './BusinessAsk.js';

export function PeriodLibrary({w}:{w:Workspace}) {
  const {perform,pending,error} = useAction();
  const {period:p,session,go,task} = w;
  return <div className="wa-stack">
    {!w.readOnly && <form className="wa-card wa-stack" onSubmit={e=>{
      e.preventDefault(); const body = new FormData(e.currentTarget);
      for (const key of ['column_roles','direction']) if (!body.get(key)) body.delete(key);
      void perform(async()=>{
        const created = await request<WindowResult>('/api/period-results/import',session,body);
        w.refresh();go('data',{period:created.period,version:String(created.version)});
      });
    }}><h2>导入月结结果</h2>
      <p>一次选择本期的全部文件。同一期间再次导入会生成新版本，原版本保留。</p>
      <div className="wa-form">
        <label>期间<Input required type="month" name="period" defaultValue={p?.period}/></label>
        <label>截至日<Input required type="date" name="as_of" defaultValue={p?.as_of}/></label>
        <label>币种<Input required name="currency" defaultValue={p?.currency ?? 'CNY'}/></label>
        <label>单位<Input required name="unit" defaultValue={p?.unit ?? '元'}/></label>
        <label>结账状态<NativeSelect name="close_status">{Object.entries(closeStatus).map(([key,label])=><option key={key} value={key}>{label}</option>)}</NativeSelect></label>
        <label>来源系统<Input required name="source_system" defaultValue={p?.source_system} placeholder="填写套表来源"/></label>
        <label>借贷方向<NativeSelect name="direction"><option value="">按文件声明</option><option value="debit_positive">借方为正</option><option value="credit_positive">贷方为正</option></NativeSelect></label>
        <label>套表文件<input type="file" multiple required name="files"/></label>
      </div>
      <details><DisclosureSummary>指定列角色</DisclosureSummary><Input name="column_roles" placeholder="可选，填写 JSON 对象"/></details>
      <div className="wa-actions"><BoardButton type="submit" variant="primary" disabled={pending}>{pending ? '正在导入…' : p ? '重新导入' : '导入月结结果'}</BoardButton>
        {!p && <BoardButton type="button" variant="secondary" disabled={pending} onClick={()=>go('data/prepare')}>下载空白模板</BoardButton>}
        {session.user.role==='manager' && <BoardButton variant="secondary" type="button" disabled={pending} onClick={()=>void perform(w.sample)}>打开示例</BoardButton>}</div>
      {error && <p role="alert">{error}</p>}
    </form>}
    {session.user.role!=='viewer' && <ChannelActivity workspace={session.workspaceId}/>}
    <section className="wa-card"><h2>期间版本</h2>
      {!w.periods.windows.length && <p>还没有导入记录。</p>}
      {w.periods.windows.map(row=><div key={row.id}>
        <button className="wa-row" onClick={()=>go('data',{period:row.period,version:String(row.version)})}>
          <b>{periodTitle(row)}</b>{row.source_system} · {row.currency} · {row.unit}<span>{row.imported_by}</span></button>
        {row.warnings?.map((warning,i)=><p className={typeof warning!=='string' && warning.code==='invalid_calendar_date' ? 'wa-notice wa-quality-alert' : 'wa-notice'} key={i}>{typeof warning==='string'?warning:warning.message}</p>)}
        {canEdit(session.user.role) && row.warnings?.some(item=>typeof item!=='string' && item.code==='invalid_calendar_date')
          && !w.periods.windows.some(other=>other.period===row.period && other.version>row.version)
          && <Button type="button" variant="link" onClick={()=>go('data/issues',{period:row.period,version:String(row.version)})}>
            查看无效日期和单元格
          </Button>}
      </div>)}
    </section>
    {task && w.state?.datasets.some(d=>d.kind==='workbook' || d.source_name?.toLowerCase().endsWith('.xlsx')) && <section className="wa-card"><h2>查看原始套表</h2>
      {w.state.datasets.filter(d=>d.kind==='workbook' || d.source_name?.toLowerCase().endsWith('.xlsx')).map(d=><div key={d.id} className="wa-actions">
        <button className="wa-row" disabled={pending}
          onClick={()=>void perform(async()=>w.preview(unwrap(await w.api.previewOpen!(task.id,d.source_hash,'.xlsx'))))}>{d.display_name ?? d.name} · 只读打开</button>
        {!w.state?.superseded_datasets?.includes(d.id) && <BusinessAsk w={w} topic="intake" refs={[{kind:'dataset',snapshotId:d.id}]}/>}
      </div>)}</section>}
    {task && !w.readOnly && <SourceRefreshPanel taskId={task.id} busy={pending} onRefresh={async()=>w.refresh()}/>}
  </div>;
}

export function Background({w}:{w:Workspace}) {
  const [record,set] = useState({label:'',text:'',basis:'user_assumption',effective_from:'',effective_to:'',dataset_id:'',paragraph:'',source:'',retrieved_at:''});
  const [scope,setScope] = useState<Record<string,string>>({period:w.period?.period ?? ''});
  const [json,setJson] = useState('');
  const [rows,show] = useState<FinanceBackground[]>([]);
  const {perform,error,pending,notice} = useAction();
  const id = w.task!.id;
  const context_id = w.state?.runs.filter(r=>r.finance_context_id).at(-1)?.finance_context_id;
  const list = async () => {
    const fields = currentBackgroundScope(scope,json);
    const result = unwrap(await w.api.financeCall!(id,'finance-background-list',{context_id,scope:fields,as_of:fields.period}));
    show((result.backgrounds ?? result.business_contexts ?? result.items ?? []) as FinanceBackground[]);
  };
  return <><FinanceBackgroundPanel background={record} onBackground={set} backgrounds={rows} scope={scope} scopeJson={json} onScope={setScope} onScopeJson={setJson}
    datasets={w.state?.datasets ?? []} busy={w.readOnly || pending} message={notice} onList={()=>void perform(list)}
    onSave={()=>void perform(async()=>{
      const fields = currentBackgroundScope(scope,json);
      if (record.basis==='professional_judgment' && w.session.user.role!=='manager') throw new Error('需要财务经理保存专业判断。');
      unwrap(await w.api.financeCall!(id,'finance-background-save',{context_id,scope:fields,basis:record.basis,text:record.text,label:record.label || undefined,
        effective_from:record.effective_from || fields.period,effective_to:record.effective_to || undefined,
        ...(record.basis==='source_fact'?{dataset_id:record.dataset_id,paragraph:Number(record.paragraph)}:{}),
        ...(record.basis==='external_reference'?{external_reference:externalReferencePayload(record.source,record.retrieved_at)}:{})}));
      await list();
    },'已保存。')}/>{error && <p role="alert">{error}</p>}</>;
}

export function Topics({w}:{w:Workspace}) {
  const [status,setStatus] = useState<'active'|'archived'|'trashed'>('active');
  const {api,period,periods,tasks,go} = w;
  const {perform,pending,error} = useAction();
  const monthly = new Set([...periods.tasks.filter(t=>t.kind==='monthly').map(t=>t.id),...periods.windows.map(p=>p.task_id)]);
  const shown = tasks.filter(t=>!monthly.has(t.id) && (t.lifecycle_status ?? 'active')===status);
  function open(t: TaskRow) {
    const bound = periods.tasks.find(row=>row.id===t.id);
    const p = periods.windows.find(p=>p.id===bound?.period_result_id) ?? periods.windows.find(p=>p.period===t.period) ?? period;
    go('topics/:id',{topic:t.id,period:p?.period,version:p && String(p.version)});
  }
  return <section className="wa-card wa-stack">
    {!w.readOnly && <form className="wa-actions" onSubmit={e=>{
      e.preventDefault(); const title=String(new FormData(e.currentTarget).get('title')).trim();
      if (!title) return;
      void perform(async()=>{
        const {id}=unwrap(await api.taskNew(title,period?.period ?? ''));
        w.refresh(); go('topics/:id',{topic:id});
      });
    }}>
      <Input aria-label="专题名称" name="title" required maxLength={120} placeholder="例如，华东利润"/>
      <BoardButton disabled={pending} type="submit" variant="primary">新建专题</BoardButton>
    </form>}
    <nav className="wa-tabs wa-sub" aria-label="专题状态">{(['active','archived','trashed'] as const).map((s,i)=>
      <button key={s} aria-current={status===s?'page':undefined} onClick={()=>setStatus(s)}>{['进行中','已归档','回收站'][i]}</button>)}</nav>
    {error && <p role="alert">{error}</p>}
    {!shown.length && <p>此分类还没有专题。</p>}
    {shown.map(t=><div className="wa-split" key={t.id}>
      <Button variant="link" onClick={()=>open(t)}>{t.title}　{t.period}</Button>
      {!w.readOnly && <div className="wa-actions">
        {status==='active' && <BoardButton variant="secondary" onClick={()=>{const title=window.prompt('专题名称',t.title)?.trim();if(title)void perform(async()=>{unwrap(await api.taskRename!(t.id,title));w.refresh();});}}>重命名</BoardButton>}
        <BoardButton variant="secondary" disabled={pending} onClick={()=>void perform(async()=>{unwrap(await (status==='active'?api.taskArchive!:api.taskRestore!)(t.id));w.refresh();})}>{status==='active'?'归档':'恢复'}</BoardButton>
        {status==='archived' && <BoardButton variant="secondary" onClick={()=>void perform(async()=>{unwrap(await api.taskTrash!(t.id));w.refresh();})}>移入回收站</BoardButton>}
      </div>}
    </div>)}
  </section>;
}

type Selection = { row?: number; column?: string; label?: string };

function PublishSelection({ w, run, kind, disabled, reason, publish }: {
  w:Workspace; run?:AnalysisRun; kind: string; disabled: boolean; reason: string;
  publish: (selection: Selection) => void;
}) {
  const [index, setIndex] = useState(0);
  const [field, setField] = useState('');
  const [label, setLabel] = useState('');
  if (disabled) return <BoardButton variant="secondary" disabled>{reason}</BoardButton>;
  if (kind==='card') return <BoardButton variant="secondary" onClick={()=>publish({})}>认可并发布到期间</BoardButton>;
  const rows=run?.result?.rows ?? [];
  const row = rows[index] ?? {};
  const choices = Object.keys(row).filter(k=>typeof row[k]==='number' ||
    (typeof row[k]==='string' && /^[-+]?(?:\d+\.?\d*|\.\d+)$/.test(String(row[k]).trim())));
  const column = choices.includes(field) ? field : choices.length===1 ? choices[0] : '';
  const labels = Object.keys(row).filter(k=>k!==column && typeof row[k]==='string');
  const showRank = kind==='chart' && rows.length>1;
  const dimension = labels.includes(label) ? label : labels.length===1 ? labels[0] : '';
  return <div className="wa-stack">
    {rows.length>0 && <div className="wa-form">
      {!showRank && <label>结果行<Input type="number" min={1} max={rows.length} value={index+1}
        onChange={e=>setIndex(Math.max(0,Math.min(rows.length-1,Math.floor(Number(e.target.value))-1)))}/></label>}
      <label>数值列<NativeSelect aria-label="数值列" value={column ?? ''} onChange={e=>setField(e.target.value)}>
        {!column && <option value="">请选择公开的数值列</option>}
        {choices.map(k=><option key={k} value={k}>{k} · {String(row[k])}</option>)}
      </NativeSelect></label>
      {showRank && <label>分组列<NativeSelect aria-label="分组列" value={dimension ?? ''} onChange={e=>setLabel(e.target.value)}>
        {!dimension && <option value="">请选择公开的分组列</option>}
        {labels.map(k=><option key={k} value={k}>{k}</option>)}
      </NativeSelect></label>}
    </div>}
    {!column ? <p>{choices.length ? '请选择一列作为期间看板的数字。' : '没有可发布的数值，请选择含数值的结果行。'}</p> :
      showRank ? <p>按所选数值列降序生成排名，最多展示前 50 项。</p> :
        <p>第 {index+1} 行　{String(row.organization ?? row.entity ?? row.city ?? '')}　{column}　{String(row[column])} {String(row.unit ?? '')}</p>}
    {run && column && !showRank && <RunAsk w={w} run={run} row={index} column={column}>核对所选数字</RunAsk>}
    <BoardButton variant="secondary" disabled={!column || (showRank && !dimension)}
      onClick={()=>publish({row:index,column,...(showRank?{label:dimension}:{})})}>认可并发布到期间</BoardButton>
  </div>;
}

export function TopicSummary({w}:{w:Workspace}) {
  const {task,api,period,session,board,state} = w;
  const {perform,pending,error,notice}=useAction();
  const charts = useRead(task?.id,async()=>unwrap(await api.gallery()).flatMap(r=>r.type==='chart' && r.task.id===task?.id ? [r.chart]:[]));
  const items = [
    ...state?.runs.filter(succeeded).map(r=>({kind:'run',id:r.id,title:state.analyses.find(a=>a.id===r.analysis_id)?.question ?? r.id,run:r.id})) ?? [],
    ...charts.data?.map(c=>({kind:'chart',id:c.id,title:c.label,run:c.run_id})) ?? [],
    ...board?.cards.map(c=>({kind:'card',id:c.id,title:c.title,run:c.run_id})) ?? [],
  ];
  const attached = w.periods.tasks.find(t=>t.id===task?.id)?.period_result_id;
  return <section className="wa-card wa-stack">
    <h2>{task?.title}</h2>
    <div className="wa-actions">
      {period && !period.sample && !w.readOnly && attached!==period.id && <BoardButton variant="secondary" disabled={pending} onClick={()=>void perform(async()=>{
        await request(periodPath(period,'attach'),session,{task_id:task!.id});w.refresh();
      },'已引用本期结果。')}>引用 {periodTitle(period)} 的月结结果</BoardButton>}
      <Button variant="link" onClick={()=>w.go('topics/:id/data')}>添加专题资料</Button>
    </div>
    <p>请核对即将公开的指标、分组和期间。经理认可后，所选数字会出现在期间看板及导出文件中。原记录保留在专题中。</p>
    {(error || charts.error) && <p role="alert">{error || charts.error}</p>}{notice && <p role="status">{notice}</p>}
    {!items.length && <p>还没有可发布的运行、图表或看板卡片。</p>}
    {items.map(item=>{
      const run = state?.runs.find(r=>r.id===item.run);
      const waiting = themeOf(state?.analyses.find(a=>a.id===run?.analysis_id),run)==='operations' && w.basis?.status!=='confirmed';
      const published = w.publications?.find(p=>p.source_id===item.id && p.task_id===task?.id && p.kind===item.kind);
      return <div className="wa-split" key={item.kind+item.id}><span>{item.kind==='run'?'运行':item.kind==='chart'?'图表':'看板卡片'} · {item.title}</span>
        {published?.projection ? <span>已纳入期间看板 · {published.published_by} · {when(published.published_at)}</span> :
          <PublishSelection w={w} run={run} kind={item.kind}
            disabled={pending || waiting || !period || !!period.sample || attached!==period.id || w.readOnly || session.user.role!=='manager'}
            reason={!period || period.sample?'请选择正式期间':attached!==period.id?'请先引用本期版本':waiting?'等待财务基数':session.user.role!=='manager'?'需要财务经理发布':w.readOnly?'当前版本只读':'正在发布…'}
            publish={selection=>void perform(async()=>{
              await request(periodPath(period!,'publications'),session,{task_id:task!.id,kind:item.kind,source_id:item.id,accept:true,...selection});
              w.refresh();
            },'已认可并加入所选期间看板。')}/>}
      </div>;
    })}
  </section>;
}

function PublishedChart({w,p}:{w:Workspace;p:Publication}) {
  const chart=useRead(p.task_id+p.source_id,async()=>{
    const record=unwrap(await w.api.financeCall!(p.task_id,'chart-deliverable-open',{id:p.source_id}));
    return (record.series as {rows?:Record<string,unknown>[]})?.rows ?? [];
  });
  const bars=archivedBars(chart.data ?? []);
  return chart.error ? <p role="alert">{chart.error}</p> : bars ? <RankBars title={p.title} items={bars.items} keepOrder/> :
    chart.data?.length ? <div className="wa-table"><table><thead><tr>{Object.keys(chart.data[0]).map(k=><th key={k}>{k}</th>)}</tr></thead>
      <tbody>{chart.data.map((row,i)=><tr key={i}>{Object.entries(row).map(([k,v])=><td key={k}>{String(v??'')}</td>)}</tr>)}</tbody></table></div> : null;
}

export function Published({w}:{w:Workspace}) {
  const rows=w.publications?.filter(p=>w.page.section==='reports' || p.theme===(w.page.section==='ops'?'operations':'finance'));
  if (!rows?.length) return null;
  return <section className="wa-card"><h2>专题发布</h2>
    {[...rows].sort((a,b)=>a.theme.localeCompare(b.theme)).map(p=><div key={p.task_id+p.kind+p.source_id} className="wa-split">
      {!canEdit(w.session.user.role) ? <b>{p.title}</b> : <Button variant="link" onClick={()=>w.go('topics/:id',{topic:p.task_id})}>{p.title}</Button>}
      <span>{p.published_by} · {when(p.published_at)}</span>
      {p.basis_outdated && <span>基于旧财务基数，请在专题重算后发布。</span>}
      {p.projection && w.page.section!=='reports' && <div className="wa-table">
        <table><thead><tr>{Object.keys(p.projection.run.result?.rows[0] ?? {}).map(k=><th key={k}>{k}</th>)}</tr></thead>
        <tbody>{p.projection.run.result?.rows.map((row,i)=><tr key={i}>{Object.keys(p.projection!.run.result?.rows[0] ?? {}).map(k=><td key={k}>{String(row[k]??'')}</td>)}</tr>)}</tbody></table>
      </div>}
      {!p.projection && p.kind==='chart' && canEdit(w.session.user.role) && <PublishedChart w={w} p={p}/>}
    </div>)}</section>;
}
