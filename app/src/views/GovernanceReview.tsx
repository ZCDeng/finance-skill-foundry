import { useState } from 'react';
import { RiDownloadLine } from '@remixicon/react';
import { Button, ButtonLink } from '@/components/boardui/base/buttons/button.js';
import { DisclosureSummary } from '../components/Disclosure.js';
import { useAction } from '../web/api.js';
import { request } from './dataIssueApi.js';

export type Coverage = {
  table: string; rows: number; excluded: number; blocked: boolean;
  excluded_amount: string | null; field: string | null; unit: string | null; unpriced: number | null;
};
type Receipt = {
  id: string; actor: string; at: string; open: number; missing: number; sha256: string; current: boolean;
};
export type Review = {
  token: string; changes: string[]; history: Receipt[];
  sources: {key:string; name:string; version:string; stale:boolean; groups:number}[];
};

type Props = {
  review: Review; coverage: Coverage[]; url: string; csrfToken: string; manager: boolean;
  refresh: (message?: string) => void;
};

export function GovernanceReview({review, coverage, url, csrfToken, manager, refresh}:Props) {
  const {pending, error, perform} = useAction();
  const [confirm, setConfirm] = useState(false);
  const [limit, setLimit] = useState(3);
  const latest = review.history[0];
  const endpoint = url + '/reviews';
  const excluded = coverage.reduce((n, item) => n + item.excluded, 0);
  const status = !latest ? '尚未留存快照' : latest.current ? '本版已留存' : '上次复核后有变化';
  const save = () => perform(async () => {
    await request(endpoint, {method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':csrfToken},
      body:JSON.stringify({token:review.token})});
    refresh('已留存本版复核快照。');
  });
  if (!latest && review.sources.length === 0) return null;
  return <details className="di-template dg-review">
    <DisclosureSummary>
      <span>来源覆盖与复核 · {review.sources.length} 项检查
        {excluded > 0 && <span data-warn="true"> · {excluded} 行未计入</span>}
        <span data-warn={!!latest && !latest.current}> · {status}</span>
      </span>
    </DisclosureSummary>
    {review.changes.length > 0 && <p className="dg-blocker">
      {review.changes.slice(0, 4).join('、')}{review.changes.length > 4 && '等 ' + review.changes.length + ' 项变化'}。此前快照保留当时结果。
    </p>}
    {coverage.length > 0 && <>
      <div className="wa-table"><table aria-label="模板来源覆盖">
        <thead><tr>{['来源表','业务行','计入行','未计入行','金额字段','未计入行的已知金额','金额未知行'].map(v => <th key={v}>{v}</th>)}</tr></thead>
        <tbody>{coverage.map(row => <tr key={row.table}>
          <td>{row.table}</td><td>{row.rows}</td><td>{row.rows-row.excluded}</td>
          <td data-warn={row.excluded>0}>{row.excluded}{row.blocked && ' · 不能计算'}</td><td>{row.field || '—'}</td>
          <td>{row.excluded_amount == null ? '—' : row.excluded_amount + ' ' + row.unit}</td>
          <td>{row.unpriced ?? '—'}</td>
        </tr>)}</tbody>
      </table></div>
      <p className="dg-caption">同一业务行命中多条规则只计一次。金额按原表字段和单位列示，未知金额不作零处理。</p>
    </>}
    <div className="wa-actions">
      {manager && !latest?.current && review.sources.length > 0 && (confirm ? <>
        <span>留存全部分组及处理进度，包括未解决的异常。此操作不核销问题，也不批准发布。</span>
        <Button size="small" disabled={pending} onClick={() => void save()}>确认留存</Button>
        <Button size="small" variant="secondary" disabled={pending} onClick={() => setConfirm(false)}>取消</Button>
      </> : <Button size="small" variant="secondary" onClick={() => setConfirm(true)}>留存复核快照</Button>)}
      {error && <div role="alert">{error} <Button size="small" variant="secondary" onClick={() => refresh()}>重新读取</Button></div>}
    </div>
    {review.history.slice(0, limit).map(r => <div key={r.id} className="wa-split dg-receipt">
      <div>
        <strong>{r.current ? '本版' : '历史'} · {r.actor}</strong> · <time dateTime={r.at}>{new Date(r.at).toLocaleString('zh-CN',{hour12:false})}</time>
        <div className="dg-caption">仍有异常 {r.open} 组 · 缺证 {r.missing} 组 · <span title={r.sha256}>SHA-256 {r.sha256.slice(0,12)}…</span></div>
      </div>
      <ButtonLink size="small" variant="ghost" leadingIcon={RiDownloadLine} href={endpoint + '/' + r.id}>下载复核快照</ButtonLink>
    </div>)}
    {review.history.length > limit && <Button size="small" variant="ghost" onClick={() => setLimit(n => n + 6)}>查看更早快照</Button>}
  </details>;
}
