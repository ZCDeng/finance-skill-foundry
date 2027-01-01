import { RiCloseLine, RiExpandDiagonalLine, RiCollapseDiagonalLine, RiSparkling2Fill } from '@remixicon/react';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { bridge, type Bridge, type PreviewSpec, type SourceLocatorResult } from '../bridge.js';
import { watchTask } from './taskEvents.js';
import { webSession } from '../lib/webBridge.js';
import { OpenWorkbookSource, PreviewBar } from '../views/Preview.js';
import { WorkbookPreviewPane } from '../views/WorkbookPreviewPane.js';
import { AssistantWelcome } from '../components/affectui/layer-stack.js';
import { ThinkingLoader } from '../components/affectui/thinking-loader-clean.js';
import { bindReceipt, hasIntent, previewTurn, scopedIntent, turnPurpose } from '../views/conversation/financeContext.js';
import type { ContextReceipt, TurnContext } from '../types/financeContext.js';
import { BusinessAskProvider } from './BusinessAsk.js';
import { ConversationPane } from '../views/conversation/ConversationPane.js';
import { ASK_EVENT } from '../views/guide/ask.js';
import { GUIDE_EVENT } from '../views/guide/GuideHub.js';
import type { Dashboard } from '../views/analysis/dashboardModel.js';
import { canEdit, menuPath, modelTab, parsePath, roleName, type Go, type Location } from './menu.js';
import { message, periodPath, request, unwrap, useRead, type Ask, type Basis, type Periods, type PeriodView, type Publication, type Session, type Source, type Workspace } from './api.js';
import { Navigation } from './Navigation.js';
import { GuidedWorkspace } from './guidance/Flow.js';
import { GuidePanel } from './guidance/Panel.js';
import { available } from './guidance/plans.js';
import { AdminAssistant } from './AdminAssistant.js';
import { PageContent } from './Pages.js';
import './web.css';

type Chat = {
  task:string; sessionId:string; boundPeriod?:string; attempt:number;
  draft?:string; draftContext?:TurnContext; draftReceipt?:ContextReceipt;
  onReady?:(error?:string) => void;
};
type FailedAsk = {problem:string; question?:string; draftId?:string; options?:Parameters<Ask>[2]};
const interrupted = '对话已关闭，或任务、版本已切换。未收到助手回执。';

type Snapshot = {name:string;row:Record<string,unknown>};

function sameCards(before: Dashboard, after: Dashboard) {
  if (before.cards.length !== after.cards.length) return false;
  const prior = new Map(before.cards.map(card => [card.id, JSON.stringify(card)]));
  return after.cards.every(card => prior.get(card.id) === JSON.stringify(card));
}

function useMobile() {
  const [mobile, set] = useState(() => window.matchMedia('(max-width: 1024px)').matches);
  useEffect(() => {
    const match = window.matchMedia('(max-width: 1024px)');
    const change = () => set(match.matches);
    match.addEventListener('change',change);
    return () => match.removeEventListener('change',change);
  }, []);
  return mobile;
}
function useRoute() {
  const [url,setUrl] = useState(() => new URL(window.location.href));
  useEffect(() => {
    const back = () => setUrl(new URL(window.location.href));
    window.addEventListener('popstate',back);
    return () => window.removeEventListener('popstate',back);
  }, []);
  const route = parsePath(url);
  const navigate = useCallback((path: string, replace = false) => {
    if (replace) history.replaceState(null,'',path);
    else history.pushState(null,'',path);
    setUrl(new URL(window.location.href));
  },[]);
  return {route,navigate,certified:!!url.searchParams.get('certified_source')};
}

export function WebApp({ session }: { session?: Session }) {
  const [attempt,retry] = useState(0);
  const {data,error} = useRead(session ? undefined : 'session', () => webSession(), attempt);
  const api = bridge();
  const active = session ?? data;
  if (active && !Object.hasOwn(roleName, active.user.role)) return <main className="wa-start" role="alert">无法识别当前账号的角色，请联系工作空间管理员。</main>;
  if (!api || !active) return <main className="wa-start" role="status">{error || (!api ? '连接服务失败' : '正在打开工作空间…')}
    {error && <BoardButton onClick={() => retry(attempt + 1)}>重新连接</BoardButton>}</main>;
  return <Connected api={api} session={active} />;
}

