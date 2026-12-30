import { useEffect, useRef, useState } from 'react';
import type { AnalysisDraft } from '../../bridge.js';
import { Input } from '../../components/ui/input.js';
import { Button } from '../../components/ui/button.js';
import { webSession } from '../../lib/webBridge.js';
import { message, request } from '../../web/api.js';
import { ChapterEditor, type ChapterBlock } from './ReportEditor.js';
import { ChapterWriter, type ChapterLease } from './workingCopy.js';

type Section = { id: string; title: string; owner?: string; edited_by?: string };
type Copy = {
  draft_id: string; content_hash: string; sections: Section[]; successor_id?: string;
  comments: { id: string; author: string; text: string; section_id?: string }[];
  reviews: { reviewed_by: string; accepted: boolean }[];
  publication?: { published_by: string; published_at: string };
};
type Editing = { writer: ChapterWriter; section: Section; lease: ChapterLease };

export function ReportCollaboration({ task, draft, onApplied, onSigned, onClose }: {
  task: string; draft: string; onApplied?(value: AnalysisDraft): void; onSigned(name: string | null): void; onClose(): void;
}) {
  const url = '/api/tasks/' + encodeURIComponent(task) + '/reports/' + encodeURIComponent(draft);
  const [copy, setCopy] = useState<Copy>();
  const [editing, setEditing] = useState<Editing>();
  const [manager, setManager] = useState(false);
  const [comment, setComment] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const current = useRef<Editing | undefined>(undefined);
  const seq = useRef(0);
  const latest = copy?.reviews.at(-1);
  const dirty = copy?.sections.some(s => s.edited_by);
  const occupied = copy?.sections.some(s => s.owner);
  const changed = copy?.sections.filter(s => s.edited_by).map(s => s.title);
  const read = async () => {
    const id = ++seq.current;
    const result = await request<Copy>(url + '/working-copy');
    if (id === seq.current) {
      setCopy(result);
      onSigned(result.publication?.published_by ?? null);
    }
  };
  const fail = (reason: unknown) => { setError(message(reason)); setNotice(''); };
  useEffect(() => {
    void webSession().then(s => setManager(s.user.role === 'manager')).catch(fail);
    void read().catch(fail);
    const refresh = () => {
      if (!document.hidden && !current.current) void read().catch(fail);
    };
    const update = window.setInterval(refresh, 15000);
    window.addEventListener('fnd:server-changed', refresh);
    return () => {
      seq.current++;
      window.removeEventListener('fnd:server-changed', refresh);
      window.clearInterval(update);
      window.clearTimeout(timer.current);
      const active = current.current;
      current.current = undefined;
      if (active) void active.writer.flush().then(() => active.writer.renew(true)).catch(() => undefined);
    };
  }, [url]);
  useEffect(() => {
    if (!editing) return;
    const id = window.setInterval(() => {
      void editing.writer.renew().catch(reason => {
        if (current.current === editing) fail(reason);
      });
    }, 20000);
    return () => window.clearInterval(id);
  }, [editing]);

  async function act(run: () => Promise<void>) {
    if (busy) return;
    setBusy(true); setError(''); setNotice('');
    try { await run(); } catch (reason) { fail(reason); } finally { setBusy(false); }
  }
  async function post<T>(path: string, body: object = {}) {
    return request<T>(url + path, await webSession(), { ...body, content_hash: copy!.content_hash });
  }
  async function enter(section: Section) {
    const path = '/sections/' + section.id;
    const lease = await post<ChapterLease>(path + '/lease');
    const value = { lease, section, writer: new ChapterWriter(url + path, copy!.content_hash, lease) };
    current.current = value; setEditing(value);
  }
  function change(content: ChapterBlock[]) {
    const active = current.current;
    if (!active) return;
    active.writer.change(content);
    setNotice('正在保存章节…');
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      void active.writer.flush().then(() => {
        if (current.current === active) setNotice('章节已保存到工作稿。');
      }).catch(fail);
    }, 600);
  }
  async function finish() {
    if (!editing) return;
    window.clearTimeout(timer.current);
    await editing.writer.flush();
    await editing.writer.renew(true);
    current.current = undefined; setEditing(undefined);
    await read();
  }
  async function decide(path: string, body?: object) {
    await post(path, body);
    await read();
  }

  return <section className="report-collaboration" aria-label="章节协作与签发">
    <div className="report-view-controls">
      <h3>章节协作与签发</h3>
      <Button size="sm" variant="ghost" disabled={busy} onClick={() => void act(async () => {
        await finish(); onClose();
      })}>返回全文</Button>
    </div>
    {copy && <>
      <p className="analysis-note">当前修订 {copy.content_hash.slice(0, 12)} · {copy.publication
        ? `已由 ${copy.publication.published_by} 签发 · ${new Date(copy.publication.published_at).toLocaleString()}`
        : latest ? `${latest.reviewed_by} ${latest.accepted ? '已复核通过' : '已退回修改'}` : '待复核'}</p>
      {copy.successor_id && <p role="status">已有新修订，请在版本列表中切换。</p>}
      {!editing && !copy.successor_id && <>
        {copy.sections.map(section => <div key={section.id} className="report-view-controls">
          <Button variant="outline" size="sm" disabled={busy || !!section.owner}
            onClick={() => void act(() => enter(section))}>编辑「{section.title}」</Button>
          {section.owner ? <span>{section.owner} 编辑中</span> :
            section.edited_by && <span>{section.edited_by} 已保存工作稿</span>}
        </div>)}
        {occupied && <p role="status">请等待编辑者保存并退出章节，再生成修订版、复核或签发。</p>}
        {dirty && <div className="report-view-controls">
          <span>将合并 {changed?.join('、')}</span>
          <Button size="sm" disabled={busy || occupied} onClick={() => void act(async () => {
            const next = await post<AnalysisDraft>('/revisions', { parent_id: draft });
            onApplied?.(next); onClose();
          })}>生成修订版</Button>
        </div>}
      </>}
      {editing && <>
        <div className="report-view-controls"><strong>{editing.section.title}</strong>
          <span className="analysis-note">工作稿自动保存，其他人可同时编辑别的章节。</span>
          <Button size="sm" disabled={busy} onClick={() => void act(finish)}>保存并退出章节</Button>
        </div>
        <ChapterEditor key={editing.lease.token} content={editing.lease.content} onChange={change} busy={busy} />
      </>}
      {copy.comments.map(item => <p key={item.id}><strong>{item.author}</strong>
        {item.section_id && ' · ' + copy.sections.find(s => s.id === item.section_id)?.title}　{item.text}</p>)}
      <div className="report-view-controls report-comment">
        <Input aria-label="修订评论" value={comment} maxLength={4000} placeholder="评论当前修订"
          onChange={e => setComment(e.target.value)} />
        <Button size="sm" variant="outline" disabled={!comment.trim() || busy}
          onClick={() => void act(async () => {
            await decide('/comments', { text: comment, section_id: editing?.section.id }); setComment('');
          })}>添加评论</Button>
      </div>
      {manager && !editing && !copy.publication && !copy.successor_id && <div className="report-view-controls">
        <Button size="sm" variant="outline" disabled={busy} onClick={() => void act(() => decide('/review', { accepted: false }))}>退回修改</Button>
        <Button size="sm" variant="outline" disabled={busy || occupied || dirty} onClick={() => void act(() => decide('/review', { accepted: true }))}>复核通过</Button>
        <Button size="sm" disabled={busy || occupied || dirty || !latest?.accepted} onClick={() => void act(() => decide('/publish'))}>签发当前修订</Button>
      </div>}
    </>}
    {busy && <p role="status">正在处理…</p>}
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert" className="analysis-message analysis-message--error">{error}</p>}
  </section>;
}
