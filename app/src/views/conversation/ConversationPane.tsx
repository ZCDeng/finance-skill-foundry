import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { RiAddLine, RiSettings3Line, RiShareForwardLine, RiLock2Line, RiTeamLine, RiArrowDownLine } from '@remixicon/react';
import type { AgentEvent, ChatRequest, ModelPurpose } from '../../types/agent.js';
import type { TurnContext } from '../../types/financeContext.js';
import type { Catalogue } from '../../types/credentials.js';
import { bridge, isWebBridge, type Answer, type AnalysisDraft, type ConversationThread, type PreviewSpec } from '../../bridge.js';
import { request as webRequest, useAction } from '../../web/api.js';
import { webSession } from '../../lib/webBridge.js';
import { Button } from '../../components/ui/button.js';
import { ThreadList } from '../../components/affectui/thread-list.js';
import { ThinkingLoader } from '../../components/affectui/thinking-loader-clean.js';
import { Checkbox } from '@/components/boardui/base/checkbox/checkbox.js';
import { Input } from '../../components/ui/input.js';
import { NativeSelect } from '../../components/ui/native-select.js';
import { OpenWorkbookSource } from '../Preview.js';
import { AskUserQuestionCard } from './AskUserQuestionCard.js';
import { ConversationComposer } from './ConversationComposer.js';
import { MessageRow } from './MessageRow.js';
import { append, reconcile, turnsOf, type ConversationHistory, type SourceProps } from './conversation.js';
import './ConversationPane.css';

type Props = SourceProps & {
  periodResultId?: string;
  boundPeriod?: string;
  revisions?: AnalysisDraft[];
  initial?: Pick<ConversationHistory, 'draft'|'draftContext'|'draftReceipt'> & {onReady?:(error?:string) => void};
  viewer?: boolean;
  purpose?: ModelPurpose;
  expanded?: boolean;
  onThreadChange?: (id: string) => void;
  sessionId: string;
  onSettings: () => void;
  onPreview?: (spec: PreviewSpec) => void;
};

export function ConversationPane({onPreview, ...props}: Props) {
  const key = JSON.stringify([props.taskId, props.periodResultId, props.boundPeriod, props.sessionId]);
  const pane = props.viewer ? <Session key={key} {...props} picker={null}/> : <ThreadPane key={key} {...props}/>;
  return onPreview ? <OpenWorkbookSource.Provider value={onPreview}>{pane}</OpenWorkbookSource.Provider> : pane;
}

