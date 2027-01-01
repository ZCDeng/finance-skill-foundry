import { useEffect, useRef, useState } from 'react';
import { RiArrowRightLine, RiSearchLine } from '@remixicon/react';
import { DisclosureSummary } from '../components/Disclosure.js';
import { Button } from '@/components/boardui/base/buttons/button.js';
import { Input } from '@/components/ui/input.js';
import { FollowPractice } from '../views/guide/FollowPractice.js';
import type { Workspace } from './api.js';
import { audiences, chapters, lessons, type Lesson } from './guideLessons.js';
import { useGuidance } from './guidance/contract.js';
import { available, briefing, practice } from './guidance/plans.js';
import { canEdit, pages, roleName, sections, type PageId } from './menu.js';
import './user-guide.css';

function pagePath(id: PageId) {
  const p = pages.find(page => page.id === id)!;
  return [...new Set([sections[p.section][1], p.group, p.title])].join(' › ');
}

function normalize(text: string) {
  return text.normalize('NFKC').toLowerCase().replace(/\s+/g, '');
}

const index = chapters.flatMap(chapter => chapter.items.map(item => {
  const title = normalize(item.title);
  const keywords = normalize(item.keywords ?? '');
  const text = [title, keywords, chapter.title, ...item.steps, item.note ?? '', ...item.examples ?? [],
    ...[item.appliesTo, ...item.related ?? []].map(pagePath)].map(normalize).join(' ');
  return {item, title, keywords, text};
}));

function matches(terms: string[]) {
  return index.filter(row => terms.every(word => row.text.includes(word)))
    .map(row => ({item:row.item, rank:terms.reduce((sum, word) =>
      sum + (row.title.includes(word) ? 2 : row.keywords.includes(word) ? 1 : 0), 0)}))
    .sort((a,b) => b.rank - a.rank).map(row => row.item);
}

function GuideActions({w, lesson}: {w: Workspace; lesson: Lesson}) {
  const guidance = useGuidance();
  const role = w.session.user.role;
  const roles = audiences[lesson.audience ?? 'finance'];
  if (!roles.includes(role)) return <p className="wa-guide-hint">此操作适用于{roles.map(r=>roleName[r]).join('或')}。
    当前身份为{roleName[role]}，如有兼任授权，请先切换身份。</p>;
  const ready = w.period && w.task;
  if (lesson.id==='practice') return w.mobile
    ? <p className="wa-guide-hint">请在电脑端选择课程或启动练习。</p> : <Exercises w={w}/>;
  const links = [lesson.appliesTo, ...lesson.related ?? []].filter(id => {
    const p = pages.find(page => page.id === id)!;
    if (!p.roles.includes(role)) return false;
    if (['me','admin','home'].includes(p.section)) return true;
    if (w.mobile || !canEdit(role)) return !!ready &&
      (['reports','reports/drafts'].includes(id) || (!w.mobile && id === 'fin'));
    if (w.readOnly) return ['reports','reports/drafts','fin','topics','data'].includes(id);
    return ready || ['topics','data','data/prepare'].includes(id);
  });
  const tryExample = ready && available(w) && guidance?.launch;
  return <>
    {lesson.examples && <div className="wa-actions">
      <span>{tryExample ? '在站内试试' : '「带我核对」示例'}</span>
      {lesson.examples.map(query => tryExample
        ? <Button key={query} size="small" variant="secondary" onClick={()=>tryExample(query)}>{query}</Button>
        : <span key={query}>“{query}”</span>)}
    </div>}
    {lesson.id==='admin-assistant' && !w.mobile &&
      <div><Button size="small" variant="secondary" onClick={()=>void w.ask()}>打开管理助手</Button></div>}
    {!links.length && <p className="wa-guide-hint">{w.mobile ? '请在电脑端操作。' :
      !ready ? '请先选择期间，或在首页打开示例。' : '当前为只读模式，请切换到可编辑的版本。'}</p>}
    {!!links.length && <div className="wa-actions wa-guide-links">
      {links.map(id=><Button key={id} variant="ghost" size="small" trailingIcon={RiArrowRightLine}
        onClick={()=>w.go(id)}>{pagePath(id)}</Button>)}
    </div>}
  </>;
}

function Exercises({w}: {w: Workspace}) {
  const guidance = useGuidance();
  return <>
    <FollowPractice w={w}/>
    {guidance && available(w) && w.period && w.task && <section className="wa-card wa-stack">
      <h2>在所选期间练习</h2>
      <p>回款练习需要能展开的数据问题、已确认的财务基数和账龄底表。准备经营汇报时，资料不全的部分会留待核实。</p>
      <div className="wa-actions">
        {w.basis?.status==='confirmed'
          ? <Button variant="secondary" onClick={()=>guidance.start(practice())}>开始回款练习</Button>
          : <Button variant="secondary" onClick={()=>w.go('fin/basis')}>先核对财务基数</Button>}
        <Button variant="secondary" onClick={()=>guidance.start(briefing(w))}>准备经营汇报</Button>
      </div>
    </section>}
  </>;
}

export function UserGuide({w, article}: {w: Workspace; article: string | null}) {
  const target = useRef<HTMLElement>(null);
  const [chapter, select] = useState(()=>chapters.find(c=>c.items.some(row=>row.id===article)) ?? chapters[0]);
  const [query, search] = useState('');
  const terms = query.trim().split(/\s+/).filter(Boolean).map(normalize);
  const searching = terms.length > 0;
  const items = searching ? matches(terms) : chapter.items;
  const initial = searching ? items[0] : items.find(row=>row.id===article) ?? items[0];

  useEffect(()=>{
    if (article && target.current) {
      target.current.focus({preventScroll:true});
      target.current.scrollIntoView?.({block:'start'});
    }
  },[article]);

  return <div className="wa-user-guide">
    <div className="wa-actions wa-guide-search">
      <RiSearchLine size={18} aria-hidden/>
      <Input aria-label="搜索指南" type="search" placeholder="搜索指南，如收缴偏差、重置密码" value={query}
        onChange={e=>search(e.target.value)} onKeyDown={e=>{if (e.key==='Escape') search('');}}/>
      {query && <Button size="small" variant="ghost" onClick={()=>search('')}>清空搜索</Button>}
    </div>
    <nav aria-label="指南目录" className="wa-guide-chapters">
      {chapters.map(c=><button type="button" key={c.title} aria-pressed={!searching && c===chapter}
        onClick={event=>{
          search('');
          select(c);
          const pane = event.currentTarget.closest('.wa-page');
          if (pane) pane.scrollTop = 0;
        }}>{c.title}<span aria-hidden>{c.items.length}</span></button>)}
    </nav>
    <div className="wa-stack">
      <section className="wa-card wa-guide-topics">
        <div className="wa-split"><h2>{searching ? '搜索结果' : chapter.title}</h2>
          <span role="status">{searching ? '找到 '+items.length+' 条指南' : roleName[w.session.user.role]+' · 共 '+lessons.length+' 条指南'}</span></div>
        {!items.length && <p>没有找到对应说明。可以换个关键词，或从目录选择章节。</p>}
        {items.map(item=><details key={item.id} open={item===initial}>
          <DisclosureSummary ref={item.id===article ? target : undefined}>{item.title}</DisclosureSummary>
          <div className="wa-guide-instructions">
            <ol>{item.steps.map(step=><li key={step}>{step}</li>)}</ol>
            {item.note && <p className="wa-guide-note-text">{item.note}</p>}
            <GuideActions w={w} lesson={item}/>
          </div>
        </details>)}
      </section>
    </div>
  </div>;
}
