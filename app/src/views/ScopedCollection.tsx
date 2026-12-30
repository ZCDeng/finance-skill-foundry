import { useState } from 'react';
import { Button } from '../components/ui/button.js';
import { NativeSelect } from '../components/ui/native-select.js';
import { request, useAction, useRead, type Session } from '../web/api.js';

type Amounts = { base:string; done:string; outstanding:string; rate:string|null };
export type Collection = {
  rows:(Amounts & {name:string|null})[]; total:Amounts; count:number;
  level:'city'|'project'|'property_id'|'bill_id'; label:string; base_label:string; done_label:string;
  as_of:string; caliber:'default'|'confirmed'|'trial'; figure:string;
};
const levels = {city:'城市公司', project:'项目', property_id:'房产', bill_id:'账单'};
const figures = {collection_rate_current:'当期收缴率', collection_rate_month:'本月收缴率',
  arrears_recovery_rate:'清欠率', collection_rate_total:'综合收缴率'};
const rateText = (rate:string|null) => rate === null ? '无分母' : (Number(rate)*100).toFixed(2)+'%';

export async function downloadCsv(url:string, name:string, session:Session, body?:unknown) {
  const response = await fetch(url, body === undefined ? {cache:'no-store'} : {
    method:'POST', headers:{'Content-Type':'application/json', 'X-CSRF-Token':session.csrfToken}, body:JSON.stringify(body),
  });
  if (!response.ok || !response.headers.get('Content-Type')?.startsWith('text/csv')) {
    throw new Error('无法导出。请刷新页面，核对登录状态和数据范围。');
  }
  const link = document.createElement('a');
  const blob = URL.createObjectURL(await response.blob());
  link.href = blob;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(blob), 1000);
}

export function ScopedCollection({period, session, initial}:{
  period:{period:string;version:number}; session:Session; initial:Collection|null;
}) {
  const [path, setPath] = useState<(string|null)[]>([]);
  const [figure, setFigure] = useState('collection_rate_current');
  const spec = {...period, path, figure};
  const initialLevel = figure === 'collection_rate_current' && path.length === 0;
  const url = '/api/scoped/collection';
  const read = useRead(initialLevel ? undefined : JSON.stringify(spec), () => request<Collection>(url,session,spec));
  const result = initialLevel ? initial : read.data;
  const download = useAction();
  const open = result && result.level !== 'bill_id' && (result.level === 'city' || ['manager','analyst'].includes(session.user.role));
  return <section className="wa-stack" aria-label="经营分析">
    <div className="scoped-figures__filters">
      <label>收缴指标<NativeSelect value={figure} onChange={e=>{ setFigure(e.target.value); setPath([]); }}>
        {Object.entries(figures).map(([id,title])=><option key={id} value={id}>{title}</option>)}
      </NativeSelect></label>
      <Button variant="outline" disabled={!result || download.pending} onClick={()=>download.perform(()=>
        downloadCsv(url, '收缴-'+period.period+'-v'+period.version+'.csv', session, {...spec, export:true}))}>导出本层 CSV</Button>
    </div>
    <nav aria-label="下钻路径" className="scoped-figures__filters">
      <button className="wa-link" onClick={()=>setPath([])}>可见组织</button>
      {path.map((item,i)=><button key={i} className="wa-link" onClick={()=>setPath(path.slice(0,i+1))}>/ {item ?? '未归属'}</button>)}
    </nav>
    {download.error && <p role="alert">{download.error}</p>}
    {read.error ? <p role="alert">{read.error}</p> : !result ?
      <p role="status">{initialLevel ? '当前版本暂无可见的当期收缴明细。可切换其他指标。' : '正在按可见范围重算…'}</p> :
      <>
        <p>截至 {result.as_of}，采用最近一次可见运行的{{default:'默认',trial:'试算',confirmed:'已确认'}[result.caliber]}口径。金额单位为元。</p>
        <div className="wa-table"><table aria-label={result.label}>
          <thead><tr><th>{levels[result.level]}</th><th>{result.base_label}</th><th>{result.done_label}</th><th>未收</th><th>{result.label}</th></tr></thead>
          <tbody>{result.rows.map((row,index)=><tr key={index}>
            <td>{open ? <button className="wa-link" onClick={()=>setPath([...path,row.name])}>{row.name ?? '未归属'}</button> : row.name ?? '未归属'}</td>
            <td>{row.base}</td><td>{row.done}</td><td>{row.outstanding}</td><td>{rateText(row.rate)}</td>
          </tr>)}</tbody>
          <tfoot><tr><th>合计 · 仅含你可见的组织</th><td>{result.total.base}</td><td>{result.total.done}</td>
            <td>{result.total.outstanding}</td><td>{rateText(result.total.rate)}</td></tr></tfoot>
        </table></div>
        {result.count > result.rows.length && <p>已列出未收金额最高的 {result.rows.length} 行。导出包含本层全部 {result.count} 行。</p>}
        {session.user.role==='admin' && <p>查看房产和账单明细需要财务经理或财务分析师权限。</p>}
      </>}
  </section>;
}

