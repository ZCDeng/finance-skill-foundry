import { CommandPalette, CommandPaletteItem } from '@/components/boardui/base/command-palette/command-palette.js';
import { Kbd } from '@/components/boardui/base/kbd/kbd.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Button } from '@/components/ui/button.js';
import { RoleSwitcher } from '@/components/RoleSwitcher.js';
import { readCopy, writeCopy } from '../views/analysis/workingCopy.js';
import { Popover, PopoverTrigger } from '@/components/boardui/base/popover/popover.js';
import { useEffect, useState, type ReactNode } from 'react';
import { RiArrowRightSLine, RiChat3Line, RiMenuLine, RiSearchLine, RiNotification3Line, RiBuildingLine } from '@remixicon/react';
import shortcuts from '../../../foundry/resources/tool_contracts/shortcuts.json';
import { periodTitle, type Workspace } from './api.js';
import { candidates, modelTab, pages, primaryMenu, roleName, sections, type Candidate, type PageId, type Section } from './menu.js';
import { targets } from './analysis.js';
import { GuideProgress } from './guidance/Flow.js';
import { useGuidance } from './guidance/contract.js';
import { available } from './guidance/plans.js';

export function Navigation({w,children,stale,assistant,onAssistant}: {
  w: Workspace; children: ReactNode; stale: boolean; assistant:boolean; onAssistant():void;
}) {
  const {page,period,session:{workspaceId,user},go,periods,task} = w;
  const guide=useGuidance();
  const [mode,setMode] = useState<Candidate>(() => {
    const name = readCopy<Candidate>('faf.menu');
    return name === 'A' || name === 'B' ? name : 'C';
  });
  const [open,setOpen] = useState(false);
  const [search,setSearch] = useState(false);
  const top = primaryMenu(mode,user.role);
  const taskMode = mode === 'A' && user.role !== 'viewer';
  const topics = w.tasks.filter(t => !periods.tasks.some(r => r.kind === 'monthly' && r.id === t.id));
  const inTopic = page.section === 'topics' && !!page.slug;
  const active = taskMode && !top.includes(page.section) ? 'topics' : page.section;
  const title = (id:Section) => id === 'topics' && taskMode ? '任务' : sections[id][1];
  const tabs = pages.filter(row => (row.id!=='admin/integrations' || user.role==='admin') && row.roles.includes(user.role) && row.section === page.section &&
    (page.section !== 'topics' || !!row.slug === inTopic));
  const groups = [...new Map(tabs.map(row => [row.group,row])).keys()];
  const leaves = tabs.filter(t => t.group === page.group);
  const todos = w.progress?.todo ?? [];
  useEffect(() => {
    if (!open) return;
    const dismiss = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false); };
    window.addEventListener('keydown',dismiss);
    return () => window.removeEventListener('keydown',dismiss);
  },[open]);
  const select = (id:PageId) => { setOpen(false); go(id); };
  const link = (id:Section) => {
    const Icon = sections[id][2];
    return <button type="button" key={id} aria-current={id === active ? 'page' : undefined}
      onClick={() => select(id === 'admin' && user.role === 'manager' ? 'admin/approval' : id)}>
      <Icon size={18} aria-hidden />{title(id)}
      {id === 'home' && todos.length > 0 && <small>{todos.length}</small>}
    </button>;
  };
  const options: {label:string;run():void}[] = [];
  if (search) {
    pages.filter(r => (r.id!=='admin/integrations' || user.role==='admin') && r.roles.includes(user.role) && !r.slug.startsWith(':id') && (mode !== 'B' || r.section !== 'topics')).forEach(r => {
      options.push({label:[...new Set([title(r.section),r.group,r.title])].join(' › '),run:() => select(r.id)});
    });
    periods.windows.forEach(p => options.push({label:periodTitle(p),run:() => go('home',{period:p.period,version:String(p.version)})}));
    if (top.includes('topics')) topics.forEach(t => options.push({label:'专题 › '+t.title,run:() => go('topics/:id',{topic:t.id})}));
    w.state?.drafts.filter(d => user.role !== 'viewer' || d.publication_status === 'published').forEach(d =>
      options.push({label:'文稿 › '+d.title,run:() => {writeCopy('faf.openDraft.'+task?.id,d.id);go(inTopic ? 'topics/:id/drafts' : 'reports/drafts');}}));
    w.board?.cards.filter(c => user.role !== 'viewer' || c.state === 'accepted').forEach(c =>
      options.push({label:'看板 › '+c.title,run:() => go(inTopic ? 'topics/:id/drafts' : 'reports')}));
    if (!w.readOnly && task) shortcuts.shortcuts.forEach(s => {
      if (pages.some(p => p.section === 'ops' && p.shortcuts.includes(s.id)) && w.basis?.status !== 'confirmed') return;
      options.push({label:'助手 › '+s.label+' /'+s.id,run:() => void w.ask(s.prompt,undefined,{context:{shortcutId:s.id}})});
    });
  }
  return <div className="wa-shell" data-rail={open} data-chat={assistant}>
    {open && <button className="wa-scrim" aria-label="收起菜单" onClick={() => setOpen(false)} />}
    <nav className="wa-rail" aria-label="主菜单">
      <div className="wa-brand"><img src={new URL('../assets/logo.png',import.meta.url).href} alt="" width={28} height={28}/>FA Foundry</div>
      <div className="wa-links">
        {[...new Set(top.map(id => sections[id][0]).filter(Boolean))].map(group =>
          <div key={group}><h2>{group}</h2>{top.filter(id => sections[id][0] === group).map(link)}</div>)}
      </div>
      <div className="wa-bottom">
        <NativeSelect className="text-caption-1-medium" aria-label="试用菜单结构" value={mode} onChange={e => {
          const value = e.target.value as Candidate;
          writeCopy('faf.menu',value); setMode(value);
          if (!primaryMenu(value,user.role).includes(page.section)) select('home');
        }}>{Object.entries(candidates).map(([id,label]) => <option key={id} value={id}>{label}</option>)}</NativeSelect>
        {link('guide')}{link('me')}
      </div>
    </nav>
    <div className="wa-pane">
      <header className="wa-context">
        <Button className="hidden max-[1025px]:inline-flex" variant="ghost" size="icon" aria-label="展开菜单" onClick={() => setOpen(true)}><RiMenuLine size={19}/></Button>
        <span className="wa-workspace" title={workspaceId}><RiBuildingLine size={17} aria-hidden/><span className="sr-only">工作空间</span>{workspaceId}</span>
        <span className="wa-sep">/</span>
        <NativeSelect aria-label="期间与版本" value={period?.id ?? ''} onChange={e => {
          const next = periods.windows.find(row => row.id === e.target.value);
          if (next) go(page.id,{period:next.period,version:String(next.version)});
        }}><option disabled value="">未选择期间</option>{periods.windows.map(p => <option value={p.id} key={p.id}>{periodTitle(p)}</option>)}</NativeSelect>
        {stale && <Button variant="link" onClick={() => go(page.id,{version:undefined})}>有新版本</Button>}
        {inTopic && <NativeSelect aria-label="专题" value={task?.id ?? ''} onChange={e => go(page.id,{topic:e.target.value})}>
          {topics.map(t => <option key={t.id} value={t.id}>{t.title}</option>)}</NativeSelect>}
        <div className="wa-right">
          <span className="wa-person max-w-28 truncate" title={user.id+' · '+roleName[user.role]}>{user.id}</span>
          <RoleSwitcher user={user} compact />
          {user.role !== 'viewer' && <PopoverTrigger>
            <Button variant="ghost" size="icon" aria-label="通知"><RiNotification3Line size={18}/></Button>
            <Popover placement="bottom end" aria-label="通知" dialogClassName="grid gap-1 p-2">
              {({close}) => todos.length ? todos.map((t,i) => <Button key={i} variant="ghost"
                className="h-auto w-full justify-start whitespace-normal px-3 py-2 text-start leading-normal"
                onClick={() => {close();go(targets[t.target ?? t.kind] ?? 'home');}}>{t.text}</Button>)
                : <p className="p-2 text-text-secondary">暂无待办通知</p>}
            </Popover>
          </PopoverTrigger>}
          <Button variant="ghost" size="sm" onClick={()=>setSearch(true)} aria-label="快速搜索" aria-haspopup="dialog">
            <RiSearchLine size={17}/><Kbd className="max-[1025px]:hidden">⌘K</Kbd>
          </Button>
          {guide?.launch && available(w) && !assistant && <Button size="sm" variant="ghost"
            onClick={()=>guide.launch?.()}>带我核对</Button>}
          <Button id="assistant-trigger" size="sm" variant={assistant?'secondary':'ghost'} aria-label="助手"
            aria-pressed={assistant} aria-expanded={assistant} disabled={inTopic && !task && !assistant} aria-controls={assistant?'assistant-panel':undefined} onClick={onAssistant}>
            <RiChat3Line size={17}/><span>助手</span>
          </Button>
        </div>
      </header>
      <div className="wa-columns">
        <div className="wa-page">
          <div className="wa-heading">
            <h1>{title(page.section)}{inTopic && <><RiArrowRightSLine aria-hidden size={20}/>{task?.title}</>}</h1>
            {inTopic && <Button variant="link" onClick={() => select('topics')}>返回列表</Button>}
          </div>
          {taskMode && active === 'topics' && <nav aria-label="任务功能" className="wa-tabs">
            {(['topics','data','fin','ops','close'] as const).map(id => <button key={id} aria-current={id === page.section ? 'page' : undefined} onClick={() => select(id)}>{title(id)}</button>)}</nav>}
          {groups.length > 1 && <nav aria-label="二级菜单" className="wa-tabs">
            {groups.map(group => <button aria-current={group === page.group ? 'page' : undefined} key={group}
              onClick={() => select(tabs.find(t => t.group === group)!.id)}>{group}</button>)}</nav>}
          {leaves.length > 1 && !modelTab(page.id) && <nav aria-label="三级菜单" className="wa-tabs wa-sub">
            {leaves.map(t => <button key={t.id} aria-current={page.id === t.id ? 'page' : undefined} onClick={() => select(t.id)}>{t.title}</button>)}</nav>}
          {stale && <p className="wa-notice">正在查看历史版本。<Button variant="link" onClick={() => go(page.id,{version:undefined})}>切换到最新版本</Button></p>}
          <GuideProgress/>
          {Array.isArray(children) ? children[0] : children}
        </div>
        {Array.isArray(children) && children.slice(1)}
      </div>
    </div>
    <CommandPalette isOpen={search} onOpenChange={setSearch} aria-label="快速搜索"
      placeholder="搜索菜单、期间、专题、文稿、看板和快捷命令" emptyState="找不到匹配项"
      footer={<><span>方向键选择</span><span>回车打开</span><span>Esc 退出</span></>}>
      {options.map(({label,run},i) =>
        <CommandPaletteItem key={i} id={String(i)} textValue={label} onAction={run}>{label}</CommandPaletteItem>)}
    </CommandPalette>
  </div>;
}
