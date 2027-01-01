import { Checkbox } from '@/components/boardui/base/checkbox/checkbox.js';
import { Textarea } from '@/components/ui/textarea.js';
import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { PeriodCards } from './publishedBoard.js';
import { readCopy } from '../views/analysis/workingCopy.js';
import { DisclosureSummary } from '../components/Disclosure.js';
import { lazy, Suspense, useState } from 'react';
import shortcuts from '../../../foundry/resources/tool_contracts/shortcuts.json';
import { ChartExplorer } from '../views/analysis/ChartExplorer.js';
import { Analysis } from '../views/Analysis.js';
import { Settings, ModelSettings } from '../views/Settings.js';
import { BillingPanel } from '../views/analysis/BillingPanel.js';
import { ControlsPanel } from '../views/analysis/ControlsPanel.js';
import { RollforwardPanel } from '../views/analysis/RollforwardPanel.js';
import { FormulaHealthDetails, useFormulaHealth } from '../views/analysis/FormulaHealthPanel.js';
import type { AnalysisSection } from '../views/analysis/steps.js';
import { BusinessPage, ViewerResults, businessPages, pageRuns, VarianceResults } from './BusinessResults.js';
import { useGuidance } from './guidance/contract.js';
import { BasisComparison } from './BasisComparison.js';
import { BasisChanges, FinanceBasis, FinanceOverview, Scale, WaitForBasis } from './Finance.js';
import { ProvisionJournals } from './ProvisionJournals.js';
import { BuildAging, AgingPage, ProvisionPage } from './Aging.js';
import { EmptyPeriod, Home } from './Home.js';
import { Topics, PeriodLibrary, TopicSummary, Published, Background } from './Period.js';
import { Archive, LegacyPeriod, ReadReports, Review } from './Reports.js';
import { reconciliation, targets } from './analysis.js';
import { unwrap, useAction, type Workspace } from './api.js';
import { canEdit, modelPages, modelTab, type PageId } from './menu.js';

const BlankTemplates = lazy(async () => ({default:(await import('../views/DataIssues.js')).BlankTemplates}));
const Guide = lazy(async () => ({default:(await import('./Guide.js')).Guide}));
const MeetingBrief = lazy(()=>import('./guidance/MeetingBrief.js'));
const DataIssues = lazy(()=>import('../views/DataIssues.js'));
const CollectionToolkit = lazy(()=>import('../views/CollectionToolkit.js'));
const ModelCenter = lazy(()=>import('../views/ModelCenter.js'));
const Administration = lazy(()=>import('../views/Administration.js'));
const Integrations = lazy(()=>import('../views/Integrations.js'));
const toolNames: Partial<Record<PageId,string>> = {
  'data/quality':'quality','fin/migration':'migration','ops/advance':'advance','ops/gap':'gap','ops/stress':'stress','ops/resources':'resources',
};

function Health({w}:{w:Workspace}) {
  const {entryOf,check,working,error} = useFormulaHealth(w.task!.id);
  const files = w.state?.datasets.filter(d=>entryOf(d)) ?? [];
  return <section className="wa-card"><h2>公式体检</h2>
    {!files.length && <p>请先导入包含公式的工作簿。</p>}
    {files.map(d=><div key={d.id}><div className="wa-split">{d.name}
      <BoardButton variant="secondary" disabled={!!working} onClick={()=>void check(d)}>检查公式</BoardButton></div>
      {entryOf(d)?.health && <FormulaHealthDetails taskId={w.task!.id} dataset={d} health={entryOf(d)!.health!}/>}</div>)}
    {error && <p role="alert">{error}</p>}
  </section>;
}

