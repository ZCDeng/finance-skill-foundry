import { useState } from 'react';
import { RiLock2Line, RiSearchLine, RiTeamLine } from '@remixicon/react';
import { Input } from '../ui/input.js';
import type { ConversationThread } from '../../bridge.js';

export function ThreadList({threads, selected, disabled, choose}: {
  threads: ConversationThread[]; selected: string; disabled: boolean; choose: (id: string) => void;
}) {
  const [query, filter] = useState('');
  const matches = threads.filter(t => t.title.toLowerCase().includes(query.toLowerCase().trim()));
  return <nav className="fa-thread-list" aria-label="当前任务的对话">
    <h3>对话记录 <small>{threads.length}</small></h3>
    <div className="fa-thread-search">
      <RiSearchLine size={16} aria-hidden/>
      <Input className="pl-8" type="search" aria-label="搜索当前任务的对话" autoComplete="off" value={query}
        onChange={event => filter(event.target.value)} placeholder="搜索对话"/>
    </div>
    <div className="fa-thread-results">
      {matches.map(t => <button key={t.sessionId} type="button" aria-current={t.sessionId === selected ? 'true' : undefined}
        title={t.title} disabled={disabled} onClick={() => choose(t.sessionId)}>
        {t.shared ? <RiTeamLine size={16}/> : <RiLock2Line size={16}/>}
        <span>{t.title}<small>{t.shared ? '团队共享' : '仅自己'}</small></span>
      </button>)}
      {!matches.length && <p role="status">没有匹配的对话</p>}
    </div>
  </nav>;
}
