import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { useEffect, useState } from 'react';
import { DisclosureSummary } from '../components/Disclosure.js';

export type CollectionBudget = {
  message:string;kind:string;skipped:boolean;confirmed:boolean;reused?:boolean;year:string;
  sheet?:string;header?:number;count?:number;first_row?:number;last_row?:number;unit?:string;
  dataset_id:string;key?:string;columns?:Record<string,string>;metrics?:string[];
  regions?:Record<string,string>;sheets?:string[];cities?:string[];region_names?:string[];
};
const metrics=['预算应收','预算已收','收缴率目标'];
const annual=[...metrics,...metrics.map(m=>'历史欠费'+m)];
const monthly=['指标',...Array.from({length:12},(_,i)=>(i+1)+'月'),'全年'];

type BudgetPage={columns:string[];rows:(string|number|null)[][];total:number;page_size:number};
function MappedRows({base,budget}:{base:string;budget:CollectionBudget}) {
  const [page,go]=useState(0);
  const [data,setData]=useState<BudgetPage>();
  const [error,setError]=useState('');
  useEffect(()=>{
    if(!page || !budget.key)return;
    const controller=new AbortController();
    const query=new URLSearchParams({dataset_id:budget.dataset_id,key:budget.key,page:String(page)});
    setData(undefined);setError('');
    void fetch(base+'/collection-budget/rows?'+query,{signal:controller.signal,credentials:'same-origin'})
      .then(async res=>{
        const response=await res.json();
        if(!res.ok)throw new Error(typeof response.detail==='string'?response.detail:'无法读取预算行');
        if(!controller.signal.aborted)setData(response);
      }).catch(e=>{if(!controller.signal.aborted)setError(e.message);});
    return ()=>controller.abort();
  },[base,budget.dataset_id,budget.key,page]);
  return <details onToggle={e=>go(e.currentTarget.open?1:0)}>
    <DisclosureSummary>逐行核对预算指标和金额</DisclosureSummary>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p>正在读取…</p>}
    {data && <>
      <div className="wa-actions">
        <span>共 {data.total} 行 · 第 {page} / {Math.ceil(data.total/data.page_size)} 页</span>
        <BoardButton variant="secondary" disabled={page<=1} onClick={()=>go(page-1)}>上一页</BoardButton>
        <BoardButton variant="secondary" disabled={page*data.page_size>=data.total} onClick={()=>go(page+1)}>下一页</BoardButton>
      </div>
      <div className="wa-table"><table><thead><tr>{data.columns.map(col=><th key={col}>{col}</th>)}</tr></thead>
        <tbody>{data.rows.map(row=><tr key={row[0]}>{row.map((value,i)=><td key={i}>{value ?? '—'}</td>)}</tr>)}</tbody>
      </table></div>
    </>}
  </details>;
}

export function CollectionBudgetMapping({budget,base,manager,pending,save}:{
  budget:CollectionBudget; base:string; manager:boolean; pending:boolean;
  save:(spec:object,message:string)=>void;
}) {
  const [long,setLong]=useState(budget.kind==='long');
  const [regions,setRegions]=useState<Record<string,string>>({});
  const ref={key:budget.key,dataset_id:budget.dataset_id};
  if (!budget.kind) return null;
  const skipped=budget.skipped;
  return <details open={!skipped && !budget.confirmed}>
    <DisclosureSummary>收缴预算 · {budget.year} 年 · {skipped?'本年不编':
      budget.confirmed ? budget.reused?'已套用确认的映射':'已确认' : '待确认'}</DisclosureSummary>
    <div className="wa-stack">
      {budget.message && <p>{budget.message}</p>}
      {budget.sheet && <>
        <p>{budget.sheet} · 表头第 {budget.header} 行 · 第 {budget.first_row} 至 {budget.last_row} 行中计入 {budget.count} 行 · {budget.unit}</p>
        <p>{budget.metrics?.join('、')}。未标明阶段的指标只对照当期，历史欠费可在模板中另加“阶段”列，填写“历史欠费”。</p>
        <div className="wa-table"><table>
          <thead><tr><th>预算字段</th><th>Excel 列和原表头</th></tr></thead>
          <tbody>{Object.entries(budget.columns ?? {}).map(([field,name])=>
            <tr key={field}><td>{field}</td><td>{name}</td></tr>)}</tbody>
        </table></div>
        {budget.key && <MappedRows base={base} budget={budget}/>}
        {budget.columns?.['区域'] && <details>
          <DisclosureSummary>核对区域归属</DisclosureSummary>
          <p>根据同一工作簿的区域和城市公司列汇总。缺少归属时仅匹配与区域同名的城市公司。</p>
          <div className="wa-form">{budget.cities?.map(city=><label key={city}>{city}
            <NativeSelect disabled={!manager} value={regions[city] ?? budget.regions?.[city] ?? (budget.region_names?.includes(city)?city:'')}
              onChange={e=>setRegions({...regions,[city]:e.target.value})}>
              <option value="">未指定</option>{budget.region_names?.map(r=><option key={r}>{r}</option>)}
            </NativeSelect></label>)}</div>
          {Object.entries(budget.regions ?? {}).filter(([city])=>!budget.cities?.includes(city))
            .map(([city,region])=><p key={city}>{city} · {region}</p>)}
        </details>}
      </>}
      <div className="wa-actions">
        {manager && budget.kind!=='absent' && (!budget.confirmed || Object.keys(regions).length>0) && <BoardButton variant="primary" disabled={pending}
          onClick={()=>save({...ref,regions,action:'confirm'},'收缴预算对应关系已确认')}>确认映射</BoardButton>}
        <a className="wa-link" href={base+'/T4'}>下载模板</a>
        {manager && !skipped && <Button variant="link" disabled={pending}
          onClick={()=>save({...ref,action:'skip'},'本年度不再提醒')}>今年不编收缴预算</Button>}
      </div>
      {manager && <details>
        <DisclosureSummary>这张表里有，我来指定</DisclosureSummary>
        <form className="wa-stack" onSubmit={e=>{
          e.preventDefault();
          const values=new FormData(e.currentTarget);
          const mapping=Object.fromEntries([...values.entries()].filter(([k,v])=>!['header','sheet'].includes(k) && v));
          save({...ref,action:'map',sheet:values.get('sheet'),header:Number(values.get('header')),mapping},'请核对识别结果并确认映射');
        }}>
          <div className="wa-form">
            <label>工作表<NativeSelect name="sheet" required defaultValue={budget.sheet}>{budget.sheets?.map(s=><option key={s}>{s}</option>)}</NativeSelect></label>
            <label>表头行号<Input type="number" min={1} required name="header" defaultValue={budget.header ?? 1}/></label>
            <label>预算表布局<NativeSelect value={long?'long':'wide'} onChange={e=>setLong(e.target.value==='long')}>
              <option value="wide">指标分列（全年）</option><option value="long">指标分行（按月或全年）</option>
            </NativeSelect></label>
          </div>
          <p>填写 Excel 列号，如 A、B、AA。至少指定一级组织和一个指标，缺少的列留空。</p>
          <div className="wa-form">
            {['区域','城市公司','项目','业态','阶段',...(long?monthly:annual)].map(k=><label key={k}>{k}
              <Input name={k} placeholder="列号" pattern="[A-Za-z]{1,3}" defaultValue={budget.columns?.[k]?.split(' · ')[0] ?? ''}/>
            </label>)}
          </div>
          <BoardButton type="submit" variant="secondary" disabled={pending}>检查映射</BoardButton>
        </form>
      </details>}
    </div>
  </details>;
}