function ThreadPane(props: Props) {
  const api = bridge();
  const [threads, setThreads] = useState<ConversationThread[]>([]);
  const [selected, select] = useState(props.sessionId);
  const {onThreadChange} = props;
  useEffect(() => { onThreadChange?.(selected); }, [selected, onThreadChange]);
  const [editing, setEditing] = useState(false);
  const [creating, setCreating] = useState(false);
  const busy = creating || !!props.initial;
  const [title, setTitle] = useState('');
  const [shared, setShared] = useState(false);
  const [problem, setProblem] = useState('');
  const [refresh, setRefresh] = useState(0);
  const task = props.taskId;
  const {periodResultId} = props;
  const boundPeriod = props.boundPeriod ?? periodResultId;
  useEffect(() => {
    if (!api?.agentThreads) return;
    let live = true;
    void (periodResultId ? api.agentThreads(task,periodResultId) : api.agentThreads(task)).then(result => {
      if (!live) return;
      if (!result.ok) { setProblem(result.message); return; }
      setThreads(result.value.filter(row => row.taskId === task && (row.periodResultId ?? undefined) === boundPeriod));
      setProblem('');
    }).catch(() => { if (live) setProblem('暂时无法读取对话列表。'); });
    return () => { live = false; };
  }, [api, task, periodResultId, boundPeriod, refresh]);

  const close = () => { setEditing(false); setTitle(''); setShared(false); setProblem(''); };
  const create = async () => {
    if (!api?.agentThreadCreate || busy || !title.trim()) return;
    setCreating(true);
    try {
      const result = await api.agentThreadCreate(task, {title: title.trim(), shared, ...(periodResultId && {periodResultId})});
      if (!result.ok) { setProblem(result.message); return; }
      if (result.value.taskId !== task || (result.value.periodResultId ?? undefined) !== boundPeriod) {
        setProblem('会话与当前任务或版本不匹配。'); return;
      }
      setThreads(current => [...current, result.value]);
      select(result.value.sessionId);
      setRefresh(value => value + 1);
      close();
    } catch {
      setProblem('新建对话失败，请重试。');
    } finally {
      setCreating(false);
    }
  };
  const selectedThread = threads.find(t => t.sessionId === selected);
  function choose(id: string) {
    if (!threads.some(row => row.sessionId === id)) return;
    select(id);
    close();
  }
  const picker = api?.agentThreads && api.agentThreadCreate ? <div className="fa-chat-threads">
    <div className="fa-thread-picker">
      <div className="fa-thread-current">
        {selectedThread?.shared ? <RiTeamLine aria-hidden size={15}/> : <RiLock2Line aria-hidden size={15}/>}
        <NativeSelect className="border-transparent bg-transparent shadow-none text-body-2-medium" aria-label="切换对话" title={selectedThread?.title} value={selected} disabled={busy}
          onChange={event => choose(event.target.value)}>
          {!selectedThread && <option value={selected}>当前对话</option>}
          {threads.map(thread => <option value={thread.sessionId} key={thread.sessionId}>
            {thread.shared ? '团队共享' : '仅自己'} · {thread.title}
          </option>)}
        </NativeSelect>
      </div>
      <Button type="button" size="sm" variant="ghost" disabled={busy} aria-expanded={editing}
        onClick={() => editing ? close() : setEditing(true)}>{!editing && <RiAddLine size={16} aria-hidden/>}{editing ? '取消' : '新建对话'}</Button>
    </div>
    {!editing && isWebBridge() && selectedThread && !selectedThread.shared &&
      <ShareAnalysis key={selected} taskId={task} sessionId={selected}/>}
    {editing && <form onSubmit={event => { event.preventDefault(); void create(); }}>
      <Input aria-label="对话名称" placeholder="对话名称" autoFocus required maxLength={100} value={title}
        disabled={busy} onChange={event => setTitle(event.target.value)}/>
      <div>
        <Checkbox size="sm" isSelected={shared} isDisabled={busy} onChange={setShared}>与团队共享</Checkbox>
        <Button type="submit" size="sm" disabled={busy || !title.trim()}>{shared ? '创建共享对话' : '创建私密对话'}</Button>
      </div>
    </form>}
    {problem && <small role="alert">{problem} {!editing && <Button type="button" size="sm" variant="ghost"
      onClick={() => setRefresh(value => value + 1)}>刷新列表</Button>}</small>}
  </div> : null;
  return <div className="fa-thread-layout">
    {props.expanded && picker && threads.length > 0 && <ThreadList threads={threads} selected={selected} disabled={busy} choose={choose}/>}
    <Session key={selected} {...props} sessionId={selected} picker={picker}
      initial={selected === props.sessionId ? props.initial : undefined}/>
  </div>;
}

