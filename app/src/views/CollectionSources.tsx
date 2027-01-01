import { Input } from '@/components/ui/input.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { useEffect, useRef, useState } from 'react';
import { DisclosureSummary } from '../components/Disclosure.js';
import type { Ask } from '../web/api.js';
import { useGuidance } from '../web/guidance/contract.js';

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

const prompts:Record<string,[string,string,string]> = {
  advance:['collection','核对预收与到账','请按所选范围核对当月到账、预收形成与释放、以前账期回款、未匹配款和按账期已收。列出桥接公式和原行，说明哪些款项仍需银行对账。'],
  quality:['governance','核对收费质量','请核对所选收费检查的范围、异常金额、来源和对收缴结果的影响。区分已核对的范围和仍缺证据的项目。'],
  gap:['collection','解释收缴偏差','请按所选范围分开当期和清欠，核对对照口径与实际账单原行，拆分量差和率差。年度预算不摊月，缺项留空。经营原因需要哪些证据？'],
  resources:['cash','复核催收投入','仅用经理保存的预算、成本与预计回收率，按账龄档和阶段复核本金、投入及增量净回收，检查是否重复分配。请明确标注情景假设。'],
  migration:['aging','核对迁徙样本','请核对选中样本的账龄档、观察期数、期初与留存金额，指出历史覆盖缺口及影响。不要代填计提比例。'],
  stress:['cash','核对资金缺口时点','按经理保存的压力情景和现金预测，核对最早出现资金缺口的周末、金额和相对基准的变化。列出回款冲击和付款假设，缺预测时说明还需哪些资料。'],
};

export function CollectionAsk({ask,tool,run,index,part,label,close}:{
  ask?:Ask;tool:string;run:string;index?:number;part?:string;label?:string;close?:()=>void;
}) {
  if (!ask || !prompts[tool]) return null;
  const [scene,action,question]=prompts[tool];
  return <Button type="button" variant="link" className={index!==undefined?'whitespace-nowrap':undefined} title="带上所选来源，编辑问题后再发送" onClick={()=>{
    close?.();
    void ask(question,undefined,{context:{scene,refs:[{kind:'collection_toolkit',tool,runId:run,
      ...(index!==undefined?{index}:{}),...(part?{part}:{})}]}});
  }}>{label ?? action}</Button>;
}

export function CollectionSources({source,path,tool,close,ask,guideId}:{
  source:SourceSelection;path:string;tool:string;close?:()=>void;ask?:Ask;guideId?:string;
}) {
  const reject=useGuidance()?.reject;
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
    setError('');
    // Keep the verified rows mounted while paging within the same guided scope.
    if (!guideId) setData(undefined);
    void fetch(path+'/drill?'+query,{credentials:'same-origin',signal:controller.signal})
      .then(async res=>{
        const result=await res.json();
        if(!res.ok) throw new Error(typeof result.detail==='string'?result.detail:'无法读取明细');
        if(guideId && (!result?.total || !result.rows?.length))
          throw new Error('所选分项没有计入的实际账单。请回到「收缴偏差」核对项目和阶段。');
        if(!controller.signal.aborted) setData(result);
      }).catch(e=>{
        if(!controller.signal.aborted) {
          setData(undefined);
          setError(e instanceof Error?e.message:'无法读取明细，请重新选择。');
        }
      });
    return ()=>controller.abort();
  },[path,source.run,source.index,source.part,page,guideId]);
  useEffect(()=>{
    if (guideId && error) reject?.(guideId,error);
  },[guideId,error,reject]);
  const columns=['file','line',...fields[tool]];
  const pages=data?Math.max(1,Math.ceil(data.total/data.page_size)):1;
  const content=<>
    <div className="wa-split">
      <h2>{source.title}</h2>
      <div className="wa-actions">
        {data && <CollectionAsk ask={ask} tool={tool} {...source} close={close} label="核对这一分项"/>}
        {close && <BoardButton variant="secondary" onClick={close}>关闭</BoardButton>}
      </div>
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
        <div className="wa-table" data-guide-target={guideId} aria-busy={data.page!==page} style={{maxHeight:'60vh',marginTop:12}}><table>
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
  </>;
  // Keep the guide controls reachable while reviewing a bill. Manual drill-downs stay modal.
  if (guideId) return <section aria-label={source.title}>{content}</section>;
  return <dialog className="wa-card" ref={dialog} aria-label={source.title} onClose={close}
    style={{width:'min(96vw, 1250px)',maxHeight:'90vh',margin:'auto',color:'inherit'}}>{content}</dialog>;
}
