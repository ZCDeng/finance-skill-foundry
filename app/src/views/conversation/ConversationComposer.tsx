import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { RiArrowUpLine, RiArrowRightUpLine, RiFileList3Line, RiBarChartBoxLine, RiHistoryLine, RiFileSearchLine, RiSparkling2Line, RiAttachment2, RiCloseLine, RiSlashCommands2, RiStopFill } from '@remixicon/react';
import { bridge } from '../../bridge.js';
import { ComposerLoader } from '../../components/boardui/application/composer-loader.js';
import { Popover } from '../../components/boardui/base/popover/popover.js';
import { Input } from '../../components/ui/input.js';
import { Button } from '../../components/ui/button.js';
import { object, type ConversationHistory, type Shortcut } from './conversation.js';
import { useConversationDraft } from './useConversationDraft.js';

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
  ['readiness', RiFileSearchLine],
  ['budget-bridge', RiBarChartBoxLine],
  ['prior-period', RiHistoryLine],
]);

type Props = {
  history: ConversationHistory;
  modelPicker: ReactNode;
  welcome: boolean;
  busy: boolean;
  onSend: (text: string, queue?: boolean) => Promise<boolean>;
  onStop: () => void;
};

export function ConversationComposer({history, busy, onSend, onStop, modelPicker, welcome}: Props) {
  const {running, pending, taskId, shortcuts, draftReference} = history;
  const {text, reference, setText, setReference, storageError, clearSent} = useConversationDraft(history);
  const [menu, setMenu] = useState<{start: number; end: number; filter: string}>();
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const box = useRef<HTMLTextAreaElement>(null);
  const disabled = busy || pending > 0 || loading;

  async function attach(files: File[]) {
    if (disabled || history.seat === 'viewer') return;
    setError('');
    setNotice('');
    if (files.some(file => !/\.(xlsx|docx|pdf|csv)$/i.test(file.name))) {
      setError('仅支持 .xlsx、.csv、.pdf 和 .docx 文件。');
      return;
    }
    setLoading(true);
    try {
      const result = await bridge()?.agentAttach?.(taskId, files);
      if (!result?.ok) setError(result?.message || '无法添加附件。');
      else if (Array.isArray(result.value) ? result.value.length > 0 : !(object(result.value) && result.value.cancelled))
        setNotice(files.length ? '已归档 · ' + files.map(file => file.name).join('、') : '附件已归档到当前任务');
    } catch {
      setError('附件归档失败，请重试。');
    } finally { setLoading(false); }
  }

  async function bindDraft() {
    setError('');
    if (draftReference) {setReference(draftReference); return;}
    setLoading(true);
    try {
      const result = await bridge()?.analysisState?.(taskId);
      const drafts = result?.ok && result.value.task_id === taskId ? result.value.drafts : [];
      const last = drafts.at(-1);
      if (last) setReference({draftId: last.id, revision: drafts.length});
      else setError('当前任务没有可引用的文稿修订。');
    } catch {
      setError('暂时无法读取文稿修订。');
    } finally { setLoading(false); }
  }

  function update(value: string, end: number) {
    setText(value);
    const before = value.slice(0, end);
    if (history.seat === 'viewer') return;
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
      const next = menu.start + item.prompt.length;
      requestAnimationFrame(() => box.current?.setSelectionRange(next, next));
    }
    setMenu(undefined);
    box.current?.focus();
  }
  const canControl = !history.shared || history.canManage || (!!history.memberId && history.memberId===history.turnAuthor);
  const enqueue = !!history.shared && running;
  async function send(queue=enqueue) {
    if (!text.trim() || disabled || menu) return;
    const prefix = reference ? `基于修订 ${reference.revision}（${reference.draftId}）\n` : '';
    if (await onSend(prefix + text.trim(), queue)) {
      clearSent();
      setError('');
      setNotice(queue ? '已提交下一轮问题' : running ? '已补充说明' : '');
      box.current?.focus();
    }
  }

  const starters = welcome && !text && !reference && !running && !pending
    ? shortcuts.flatMap(item => {
        const Icon = starterIcons.get(item.id);
        return Icon ? [{item, Icon}] : [];
      }) : [];
  return <>
    {welcome && !running && !pending && <div className="fa-chat-empty">
      <RiSparkling2Line size={24} aria-hidden/>
      <strong>想先核对什么？</strong>
      <p>{starters.length ? '选择一条指令，编辑后再发送。' : '输入问题，或用 / 查找快捷指令。'}</p>
      {starters.map(({item, Icon}) => <Button key={item.id} type="button" variant="outline" className="justify-start gap-2" disabled={disabled}
        onClick={()=>{setText(item.prompt);box.current?.focus();}}>
        <Icon size={16} aria-hidden/>{item.label}<RiArrowRightUpLine className="ml-auto" size={16} aria-hidden/>
      </Button>)}
    </div>}
    <div className="fa-chat-composer" onDragOver={event => event.preventDefault()}
      onDrop={event => {
        event.preventDefault();
        if (event.dataTransfer.files.length) void attach(Array.from(event.dataTransfer.files));
      }}>
      {error && <p role="alert">{error}</p>}
      {storageError && <small role="status">无法保存本地草稿，离开对话前请复制消息。</small>}
      {notice && <small role="status">{notice}</small>}
      <ComposerLoader active={running} radius={16}>
        <div className="fa-chat-input">
          {reference && <Button type="button" size="chip" variant="outline" aria-label="移除修订引用"
            disabled={disabled} onClick={() => setReference(undefined)}>基于修订 {reference.revision}<RiCloseLine size={14}/></Button>}
          <textarea ref={box} aria-label="消息" rows={3} disabled={pending > 0} readOnly={busy || loading}
            placeholder={pending ? '请先回答上面的问题' : enqueue ? '输入下一轮问题，回车排队' : running ? '补充说明，让助手调整方向' : '输入消息，/ 选择指令，§ 引用文稿'}
            value={text} onChange={event => update(event.target.value, event.target.selectionStart)}
            onKeyDown={event => {
              if (event.key !== 'Enter' || event.nativeEvent.isComposing || event.keyCode === 229 || event.shiftKey) return;
              event.preventDefault();
              void send();
            }}/>
          {menu && <ShortcutMenu items={shortcuts} filter={menu.filter} anchor={box} close={close}/>}
          <div className="fa-chat-actions" data-running={running}>
            {history.seat!=='viewer' && <><Button type="button" variant="ghost" size="icon" aria-label="添加附件" title="添加附件" disabled={disabled}
              onClick={() => void attach([])}><RiAttachment2 size={18}/></Button>
            <Button type="button" variant="ghost" size="icon" title="快捷指令" aria-label="快捷指令" disabled={disabled}
              onClick={() => setMenu({start: box.current!.selectionStart, end: box.current!.selectionEnd, filter: ''})}>
              <RiSlashCommands2 size={18}/>
            </Button>
            <Button type="button" variant="ghost" size="icon" title="引用文稿修订" aria-label="引用文稿修订" disabled={disabled}
              onClick={() => void bindDraft()}><RiFileList3Line size={18} aria-hidden/></Button></>}
            {modelPicker}
            <div className="fa-chat-submit">
              {enqueue && canControl && <Button type="button" size="sm" variant="outline" disabled={disabled || !text.trim()}
                onClick={() => void send(false)}>补充</Button>}
              {running && canControl && <Button type="button" variant="outline" size="sm" disabled={busy} onClick={onStop}>
                <RiStopFill size={14}/>停止</Button>}
              <Button type="button" size={running ? 'sm' : 'icon'} disabled={disabled || !text.trim()}
                aria-label={enqueue ? '排队发送' : running ? '补充' : '发送'} onClick={() => void send()}>
                {enqueue ? '排队发送' : running ? '补充' : <RiArrowUpLine size={18}/>}
              </Button>
            </div>
          </div>
        </div>
      </ComposerLoader>
    </div>
  </>;
}
