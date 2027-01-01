import { AccountSecurity } from './AccountSecurity.js';
import { SignOut } from '../components/SignOut.js';
import { DisclosureSummary } from '../components/Disclosure.js';
import { RoleSwitcher } from '../components/RoleSwitcher.js';
import { roleName } from '../web/menu.js';
import { useState } from 'react';
import { Button } from '../components/ui/button.js';
import { NativeSelect } from '../components/ui/native-select.js';
import { webRead, type WebSession } from '../lib/webBridge.js';
import { useAction, useRead } from '../web/api.js';
import { downloadCsv, ScopedAging, ScopedCollection, type Aging, type Collection } from './ScopedCollection.js';
import { metricName, ScopedLookup } from './ScopedLookup.js';
import './scoped-figures.css';

type Period = { period: string; version: number };
export type CertifiedFigure = Period & {
  kind?: 'card' | 'basis' | 'report'; metric: string; organization: string; value: string; unit: string; evidence_label: string;
  confirmed_by: string; confirmed_at: string; source_id: string;
};

const columns = [
  ['period', '期间'], ['version', '版本'], ['organization', '组织'], ['metric', '指标'],
  ['value', '数值'], ['unit', '单位'], ['evidence_label', '证据'], ['confirmed_by', '签发人'],
  ['confirmed_at', '签发时间'], ['source_id', '出处编号'],
] as const;

function cell(value: string, numeric: boolean) {
  // Preserve decimal strings, including negative amounts. Other fields are text, never formulas.
  const safe = numeric && /^-?\d+(\.\d+)?$/.test(value) ? value
    : /^[\t\r\n]|^\s*[=+@-]/.test(value) ? "'" + value : value;
  return '"' + safe.replaceAll('"', '""') + '"';
}

export function certifiedCsv(rows: CertifiedFigure[]) {
  return '\ufeff' + [
    columns.map(([, label]) => label).join(','),
    ...rows.map(row => columns.map(([key]) => cell(String(row[key] ?? ''), key === 'value')).join(',')),
  ].join('\r\n');
}

type Derived = {metric:string; value:string; unit:string; source_ids:string[]};
type Analysis = {
  figures:CertifiedFigure[]; totals?:(Period & Derived)[]; comparisons?:(Derived & {organization:string})[];
  collection?:Collection|null; aging?:Aging|null;
};

