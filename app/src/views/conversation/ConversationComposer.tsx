import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { RiArrowUpLine, RiArrowRightUpLine, RiFileList3Line, RiBarChartBoxLine, RiHistoryLine, RiFileSearchLine, RiAttachment2, RiCloseLine, RiSlashCommands2, RiStopFill } from '@remixicon/react';
import { bridge, type AnalysisDraft } from '../../bridge.js';
import type { ModelPurpose } from '../../types/agent.js';
import type { FinanceIntent, TurnContext } from '../../types/financeContext.js';
import { draftRef } from '../analysis/reportIntent.js';
import { hasIntent, scopedIntent, turnPurpose } from './financeContext.js';
import { SelectionOverview, TurnPreview, useTurnPreview } from './TurnPreview.js';
import { AssistantWelcome } from '../../components/affectui/layer-stack.js';
import { ComposerLoader } from '../../components/boardui/application/composer-loader.js';
import { Popover } from '../../components/boardui/base/popover/popover.js';
import { Input } from '../../components/ui/input.js';
import { Button } from '../../components/ui/button.js';
import { object, type ConversationHistory, type Shortcut } from './conversation.js';
import { useConversationDraft } from './useConversationDraft.js';
import { useGuidance } from '../../web/guidance/contract.js';

function ShortcutMenu({items, filter, anchor, close}: {
  items: Shortcut[]; filter: string; anchor: RefObject<HTMLTextAreaElement | null>; close: (item?: Shortcut) => void;
}) {
  const [query, setQuery] = useState(filter);
  const [cursor, setCursor] = useState(0);
  const options = items.filter(item => [item.label, item.section, item.id, ...item.keywords, item.prompt]
    .some(word => word.toLowerCase().includes(query.trim().toLowerCase())));
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => { list.current?.children[cursor]?.scrollIntoView({block: 'nearest'}); }, [cursor]);
  return <Popover triggerRef={anchor} isOpen placement="top start" aria-label="快捷指令"
    dialogClassName="fa-chat-menu" onOpenChange={open => { if (!open) close(); }}>
    <Input type="search" autoFocus aria-label="筛选快捷指令" placeholder="搜索快捷指令" value={query}
      aria-controls="fa-chat-shortcuts" aria-activedescendant={options[cursor] ? 'fa-choice-' + cursor : undefined}
      onChange={event => {setQuery(event.target.value); setCursor(0);}}
      onKeyDown={event => {
        if (event.nativeEvent.isComposing) return;
        if (event.key === 'Enter' && options[cursor]) {event.preventDefault(); close(options[cursor]);}
        if (options.length && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
          event.preventDefault();
          setCursor((cursor + (event.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length);
        }
      }}/>
    <div ref={list} role="listbox" aria-label="财务指令" id="fa-chat-shortcuts">
      {options.map((item, i) => <button key={item.id} type="button" role="option" aria-selected={cursor === i}
        id={'fa-choice-' + i} onClick={() => close(item)}>
        {item.label}<small>{item.section === '月结' ? '月结工具箱' : item.section}</small>
      </button>)}
    </div>
    {!options.length && <small>没有匹配的指令</small>}
  </Popover>;
}

const starterIcons = new Map([
  ['readiness', {Icon: RiFileSearchLine, hint: '检查期间、币种与科目映射'}],
  ['budget-bridge', {Icon: RiBarChartBoxLine, hint: '拆解各项因素对利润差额的影响'}],
  ['prior-period', {Icon: RiHistoryLine, hint: '找出推动利润变化的主要项目'}],
]);

type Props = {
  history: ConversationHistory;
  modelPicker: ReactNode;
  welcome: boolean;
  viewer?: boolean;
  missingModel?: boolean;
  busy: boolean;
  periodResultId?: string;
  revisions?: AnalysisDraft[];
  onReady?: (problem?:string) => void;
  onPurpose?: (purpose?:ModelPurpose) => void;
  onSend: (text: string, queue?: boolean, context?: TurnContext) => Promise<boolean>;
  onStop: () => void;
};

export function ConversationComposer({history, busy, onSend, onStop, modelPicker, welcome, viewer = false,
  missingModel = false, periodResultId, revisions, onReady, onPurpose}: Props) {
  const {running, pending, taskId, shortcuts, draftReference} = history;
  const api = bridge();
  const restricted = viewer || history.seat === 'viewer';
  const guide = useGuidance();
  const contextual = !!api?.agentContext && !restricted;
  const {text, reference, setText, setReference, storageError, clearSent, count, nextDraft, context, setContext} = useConversationDraft(history);
  const preview = useTurnPreview(history, contextual ? context : undefined, setContext);
  const purpose = contextual ? turnPurpose(context,preview.receipt?.scene) : undefined;
  useLayoutEffect(() => { onPurpose?.(purpose); }, [onPurpose,purpose]);
  const [choices, setChoices] = useState<AnalysisDraft[]>();
  const live = useRef(false);
  useLayoutEffect(() => {
    live.current = true;
    return () => {live.current = false;};
  }, []);
  useEffect(() => { onReady?.(); }, [onReady]);
  const [menu, setMenu] = useState<{start: number; end: number; filter: string}>();
  const [layer, setLayer] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const box = useRef<HTMLTextAreaElement>(null);
  const disabled = busy || pending > 0 || loading;
  function changeContext(intent: FinanceIntent) {
    setContext(hasIntent(intent) ? scopedIntent(intent,periodResultId) : undefined);
    setNotice('');
    setError('');
  }
  function insertShortcut(id:string) {
    if (contextual) changeContext({...context,shortcutId:id});
  }

  async function attach(files: File[]) {
    if (disabled || restricted) return;
    setError('');
    setNotice('');
    if (files.some(file => !/\.(xlsx|docx|pdf|csv)$/i.test(file.name))) {
      setError('仅支持 .xlsx、.csv、.pdf 和 .docx 文件。');
      return;
    }
    setLoading(true);
    try {
      const result = await (contextual ? api.agentAttach?.(taskId,files,history.sessionId) : api?.agentAttach?.(taskId,files));
      if (!live.current) return;
      if (!result?.ok) setError(result?.message || '无法添加附件。');
      else if (contextual) {
        const ids = result.value;
        if (!Array.isArray(ids) || !ids.every(id => typeof id === 'string' && id)) {
          setError('没有收到附件引用，请重新添加。');
        } else if (ids.length) {
          changeContext({...context, refs:[...context?.refs ?? [], ...ids.map((path, i) =>
            ({kind:'attachment' as const,path,label:files[i]?.name}))]});
        }
      } else if (Array.isArray(result.value) ? result.value.length > 0 : !(object(result.value) && result.value.cancelled))
        setNotice(files.length ? '已归档 · ' + files.map(file => file.name).join('、') : '附件已归档到当前任务');
    } catch {
      setError('附件归档失败，请重试。');
    } finally { setLoading(false); }
  }

  async function bindDraft() {
    setError('');
    if (!contextual && draftReference) {setReference(draftReference); return;}
    setLoading(true);
    try {
      // A monthly view already filters revisions. Never fall back to the whole task there.
      const result = !revisions && !periodResultId ? await api?.analysisState?.(taskId) : undefined;
      const drafts = revisions ?? (result?.ok && result.value.task_id === taskId ? result.value.drafts : []);
      const last = drafts.at(-1);
      if (last && contextual) setChoices(drafts);
      else if (last) setReference({draftId:last.id, revision:drafts.length});
      else setError('当前任务没有可引用的文稿修订。');
    } catch {
      setError('暂时无法读取文稿修订。');
    } finally { setLoading(false); }
  }

  function update(value: string, end: number) {
    setText(value);
    if (!value && context?.shortcutId) changeContext({...context,shortcutId:undefined});
    const before = value.slice(0, end);
    if (restricted) return;
    if (before.endsWith('§')) {
      setText(before.slice(0, -1) + value.slice(end));
      void bindDraft();
      return;
    }
    const match = before.match(/(?:^|\s)\/([^\s/]*)$/);
    setMenu(match ? {start: end - match[1].length - 1, end, filter: match[1]} : undefined);
  }
  function close(item?: Shortcut) {
    if (menu && item) {
      setText(text.slice(0, menu.start) + item.prompt + text.slice(menu.end));
      insertShortcut(item.id);
      const next = menu.start + item.prompt.length;
      requestAnimationFrame(() => {
        box.current?.focus();
        box.current?.setSelectionRange(next, next);
      });
    }
    setMenu(undefined);
    box.current?.focus();
  }
  const canControl = !history.shared || history.canManage || (!!history.memberId && history.memberId===history.turnAuthor);
  const selected = contextual && hasIntent(context);
  const enqueue = (!!history.shared || selected) && running;
  async function send(queue=enqueue) {
    if (!text.trim() || disabled || menu || choices || missingModel || preview.problem) return;
    const prefix = !restricted && !contextual && reference ? `基于修订 ${reference.revision}（${reference.draftId}）\n` : '';
    setLoading(true);
    try {
      const bound = preview.checking ? await preview.pending() : context;
      if (!live.current || ((selected || context?.fingerprint) && !bound?.fingerprint)) return;
      const accepted = await onSend(prefix + text.trim(), queue, contextual ? bound : undefined);
      if (accepted) clearSent(bound);
      if (!live.current) return;
      if (!accepted) {
        if (selected) preview.retry();
        return;
      }
      setError('');
      setNotice(queue ? '已提交下一轮问题' : running ? '已补充说明' : '');
      box.current?.focus();
    } finally { if (live.current) setLoading(false); }
  }

  const starters = restricted ? [
    {item:{id:'board',label:'已认可的看板',prompt:'看板'}, Icon:RiBarChartBoxLine, hint:'查询经理已认可的卡片'},
    {item:{id:'reports',label:'已发布的文稿',prompt:'文稿'}, Icon:RiFileList3Line, hint:'查看可阅读的汇报内容'},
  ] : shortcuts.flatMap(item => {
    const info = starterIcons.get(item.id);
    return info ? [{item, ...info}] : [];
  });
  const hasDraft = !!text.trim() && !starters.some(({item}) => item.prompt === text);
  return <>
    {welcome && !running && !pending && (contextual && context?.refs?.length
      ? <SelectionOverview receipt={preview.receipt} intent={context} checking={preview.checking}/>
      : <AssistantWelcome title={restricted ? '想查看哪些成果？' : '想先核对什么？'} active={layer}
        description={restricted ? '仅可查询已认可的看板与已发布的文稿。' : !starters.length
        ? '输入问题，或用 / 查找快捷指令。'
        : hasDraft ? '选择下方指令，追加到当前草稿。' : '选一个起点，编辑问题后再发送。'}>
        {starters.length > 0 && <div className="fa-starters" onMouseLeave={()=>setLayer(0)}
          onBlur={event => {if (!event.currentTarget.contains(event.relatedTarget)) setLayer(0);}}>
          {starters.map(({item, Icon, hint},index) => <Button key={item.id} type="button" variant="ghost"
            aria-label={item.label} className="fa-suggestion h-auto w-full justify-start gap-3 whitespace-normal rounded-none px-3 py-[var(--starter-pad)] text-left" disabled={disabled}
            onMouseEnter={()=>setLayer(index)} onFocus={()=>setLayer(index)}
            onClick={()=>{
              setText(hasDraft ? text + '\n' + item.prompt : item.prompt);
              insertShortcut(item.id);
              box.current?.focus();
            }}>
            <span className="fa-suggestion-icon"><Icon size={18} aria-hidden/></span>
            <span className="fa-suggestion-label">{item.label}<small>{hint}</small></span>
            <RiArrowRightUpLine size={16} aria-hidden/>
          </Button>)}
        </div>}
      </AssistantWelcome>)}
    <div className="fa-chat-composer" data-drop={dragging}
      onDragOver={event => {
        event.preventDefault();
        if (!disabled && !restricted && event.dataTransfer.types.includes('Files')) setDragging(true);
      }}
      onDragLeave={event => {if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragging(false);}}
      onDrop={event => {
        event.preventDefault();
        setDragging(false);
        if (event.dataTransfer.files.length) void attach(Array.from(event.dataTransfer.files));
      }}>
      {error && <p role="alert">{error}</p>}
      {guide?.launch && !restricted && !running && !pending && !selected && !reference && text.trim().length<=220 &&
        /带我|打开|查看|定位|下钻|核对|准备经营汇报|预算差异|收缴偏差/.test(text) &&
        <div className="wa-actions"><Button type="button" variant="outline" size="sm"
          onClick={()=>guide.launch?.(text.trim())}>在站内定位</Button><small>保留草稿，不发送给模型</small></div>}
      {missingModel && <small role="status">暂无可用模型。可先编辑草稿，配置模型后再发送。</small>}
      {storageError && <small role="status">无法保存本地草稿，离开对话前请复制消息。</small>}
      {notice && <small role="status">{notice}</small>}
      <ComposerLoader active={running} radius={16} intensity={0.65} bloomStrength={0.25}>
        <div className="fa-chat-input">
          {dragging && <div className="fa-drop-target"><RiAttachment2 size={18}/>松开以添加到当前任务</div>}
          {count > 1 && <Button size="chip" variant="outline" disabled={disabled} onClick={nextDraft}>切换草稿 · {count}</Button>}
          {contextual && context && (selected || context.fingerprint) && <TurnPreview intent={context}
            receipt={preview.receipt} checking={preview.checking} problem={preview.problem} retry={preview.retry}
            shortcut={shortcuts.find(item => item.id === context.shortcutId)?.label}
            disabled={disabled} change={changeContext}/>}
          {!contextual && !restricted && reference && <Button type="button" size="chip" variant="outline" aria-label="移除修订引用"
            disabled={disabled} onClick={() => setReference(undefined)}>基于修订 {reference.revision}<RiCloseLine size={14}/></Button>}
          <textarea ref={box} aria-label="消息" rows={3} disabled={pending > 0} readOnly={busy || loading}
            placeholder={pending ? '请先回答上面的问题' : enqueue ? '输入下一轮问题，回车排队' : running ? '补充说明，让助手调整方向'
              : restricted ? '查询已认可的看板或已发布的文稿' : '输入财务问题，或用 / 选择指令'}
            value={text} onChange={event => update(event.target.value, event.target.selectionStart)}
            onKeyDown={event => {
              if (event.key !== 'Enter' || event.nativeEvent.isComposing || event.keyCode === 229 || event.shiftKey) return;
              event.preventDefault();
              void send();
            }}/>
          {choices && <Popover triggerRef={box} isOpen placement="top start" aria-label="选择文稿修订"
            dialogClassName="fa-chat-menu" onOpenChange={open => { if (!open) setChoices(undefined); }}>
            <div className="fa-revision-list">
              {choices.slice().reverse().map(item => {
                const ref = draftRef(item);
                return <Button key={item.id} variant="ghost" type="button" onClick={() => {
                  const refs = context?.refs?.filter(row => row.kind !== 'draft') ?? [];
                  changeContext({...context, scene:context?.scene ?? 'report', refs:[...refs,ref]});
                  setChoices(undefined);
                  box.current?.focus();
                }}>{ref.revision != null ? '修订 ' + ref.revision : item.id.slice(0,8)} · {item.title}</Button>;
              })}
            </div>
          </Popover>}
          {menu && <ShortcutMenu items={shortcuts} filter={menu.filter} anchor={box} close={close}/>}
          <div className="fa-chat-actions" data-running={running}>
            {!restricted && <><Button type="button" variant="ghost" size="icon" aria-label="添加附件" title="添加附件" disabled={disabled}
              onClick={() => void attach([])}><RiAttachment2 size={18}/></Button>
            <Button type="button" variant="ghost" size="icon" title="快捷指令" aria-label="快捷指令" disabled={disabled}
              onClick={() => setMenu({start: box.current!.selectionStart, end: box.current!.selectionEnd, filter: ''})}>
              <RiSlashCommands2 size={18}/>
            </Button>
            <Button type="button" variant="ghost" size="icon" title="引用文稿修订" aria-label="引用文稿修订" disabled={disabled}
              onClick={() => void bindDraft()}><RiFileList3Line size={18} aria-hidden/></Button></>}
            {modelPicker}
            <div className="fa-chat-submit">
              {enqueue && !selected && canControl && <Button type="button" size="sm" variant="outline" disabled={disabled || !text.trim()}
                onClick={() => void send(false)}>补充</Button>}
              {running && canControl && <Button type="button" variant="outline" size="sm" disabled={busy} onClick={onStop}>
                <RiStopFill size={14}/>停止</Button>}
              <Button type="button" size={running ? 'sm' : 'icon'} disabled={disabled || missingModel || !!preview.problem || !text.trim()}
                className={running ? undefined : "rounded-full"} aria-label={enqueue ? '排队发送' : running ? '补充' : '发送'} onClick={() => void send()}>
                {enqueue ? '排队发送' : running ? '补充' : <RiArrowUpLine size={18}/>}
              </Button>
            </div>
          </div>
        </div>
      </ComposerLoader>
      {!pending && !missingModel && <div className="fa-chat-keys">
        {history.shared && <span>团队可见</span>}
        <span><kbd>Enter</kbd> {enqueue ? '排队' : running ? '补充' : '发送'}</span>
        <span><kbd>Shift</kbd> + <kbd>Enter</kbd> 换行</span>
      </div>}
    </div>
  </>;
}
