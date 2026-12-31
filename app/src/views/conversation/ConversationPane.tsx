import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { RiAddLine, RiSettings3Line, RiShareForwardLine } from '@remixicon/react';
import type { AgentEvent, ChatRequest } from '../../types/agent.js';
import type { Catalogue } from '../../types/credentials.js';
import { bridge, isWebBridge, type Answer, type ConversationThread, type PreviewSpec } from '../../bridge.js';
import { request as webRequest, useAction } from '../../web/api.js';
import { webSession } from '../../lib/webBridge.js';
import { Button } from '../../components/ui/button.js';
import { Checkbox } from '@/components/boardui/base/checkbox/checkbox.js';
import { Input } from '../../components/ui/input.js';
import { NativeSelect } from '../../components/ui/native-select.js';
import { OpenWorkbookSource } from '../Preview.js';
import { AskUserQuestionCard } from './AskUserQuestionCard.js';
import { ConversationComposer } from './ConversationComposer.js';
import { MessageRow } from './MessageRow.js';
import { append, reconcile, turnsOf, type ConversationHistory, type SourceProps } from './conversation.js';
import './ConversationPane.css';

type Props = SourceProps & {viewer?: boolean; sessionId: string; onSettings: () => void; onPreview?: (spec: PreviewSpec) => void};

export function ConversationPane({onPreview, ...props}: Props) {
  const pane = props.viewer ? <Session {...props} picker={null}/> : <ThreadPane key={JSON.stringify([props.taskId, props.sessionId])} {...props}/>;
  return onPreview ? <OpenWorkbookSource.Provider value={onPreview}>{pane}</OpenWorkbookSource.Provider> : pane;
}