export function ScopedFigures({ session }: { session: WebSession }) {
  const [settings, showSettings] = useState(false);
  const allowed = session.user.organizations ?? [];
  const [revision, refresh] = useState(0);
  const [view, setView] = useState('可信数字');
  const download = useAction();
  const permission = JSON.stringify([session.workspaceId,session.user.id,session.user.role,allowed]);
  const [params, setParams] = useState(() => new URLSearchParams(location.search));
  const periods = useRead(permission, () => webRead<{ periods: Period[] }>('/api/scoped/periods'), revision);
  const windows = [...(periods.data?.periods ?? [])].sort((a, b) => b.period.localeCompare(a.period) || b.version - a.version);
  const months = [...new Set(windows.map(row => row.period))];
  const versions = windows.filter(row => row.period === (params.get('period') || months[0]));
  const selected = params.get('version') ? versions.find(row => String(row.version) === params.get('version')) : versions[0];
  const source = params.get('certified_source');
  const query = selected && new URLSearchParams({
    period: selected.period, version: String(selected.version), ...(source && { source_id: source }),
  }).toString();
  const result = useRead(query && permission+query, () => webRead<Analysis>(
    (source ? '/api/integrations/figures?' : '/api/scoped/analysis?') + query), revision);
  // Fail closed even for stale replies. The service also enforces organization and source visibility.
  const rows = (result.data?.figures ?? []).filter(row => row.period === selected?.period &&
    row.version === selected.version && allowed.includes(row.organization) && (!source || row.source_id === source));
  const totals = (result.data?.totals ?? []).filter(total => !source && total.period === selected?.period &&
    total.version === selected.version && total.source_ids.every(key => rows.some(r=>r.source_id===key)));
  const visible = rows.filter(row => source || view==='可信数字' ||
    (view==='财务分析' && (session.user.role==='viewer' || row.kind==='basis')) ||
    (view==='已认可看板' && row.kind==='card'));
  const error = periods.error || result.error;
  const views = ['可信数字','财务分析','已认可看板', ...(session.user.role==='viewer'?[]:['经营分析'])];

  function choose(period: Period, id?: string) {
    const next = new URLSearchParams({
      period: period.period, version: String(period.version), ...(id && { certified_source: id }),
    });
    history.replaceState(null, '', '/?' + next);
    setParams(next);
  }

  return <main className="scoped-figures wa-stack">
    <header>
      <strong>FA Foundry</strong>
      <span>{session.workspaceId} · {session.user.id} · {roleName[session.user.role]}</span>
      <div className="flex flex-wrap gap-2">
        <RoleSwitcher user={session.user} />
        <Button variant="outline" aria-expanded={settings} onClick={() => showSettings(value => !value)}>个人设置</Button>
        <SignOut />
      </div>
    </header>
    {settings && <AccountSecurity session={session} />}
    <h1>可信数字</h1>
    <p>仅含你可见的组织　{allowed.join('、')}</p>
    <details className="wa-card">
      <DisclosureSummary>限定组织使用指南</DisclosureSummary>
      <div className="wa-stack">
        <p>先核对顶部可见组织，再选择期间和版本。可切换「财务分析」和「已认可看板」{session.user.role!=='viewer' && '，或在「经营分析」核对授权范围内的账龄与收缴情况'}。</p>
        <p>在「查数助手」输入组织和指标，点「查数」。点「核对出处」查看证据、签发人和时间，再点「返回全部数字」继续。未匹配到可见数字时，请核对版本和指标名称。</p>
        <p>「导出全部可信数字 CSV」包含所选版本内全部获授权的可信数字。只需要某一处来源时，先打开出处再导出。切换身份不会扩大组织范围。</p>
      </div>
    </details>
    {!source && <nav className="scoped-figures__filters" aria-label="授权范围分析">
      {views.map(name=><Button key={name} type="button" variant={name===view?'default':'outline'}
        aria-pressed={name===view} onClick={()=>setView(name)}>{name}</Button>)}
    </nav>}
    {selected && <div className="scoped-figures__filters">
      <label>期间<NativeSelect value={selected.period} onChange={event => {
        const row = windows.find(window => window.period === event.target.value);
        if (row) choose(row);
      }}>{months.map(month => <option key={month}>{month}</option>)}</NativeSelect></label>
      <label>版本<NativeSelect value={selected.version} onChange={event =>
        choose({ period: selected.period, version: Number(event.target.value) })}>
        {versions.map(row => <option key={row.version} value={row.version}>第 {row.version} 版</option>)}
      </NativeSelect></label>
      <Button type="button" disabled={!rows.length || download.pending} onClick={() => download.perform(()=>
        downloadCsv('/api/scoped/export?'+query, '可信数字-'+selected.period+'-v'+selected.version+'.csv',session)
      )}>{source || view==='可信数字' ? '导出 CSV' : '导出全部可信数字 CSV'}</Button>
    </div>}
    {download.error && <p role="alert">{download.error}</p>}
    {!source && selected && result.data && <ScopedLookup key={permission+query} period={selected} session={session}
      rows={rows} open={id => choose(selected, id)} />}
    {!source && selected && view==='财务分析' && result.data?.comparisons?.map(c=>
      <article className="wa-card wa-stack" key={c.organization+c.metric+c.unit}>
        <h2>{c.organization} · {c.metric}</h2>
        <strong className="fnd-figure">{c.value} {c.unit}</strong>
        {c.source_ids.map(id=><Button variant="link" key={id} onClick={()=>choose(selected,id)}>
          查看{metricName(rows.find(row=>row.source_id===id)?.metric ?? '')}出处</Button>)}
      </article>)}
    {!source && selected && view==='已认可看板' && <div className="scoped-board">
      {visible.map(row=><article className="wa-card wa-stack" key={row.source_id}>
        <p>{row.organization} · {metricName(row.metric)}</p>
        <h2 className="fnd-figure">{row.value} {row.unit}</h2>
        <p>{row.confirmed_by} 认可 · {row.evidence_label}</p>
        <Button variant="link" onClick={()=>choose(selected,row.source_id)}>查看出处</Button>
      </article>)}
      {result.data && !visible.length && <p>该版本暂无可见的已认可卡片。</p>}
    </div>}
    {!source && selected && view==='经营分析' && result.data?.aging && session.user.role!=='viewer' &&
      <ScopedAging key={permission+query+'aging'} session={session} period={selected} initial={result.data.aging} />}
    {!source && selected && view==='经营分析' && result.data && session.user.role!=='viewer' &&
      <ScopedCollection key={permission+query+'collection'} session={session} period={selected} initial={result.data.collection ?? null} />}
    {(view==='可信数字' || view==='财务分析') && totals.length>0 && <section className="wa-card wa-stack">
      <h2>财务基数合计</h2><p>仅含你可见的组织。只汇总各组织均已确认、单位相同的金额。</p>
      {totals.map(t=><p key={t.metric+t.unit}>{metricName(t.metric)}　<strong className="fnd-figure">{t.value}</strong> {t.unit}</p>)}
    </section>}
    {source && selected && <div className="wa-card wa-stack">
      <h2>数字出处</h2>
      {rows.length > 0 && <p>出处编号　{rows[0].source_id}</p>}
      <p>可核对签发信息和证据类型。原始资料仅对具备明细权限的成员开放。</p>
      <Button type="button" variant="outline" onClick={() => choose(selected)}>返回全部数字</Button>
    </div>}
    {error ? <div role="alert">{error} <Button variant="outline" onClick={() => refresh(n => n + 1)}>重试</Button></div>
      : !periods.data ? <p role="status">正在读取期间…</p>
      : !windows.length ? <p>暂无可查看的期间。</p>
      : !selected ? <div role="alert">该期间或版本不可用。 <Button onClick={() => choose(windows[0])}>查看最新期间</Button></div>
      : !result.data ? <p role="status">正在读取可信数字…</p>
      : !source && (view==='经营分析' || view==='已认可看板') ? null
      : !visible.length ? <p>本期暂无可查看的可信数字。</p>
      : <div className="wa-table" tabIndex={0} role="region" aria-label="可信数字表">
        <table>
          <thead><tr><th>指标</th><th>来源</th><th>组织</th><th>数值</th><th>单位</th><th>证据</th><th>签发人</th><th>签发时间</th></tr></thead>
          <tbody>{visible.map(row => <tr key={row.source_id}>
            <td>{source ? metricName(row.metric) : <Button variant="link" type="button" onClick={() => choose(selected, row.source_id)}>{metricName(row.metric)}</Button>}</td>
            <td>{row.kind === 'card' ? '已认可看板' : row.kind === 'report' ? '已发布文稿' : '财务基数'}</td>
            <td>{row.organization}</td><td className="fnd-figure">{row.value}</td><td>{row.unit}</td>
            <td>{row.evidence_label}</td><td>{row.confirmed_by}</td><td>{row.confirmed_at}</td>
          </tr>)}</tbody>
        </table>
      </div>}
  </main>;
}
