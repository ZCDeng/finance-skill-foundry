import { useCallback, useEffect, useRef, useState } from 'react';
import { RiArrowRightLine, RiArrowUpLine, RiGroupLine, RiListCheck3, RiSettings3Line, RiPulseLine } from '@remixicon/react';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { AlertDialog } from '@/components/boardui/base/modal/modal.js';
import { Button } from '@/components/ui/button.js';
import { Textarea } from '@/components/ui/textarea.js';
import { AssistantWelcome } from '@/components/affectui/layer-stack.js';
import { ThinkingLoader } from '@/components/affectui/thinking-loader-clean.js';
import { switchRole } from '@/lib/webBridge.js';
import { message, request, type Session } from './api.js';
import { pages, roleName, type Go, type Role } from './menu.js';
import './admin-assistant.css';

const path = '/api/admin/assistant';
const labels = { unconfigured:'未配置', configured:'已配置', connected:'连接正常', error:'连接异常' };
type Status = {status:keyof typeof labels; model:string|null; enabledModels:number; message:string; revision:string};
type Reply = { answer:string; sources:string[]; topic:string; actions:{page:string;label:string}[] };
type Turn = {question:string; reply?:Reply; error?:string; extra?:string};
const starters = [
  ['模型调用诊断', '默认模型可用吗？最近有哪些调用失败？', RiPulseLine],
  ['成员与权限', '哪些成员可以使用财务助手？如何设置兼任身份？', RiGroupLine],
  ['数据治理检查', '工作空间有哪些待处理的数据治理问题？', RiListCheck3],
  ['系统配置', '工作空间的系统配置还需要检查什么？', RiSettings3Line],
] as const;

function useStatus(session:Session) {
  const [status, setStatus] = useState<Status>();
  const [error, setError] = useState('');
  const [checking, setChecking] = useState(false);
  const sequence = useRef(0);
  const refresh = useCallback(async (test = false) => {
    const id = ++sequence.current;
    setChecking(test); setError('');
    try {
      const value = await (test ? request<Status>(path + '/check', session, {}) : request<Status>(path));
      if (id === sequence.current) setStatus(value);
    } catch (e) {
      if (id === sequence.current) { setStatus(undefined); setError(message(e)); }
    } finally { if (id === sequence.current) setChecking(false); }
  }, [session]);
  useEffect(() => {
    const reload = () => { setStatus(undefined); void refresh(); };
    reload();
    window.addEventListener('fnd:model-changed', reload);
    window.addEventListener('focus', reload);
    return () => {
      ++sequence.current;
      window.removeEventListener('fnd:model-changed', reload);
      window.removeEventListener('focus', reload);
    };
  }, [refresh]);
  return { status, error, checking, refresh };
}

