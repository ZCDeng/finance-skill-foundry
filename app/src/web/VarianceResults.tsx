import { useEffect, useMemo, useState } from 'react';
import { Button } from '@/components/ui/button.js';
import { DisclosureSummary } from '@/components/Disclosure.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import type { Answer, FinanceDrilldown } from '../bridge.js';
import { message, unwrap, type Workspace } from './api.js';
import { RunAsk } from './BusinessAsk.js';
import { useGuidance } from './guidance/contract.js';
import { currentVariances, measureName, noVariance, varianceEvidence, varianceProblem, varianceStepRow,
  type VarianceRow } from './guidance/variance.js';

type Selection = {w:Workspace; item:VarianceRow; column:string};
const keyFor = (r:VarianceRow)=>r.run.id+':'+r.index+':'+r.run.output_hash;

function Evidence({w,item,column,guideId}:Selection & {guideId?:string}) {
  const {run,index}=item;
  const [data,setData]=useState<FinanceDrilldown>();
  const [pending,setPending]=useState(false);
  const [problem,setProblem]=useState('');
  const refs=varianceEvidence(item,column);
  if (!refs.length) return <p>此项没有已记录的来源行，请核对两侧资料和缺项。</p>;
  const first=refs[0];
  const dataset=w.state?.datasets.find(d=>d.id===first.dataset_id);
  const sides=column==='actual'||column==='baseline' ? [column] : ['actual','baseline'];
  async function read(offset:number) {
    if (pending || !w.api.financeCall || !w.task) return;
    setPending(true);
    setProblem('');
    try {
      const response=unwrap(await w.api.financeCall(w.task.id,'drilldown-fact',{
        run_id:run.id,row:index,column,offset,limit:20,
      }) as Answer<FinanceDrilldown>);
      if (response.run_id!==run.id || response.row!==index || response.column!==column || response.offset!==offset)
        throw new Error('返回的来源与所选差异行不符，请刷新后重试。');
      setData(response);
    } catch (error) { setProblem(message(error)); }
    finally { setPending(false); }
  }
  return <section className="wa-stack" aria-label="差异来源" data-guide-target={guideId}>
    <p>{measureName(column)} · {refs.length} 条来源引用。首条为 {dataset?.display_name || dataset?.name || first.dataset_id}，
      {first.source_locator?.excel_range || `数据第 ${first.row_index} 行`}。</p>
    <div className="wa-actions">
      {sides.map(side=>{
        const link=varianceEvidence(item,side).find(r=>r.source_locator)?.source_locator;
        if (!link?.preview_available || !['xlsx','csv','json'].includes(link.kind ?? '')) return null;
        return <Button type="button" variant="link" key={side} onClick={()=>w.openSource({run_id:run.id,row:index,column:side})}>
          查看{measureName(side)}{link.excel_range?'原格 '+link.excel_range:'首条来源'}</Button>;
      })}
      {w.api.financeCall && <Button type="button" variant="outline" disabled={pending} onClick={()=>void read(0)}>查看来源行</Button>}
    </div>
    {problem && <p role="alert">{problem}</p>}
    {data && <>
      <p>{data.message} 共 {data.total} 行。</p>
      {data.rows.map((ref,i)=><details key={data.offset+i}>
        <DisclosureSummary>来源 {data.offset+i+1} · 数据第 {String(ref.source.row_index)} 行</DisclosureSummary>
        <div className="wa-table"><table><tbody>{Object.entries(ref.data).map(([key,value])=>
          <tr key={key}><th>{key}</th><td>{String(value ?? '—')}</td></tr>)}</tbody></table></div>
      </details>)}
      <div className="wa-actions">
        {data.offset>0 && <Button variant="link" disabled={pending} onClick={()=>void read(data.offset-20)}>上一页来源</Button>}
        {data.has_more && <Button variant="link" disabled={pending} onClick={()=>void read(data.offset+20)}>下一页来源</Button>}
      </div>
    </>}
  </section>;
}

export function VarianceResults({w}:{w:Workspace}) {
  const {step:current,reject}=useGuidance() ?? {};
  const step=current?.page==='fin/variance' && (current.kind==='variance'||current.kind==='source') ? current : undefined;
  const [selection,select]=useState({key:'',column:'',sources:false});
  const rows=useMemo(()=>currentVariances(w),[w.state,w.period,w.periods,w.task,w.session,w.basis,w.readOnly,w.mobile]);
  const target=step && varianceStepRow(rows,step,w.period?.id);
  const blocked=varianceProblem(w);
  useEffect(()=>{
    if (!step || (!blocked && !w.state)) return;
    if (blocked || !target) {
      reject?.(step.id,blocked || '差异结果、期间或来源已变化，请重新查找本期差异。');
      return;
    }
    select({key:keyFor(target),column:step.params.column,sources:step.kind==='source'});
  },[step,target,blocked,w.state,reject]);
  if (blocked) return null;
  if (!w.state) return <p role="status">正在读取本期预实差异…</p>;
  if (!rows.length) return <p className="wa-card">{noVariance}</p>;
  const item=rows.find(r=>keyFor(r)===selection.key);
  const {column,sources}=selection;
  const guideId=target && item===target && column===step?.params.column ? step.id : undefined;
  return <section className="wa-card wa-stack" aria-label="预实差异核对">
    <h2>核对预实差异</h2>
    <div className="wa-form">
      <label>差异行<NativeSelect value={item?selection.key:''} onChange={e=>{
        const next=rows.find(r=>keyFor(r)===e.target.value);
        select({key:e.target.value,column:next?.column ?? '',sources:false});
      }}>
        <option value="">按项目或科目选择差异行</option>
        {rows.map(r=><option key={keyFor(r)} value={keyFor(r)}>{r.label}</option>)}
      </NativeSelect></label>
      {item && <label>核对金额<NativeSelect value={column} onChange={e=>select({...selection,column:e.target.value,sources:false})}>
        {item.measures.map(key=>
          <option key={key} value={key}>{measureName(key)} · {String(item.row[key])}</option>)}
      </NativeSelect></label>}
    </div>
    {item && <>
      <div className="wa-table"><table aria-label="所选预实差异"><thead><tr><th>项目与科目</th><th>实际</th><th>预算</th><th>金额变化</th><th>利润影响</th></tr></thead>
        <tbody><tr data-guide-target={step?.kind==='variance'?guideId:undefined}>
          <th>{item.label}</th>
          <td>{String(item.row.actual ?? '—')}</td><td>{String(item.row.baseline ?? '—')}</td>
          <td>{String(item.row.amount_change ?? item.row.variance ?? item.row.difference ?? item.row.delta ?? item.row.total_variance ?? '—')}</td>
          <td>{String(item.row.profit_impact ?? item.row.contribution ?? '—')}</td>
        </tr></tbody></table></div>
      {item.row.comparison_status && item.row.comparison_status!=='complete' ?
        <p>对照存在缺项{item.row.comparison_status==='assumed_zero'?'，计算采用了补零假设':''}，请先核对两侧口径。</p> : null}
      <div className="wa-actions">
        <Button type="button" variant="outline" aria-expanded={sources} onClick={()=>select({...selection,sources:!sources})}>
          {sources?'收起来源':'查看来源'}</Button>
        <RunAsk w={w} run={item.run} row={item.index} column={column} topic="variance">准备核对草稿</RunAsk>
      </div>
      {sources && <Evidence key={selection.key+':'+column} {...{w,item,column}} guideId={step?.kind==='source'?guideId:undefined}/>}
    </>}
  </section>;
}