function ThreadPane(props: Props) {
  const api = bridge();
  const [threads, setThreads] = useState<ConversationThread[]>([]);
  const [selected, select] = useState(props.sessionId);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState('');
  const [shared, setShared] = useState(false);
  const [problem, setProblem] = useState('');
  const [refresh, setRefresh] = useState(0);
  const task = props.taskId;
  useEffect(() => {
    if (!api?.agentThreads) return;
    let live = true;
    void api.agentThreads(task).then(result => {
      if (!live) return;
      if (!result.ok) { setProblem(result.message); return; }
      setThreads(result.value.filter(row => row.taskId === task));
      setProblem('');
    });
    return () => { live = false; };
  }, [api, task, refresh]);

  const close = () => { setEditing(false); setTitle(''); setShared(false); setProblem(''); };
  const create = async () => {
    if (!api?.agentThreadCreate || busy || !title.trim()) return;
    setBusy(true);
    const result = await api.agentThreadCreate(task, { title: title.trim(), shared });
    setBusy(false);
    if (!result.ok) { setProblem(result.message); return; }
    if (result.value.taskId !== task) { setProblem('会话与当前任务不匹配。'); return; }
    setThreads(current => [...current, result.value]);
    select(result.value.sessionId);
    setRefresh(value => value + 1);
    close();
  };
  const picker = api?.agentThreads && api.agentThreadCreate ? <div className="fa-chat-threads">
    <div className="fa-thread-picker">
      <NativeSelect aria-label="切换对话" value={selected} disabled={busy}
        onChange={event => { select(event.target.value); close(); }}>
        {!threads.some(thread => thread.sessionId === selected) && <option value={selected}>当前对话</option>}
        {threads.map(thread => <option value={thread.sessionId} key={thread.sessionId}>
          {thread.shared ? '团队共享' : '仅自己'} · {thread.title}
        </option>)}
      </NativeSelect>
      <Button type="button" size="sm" variant="ghost" disabled={busy} aria-expanded={editing}
        onClick={() => editing ? close() : setEditing(true)}>{!editing && <RiAddLine size={16} aria-hidden/>}{editing ? '取消' : '新建对话'}</Button>
    </div>
    {!editing && isWebBridge() && threads.some(t => t.sessionId===selected && !t.shared) &&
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
  return <Session key={selected} {...props} sessionId={selected} picker={picker}/>;
}

function Session({sessionId, taskId, onSource, onSettings, picker, viewer}: Props & { picker: ReactNode }) {
  const api = bridge();
  const [history, setHistory] = useState<ConversationHistory>();
  const [catalogue, setCatalogue] = useState<Catalogue>();
  const [selection, setSelection] = useState<Catalogue['selected']>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const log = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const eventsSeen = useRef(0);
  // Reading the history consumes the initial draft. Share this request across
  // StrictMode's mount/cleanup/mount probe, but never between sessions.
  const request = useRef<Promise<Answer<ConversationHistory>>>(undefined);
  useEffect(() => {
    if (!api?.agentHistory) { setError('对话服务不可用。'); return; }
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
      if (!result.ok) {setError(result.message); return;}
      const snapshot = result.value;
      if (snapshot.taskId !== taskId || snapshot.sessionId !== sessionId) {
        setError('会话与当前任务不匹配。');
        return;
      }
      setHistory(reconcile(snapshot, queue));
      ready = true;
    }).catch(() => { if (live) setError('无法读取对话，请重试。'); });
    if (!viewer) void api.providersList?.().then(result => {
      if (!live) return;
      if (result.ok) setCatalogue(result.value);
      else setError(result.message);
    }).catch(() => { if (live) setError('无法读取模型配置。'); });
    return () => {live = false; off?.();};
  }, [api, sessionId, taskId, retry, viewer]);

  const models = catalogue?.providers.flatMap(provider => provider.models.map(model => ({
    provider: provider.id, model: model.modelId, label: provider.label + ' · ' + (model.label || model.modelId),
  }))) ?? [];
  const selected = selection ?? catalogue?.selected;
  const active = Math.max(0, models.findIndex(row => row.provider === selected?.provider && row.model === selected.model));
  const turns = useMemo(() => turnsOf(history?.events ?? []), [history?.events]);
  const waiting = history?.pending ? turns.slice().reverse().find(turn => turn.questions.length > 0) : undefined;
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
      const model = models[active];
      if (!control && catalogue && !model) {setError(isWebBridge() ? '请联系管理员配置对话模型。' : '请在设置中添加对话模型。'); return false;}
      const result = input === 'stop' ? await api?.agentControl?.(sessionId, 'stop')
        : steer && 'text' in input ? await api?.agentControl?.(sessionId, 'steer', input.text)
        : await api?.agentSend?.(sessionId, model ? {...input, provider: model.provider, model: model.model} : input);
      if (!result?.ok || !('submitted' in result.value ? result.value.submitted : result.value.ok)) {
        setError(result && !result.ok ? result.message : '操作未完成，请重试。');
        return false;
      }
      following.current = true;
      if (before === eventsSeen.current && !control) setHistory(current => current && {...current, running: true});
      return true;
    } catch {
      setError('对话服务暂时不可用，请重试。');
      return false;
    } finally { setBusy(false); }
  }

  const modelPicker = !viewer && <div className="fa-chat-model-picker">
      {models.length > 0 ? <NativeSelect wrapperClassName="fa-chat-model" aria-label="对话模型"
        value={active} disabled={history?.running || busy} onChange={event => setSelection(models[Number(event.target.value)])}>
        {models.map((model, i) => <option key={i} value={i}>{model.label}</option>)}
      </NativeSelect> : <Button variant="ghost" size="sm" onClick={onSettings}>{isWebBridge() ? '查看模型' : '配置模型'}</Button>}
      <Button type="button" variant="ghost" size="icon" aria-label="模型设置" title="模型设置" onClick={onSettings}>
        <RiSettings3Line size={18}/>
      </Button>
    </div>;
  return <section className="fa-chat" aria-label="任务对话">
    {viewer && <p className="fa-chat-scope">只读查询范围为已认可的看板卡片和已发布文稿。输入“看板”或“文稿”查看。</p>}
    {picker}
    <div ref={log} className="fa-chat-log" role="log" aria-label="历史消息" onScroll={event => {
      const node = event.currentTarget;
      following.current = node.scrollHeight - node.scrollTop - node.clientHeight < 48;
    }}>
      {!history && !error && <small role="status">正在读取对话…</small>}
      {turns.map((turn, i) => <MessageRow key={i} turn={turn} taskId={taskId} sessionId={sessionId}
        onSource={onSource} waiting={turn === waiting} running={!!history?.running && i === turns.length - 1}/>)}
      {history && waiting && !history.running && waiting.questions.length === history.pending &&
        <AskUserQuestionCard key={turns.indexOf(waiting)} calls={waiting.questions}
          busy={busy} onSubmit={answers => void submit({answers})}/>}
    </div>
    {error && <div className="fa-chat-error" role="alert">{error}
      {!history && <Button type="button" size="sm" variant="outline" onClick={() => {
        request.current = undefined;
        setError('');
        setRetry(retry + 1);
      }}>重试</Button>}
    </div>}
    {history && <ConversationComposer history={history} busy={busy} modelPicker={modelPicker}
      welcome={!viewer && !turns.length && !error} onSend={(text,queue) => submit({text}, queue)}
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