export function AdminAssistant({session, open}: {session:Session;open:Go}) {
  const {status, error, checking, refresh} = useStatus(session);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState('');
  const [layer, setLayer] = useState(0);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<{index:number; revision:string; model:string}>();
  const [switching, setSwitching] = useState(false);
  const [problem, setProblem] = useState('');
  const sending = useRef(false);
  const log = useRef<HTMLDivElement>(null);
  const roles = (session.user.roles ?? []).filter(r => r === 'manager' || r === 'analyst');
  const change = async (role:Role) => {
    setSwitching(true); setProblem('');
    try { await switchRole(role); } catch (e) {setProblem(message(e)); setSwitching(false);}
  };
  useEffect(() => {
    const node = log.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [turns, busy]);

  async function run(question:string, index?:number, revision?:string) {
    const text = question.trim();
    if (sending.current || !text) return;
    sending.current = true; setBusy(true);
    const position = index ?? turns.length;
    const update = (fields: Partial<Turn>) => setTurns(rows =>
      rows.map((turn,i) => i === position ? {...turn, ...fields} : turn));
    if (index === undefined) {
      setTurns(rows => [...rows, {question:text}]);
      if (draft.trim() === text) setDraft('');
    } else update({error:undefined});
    try {
      if (revision) {
        const result = await request<{answer:string}>(path + '/explain', session, {question:text,revision,confirmed:true});
        update({extra:result.answer});
        void refresh();
      } else {
        const reply = await request<Reply>(path + '/ask', session, {question:text});
        update({reply});
      }
    } catch (e) { update({error:message(e)}); }
    finally {sending.current = false; setBusy(false);}
  }
  return <section className="wa-admin-chat" aria-label="管理助手对话">
    <div className="wa-admin-health">
      <div className="wa-admin-row">
        <div className="wa-admin-model" role="status" data-state={status?.status}>
          {status ? <><strong>{status.model || (status.enabledModels ? '未指定默认模型' : '尚未启用模型')}</strong>
            <span>{labels[status.status]}</span></> : error ? '读取模型配置失败' : '正在读取模型配置…'}
        </div>
        {error ? <BoardButton size="xs" variant="secondary" onClick={() => void refresh()}>重试</BoardButton> :
          status?.model && <BoardButton size="xs" variant="secondary" disabled={checking || busy}
            onClick={() => void refresh(true)}>{checking ? '正在检测' : '测试连接'}</BoardButton>}
      </div>
      {error ? <small role="alert">{error}</small> : status && <small>{status.message}</small>}
      <div className="wa-admin-row">
        <BoardButton size="xs" variant="ghost" onClick={() => open('admin/models')}>管理模型服务</BoardButton>
        {roles.length ? roles.map(role => <BoardButton size="xs" variant="ghost" key={role}
          disabled={busy || switching} onClick={() => void change(role)}>切换为{roleName[role]}</BoardButton>) :
          <BoardButton size="xs" variant="ghost" onClick={() => open('admin')}>设置兼任身份</BoardButton>}
      </div>
      {problem && <small role="alert">{problem}</small>}
    </div>
    {!turns.length ? <AssistantWelcome title="想检查什么？" active={layer}
      description="当前身份可以检查配置和权限。要分析财务数据，请切换到财务经理或财务分析师。">
      <div className="fa-starters" onMouseLeave={() => setLayer(0)}>
        {starters.map(([label, question, Icon], i) => <Button key={question} type="button" variant="ghost"
          className="fa-suggestion h-auto w-full justify-start gap-3 rounded-none px-3 py-[var(--starter-pad)] text-left"
          onFocus={() => setLayer(i % 3)} onMouseEnter={() => setLayer(i % 3)} onClick={() => void run(question)}>
          <span className="fa-suggestion-icon"><Icon size={18} aria-hidden/></span>
          <span className="fa-suggestion-label">{label}</span><RiArrowRightLine size={16} className="ml-auto" aria-hidden/>
        </Button>)}
      </div>
    </AssistantWelcome> : <div ref={log} className="wa-admin-log" role="log" aria-label="管理问答">
      {turns.map(({question,reply,error,extra}, index) => <article key={index}>
        <p className="wa-admin-question">{question}</p>
        {reply && <>
          <p>{reply.answer}</p>
          {!!reply.sources.length && <small>依据 · {reply.sources.join('、')}</small>}
          <div className="wa-admin-row">{reply.actions.map(({page,label}) => {
            const target = pages.find(p => p.section === 'admin' && p.id === page);
            return target && <BoardButton key={page} size="xs" variant="secondary"
              onClick={() => open(target.id)}>{label}</BoardButton>;
          })}
          {status?.model && !extra && reply.topic !== 'restricted' && <BoardButton size="xs" variant="ghost"
            disabled={busy} onClick={() => setConfirm({index, model:status.model!, revision:status.revision})}>模型补充说明</BoardButton>}
          </div>
        </>}
        {extra && <div className="wa-admin-extra"><strong>模型建议</strong><p>{extra}</p></div>}
        {error && <div role="alert">{error} {!reply && <BoardButton size="xs" disabled={busy}
          variant="secondary" onClick={() => void run(question,index)}>重试</BoardButton>}</div>}
      </article>)}
      {busy && <ThinkingLoader label="正在处理"/>}
    </div>}
    <div className="wa-admin-foot">
      <Textarea rows={2} maxLength={1000} value={draft} aria-label="向管理助手提问"
        className="border-transparent shadow-none hover:border-transparent focus-visible:border-transparent focus-visible:ring-0"
        placeholder="询问模型、成员、审批或数据治理…" onChange={e => setDraft(e.target.value)}
        onKeyDown={e => {if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
          e.preventDefault(); void run(draft);
        }}} />
      <div className="wa-admin-row">
        <small>先在工作空间内检查，不调用模型</small>
        {!!turns.length && <BoardButton size="xs" variant="ghost" disabled={busy} onClick={() => setTurns([])}>新对话</BoardButton>}
        <Button size="icon" aria-label="发送管理问题" disabled={!draft.trim() || busy} onClick={() => void run(draft)}>
          <RiArrowUpLine size={17}/></Button>
      </div>
    </div>
    {confirm && <AlertDialog isOpen onOpenChange={v => { if (!v) setConfirm(undefined); }}
      title={'请「' + confirm.model + '」补充说明？'} variant="default"
      description="将发送下方问题和通用操作说明，可能计费。不会附带本地检查结果或工作空间资料。请确认问题中不含敏感信息。"
      confirmLabel="确认调用" pendingLabel="处理中…" onConfirm={async () => {
        const {index, revision} = confirm;
        await run(turns[index].question,index,revision);
        setConfirm(undefined);
      }}><p className="wa-admin-prompt">{turns[confirm.index].question}</p></AlertDialog>}
  </section>;
}
