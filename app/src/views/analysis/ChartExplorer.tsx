import { NativeSelect } from '@/components/ui/native-select.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { useState } from 'react';
import { RankBars } from '../../components/charts/RankBars.js';
import { DisclosureSummary } from '../../components/Disclosure.js';
import { request, useAction, type Workspace } from '../../web/api.js';

type Point = {category:string;amount:string|number};
const reductions = {sum:'求和',count:'计数',max:'最大值',min:'最小值',avg:'平均值'};
export function ChartExplorer({w}:{w:Workspace}) {
  const [dataset,select]=useState('');
  const [measure,setMeasure]=useState('');
  const [dimension,setDimension]=useState('');
  const [aggregate,setAggregate]=useState('sum');
  const [preview,setPreview]=useState<{key:string;rows:Point[]}>();
  const {pending,perform,error,notice}=useAction();
  const tables = w.state?.datasets.filter(d=>d.kind==='table' && d.schema?.length) ?? [];
  const table=tables.find(t=>t.id===dataset) ?? tables[0];
  const body={dataset:table?.id,measure,dimension,aggregate,theme:w.page.section==='ops'?'operations':'finance'};
  const key=JSON.stringify(body);
  const rows=preview?.key===key?preview.rows:undefined;
  const endpoint='/api/tasks/'+encodeURIComponent(w.task!.id)+'/charts/';
  const draw = () => void perform(async()=>{
    const result=await request<{rows:Point[]}>(endpoint+'preview',w.session,body);
    setPreview({key,rows:result.rows});
  });
  const pin = () => void perform(async()=>{
    await request(endpoint+'pin',w.session,body);
    w.refresh();
  },'分析版本和运行已保存，卡片已钉到看板，等待认可。');
  const field = (label:string,value:string,change:(s:string)=>void) => <label onDragOver={e=>e.preventDefault()} onDrop={e=>{
    e.preventDefault();
    const name=e.dataTransfer.getData('text/plain');
    if(table?.schema?.some(c=>c.name===name))change(name);
  }}>{label}<NativeSelect value={value} onChange={e=>change(e.target.value)}><option value="">选择或拖入字段</option>
    {table?.schema?.map(c=><option key={c.name} value={c.name}>{c.name}</option>)}</NativeSelect></label>;
  const points = rows?.filter(r=>r.category!=null && r.amount!=null && Number.isFinite(Number(r.amount))) ?? [];
  return <details className="wa-card"><DisclosureSummary>自助作图</DisclosureSummary>
    {!table ? <p>请先导入表格，或确认工作簿的表结构。</p> : <div className="wa-stack">
      <p>拖动字段或使用下拉列表。预览只读取所选资料，按数值降序展示前 50 项。</p>
      <div className="wa-actions">{table.schema?.map(c=><BoardButton variant="secondary" type="button" key={c.name} draggable
        onDragStart={e=>e.dataTransfer.setData('text/plain',c.name)} onClick={()=>dimension?setMeasure(c.name):setDimension(c.name)}>{c.name}</BoardButton>)}</div>
      <div className="wa-form">
        <label>资料<NativeSelect value={table.id} onChange={e=>{select(e.target.value);setDimension('');setMeasure('');}}>
          {tables.map(t=><option key={t.id} value={t.id}>{t.display_name ?? t.name}</option>)}</NativeSelect></label>
        {field('分组字段',dimension,setDimension)}{field('数值字段',measure,setMeasure)}
        <label>汇总方式<NativeSelect value={aggregate} onChange={e=>setAggregate(e.target.value)}>
          {Object.entries(reductions).map(([k,label])=><option key={k} value={k}>{label}</option>)}</NativeSelect></label>
      </div>
      <div className="wa-actions">
        <BoardButton variant="secondary" disabled={pending || !measure || !dimension} onClick={draw}>预览图表</BoardButton>
        <BoardButton variant="primary" disabled={pending || points.length<2 || w.session.user.role!=='manager'} onClick={pin}>钉到看板</BoardButton>
        {w.session.user.role!=='manager' ? <span>需要财务经理钉到看板</span> : rows && points.length<2 && <span>至少需要两组有效数值</span>}
      </div>
      {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice} <Button variant="link" onClick={()=>w.go('reports')}>查看看板</Button></p>}
      {points.length>0 && <RankBars title={measure+' · 按'+dimension+'分组'} items={points.map(r=>({label:String(r.category),value:Number(r.amount),text:String(r.amount)}))} keepOrder/>}
    </div>}
  </details>;
}