function Connected({api,session}: {api: Bridge; session: Session}) {
  const {route,navigate,certified} = useRoute();
  const {workspaceId:ws,user:{role}} = session;
  const [revision,setRevision] = useState(0);
  const [boardRevision,refreshBoard] = useState(0);
  const refresh = useCallback(() => setRevision(n => n+1),[]);
  const mobile = useMobile();
  const index = useRead(ws, () => request<Periods>('/api/period-results'),revision);
  const list = useRead(ws, async () => unwrap(await api.tasks('all')),revision);
  const windows = index.data?.windows ?? [];
  const tasks = list.data ?? [];
  const period = windows.find(p => (!route?.version || String(p.version) === route.version) && (!route?.period || p.period === route.period));
  const topic = route?.topic;
  const monthly = index.data?.tasks.find(t => t.kind === 'monthly' && t.period === period?.period);
  const taskId = topic || period?.task_id || monthly?.id;
  const task = tasks.find(t => t.id === taskId);
  const location: Location = {ws,topic,period: period?.period,version: period && String(period.version)};
  const go: Go = (id,override) => navigate(menuPath(id,{ ...location, ...override }));
  useEffect(() => {
    if (route?.page.id === 'home' && !route.ws) navigate(menuPath('home',{ws,period:route.period,version:route.version}),true);
  },[route?.page.id,route?.ws,navigate,ws]);
  const denied = !route || !!(route.ws && route.ws !== ws) || !route.page.roles.includes(role)
    || !!topic && index.data?.tasks.some(t => t.id === topic && t.kind === 'monthly');
  const periodResultId = topic ? undefined : period?.id;
  const topicPeriod = topic ? index.data?.tasks.find(t => t.id === topic)?.period_result_id : undefined;
  const version = topic ? windows.find(p => p.id === topicPeriod) : period;
  const stale = !!version && !version.sample && windows.some(p => p.period === version.period && p.version > version.version);
  const limited = !!session.user.organizations?.length;
  const readOnly = mobile || stale || limited || !canEdit(role) || !!(task?.lifecycle_status && task.lifecycle_status !== 'active');
  const readingPublished = readOnly && route?.page.section === 'reports' && route.page.id !== 'reports';
  const basis = useRead(readingPublished ? undefined : period?.id, () => request<Basis>(periodPath(period!,'basis')),revision);
  const publications = useRead(period?.id, () => request<{publications:Publication[]}>(periodPath(period!,'publications')),revision);
  const operations = route?.page.section === 'ops' || route?.page.id === 'topics/:id/ops';
  const blocked = operations && basis.data?.status !== 'confirmed';
  const scope = !denied && !blocked && task ? task.id + ':' + (period?.id ?? '') : undefined;
  // Reordering alone needs no new run data. An approval, edit or removal
  // changes which cells may be displayed, so reload the authorized projection.
  const monthlyKey = !topic && period ? scope : undefined;
  const previous = useRef<PeriodView | undefined>(undefined);
  useEffect(() => { previous.current = undefined; }, [monthlyKey, revision]);
  const monthlyView = useRead(monthlyKey, async () => {
    const path = periodPath(period!, 'view');
    const prior = previous.current;
    if (prior?.dashboard) {
      const {dashboard} = await request<Pick<PeriodView,'dashboard'>>(path + '?board_only=true');
      if (dashboard && sameCards(prior.dashboard, dashboard)) return {...prior, dashboard};
    }
    return request<PeriodView>(path);
  },revision + boardRevision);
  useEffect(() => { previous.current = monthlyView.data; }, [monthlyView.data]);
  const topicState = useRead(topic && api.analysisState ? scope : undefined,
    async () => unwrap(await api.analysisState!(task!.id)), revision);
  const topicBoard = useRead(topic && api.financeCall ? scope : undefined,async () =>
    unwrap(await api.financeCall!(task!.id,'dashboard-read')).dashboard as Dashboard | null, revision + boardRevision);
  const state = topic ? topicState.data : monthlyView.data?.state;
  const board = topic ? topicBoard.data : monthlyView.data?.dashboard;
  const [preview, showPreview] = useState<PreviewSpec>();
  const [snapshot,showSnapshot]=useState<{data:Snapshot;row:number;column?:string}>();
  const [problem,setProblem] = useState('');
  const [assistant,setAssistant] = useState(false);
  const [guideQuery,setGuideQuery] = useState<string>();
  const [chat,setChat] = useState<Chat>();
  const [chatError, setChatError] = useState<FailedAsk>();
  const [connecting,setConnecting] = useState(false);
  const pending = useRef<{controller:AbortController; source?:FailedAsk} | undefined>(undefined);
  const nextAttempt = useRef(0);
  // Management tools belong to the workspace, even while the initial period is loading.
  const assistantScope = role === 'admin' ? undefined : scope;
  const identity = useMemo(() => ({}), [assistantScope,ws,session.user.id,role,readOnly,topicPeriod,stale,mobile,limited]);
  const current = useRef(identity);
  const activeThread = useRef<string | undefined>(undefined);
  const rememberThread = useCallback((id:string) => { activeThread.current = id; }, []);
  const [expanded,setExpanded] = useState(false);
  const wide = expanded && !mobile;
  useEffect(() => setExpanded(false), [scope, route?.page.id, mobile]);
  function closeAssistant() {
    setGuideQuery(undefined);
    pending.current?.controller.abort();
    setConnecting(false);
    if (pending.current?.source) {
      setChatError(pending.current.source);
      setChat(undefined);
    } else if (chat && activeThread.current && chat.sessionId !== activeThread.current) {
      setChat({...chat, sessionId:activeThread.current});
    }
    setExpanded(false);
    setAssistant(false);
    document.getElementById('assistant-trigger')?.focus();
  }
  const sourceTicket = useRef(0);
  useLayoutEffect(() => {
    current.current = identity;
    setGuideQuery(undefined);
    sourceTicket.current++;
    activeThread.current = undefined;
    showSnapshot(undefined);
    setChat(undefined); setAssistant(false); setConnecting(false); setProblem(''); setChatError(undefined); showPreview(undefined);
    return () => { pending.current?.controller.abort(); pending.current = undefined; current.current = {}; };
  },[identity]);
  useEffect(() => {
    let timer = 0;
    const changed = () => { clearTimeout(timer); timer = window.setTimeout(refresh,400); };
    window.addEventListener('fnd:task-changed',changed);
    return () => { clearTimeout(timer); window.removeEventListener('fnd:task-changed',changed); };
  },[refresh]);
  // A pending basis blocks financial reads, but approval arrives on the task stream.
  const watchedTask = !denied && task ? task.id : undefined;
  const basisTask = operations && topic ? period?.task_id : undefined;
  useEffect(() => {
    if (!watchedTask || typeof EventSource === 'undefined') return;
    const reconcile = () => {
      window.dispatchEvent(new Event('fnd:server-changed'));
      window.dispatchEvent(new Event('fnd:task-changed'));
    };
    const stop = watchTask(watchedTask, () => refreshBoard(n => n + 1), reconcile);
    const stopBasis = basisTask && basisTask !== watchedTask
      ? watchTask(basisTask, () => {}, reconcile) : undefined;
    return () => { stop(); stopBasis?.(); };
  }, [role,watchedTask,basisTask]);
  const viewerQuery = role==='viewer' && !mobile && !stale && !limited;
  const pageId = route?.page.id;
  const purpose = pageId === 'reports/drafts' || pageId === 'topics/:id/drafts' || pageId === 'reports/review'
    ? 'draft' : ['fin','ops','topics','reports'].includes(route?.page.section ?? '') ? 'analysis' : 'default';
  const ask: Ask = useCallback(async (question,draftId,options) => {
    const prefill = !!(question || draftId || hasIntent(options?.context));
    if (current.current !== identity || (options?.targetTaskId && options.targetTaskId !== taskId)) {
      if (options?.requireAck) throw new Error(interrupted);
      return;
    }
    setGuideQuery(undefined);
    setAssistant(true);
    if (!scope || !taskId || (readOnly && !viewerQuery) || (viewerQuery && prefill)) {
      if (options?.requireAck) throw new Error('当前无法向助手转交问题，请检查任务、版本和权限。');
      return;
    }
    if (!prefill && chat?.task === taskId && !chatError) return;
    pending.current?.controller.abort();
    const controller = new AbortController();
    pending.current = {controller,source:prefill ? {problem:interrupted,question,draftId,options} : undefined};
    const {signal} = controller;
    const wait = <T,>(operation:Promise<T>) => Promise.race([operation,new Promise<never>((_,reject) => {
      signal.addEventListener('abort',() => reject(new Error(interrupted)),{once:true});
    })]);
    const check = () => { if (signal.aborted || identity !== current.current) throw new Error(interrupted); };
    setConnecting(true); setChatError(undefined);
    try {
      const intent = {...options?.context};
      if (draftId && !intent.refs?.some(ref => ref.kind === 'draft' && ref.draftId === draftId)) {
        intent.refs = [...intent.refs ?? [], {kind:'draft',draftId}];
        intent.scene ??= 'report';
      }
      const context = scopedIntent(intent,periodResultId);
      const receipt = prefill ? await wait(previewTurn(api,taskId,context)) : undefined;
      check();
      const bound = receipt ? bindReceipt(context,receipt) : context;
      const opening = !prefill && api.agentResume
        ? (periodResultId ? api.agentResume(taskId,bound) : api.agentResume(taskId))
        : api.harnessOpen?.('analysis',taskId,{verbatim:question,draftId,purpose:turnPurpose(bound,receipt?.scene) ?? purpose,
            submit:options?.submit,requestId:options?.requestId,context:bound},signal);
      if (!opening) throw new Error('对话服务暂不可用。');
      const result = unwrap(await wait(opening));
      check();
      const expected = periodResultId ?? topicPeriod ?? receipt?.periodResultId;
      if (!result.sessionId || (result.taskId && result.taskId !== taskId)
          || (expected && result.periodResultId !== expected)) {
        throw new Error('助手返回了其他任务或版本的对话，请重新选择。');
      }
      if (options?.submit && !result.submitted) throw new Error(result.blockedReason || '尚未发送，请检查对话设置。');
      const next: Chat = {task:taskId,sessionId:result.sessionId,boundPeriod:result.periodResultId,attempt:++nextAttempt.current};
      activeThread.current = result.sessionId;
      setConnecting(false);
      if (!prefill || result.submitted) { setChat(next); return; }
      // A successful open alone does not mean that the recipient loaded the draft.
      const received = new Promise<void>((resolve,reject) => {
        const onReady = (problem?:string) => {
          if (signal.aborted) return;
          if (problem) reject(new Error(problem));
          else { setChat(next); resolve(); }
        };
        setChat({...next,draft:question,draftContext:bound,draftReceipt:receipt,onReady});
      });
      await wait(received);
      check();
    } catch (error) {
      if (!signal.aborted && identity === current.current) {
        setChat(undefined);
        setChatError({problem:message(error),question,draftId,options});
        controller.abort();
      }
      if (options?.requireAck) throw error;
    } finally {
      if (pending.current?.controller === controller) {
        pending.current = undefined;
        setConnecting(false);
      }
    }
  },[api,identity,scope,taskId,periodResultId,topicPeriod,readOnly,viewerQuery,chat,chatError,purpose]);
  useEffect(() => {
    const assistant = (e:Event) => void ask(String((e as CustomEvent).detail || ''));
    const guide = (event: Event) => {
      const url = new URL(menuPath('guide',{ws,period:period?.period,version:period && String(period.version)}), window.location.href);
      const article = (event as CustomEvent).detail;
      if (typeof article === 'string' && /^[a-z][a-z0-9-]{0,63}$/.test(article)) url.searchParams.set('article',article);
      navigate(url.pathname + url.search);
    };
    window.addEventListener(ASK_EVENT,assistant);
    window.addEventListener(GUIDE_EVENT,guide);
    return () => { window.removeEventListener(ASK_EVENT,assistant); window.removeEventListener(GUIDE_EVENT,guide); };
  },[ask,ws,navigate,period]);
  const openSource = async (spec:Source) => {
    if (!taskId || !api.sourceLocatorOpen) { setProblem('当前记录没有可打开的来源。'); return; }
    const seq = ++sourceTicket.current;
    try {
      const {task,sha256,page,locator,snapshot:data,viewer,status}:SourceLocatorResult & {snapshot?:Snapshot} =
        unwrap(await api.sourceLocatorOpen(taskId,spec));
      if (seq !== sourceTicket.current) return;
      setProblem('');
      if (status==='ok' && viewer==='snapshot' && data) {
        showPreview(undefined);
        showSnapshot({data,row:Number(locator?.source_row),column:typeof locator?.source_column==='string'?locator.source_column:undefined});
        return;
      }
      if (!task || !sha256 || !page) throw new Error('当前来源没有可预览的工作表。');
      showSnapshot(undefined);
      showPreview({task,sha256,page,excel_range:typeof locator?.excel_range === 'string' ? locator.excel_range : undefined});
    } catch (error) { if (seq === sourceTicket.current) setProblem(message(error)); }
  };
  const sample = async () => {
    if (!api.taskSampleReference && !api.taskSample) throw new Error('当前服务没有示例。');
    const {id} = unwrap(await (api.taskSampleReference ? api.taskSampleReference() : api.taskSample!()));
    const current = await request<Periods>('/api/period-results');
    refresh();
    const next = current.windows.find(p => p.task_id === id);
    if (next) go('home',{period:next.period,version:String(next.version)});
    else go('topics/:id',{topic:id});
  };
  if (!route || denied) return <main className="wa-start"><h1>{route ? '没有访问权限' : '找不到此页面'}</h1>
    {route && <p>需要{route.page.roles.map(r => roleName[r]).join('、')}权限并进入对应工作空间。请联系工作空间管理员。</p>}
    <BoardButton onClick={() => navigate(menuPath('home',{ws}))}>返回首页</BoardButton></main>;
  const page = route.page;
  const w: Workspace = {api,session,page,period,periods:index.data ?? {windows:[],tasks:[]},tasks,task,basis:basis.data,basisError:basis.error,
    state,board,progress:monthlyView.data?.progress,reports:monthlyView.data?.reports,
    calculationOptions:monthlyView.data?.calculation_options,
    collection:monthlyView.data?.collection,publications:publications.data?.publications,
    go,ask,openSource,preview:showPreview,refresh,readOnly,mobile,sample};
  const loadingHome = page.id==='home' && task && (!state || board===undefined || !basis.data);
  const error = problem || index.error || list.error || monthlyView.error || topicState.error || topicBoard.error || publications.error;
  const launchGuide = (query='') => {
    if (!available(w)) return;
    setExpanded(false);
    setGuideQuery(query);
    setAssistant(true);
  };
  return <OpenWorkbookSource.Provider value={showPreview}>
    <BusinessAskProvider w={w}>
    <GuidedWorkspace w={w} close={closeAssistant} launch={launchGuide}>
    <Navigation w={w} stale={stale} assistant={assistant} onAssistant={() => assistant ? closeAssistant() : chatError ? setAssistant(true) : void ask()}>
      <main className="wa-main" data-guide-page={page.id} key={(modelTab(page.id) ? 'admin/models' : page.id) + ':' + scope + ':' + period?.id}>
        {error && <div className="wa-error" role="alert">{error} <Button variant="link" onClick={() => {setProblem('');refresh();}}>重试</Button></div>}
        {index.data && list.data ? (!certified && route.period && !period ? <p>找不到指定的期间或版本，请在上方重新选择。</p> :
          topic && !task ? <p>找不到此专题，请返回专题列表。</p> :
          loadingHome && !error && !basis.error ? <p role="status">正在读取本期进度和已认可的数字…</p> : <PageContent w={w} />) : !error ? <p role="status">正在读取期间…</p> : null}
      </main>
      {assistant && <aside id="assistant-panel" className="wa-assistant" aria-label="助手面板" data-expanded={wide}
        onKeyDown={e => {
          if (wide && e.key === 'Escape' && !e.defaultPrevented && !e.nativeEvent.isComposing &&
              e.currentTarget.contains(e.target as Node) && !(e.target instanceof HTMLSelectElement)) setExpanded(false);
        }}>
        <header className="wa-assistant-heading">
          <span className="wa-assistant-emblem"><RiSparkling2Fill size={17} aria-hidden/></span>
          <h2>{role === 'admin' ? '管理助手' : '财务助手'}</h2>
          {role === 'admin' ? <span className="wa-assistant-context">{roleName.admin}</span> :
            <span className="wa-assistant-context" title={task?.title}>{task?.title ?? '未选择资料'}{version && ' · v' + version.version}</span>}
          {available(w) && <BoardButton variant="secondary" size="xs" disabled={connecting}
            onClick={()=> guideQuery===undefined ? launchGuide() : void ask()}>{guideQuery===undefined?'带我核对':'返回对话'}</BoardButton>}
          {!mobile && <Button size="icon" variant="ghost" aria-label={wide ? '收起专注视图' : '展开专注视图'} aria-pressed={wide}
            title={wide ? '收起专注视图（Esc）' : '展开专注视图'} onClick={()=>setExpanded(!wide)}>
            {wide ? <RiCollapseDiagonalLine size={17}/> : <RiExpandDiagonalLine size={17}/>}
          </Button>}
          <Button size="icon" variant="ghost" aria-label="关闭助手" title="关闭助手" onClick={closeAssistant}><RiCloseLine size={19}/></Button>
        </header>
        {guideQuery!==undefined && available(w) ? <GuidePanel w={w} initial={guideQuery} key={period?.id + ':' + guideQuery}/> :
          role === 'admin' ? <AdminAssistant key={ws + ':' + session.user.id} session={session}
          open={id => { closeAssistant(); go(id); }}/>
          : readOnly && !viewerQuery ? <AssistantWelcome title="当前为只读模式" description={mobile
          ? '请在电脑端打开助手，手机上可继续查看已发布的汇报。' : stale
            ? '当前为历史版本，请切换到最新版本后使用助手。' : '此工作空间或任务仅允许查看。'}/>
          : blocked && period ? <AssistantWelcome title={basis.error ? '财务基数读取失败' : '等待确认财务基数'}
            description={basis.error || (role === 'manager' ? '请先核对并确认本期财务基数，再进行经营分析。' : '本期财务基数需由财务经理确认后才能进行经营分析。')}>
            {!viewerQuery && <div className="wa-actions"><BoardButton size="small" onClick={() => {
              closeAssistant(); go('fin/basis');
            }}>查看财务基数</BoardButton></div>}
          </AssistantWelcome>
          : !task ? <AssistantWelcome title="先选择分析资料" description="请先导入月结结果，或打开一个专题。">
            {!viewerQuery && <div className="wa-actions">
              <BoardButton size="small" onClick={()=>{closeAssistant();go('data');}}>导入月结结果</BoardButton>
              <BoardButton size="small" variant="secondary" onClick={()=>{closeAssistant();go('topics');}}>打开专题列表</BoardButton>
            </div>}
          </AssistantWelcome>
          : connecting ? <div className="wa-assistant-load"><ThinkingLoader label="正在连接"/></div>
          : chat?.task === task.id && <ConversationPane expanded={wide} onThreadChange={rememberThread} viewer={viewerQuery} key={chat.attempt} taskId={task.id} sessionId={chat.sessionId}
            revisions={state?.drafts} periodResultId={periodResultId} boundPeriod={chat.boundPeriod} initial={chat.onReady ? chat : undefined}
            purpose={purpose}
            onSettings={() => {closeAssistant(); go('me/models');}} onPreview={showPreview} onSource={locator => {
              if (typeof locator.fact_id === 'string') void openSource({fact_id:locator.fact_id});
              else if (typeof locator.run_id === 'string' && typeof locator.row === 'number') void openSource({run_id:locator.run_id,row:locator.row,column: typeof locator.column === 'string' ? locator.column : undefined});
            }} />}
        {guideQuery===undefined && chatError && <div className="fa-chat-error fa-handoff-error" role="alert">
          {chatError.problem}
          {chatError.question && <textarea aria-label="未转交的问题" readOnly value={chatError.question}/>}
          <BoardButton variant="secondary" size="small" onClick={() => void ask(chatError.question,chatError.draftId,
            {...chatError.options,submit:false,requireAck:false})}>{chatError.question ? '重新接收为草稿' : '重新连接'}</BoardButton>
        </div>}
      </aside>}
      {snapshot && !preview && <aside className="wa-source wa-card" aria-label="数字来源">
        <div className="wa-split"><h2>{snapshot.data.name} · 第 {snapshot.row} 行</h2>
          <BoardButton variant="secondary" onClick={()=>showSnapshot(undefined)}>关闭来源</BoardButton></div>
        <div className="wa-table"><table><thead><tr><th>字段</th><th>来源值</th></tr></thead>
          <tbody>{Object.entries(snapshot.data.row).map(([key,value])=><tr key={key}>
            <th>{key}</th><td>{snapshot.column===key?<mark>{String(value)}</mark>:String(value??'—')}</td>
          </tr>)}</tbody></table></div>
      </aside>}
      {preview && <aside className="wa-source" aria-label="数字来源"><PreviewBar task={tasks.find(t => t.id === preview.task) ?? null} preview={preview}
        onClose={() => {showPreview(undefined);void api.previewClose?.();}} /><WorkbookPreviewPane key={preview.sha256} preview={preview} /></aside>}
    </Navigation>
    </GuidedWorkspace>
    </BusinessAskProvider>
  </OpenWorkbookSource.Provider>;
}
