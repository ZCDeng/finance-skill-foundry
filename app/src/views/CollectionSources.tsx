import { Input } from '@/components/ui/input.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { useEffect, useRef, useState } from 'react';
import { DisclosureSummary } from '../components/Disclosure.js';

export type SourceSelection = { index:number; part:string; title:string; run:string };
type Page = {
  rows: (Record<string,unknown> & {original: (string|null)[]})[];
  columns: string[]; total:number; page:number; page_size:number;
};

const labels:Record<string,string> = {
  file:'源文件',line:'行号',bill_id:'应收单号',property_id:'房产编号',project:'项目',city:'城市公司',
  period:'账期',kind:'业态',fee_item:'收费项目',status:'状态',net:'原行净额',amount:'剔除金额',
  exclusion:'剔除原因',adjustment_lines:'调整清单行号',receipt_id:'收款单号',date:'收款日期',
  refund:'调整退款',nature:'款项性质',method:'方式',cash:'计入现金',due:'实际应收',paid:'实际已收',
};
const fields:Record<string,string[]> = {
  quality:['exclusion','amount','bill_id','project','property_id','period','fee_item','net','adjustment_lines'],
  advance:['cash','receipt_id','date','bill_id','period','city','project','kind','amount','refund','nature','method'],
  gap:['due','paid','bill_id','period','city','project','kind','property_id','fee_item','status','net'],
};

export function CollectionSources({source,path,tool,close}:{
  source:SourceSelection;path:string;tool:string;close:()=>void;
}) {
  const dialog=useRef<HTMLDialogElement>(null);
  const [page,go]=useState(1);
  const [data,setData]=useState<Page>();
  const [error,setError]=useState('');
  useEffect(()=>{
    const el=dialog.current;
    if (el && !el.open) el.showModal();
  },[]);
  useEffect(()=>{
    const controller=new AbortController();
    const query=new URLSearchParams({run_id:source.run,index:String(source.index),part:source.part,page:String(page)});
    setError('');setData(undefined);
    void fetch(path+'/drill?'+query,{credentials:'same-origin',signal:controller.signal})
      .then(async res=>{
        const result=await res.json();
        if(!res.ok) throw new Error(typeof result.detail==='string'?result.detail:'无法读取明细');
        if(!controller.signal.aborted) setData(result);
      }).catch(e=>{if(!controller.signal.aborted) setError(e.message);});
    return ()=>controller.abort();
  },[path,source,page]);
  const columns=['file','line',...fields[tool]];
  const pages=data?Math.max(1,Math.ceil(data.total/data.page_size)):1;
  return <dialog className="wa-card" ref={dialog} aria-label={source.title} onClose={close}
    style={{width:'min(96vw, 1250px)',maxHeight:'90vh',margin:'auto',color:'inherit'}}>
    <div className="wa-split">
      <h2>{source.title}</h2>
      <BoardButton variant="secondary" onClick={close}>关闭</BoardButton>
    </div>
    {tool==='gap' && <p>实际应收和已收仅在同一账单的第一条有效原始行显示。红冲行单列，预算不分摊到账单。</p>}
    {error && <p role="alert">{error}</p>}
    {!error && !data && <p role="status">正在读取来源行…</p>}
    {data && <>
      <div className="wa-actions">
        <span role="status">共 {data.total} 行 · 第 {data.page} / {pages} 页</span>
        <BoardButton variant="secondary" disabled={page<=1} onClick={()=>go(1)}>首页</BoardButton>
        <BoardButton variant="secondary" disabled={page<=1} onClick={()=>go(page-1)}>上一页</BoardButton>
        <BoardButton variant="secondary" disabled={page>=pages} onClick={()=>go(page+1)}>下一页</BoardButton>
        <BoardButton variant="secondary" disabled={page>=pages} onClick={()=>go(pages)}>末页</BoardButton>
        {pages>2 && <form onSubmit={e=>{e.preventDefault();go(Number(new FormData(e.currentTarget).get('page')));}}>
          <Input type="number" required aria-label="页码" name="page" min={1} max={pages} defaultValue={page} style={{width:'6em'}}/>
          <Button type="submit" variant="link">跳转</Button>
        </form>}
      </div>
      {data.total===0 ? <p>此项没有计入记录。</p> :
        <div className="wa-table" style={{maxHeight:'60vh',marginTop:12}}><table>
          <thead><tr><th>来源</th>{columns.map(k=><th key={k}>
            {k==='amount' && tool==='advance' ? '收款金额' : k==='net' && tool==='quality' ? '账单净额' : labels[k]}
          </th>)}</tr></thead>
          <tbody>{data.rows.map(row=><tr key={String(row.file)+'/'+row.line}>
            <td><details><DisclosureSummary>原始行</DisclosureSummary>
              {data.columns.map((name,i)=><div key={i}>{name}　{row.original[i] ?? '—'}</div>)}
            </details></td>
            {columns.map(k=><td key={k}>{Array.isArray(row[k])?row[k].join('、'):String(row[k] ?? '—')}</td>)}
          </tr>)}</tbody>
        </table></div>}
    </>}
  </dialog>;
}