function DraftAnalysis({w}:{w:Workspace}) {
  const [theme,setTheme] = useState(w.page.section==='ops' ? 'operations':'finance');
  const [language,setLanguage] = useState('sql');
  const {perform,pending,error} = useAction();
  function selection(form: FormData) {
    const bindings: Record<string, string> = {};
    w.state?.datasets.forEach((dataset,i)=>{
      const alias='data'+(i+1);
      if (form.get(alias)===dataset.id) bindings[alias]=dataset.id;
    });
    return {bindings, question:String(form.get('question') ?? ''), code:String(form.get('source') ?? '')};
  }
  function handoff(form:FormData, execute=false) {
    const {bindings,question,code}=selection(form);
    const refs=Object.entries(bindings).map(([alias,snapshotId])=>({kind:'dataset' as const,snapshotId,alias}));
    const prompt=[
      execute ? '请先核对所选资料和代码，再在受限环境中执行此分析。' : '请起草可核对的分析，暂不执行。',
      '语言为 '+(language==='python'?'Python':'SQL')+'，保存主题为 '+theme+'。',
      question.trim() && '分析问题：'+question,
      refs.length ? '只使用本轮引用的资料别名 '+Object.keys(bindings).join('、')+'。' : '尚未选择资料，请先列出需要的输入。',
      code.trim() && '以下是待复核的代码草稿。\n'+code,
    ].filter(Boolean).join('\n');
    return w.ask(prompt,undefined,{requireAck:true,context:{scene:'custom',refs}});
  }
  return <details className="wa-card"><DisclosureSummary>新建自定义分析</DisclosureSummary>
    <form className="wa-stack" onSubmit={e=>{
      e.preventDefault();
      const form=new FormData(e.currentTarget);
      void perform(async()=>{
        if (language==='python') return handoff(form,true);
        const {bindings,question,code}=selection(form);
        const spec={theme,question,bindings,parameters:[],assumptions:[],sql:code};
        const saved=unwrap(await w.api.analysisSave!(w.task!.id,spec));
        unwrap(await w.api.analysisRun!(w.task!.id,saved.id));
        w.refresh();w.go(theme==='finance'?'fin/custom':'ops/custom');
      });
    }}>
      <div className="wa-form"><label>主题<NativeSelect value={theme} onChange={e=>setTheme(e.target.value)}>
        <option value="finance">财务分析</option><option disabled={w.basis?.status!=='confirmed'} value="operations">经营分析</option></NativeSelect></label>
        <label>语言<NativeSelect value={language} onChange={e=>setLanguage(e.target.value)}><option value="sql">SQL</option><option value="python">Python</option></NativeSelect></label>
        <label>分析问题<Input name="question" required/></label></div>
      {w.state?.datasets.map((d,i)=><Checkbox key={d.id} value={d.id} name={'data'+(i+1)}>data{i+1} · {d.name}</Checkbox>)}
      <Textarea name="source" required rows={6} aria-label="分析代码" placeholder="使用勾选的资料别名编写分析"/>
      <div className="wa-actions"><BoardButton type="submit" variant="primary" disabled={pending}>{language==='python'?'交给助手核对执行草稿':'保存并运行'}</BoardButton>
        <BoardButton type="button" variant="secondary" disabled={pending} onClick={event=>{
          const form=event.currentTarget.closest('form');
          if (form) void perform(()=>handoff(new FormData(form)));
        }}>请助手起草</BoardButton></div>
      {error && <p role="alert">{error}</p>}
    </form>
  </details>;
}

function Commands({w}:{w:Workspace}) {
  const {page}=w;
  const prompts = shortcuts.shortcuts.filter(s=>page.shortcuts.includes(s.id));
  return <>
    {page.section==='ops' && <BasisChanges w={w} run={pageRuns(w).at(-1)}/>}
    {!w.readOnly && <div className="wa-actions">
      {prompts.map(s=><BoardButton variant="secondary" key={s.id} onClick={()=>void w.ask(s.prompt,undefined,{context:{shortcutId:s.id}})}>{s.label}</BoardButton>)}
      {!prompts.length && ['ops','fin'].includes(page.section) && <BoardButton variant="secondary" onClick={()=>void w.ask('请在当前资料范围内做'+page.title+'，逐项列出依据、口径及缺少的输入。')}>让助手分析{page.title}</BoardButton>}
    </div>}
  </>;
}

function Engine({w,section}:{w:Workspace;section:AnalysisSection}) {
  const [draftId]=useState(()=>readCopy<string>('faf.openDraft.'+w.task?.id) ?? '');
  const {task,page,go} = w;
  if (!task) return null;
  if (!w.state || w.board===undefined) return <p role="status">正在读取本版分析…</p>;
  return <Analysis remoteBoard={w.board} workspaceState={w.state} onWorkspaceRefresh={w.refresh}
    page={page.id} key={page.id+section} section={section} readOnly={w.readOnly} embedded task={task} tasks={w.tasks}
    draftRequest={draftId?{count:1,taskId:task.id,draftId}:undefined}
    onChat={w.ask} onNew={()=>go('topics')} onSectionChange={id=>go(targets[id] ?? 'home')}
    onOpenTarget={id=>go(targets[id] ?? 'home')} onPick={topic=>go('topics/:id',{topic})}
    progress={w.progress} onLocatorPreview={w.preview}/>;
}

function TopicPage({w}:{w:Workspace}) {
  const [board,toggle]=useState(false);
  if (w.page.id==='topics') return <Topics w={w}/>;
  if (w.page.id==='topics/:id') return <TopicSummary w={w}/>;
  if (w.page.id==='topics/:id/drafts') return <>
    <div className="wa-actions"><BoardButton variant="secondary" onClick={()=>toggle(!board)}>{board?'返回文稿':'专题看板'}</BoardButton></div>
    <Engine w={w} section={board?'dashboard':'drafts'}/>
  </>;
  return <Engine w={w} section={w.page.id==='topics/:id/data'?'materials':'results'}/>;
}

