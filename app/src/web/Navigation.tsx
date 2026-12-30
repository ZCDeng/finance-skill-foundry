import { readCopy, writeCopy } from '../views/analysis/workingCopy.js';
import { DisclosureSummary } from '../components/Disclosure.js';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { RiArrowRightSLine, RiChat3Line, RiMenuLine, RiSearchLine, RiNotification3Line, RiBuildingLine } from '@remixicon/react';
import shortcuts from '../../../foundry/resources/tool_contracts/shortcuts.json';
import { periodTitle, type Workspace } from './api.js';
import { candidates, pages, primaryMenu, roleName, sections, type Candidate, type PageId, type Section } from './menu.js';
import { targets } from './analysis.js';

export function Navigation({w,children,stale,assistant,onAssistant}: {
  w: Workspace; children: ReactNode; stale: boolean; assistant:boolean; onAssistant():void;
}) {
  const {page,period,session:{workspaceId,user},go,periods,task} = w;
  const [mode,setMode] = useState<Candidate>(() => {
    const name = readCopy<Candidate>('faf.menu');
    return name === 'A' || name === 'B' ? name : 'C';
  });
  const [open,setOpen] = useState(false);
  const [search,setSearch] = useState(false);
  const [query,setQuery] = useState('');
  const dlg = useRef<HTMLDialogElement>(null);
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
  function startSearch() { setQuery(''); setSearch(true); }
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); startSearch(); }
      if (event.key === 'Escape') setOpen(false);
    };
    window.addEventListener('keydown',key);
    return () => window.removeEventListener('keydown',key);
  },[]);
  useEffect(() => {if (search) dlg.current?.showModal(); else if (dlg.current?.open) dlg.current.close();},[search]);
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
      options.push({label:'助手 › '+s.label+' /'+s.id,run:() => void w.ask(s.prompt)});
    });
  }
  const choices = options.filter(row => row.label.toLowerCase().includes(query.toLowerCase().trim()));
  return <div className="wa-shell" data-rail={open} data-chat={assistant}>
    {open && <button className="wa-scrim" aria-label="收起菜单" onClick={() => setOpen(false)} />}
    <nav className="wa-rail" aria-label="主菜单">
      <div className="wa-brand"><img src={new URL('../assets/logo.png',import.meta.url).href} alt="" width={28} height={28}/>FA Foundry</div>
      <div className="wa-links">
        {[...new Set(top.map(id => sections[id][0]).filter(Boolean))].map(group =>
          <div key={group}><h2>{group}</h2>{top.filter(id => sections[id][0] === group).map(link)}</div>)}
      </div>
      <div className="wa-bottom">
        <select aria-label="试用菜单结构" value={mode} onChange={e => {
          const value = e.target.value as Candidate;
          writeCopy('faf.menu',value); setMode(value);
          if (!primaryMenu(value,user.role).includes(page.section)) select('home');
        }}>{Object.entries(candidates).map(([id,label]) => <option key={id} value={id}>{label}</option>)}</select>
        {link('guide')}{link('me')}
      </div>
    </nav>
    <div className="wa-pane">
      <header className="wa-context">
        <button className="wa-mobile-menu" aria-label="展开菜单" onClick={() => setOpen(true)}><RiMenuLine size={19}/></button>
        <label className="wa-workspace"><RiBuildingLine size={17}/><select aria-label="工作空间" value={workspaceId} disabled>
          <option>{workspaceId}</option></select></label>
        <span className="wa-sep">/</span>
        <select aria-label="期间与版本" value={period?.id ?? ''} onChange={e => {
          const next = periods.windows.find(row => row.id === e.target.value);
          if (next) go(page.id,{period:next.period,version:String(next.version)});
        }}><option disabled value="">未选择期间</option>{periods.windows.map(p => <option value={p.id} key={p.id}>{periodTitle(p)}</option>)}</select>
        {stale && <button className="wa-link" onClick={() => go(page.id,{version:undefined})}>有新版本</button>}
        {inTopic && <select aria-label="专题" value={task?.id ?? ''} onChange={e => go(page.id,{topic:e.target.value})}>
          {topics.map(t => <option key={t.id} value={t.id}>{t.title}</option>)}</select>}
        <div className="wa-right">
          <span className="wa-person" title={roleName[user.role]}>{user.id}</span>
          {user.role !== 'viewer' && <details className="wa-notifications"><DisclosureSummary><RiNotification3Line size={18}/><span className="sr-only">通知</span></DisclosureSummary>
            <div>{!todos.length && <p>暂无待办通知</p>}{todos.map((t,i) => <button key={i} onClick={e => {
              e.currentTarget.closest('details')?.removeAttribute('open'); go(targets[t.target ?? t.kind] ?? 'home');
            }}>{t.text}</button>)}</div></details>}
          <button onClick={startSearch} aria-label="快速搜索"><RiSearchLine size={17}/><kbd>⌘K</kbd></button>
          <button aria-label="助手" aria-pressed={assistant} onClick={onAssistant}><RiChat3Line size={17}/><span>助手</span></button>
        </div>
      </header>
      <div className="wa-columns">
        <div className="wa-page">
          <div className="wa-heading">
            <h1>{title(page.section)}{inTopic && <><RiArrowRightSLine aria-hidden size={20}/>{task?.title}</>}</h1>
            {inTopic && <button className="wa-link" onClick={() => select('topics')}>返回列表</button>}
          </div>
          {taskMode && active === 'topics' && <nav aria-label="任务功能" className="wa-tabs">
            {(['topics','data','fin','ops','close'] as const).map(id => <button key={id} aria-current={id === page.section ? 'page' : undefined} onClick={() => select(id)}>{title(id)}</button>)}</nav>}
          {groups.length > 1 && <nav aria-label="二级菜单" className="wa-tabs">
            {groups.map(group => <button aria-current={group === page.group ? 'page' : undefined} key={group}
              onClick={() => select(tabs.find(t => t.group === group)!.id)}>{group}</button>)}</nav>}
          {leaves.length > 1 && <nav aria-label="三级菜单" className="wa-tabs wa-sub">
            {leaves.map(t => <button key={t.id} aria-current={page.id === t.id ? 'page' : undefined} onClick={() => select(t.id)}>{t.title}</button>)}</nav>}
          {stale && <p className="wa-notice">正在查看历史版本。<button className="wa-link" onClick={() => go(page.id,{version:undefined})}>切换到最新版本</button></p>}
          {Array.isArray(children) ? children[0] : children}
        </div>
        {Array.isArray(children) && children.slice(1)}
      </div>
    </div>
    <dialog className="wa-search" ref={dlg} aria-label="快速搜索" onClose={() => setSearch(false)}>
      <input autoFocus placeholder="搜索菜单、期间、专题、文稿、看板和快捷命令" aria-label="搜索内容" value={query} onChange={e => setQuery(e.target.value)}
        onKeyDown={e => {if(e.key === 'Enter' && choices.length){setSearch(false);choices[0].run();}}}/>
      {choices.map((row,i) => <button key={i} onClick={() => {setSearch(false);row.run();}}>{row.label}</button>)}
      {!choices.length && <p>找不到匹配项</p>}
    </dialog>
  </div>;
}