function Session({sessionId, taskId, onSource, onSettings, picker, viewer, purpose:pagePurpose, periodResultId, boundPeriod, initial, revisions}: Props & { picker: ReactNode }) {
  const api = bridge();
  const incoming = useRef(initial);
  const [history, setHistory] = useState<ConversationHistory>();
  const [catalogue, setCatalogue] = useState<Catalogue>();
  const [selection, setSelection] = useState<Catalogue['selected']>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const log = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const [away, setAway] = useState(false);
  function toLatest() {
    following.current = true;
    setAway(false);
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }
  const eventsSeen = useRef(0);
  // Reading the history consumes the initial draft. Share this request across
  // StrictMode's mount/cleanup/mount probe, but never between sessions.
  const request = useRef<Promise<Answer<ConversationHistory>>>(undefined);
  useEffect(() => {
    const fail = (problem:string) => { setError(problem); incoming.current?.onReady?.(problem); };
    if (!api?.agentHistory) { fail('对话服务不可用。'); return; }
    let live = true;
    let ready = false;
    const queue: AgentEvent[] = [];
    const off = api.onAgentEvent?.((id, event) => {
      if (!live || id !== sessionId) return;
      eventsSeen.current++;
      if (!ready) queue.push(event);
      else setHistory(current => current && append(current, event));
    }, sessionId);
    request.current ??= api.agentHistory(sessionId);
    void request.current.then(result => {
      if (!live) return;
      if (!result.ok) {fail(result.message); return;}
      const snapshot = result.value;
      if (snapshot.taskId !== taskId || snapshot.sessionId !== sessionId || (snapshot.seat === 'viewer') !== !!viewer) {
        fail('会话与当前任务不匹配。');
        return;
      }
      const handoff = incoming.current;
      const context = handoff?.draftContext ?? snapshot.draftContext;
      if (((snapshot.periodResultId ?? undefined) !== (boundPeriod ?? periodResultId))
          || (context?.periodResultId && context.periodResultId !== snapshot.periodResultId)
          || (handoff && snapshot.draftContext && context?.fingerprint !== snapshot.draftContext.fingerprint)) {
        fail('会话与当前版本不匹配，请重新选择。');
        return;
      }
      setHistory(reconcile({...snapshot, draft:handoff?.draft ?? snapshot.draft, draftContext:context,
        draftReceipt:handoff?.draftReceipt ?? snapshot.draftReceipt}, queue));
      ready = true;
    }).catch(() => { if (live) fail('无法读取对话，请重试。'); });
    if (!viewer) void api.providersList?.().then(result => {
      if (!live) return;
      if (result.ok) setCatalogue(result.value);
      else setError(result.message);
    }).catch(() => { if (live) setError('无法读取模型配置。'); });
    return () => {live = false; off?.();};
  }, [api, sessionId, taskId, retry, viewer, boundPeriod, periodResultId]);

  const models = catalogue?.providers.flatMap(provider => provider.models.map(model => ({
    provider: provider.id, model: model.modelId, label: provider.label + ' · ' + (model.label || model.modelId),
  }))) ?? [];
  const [selectionPurpose,setSelectionPurpose] = useState<ModelPurpose>();
  const purpose = selectionPurpose ?? pagePurpose;
  const automatic = purpose && purpose !== 'default' ? catalogue?.routes?.[purpose] : undefined;
  const configured = automatic ?? catalogue?.selected;
  const preset = models.find(row => row.provider === configured?.provider && row.model === configured.model);
  const selected = selection ?? preset;
  const active = models.findIndex(row => row.provider === selected?.provider && row.model === selected.model);
  const followPolicy = !!purpose && !!catalogue?.routes && !selection;
  const effective = models[active] ?? (catalogue?.routes ? undefined : models[0]);
  const routeName = automatic ? (purpose === 'draft' ? '文稿生成' : '财务分析') : '工作空间默认';
  const turns = useMemo(() => turnsOf(history?.events ?? []), [history?.events]);
  const waiting = history?.pending ? turns.slice().reverse().find(turn => turn.questions.length > 0) : undefined;
  useLayoutEffect(() => {
    const node = log.current;
    if (!node || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => {
      if (following.current || node.scrollHeight <= node.clientHeight) toLatest();
    });
    observer.observe(node);
    if (node.firstElementChild) observer.observe(node.firstElementChild);
    return () => observer.disconnect();
  }, []);

  useLayoutEffect(() => {
    if (following.current && log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [history]);

  async function submit(input: ChatRequest | 'stop', queue = false) {
    if (!history || busy) return false;
    setBusy(true);
    setError('');
    const before = eventsSeen.current;
    try {
      const steer = input !== 'stop' && !queue && history.running && 'text' in input;
      const control = input === 'stop' || steer;
      if (!control && !viewer && !effective) {
        setError(models.length ? '请先选择对话模型。' : '请联系组织管理员配置对话模型。');
        return false;
      }
      const choice = followPolicy || !effective ? {} : {provider:effective.provider, model:effective.model};
      const result = input === 'stop' ? await api?.agentControl?.(sessionId, 'stop')
        : steer && 'text' in input ? await api?.agentControl?.(sessionId, 'steer', input.text)
        : await api?.agentSend?.(sessionId, {...input, ...choice, ...(!viewer && purpose && {purpose}),
            ...(periodResultId && {context:{...input.context,periodResultId}})});
      if (!result?.ok || !('submitted' in result.value ? result.value.submitted : result.value.ok)) {
        setError(result && !result.ok ? result.message :
          (result?.ok && 'blockedReason' in result.value && result.value.blockedReason) || '操作未完成，请重试。');
        return false;
      }
      toLatest();
      if (before === eventsSeen.current && !control) setHistory(current => current && {...current, running: true});
      return true;
    } catch {
      setError('对话服务暂时不可用，请重试。');
      return false;
    } finally { setBusy(false); }
  }

  const welcome = !!history && !turns.length && !history.running && !history.pending && !error;
  const missingModel = !viewer && !!catalogue && models.length === 0 && !history?.running;
  const modelPicker = !viewer && <div className="fa-chat-model-picker">
      {models.length > 0 ? <NativeSelect wrapperClassName="fa-chat-model" className="border-transparent bg-transparent shadow-none text-body-2-medium" aria-label="对话模型" title={effective?.label}
        value={followPolicy ? -1 : Math.max(0, active)} disabled={history?.running || busy}
        onChange={event => setSelection(models[Number(event.target.value)])}>
        {purpose && catalogue?.routes && <option value={-1} disabled={!preset}>
          {preset ? routeName + ' · ' + preset.label : '请选择对话模型'}
        </option>}
        {models.map((model, i) => <option key={i} value={i}>{model.label}</option>)}
      </NativeSelect> : <Button variant="ghost" size="sm" onClick={onSettings}>{isWebBridge() ? '查看模型' : '配置模型'}</Button>}
      <Button type="button" variant="ghost" size="icon" aria-label="模型设置" title="模型设置" onClick={onSettings}>
        <RiSettings3Line size={18}/>
      </Button>
    </div>;
  return <section className="fa-chat" aria-label="任务对话">
    {viewer && !welcome && <p className="fa-chat-scope">只读查询范围为已认可的看板卡片和已发布文稿。输入“看板”或“文稿”查看。</p>}
    {picker}
    <div className="fa-chat-scroll" hidden={welcome}>
      <div ref={log} className="fa-chat-log" role="log" aria-label="历史消息" onScroll={event => {
        const node = event.currentTarget;
        following.current = node.scrollHeight - node.scrollTop - node.clientHeight < 48;
        setAway(!following.current);
      }}>
        <div className="fa-chat-feed">
          {!history && !error && <ThinkingLoader label="正在读取对话"/>}
          {history?.running && !turns.length && <ThinkingLoader label="正在处理"/>}
          {turns.map((turn, i) => <MessageRow key={i} turn={turn} taskId={taskId} sessionId={sessionId}
            onSource={onSource} waiting={turn === waiting} running={!!history?.running && i === turns.length - 1}/>)}
          {history && waiting && !history.running && waiting.questions.length === history.pending &&
            <AskUserQuestionCard key={turns.indexOf(waiting)} calls={waiting.questions}
              busy={busy} onSubmit={answers => void submit({answers})}/>}
        </div>
      </div>
      {away && <Button className="fa-chat-latest rounded-full" aria-label="回到最新消息" variant="outline" size="sm"
        onClick={toLatest}><RiArrowDownLine size={15} aria-hidden/>最新消息</Button>}
    </div>
    {error && <div className="fa-chat-error" role="alert">{error}
      {!history && <Button type="button" size="sm" variant="outline" onClick={() => {
        request.current = undefined;
        setError('');
        setRetry(retry + 1);
      }}>重试</Button>}
    </div>}
    {history && !viewer && !history.running && !!catalogue && models.length > 0 && !effective &&
      <p className="fa-chat-scope" role="status">当前用途未指定默认模型，请在下方选择对话模型后发送。</p>}
    {history && <ConversationComposer history={history} busy={busy} modelPicker={modelPicker}
      welcome={welcome} viewer={viewer} missingModel={missingModel} periodResultId={periodResultId}
      revisions={revisions} onReady={initial?.onReady} onPurpose={setSelectionPurpose}
      onSend={(text,queue,context?:TurnContext) => submit({text,...(context && {context})}, queue)}
      onStop={() => void submit('stop')}/>}
  </section>;
}

function ShareAnalysis({taskId,sessionId}:{taskId:string;sessionId:string}) {
  const [runs,setRuns] = useState<{id:string;name:string}[]>([]);
  const [selected,setSelected] = useState('');
  const {pending,error,notice,perform}=useAction();
  function findRuns() {
    return perform(async()=>{
      const result = await bridge()?.analysisState?.(taskId);
      if (!result?.ok) throw new Error('未能读取运行结果');
      const rows = result.value.runs.filter(run=>run.execution_status==='succeeded'
        && (run as {private_thread?:{session:string}}).private_thread?.session===sessionId)
        .map(run=>({id:run.id,name:result.value.analyses.find(a=>a.id===run.analysis_id)?.question || run.created_at}));
      setRuns(rows);
      setSelected(rows[0]?.id ?? '');
      if (!rows.length) throw new Error('本次对话还没有可以发布的私有计算结果。');
    });
  }
  return <>
    <div className={runs.length ? 'fa-chat-publish' : 'fa-chat-share'}>
      {!runs.length ? <Button size="icon" variant="ghost" aria-label="选择私有结果" title="选择私有结果发布到任务"
        disabled={pending} onClick={()=>void findRuns()}><RiShareForwardLine size={16} aria-hidden/></Button> :
        <><NativeSelect aria-label="要发布的运行" disabled={pending} value={selected} onChange={e=>setSelected(e.target.value)}>
          {runs.map(row=><option value={row.id} key={row.id}>{row.name}</option>)}
        </NativeSelect>
        <Button size="sm" disabled={pending} onClick={()=>void perform(async()=>{
          await webRequest('/api/tasks/'+taskId+'/threads/'+sessionId+'/runs/'+selected+'/publish',await webSession(),{});
          setRuns([]);
        },'运行结果已发布到任务，对话仍为私有。')}>发布到任务</Button>
        <Button size="sm" variant="ghost" onClick={()=>setRuns([])}>取消</Button></>}
    </div>
    {error && <small role="alert">{error}</small>}{notice && <small role="status">{notice}</small>}
  </>;
}