export function PageContent({w}:{w:Workspace}) {
  const guide=useGuidance();
  const {page,task,go,session:{user:{role}},state}=w;
  const id = page.id;
  const viewer = role==='viewer';
  if (id==='guide' || (page.section==='library' && page.slug))
    return <Suspense fallback={<p role="status">正在读取{page.title}…</p>}><Guide w={w}/></Suspense>;
  const tab = modelTab(id);
  if (tab) return <Suspense fallback={<p>正在打开模型管理…</p>}>
    <ModelCenter page={tab} onPage={next=>go(modelPages[next])}/>
  </Suspense>;
  const onManage = role === 'admin' ? () => go('admin/models') : undefined;
  if (id==='me') return <Settings session={w.session} onWorkspace={()=>go('home')} onManage={onManage}/>;
  if (id==='me/models') return <div className="fnd-settings">
    <ModelSettings onWorkspace={()=>go('home')} onManage={onManage}/>
  </div>;
  if (id==='me/subscriptions' || id==='admin/integrations') return <Suspense fallback={<p>正在读取订阅…</p>}><Integrations/></Suspense>;
  if (page.section==='admin') return <Suspense fallback={<p>正在打开管理页面…</p>}>
    <Administration page={page.slug || 'members'}/>
  </Suspense>;
  if (w.mobile && !['reports','home'].includes(page.section)) return <section className="wa-empty"><h2>请在电脑上打开</h2><p>手机和平板可以查看首页、看板和已发布文稿。</p></section>;
  if (id==='data') return <PeriodLibrary w={w}/>;
  const historical = w.readOnly && w.period && !w.period.sample && w.periods.windows.some(row =>
    row.period===w.period!.period && row.version>w.period!.version);
  if (historical && ['data/prepare','data/issues','data/background','close/health','close/roll','close/legacy','fin/scope'].includes(id))
    return <section className="wa-card"><h2>{page.title}</h2><p>此功能仅在当前版本可用。切换版本后可查看和处理。</p>
      <Button variant="link" onClick={()=>go(id,{version:undefined})}>切换到当前版本</Button></section>;
  if (historical && ['close','close/controls','close/exceptions'].includes(id)) return <section className="wa-card">
    <h2>{page.title} · 只读</h2>
    <p>{w.progress ? reconciliation(w.progress) : '正在读取本版核对结果…'}</p>
    {w.progress?.blocks?.find(block=>block.key==='exceptions')?.items?.map((item,i)=>
      <p key={i}>{item.text}</p>)}
  </section>;
  if (id==='close/legacy') return <LegacyPeriod w={w}/>;
  if (id==='reports/archive' && !w.readOnly) return <Archive w={w}/>;
  if (id==='topics' || (page.section==='topics' && id!=='topics/:id/ops')) return <TopicPage w={w}/>;
  if (id==='data/prepare' && !w.period && canEdit(role) && !w.readOnly) return <div className="wa-stack">
    <div className="wa-actions"><BoardButton variant="secondary" onClick={()=>go('data')}>导入月结结果</BoardButton></div>
    <Suspense fallback={<p>正在打开资料准备…</p>}><BlankTemplates/></Suspense>
  </div>;
  if (!w.period || !task) return <EmptyPeriod w={w}/>;
  if (page.section==='home') return <Home w={w}/>;
  if ((page.section==='ops' || id==='topics/:id/ops') && !w.basis && !w.basisError)
    return <p role="status">正在读取财务基数…</p>;
  if ((page.section==='ops' || id==='topics/:id/ops') && w.basis?.status!=='confirmed') return <WaitForBasis w={w}/>;
  if (id==='topics/:id/ops') return <TopicPage w={w}/>;
  if (page.section==='reports') {
    if (id==='reports' && !w.readOnly && guide?.step?.kind==='brief')
      return <Suspense fallback={<p role="status">正在整理经营汇报…</p>}><MeetingBrief w={w}/></Suspense>;
    if (id==='reports') return <PeriodCards.Provider value={{periodId:w.period!.id,
      items:w.publications?.flatMap(p=>p.projection && p.accepted ? [p.projection] : []) ?? []}}>
      <Published w={w}/><Engine w={w} section="dashboard"/>
    </PeriodCards.Provider>;
    if (w.readOnly || new URLSearchParams(window.location.search).has('report')) return <ReadReports w={w}/>;
    if (id==='reports/review') return <Review w={w}/>;
    if (id==='reports/export') return <><div className="wa-actions">
      <BoardButton variant="secondary" onClick={()=>go('reports')}>一页纸 PDF、PPT 与 Excel</BoardButton>
      <BoardButton variant="secondary" onClick={()=>go('reports/drafts')}>导出文稿</BoardButton></div><Engine w={w} section="workbook"/></>;
    return <Engine w={w} section="drafts"/>;
  }
  if (id==='ops/aging') return <><BasisChanges w={w} run={pageRuns(w).at(-1)}/><AgingPage w={w} engine={canEdit(role)?<Engine w={w} section="results"/>:null}/></>;
  if ((viewer || role==='admin') && ['fin','ops'].includes(page.section)) return <ViewerResults w={w}/>;
  if (businessPages.has(id)) return <BusinessPage key={w.period.id+':'+id} w={w}/>;
  if (id==='fin/basis') return <><BasisComparison w={w}/><FinanceBasis w={w}/></>;
  if (id==='fin') return <><FinanceOverview w={w}/><Published w={w}/></>;
  if (id==='fin/policy' || id==='fin/provision') return <ProvisionPage w={w}/>;
  if (id==='fin/scope') return <Engine w={w} section="scope"/>;
  if (id==='ops/scale') return <><BasisChanges w={w} run={pageRuns(w).at(-1)}/><Scale w={w}/></>;
  if (id==='data/prepare' || id==='data/issues') return <Suspense fallback={<p>正在读取模板和数据问题…</p>}><DataIssues ask={w.readOnly?undefined:w.ask} taskId={task.id}/></Suspense>;
  const tool=toolNames[id];
  if (tool) return <Suspense fallback={<p role="status">正在打开收缴工具…</p>}><CollectionToolkit ask={w.readOnly?undefined:w.ask} taskId={task.id} tool={tool} windowId={w.period.id} basisId={w.basis?.id} readOnly={w.readOnly}/></Suspense>;
  if (id==='data/background') return <Background w={w}/>;
  if (id==='data/structure' || id==='data/details') return <>
    {!w.readOnly && <div className="wa-actions"><BoardButton variant="secondary" onClick={()=>go('data/prepare')}>下载模板</BoardButton>
      <BoardButton variant="secondary" onClick={()=>go('data/issues')}>导入已有台账</BoardButton></div>}
    {id==='data/details' && <><BillingPanel ask={w.readOnly?undefined:w.ask} key={w.period.id} windowId={w.period.id} taskId={task.id} period={task.period} practice={!!task.sample} readOnly={w.readOnly} preparation/>
      {!w.readOnly && <BuildAging w={w}/>}</>}
    {w.readOnly ? <PeriodLibrary w={w}/> : <Engine w={w} section="materials"/>}</>;
  if (['ops/collection','ops/caliber','ops/bills'].includes(id)) return <BillingPanel ask={w.readOnly?undefined:w.ask} key={w.period.id} windowId={w.period.id} taskId={task.id} period={task.period} practice={!!task.sample} readOnly={w.readOnly}/>;
  if (id==='library') return <Engine w={w} section="methods"/>;
  if (id==='close/health') return <Health w={w}/>;
  // RollforwardPanel already emits fnd:task-changed. Let WebApp coalesce it with the server event.
  if (id==='close/roll') return <RollforwardPanel taskId={task.id} datasets={state?.datasets??[]} runs={state?.runs??[]} busy={w.readOnly}/>;
  if (id==='close/controls' || id==='close/exceptions') return <ControlsPanel taskId={task.id} busy={w.readOnly} onChanged={w.refresh}/>;
  if (id==='close') return <><Button variant="link" onClick={()=>go('fin/adjust')}>管理调整 →</Button><Engine w={w} section="close"/></>;
  if (id==='close/reconcile' || id==='close/journal') return <div className="wa-stack">
    {id==='close/journal' && <ProvisionJournals key={w.period.id} w={w}/>}
    <section className="wa-card wa-stack"><h2>{page.title}</h2>
    <p>选择命令，在右侧助手中核对资料并发送。分录只生成草稿，不会过账。</p><Commands w={w}/>
    {id==='close/journal' && <Engine w={w} section="results"/>}</section></div>;
  return <div className="wa-stack">
    {id==='ops' && <Published w={w}/>}
    {(id==='fin/custom' || id==='ops/custom') && !w.readOnly && <><ChartExplorer w={w}/><DraftAnalysis w={w}/></>}
    <Commands w={w}/>
    {id==='fin/variance' && <VarianceResults key={w.period.id} w={w}/>}
    <Engine w={w} section={['ops','ops/health','ops/contracts','ops/projects'].includes(id)?'operations':'results'}/>
  </div>;
}