type AgingAmount = {balance:string;households:number;over_3y_ratio:string|null};
export type Aging = {summary:AgingAmount; rows:(AgingAmount & {name:string|null})[];
  level:Collection['level']; buckets:Record<string,string>; as_of:string};

export function ScopedAging({period,session,initial}:{
  period:{period:string;version:number}; session:Session; initial:Aging;
}) {
  const [path,setPath]=useState<string[]>([]);
  const spec = {...period,path};
  const url = '/api/scoped/aging';
  const read = useRead(path.length ? JSON.stringify(spec) : undefined, ()=>request<Aging>(url,session,spec));
  const result = path.length ? read.data : initial;
  const download = useAction();
  const open = result && result.level!=='bill_id' && (result.level==='city' || ['manager','analyst'].includes(session.user.role));
  return <section className="wa-stack" aria-label="小业主账龄">
    <div className="scoped-figures__filters">
      <h2>小业主账龄</h2>
      <Button variant="outline" disabled={!result || download.pending} onClick={()=>download.perform(()=>
        downloadCsv(url, '小业主账龄-'+period.period+'-v'+period.version+'.csv',session,{...spec,export:true}))}>导出账龄 CSV</Button>
    </div>
    <nav aria-label="账龄下钻路径" className="scoped-figures__filters">
      <button className="wa-link" onClick={()=>setPath([])}>可见组织</button>
      {path.map((item,i)=><button key={i} className="wa-link" onClick={()=>setPath(path.slice(0,i+1))}>/ {item}</button>)}
    </nav>
    {download.error && <p role="alert">{download.error}</p>}
    {read.error ? <p role="alert">{read.error}</p> : !result ? <p role="status">正在重算可见账龄…</p> :
      <>
        <p>截至 {result.as_of}，各账龄档欠费（元）　{Object.entries(result.buckets).map(([label,amount])=>label+' '+amount).join('　')}</p>
        <div className="wa-table"><table aria-label="小业主欠费">
          <thead><tr><th>{levels[result.level]}</th><th>欠费（元）</th><th>欠费户数</th><th>三年以上占比</th></tr></thead>
          <tbody>{result.rows.map((row,index)=><tr key={index}>
            <td>{open && row.name ? <button className="wa-link" onClick={()=>setPath([...path,row.name!])}>{row.name}</button> : row.name ?? '未归属'}</td>
            <td>{row.balance}</td><td>{row.households}</td><td>{rateText(row.over_3y_ratio)}</td>
          </tr>)}</tbody>
          <tfoot><tr><th>合计 · 仅含你可见的组织</th><td>{result.summary.balance}</td>
            <td>{result.summary.households}</td><td>{rateText(result.summary.over_3y_ratio)}</td></tr></tfoot>
        </table></div>
      </>}
  </section>;
}
