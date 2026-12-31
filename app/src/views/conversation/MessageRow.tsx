import { useContext, useEffect, useState } from 'react';
import { RiFileExcel2Line, RiSparkling2Fill, RiStopCircleLine, RiErrorWarningLine } from '@remixicon/react';
import { MessageActions } from '../../components/affectui/message-actions-clean.js';
import { ThinkingLoader } from '../../components/affectui/thinking-loader-clean.js';
import { Button } from '../../components/ui/button.js';
import { bridge } from '../../bridge.js';
import { OpenWorkbookSource } from '../Preview.js';
import { AnswerCard } from './AnswerCard.js';
import { ToolStepGroup } from './ToolStepGroup.js';
import { SubagentTabs } from './SubagentTabs.js';
import { object, records, string, succeeded, turnsOf, type Data, type SourceProps, type Turn } from './conversation.js';

type MessageProps = SourceProps & {sessionId: string; turn: Turn; running: boolean; waiting?: boolean};
const terminal = ['complete', 'awaiting_input', 'needs_review', 'awaiting_manager', 'needs_requirements'];
const required = ['request_key', 'call_id', 'draft_id', 'draft_content_hash', 'receipt_id', 'requirements_id'];

// Only the server checks the live receipt. Check the persisted marker's shape,
// scope and exact bytes here too, including when reopening an older session.
async function verifiedText(proof: Data, task: string, session: string) {
  const bindings = proof.bindings;
  const text = string(proof.final_response);
  if (proof.schema_version !== 1 || proof.status !== 'verified' || proof.channel !== 'tool/result' ||
      !text.trim() || !object(bindings) || bindings.task_id !== task || bindings.session_id !== session ||
      !terminal.includes(string(bindings.completion_status)) || !required.every(key => string(bindings[key]).trim()) ||
      !/^[a-f0-9]{64}$/.test(string(proof.final_response_sha256))) return null;
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  const hash = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('');
  return hash === proof.final_response_sha256 ? text : null;
}

function FiledChip({taskId, file}: {taskId: string; file: Data}) {
  const preview = useContext(OpenWorkbookSource);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const sha = string(file.sha256);
  const ext = '.' + (string(file.ext) || 'md').replace(/^\./, '').toLowerCase();
  async function open() {
    const api = bridge();
    if (!api) return;
    setBusy(true);
    setError('');
    try {
      if (ext === '.xlsx' && preview && api.previewOpen) {
        const result = await api.previewOpen(taskId, sha, ext);
        if (!result.ok) setError(result.message);
        else if (result.value.task === taskId && result.value.sha256 === sha) preview(result.value);
        else setError('工作簿与这份归档不匹配。');
      } else {
        const result = await api.deliverableOpen(taskId, sha, ext);
        if (!result.ok) setError(result.message);
      }
    } catch {
      setError('无法打开这份归档。');
    } finally { setBusy(false); }
  }
  return <>
    <Button type="button" size="chip" variant="outline" disabled={busy} onClick={() => void open()}>
      归档 · {typeof file.seq === 'number' ? '第 ' + file.seq + ' 版' : sha.slice(0, 8)} {ext.slice(1).toUpperCase()}
    </Button>
    {error && <small role="alert">{error}</small>}
  </>;
}

function FoundryRow({data, taskId, onSource}: SourceProps & {data: Data}) {
  const cards = records(data.cards);
  const locator = object(data.locator) ? data.locator : undefined;
  return <>
    {cards.map((card, i) => <AnswerCard key={i} card={card} taskId={taskId} onSource={onSource}/>)}
    {locator && <Button type="button" size="chip" variant="outline" onClick={() => onSource(locator)}>
      <RiFileExcel2Line size={14}/>查看来源 {string(locator.excel_range)}
    </Button>}
    {records(data.filed).filter(file => /^[a-f0-9]{64}$/.test(string(file.sha256))).map((file, i) =>
      <FiledChip key={i} taskId={taskId} file={file}/>)}
  </>;
}

function FinanceStageRow({proof, taskId, sessionId, onSource}: SourceProps & {sessionId: string; proof: Data}) {
  const [checked, setChecked] = useState<{proof: Data; taskId: string; sessionId: string; text: string | null}>();
  useEffect(() => {
    let live = true;
    void verifiedText(proof, taskId, sessionId).catch(() => null).then(text => {
      if (live) setChecked({proof, taskId, sessionId, text});
    });
    return () => { live = false; };
  }, [proof, taskId, sessionId]);
  if (checked?.proof !== proof || checked.taskId !== taskId || checked.sessionId !== sessionId) {
    return <small role="status">正在核验最终答复…</small>;
  }
  if (!checked.text) return <p role="alert">最终答复未通过核验，请重新打开对话。</p>;
  return <>
    <div aria-label="已保存的最终答复" className="fa-chat-text fa-affect-answer">{checked.text}</div>
    <MessageActions verifiedText={checked.text}/>
    <FoundryRow data={proof} taskId={taskId} onSource={onSource}/>
  </>;
}

export function MessageRow({turn, running, sessionId, waiting, ...source}: MessageProps) {
  const processing = running && !turn.error && !turn.stopped && !turn.delivery && !waiting;
  return <div className="fa-chat-turn">
    {turn.author && <small className="fa-chat-author">{turn.author}</small>}
    {turn.user && <div className="fa-chat-text fa-chat-user">{turn.user}</div>}
    {(turn.tools.length > 0 || turn.delivery || turn.text || turn.children.size > 0 || turn.error || turn.stopped || processing || waiting) &&
      <div className="fa-chat-agent">
        <RiSparkling2Fill size={16} aria-hidden/>财务助手
        {processing && <ThinkingLoader label={turn.thinking ? '正在思考' : '正在处理'}/>}
      </div>}
    {turn.tools.length > 0 && <ToolStepGroup tools={turn.tools} running={processing} stopped={turn.stopped}/>}
    {turn.tools.map(tool => tool.result && succeeded(tool) && <FoundryRow key={tool.index} data={tool.result} {...source}/>)}
    {turn.children.size > 0 && <SubagentTabs trails={turn.children} render={(id, events) => {
      const turns = turnsOf(events);
      const active = events.some(event => event.type === 'start') && events.at(-1)?.type !== 'end';
      if (active && !turns.length) return <ThinkingLoader label="正在处理"/>;
      return turns.map((child, i) => <MessageRow key={i} turn={child} running={active && i === turns.length - 1}
        sessionId={id} {...source}/>);
    }}/>}
    {turn.delivery ? <FinanceStageRow proof={turn.delivery} sessionId={sessionId} {...source}/>
      : turn.text && <div className="fa-chat-text fa-affect-answer">{turn.text}</div>}
    {!waiting && turn.questions.length > 0 && <small>{turn.questions.flatMap(call =>
      Array.isArray(call.questions) ? records(call.questions) : [call]).map(q => string(q.question)).join(' · ')}</small>}
    {turn.stopped && <small className="fa-chat-stop"><RiStopCircleLine size={15} aria-hidden/>已停止</small>}
    {turn.error && <p className="fa-chat-turn-error" role="alert"><RiErrorWarningLine size={16} aria-hidden/>{turn.error}</p>}
  </div>;
}
