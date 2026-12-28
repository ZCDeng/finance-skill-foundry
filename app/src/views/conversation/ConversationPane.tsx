import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { RiSettings3Line } from '@remixicon/react';
import type { AgentEvent, ChatRequest } from '../../../electron/agent/client.js';
import type { Catalogue } from '../../../electron/credentials.js';
import { bridge, type Answer, type PreviewSpec } from '../../bridge.js';
import { Button } from '../../components/ui/button.js';
import { NativeSelect } from '../../components/ui/native-select.js';
import { OpenWorkbookSource } from '../Preview.js';
import { AskUserQuestionCard } from './AskUserQuestionCard.js';
import { ConversationComposer } from './ConversationComposer.js';
import { MessageRow } from './MessageRow.js';
import { append, reconcile, turnsOf, type ConversationHistory, type SourceProps } from './conversation.js';
import './ConversationPane.css';

type Props = SourceProps & {sessionId: string; onSettings: () => void; onPreview?: (spec: PreviewSpec) => void};

export function ConversationPane({onPreview, ...props}: Props) {
  const pane = <Session key={JSON.stringify([props.taskId, props.sessionId])} {...props}/>;
  return onPreview ? <OpenWorkbookSource.Provider value={onPreview}>{pane}</OpenWorkbookSource.Provider> : pane;
}

function Session({sessionId, taskId, onSource, onSettings}: Props) {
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
    });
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
    void api.providersList?.().then(result => {
      if (!live) return;
      if (result.ok) setCatalogue(result.value);
      else setError(result.message);
    }).catch(() => { if (live) setError('无法读取模型配置。'); });
    return () => {live = false; off?.();};
  }, [api, sessionId, taskId, retry]);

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

  async function submit(input: ChatRequest | 'stop') {
    if (!history || busy) return false;
    setBusy(true);
    setError('');
    const before = eventsSeen.current;
    try {
      const control = input === 'stop' || (history.running && 'text' in input);
      const model = models[active];
      if (!control && catalogue && !model) {setError('请在设置中添加对话模型。'); return false;}
      const result = input === 'stop' ? await api?.agentControl?.(sessionId, 'stop')
        : history.running && 'text' in input ? await api?.agentControl?.(sessionId, 'steer', input.text)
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

  return <section className="fa-chat" aria-label="任务对话">
    <header>
      <strong>助手</strong>
      {models.length > 0 ? <NativeSelect wrapperClassName="fa-chat-model" aria-label="对话模型"
        value={active} disabled={history?.running || busy} onChange={event => setSelection(models[Number(event.target.value)])}>
        {models.map((model, i) => <option key={i} value={i}>{model.label}</option>)}
      </NativeSelect> : <Button variant="ghost" size="sm" onClick={onSettings}>配置模型</Button>}
      <Button type="button" variant="ghost" size="icon" aria-label="模型设置" title="模型设置" onClick={onSettings}>
        <RiSettings3Line size={18}/>
      </Button>
    </header>
    <div ref={log} className="fa-chat-log" role="log" aria-label="历史消息" onScroll={event => {
      const node = event.currentTarget;
      following.current = node.scrollHeight - node.scrollTop - node.clientHeight < 48;
    }}>
      {!history && !error && <small role="status">正在读取对话…</small>}
      {history && !turns.length && !history.running && <div className="fa-chat-empty">
        <strong>想先核对什么？</strong>
        <p>从当前任务的资料开始，或选择一条快捷指令。</p>
      </div>}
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
    {history && <ConversationComposer history={history} busy={busy} onSend={text => submit({text})}
      onStop={() => void submit('stop')}/>}
  </section>;
}
