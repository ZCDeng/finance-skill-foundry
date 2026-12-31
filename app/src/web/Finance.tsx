import { NativeSelect } from '@/components/ui/native-select.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { DisclosureSummary } from '../components/Disclosure.js';
import { useState } from 'react';
import type { AnalysisRun } from '../bridge.js';
import { periodPath, request, unwrap, useAction, type Basis, type BasisItem, type Source, type Workspace } from './api.js';
import { kindOf, matchesPage, succeeded, themeOf, topVariances } from './analysis.js';
import { canEdit } from './menu.js';
import { canAskBusiness, RunAsk } from './BusinessAsk.js';

export function WaitForBasis({w}:{w:Workspace}) {
  const manager = w.session.user.role === 'manager';
  const {basis,go} = w;
  return <section className="wa-card wa-stack">
    <h2>等待财务基数</h2>
    <p>本期财务基数尚未确认，经营分析暂不能运行。</p>
    {w.basisError && <p role="alert">{w.basisError} <Button variant="link" onClick={w.refresh}>重新读取</Button></p>}
    {basis && <><p>提议人　{basis.proposed_by || '尚未提议'}　　待确认　{basis.manager || '财务经理'}</p>
      <p>待确认项　{basis.pending.slice(0,6).map(k => basis.fields[k] ?? k).join('、') || '请检查财务基数版本'}</p>
      {basis.pending.length > 6 && <details><DisclosureSummary>查看全部 {basis.pending.length} 项</DisclosureSummary>
        <ul className="wa-form">{basis.pending.map(k=><li key={k}>{basis.fields[k] ?? k}</li>)}</ul></details>}</>}
    <div className="wa-actions">{canEdit(w.session.user.role) && <BoardButton variant="primary" onClick={() => go('fin/basis')}>{manager ? '去确认' : '去提议'}</BoardButton>}
      {w.periods.windows.filter(p => p.id !== w.period?.id).map(p =>
        <BoardButton variant="secondary" key={p.id} onClick={() => go(w.page?.section==='ops'?w.page.id:'ops',{period:p.period,version:String(p.version)})}>查看 {p.period} · v{p.version}</BoardButton>)}</div>
  </section>;
}

type Item = BasisItem & {unit?:string};
type BasisVersion = Basis & {entities?:Record<string,Record<string,Item>>};
type Stamped = AnalysisRun & {finance_basis_id?:string;basis_outdated?:boolean};

// Keep exact decimal scale even when the integer part exceeds Number.MAX_SAFE_INTEGER.
export function difference(from?:string,to?:string) {
  const parts = [from,to].map(value=>/^([+-]?)(\d+)(?:\.(\d+))?(?:e([+-]?\d+))?$/i.exec(value ?? ''));
  if (!parts[0] || !parts[1]) return;
  const parse = (m:RegExpExecArray) => ({n:BigInt((m[1]||'')+m[2]+(m[3]||'')),scale:(m[3]?.length??0)-Number(m[4]||0)});
  const a=parse(parts[0]),b=parse(parts[1]);
  if ([a,b].some(v=>Math.abs(v.scale)>1000)) return;
  const scale=Math.max(0,a.scale,b.scale);
  const delta=b.n*10n**BigInt(scale-b.scale)-a.n*10n**BigInt(scale-a.scale);
  if (delta===0n) return '0';
  const digits=(delta<0n?-delta:delta).toString().padStart(scale+1,'0');
  return (delta>0n?'+':'-')+(scale ? digits.slice(0,-scale)+'.'+digits.slice(-scale) : digits);
}

function BasisValue({w,item}:{w:Workspace;item?:Item}) {
  return item ? <><Button variant="link" onClick={()=>w.openSource({run_id:item.run_id,row:item.row,column:item.column})}>
    {item.value}</Button> {item.unit}</> : <>—</>;
}

function Changes({w,before,after}:{w:Workspace;before:BasisVersion;after:BasisVersion}) {
  const entities = new Set(['',...Object.keys(before.entities??{}),...Object.keys(after.entities??{})]);
  const rows = [...entities].flatMap(entity=>{
    const a:Record<string,Item> = entity ? before.entities?.[entity]??{} : before.items;
    const b:Record<string,Item> = entity ? after.entities?.[entity]??{} : after.items;
    return [...new Set([...Object.keys(a),...Object.keys(b)])].flatMap(key=>{
      const old=a[key],next=b[key];
      const delta=old?.unit!==next?.unit ? undefined : difference(old?.value,next?.value);
      const unchanged=delta==='0' && old?.run_id===next?.run_id && old?.row===next?.row && old?.column===next?.column;
      return unchanged?[]:[{entity,key,old,next,delta}];
    });
  });
  if (!rows.length) return <p>基数版本已更新，项目数值和来源未变。</p>;
  return <div className="wa-table"><table aria-label="财务基数变化"><thead><tr>
    <th>项目</th><th>原值</th><th>{after.status==='proposed'?'提议值':'生效值'}</th><th>差额</th></tr></thead>
    <tbody>{rows.map(({entity,key,old,next,delta})=><tr key={entity+':'+key}>
      <th>{entity && entity+' · '}{after.fields?.[key]??key}</th>
      <td><BasisValue w={w} item={old}/></td><td><BasisValue w={w} item={next}/></td>
      <td>{!old?'新增':!next?'移除':delta==='0'?'来源变化':delta??'口径不同，未比较'}</td>
    </tr>)}</tbody></table></div>;
}

export function BasisChanges({w,run,onRun}:{w:Workspace;run?:Stamped;onRun?:(r:AnalysisRun)=>void}) {
  const {pending,perform,error,notice}=useAction();
  const current=w.basis;
  if (!current || !run || current.status!=='confirmed' || !(run.basis_outdated || (run.finance_basis_id && current.id!==run.finance_basis_id))) return null;
  const old=current.history?.find(b=>b.id===run.finance_basis_id);
  return <section className="wa-card wa-stack">
    <h2>基于旧财务基数</h2>
    <p>运行 {run.id} · {run.finance_basis_id || '原版本'} → {current.id}</p>
    {old ? <Changes w={w} before={old} after={current}/> : <p>原版本明细不可用，无法比较差额。</p>}
    {!w.readOnly && canEdit(w.session.user.role) && <div className="wa-actions">
      <BoardButton variant="secondary" disabled={pending} onClick={()=>void perform(async()=>{
        const next:Stamped=unwrap(await w.api.analysisRun!(w.task!.id,run.analysis_id));
        if (!succeeded(next)) throw new Error(next.error || '重算未完成。');
        w.refresh();
        if (next.finance_basis_id!==current.id) throw new Error('本次运行的财务基数与页面版本不一致，请刷新后核对。');
        onRun?.(next);
      },'已按新财务基数重算。')}>按新财务基数重算</BoardButton>
    </div>}
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
  </section>;
}

export function FinanceBasis({w}:{w:Workspace}) {
  const {state,basis,session,period} = w;
  const {perform,error,notice,pending} = useAction();
  const [selected,setSelected] = useState<Record<string,Source>>({});
  const [field,setField] = useState('');
  const runs = state?.runs.filter(r => succeeded(r) && !r.result?.truncated && themeOf(state.analyses.find(a=>a.id===r.analysis_id),r)==='finance') ?? [];
  const [runId,setRunId] = useState('');
  const [row,setRow] = useState(0);
  const [column,setColumn] = useState('');
  const run = runs.find(r=>r.id===runId) ?? runs.at(-1);
  const [result,setResult] = useState<{at?:Basis;value:Basis}>();
  const saved = result && result.at===basis ? result.value : undefined;
  const active = saved?.status==='confirmed' ? saved : basis;
  const display = saved ?? basis?.proposal ?? basis;
  if (!display || !period) return <p role="status">{w.basisError || '正在读取财务基数…'}</p>;
  const proposed = display.status === 'proposed';
  const step = { unconfirmed:'尚未提议',reconfirm:'需要重新确认',confirmed:'已确认',proposed:'待经理确认' };
  const submit = (action:string,body:unknown) => void perform(async () => {
    const next = await request<Basis>(periodPath(period,'basis/'+action),session,body);
    setResult({at:basis,value:next});setSelected({});w.refresh();
  },action === 'confirm' ? '财务基数已确认。' : '已提交提议，等待财务经理确认。');
  const sourceRow=run?.result?.rows[row];
  const actual=sourceRow && !sourceRow.estimate && !/budget|forecast|stress|sensitivity|预算|预测/i.test(String(sourceRow.scenario));
  const values = Object.entries(actual?sourceRow:{}).filter(([,value]) => /^[-+]?\d+(\.\d+)?$/.test(String(value)));
  const manager = session.user.role === 'manager';
  const sourcesOf=(items:Record<string,BasisItem>)=>Object.fromEntries(Object.entries(items).map(([k,{run_id,row,column}])=>[k,{run_id,row,column}]));
  const sources=sourcesOf(display.items);
  const entities=Object.fromEntries(Object.entries((display as BasisVersion).entities??{}).map(([name,items])=>[name,sourcesOf(items)]));
  return <div className="wa-stack">
    <section className="wa-card">
      <div className="wa-split"><h2>财务基数 · {step[display.status]}</h2>
        <span>提议人　{display.proposed_by ?? '—'}　 确认人　{display.confirmed_by ?? '—'}</span></div>
      {active?.status==='confirmed' && proposed ? <>
        <p>经营分析继续使用已确认基数 {active.id}，确认人 {active.confirmed_by}。以下提议尚未生效。</p>
        <Changes w={w} before={active} after={display}/>
      </> : <p>只引用本期成功运行的实际数。确认后，经营分析才能使用这些数字。</p>}
      {!w.readOnly && <>
        <div className="wa-actions">
          <BoardButton variant="secondary" disabled={pending} onClick={() => submit('propose',{auto:true})}>从财务运行自动提议</BoardButton>
          <BoardButton variant="primary" disabled={!manager || !proposed || pending} onClick={() => submit('confirm',{id:display.id})}>确认本期财务基数</BoardButton>
          {!manager && <span>需要财务经理确认</span>}
        </div>
        <details><DisclosureSummary>逐项选择运行、行和列</DisclosureSummary>
          <div className="wa-form">
            <label>财务基数项<NativeSelect value={field} onChange={e=>setField(e.target.value)}><option value="">选择项目</option>{Object.entries(display.fields).map(([k,v])=><option key={k} value={k}>{v}</option>)}</NativeSelect></label>
            <label>来源运行<NativeSelect value={run?.id ?? ''} onChange={e=>{setRunId(e.target.value);setRow(0);setColumn('');}}>{runs.map(r=><option key={r.id} value={r.id}>{state?.analyses.find(a=>a.id===r.analysis_id)?.question} · {r.id}</option>)}</NativeSelect></label>
            <label>行<NativeSelect value={row} onChange={e=>{setRow(Number(e.target.value));setColumn('');}}>{run?.result?.rows.map((r,i)=><option key={i} value={i}>{[i+1,r.organization??r.entity,r.period,scenarioNames[String(r.scenario)]??r.scenario,r.metric_label??r.metric_key??r.metric??r.name].filter(Boolean).join(' · ')}</option>)}</NativeSelect></label>
            <label>列与数值<NativeSelect value={column} onChange={e=>setColumn(e.target.value)}><option value="">选择数值列</option>{values.map(([key,value])=><option key={key} value={key}>{key} · {String(value)}</option>)}</NativeSelect></label>
          </div>
          <div className="wa-actions"><BoardButton variant="secondary" disabled={!run || !field || !column} onClick={() => setSelected({...selected,[field]:{run_id:run!.id,row,column}})}>加入清单</BoardButton>
            <BoardButton variant="primary" disabled={!Object.keys(selected).length || pending} onClick={() => submit('propose',{items:{...sources,...selected},entities})}>提交清单（{Object.keys(selected).length} 项变更）</BoardButton></div>
          {Object.keys(selected).map(k=><Button key={k} variant="link" onClick={()=>{const next={...selected};delete next[k];setSelected(next);}}>{display.fields[k]} ×</Button>)}
        </details>
      </>}
      {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    </section>
    <div className="wa-table"><table><thead><tr><th>项目</th><th>{proposed?'待审数值':'数值'}</th><th>来源运行 · 行 · 列</th><th>引用此项的经营分析</th></tr></thead>
      <tbody>{Object.entries(display.fields).map(([key,label]) => {
        const item = display.items[key];
        const refs = state?.runs.filter((r:Stamped)=>r.finance_basis_id===display.id && succeeded(r) &&
          r.result?.rows.some(row=>(row.source_rows as {finance_basis?:{basis:string}}[]|undefined)?.some(ref=>ref.finance_basis?.basis===key)))
          .map(r=>state.analyses.find(a=>a.id===r.analysis_id)?.question+' · '+r.id);
        return <tr key={key}><th>{label}</th><td>{item ? <Button variant="link" onClick={() => w.openSource({run_id:item.run_id,row:item.row,column:item.column})}>{item.value}</Button> : '—'}</td>
          <td>{item ? [item.run_id,item.row+1,item.column].join(' · ') : '待提议'}</td><td>{(item?.references ?? display.references?.[key] ?? refs)?.join('、') || '—'}</td></tr>;
      })}</tbody></table></div>
    {!!basis?.history?.length && <details className="wa-card"><DisclosureSummary>已确认版本（{basis.history.length}）</DisclosureSummary>
      {basis.history.map(version=><details key={version.id}><DisclosureSummary>{version.id} · 提议人 {version.proposed_by} · 确认人 {version.confirmed_by}</DisclosureSummary>
        {Object.entries(version.items).map(([key,item])=><p key={key}>{basis.fields[key]??key}　<BasisValue w={w} item={item}/></p>)}</details>)}
    </details>}
  </div>;
}

const labels: Record<string,string> = {revenue:'营业收入',cost:'营业成本',expense:'期间费用',profit:'利润',gross_profit:'毛利',gross_margin:'毛利率'};
const scenarioNames: Record<string,string> = {actual:'实际',budget:'预算'};
type Row = Record<string,unknown>;

function scopeLabel(row:Row) {
  return [row.ledger,row.organization ?? row.entity,row.period,row.product,row.currency,row.unit].filter(Boolean).join(' · ');
}

export function SourceValue({w,run,index,row,column,display}:{w:Workspace;run:string;index:number;row:Row;column:string;display?:unknown}) {
  if (row[column] == null || row[column] === '') return <>—</>;
  return <Button variant="link" data-run={run} data-column={column} title={`查看出处 · 第 ${index+1} 行 · ${column}`}
    onClick={()=>w.openSource({run_id:run,row:index,column})}>{String(display??row[column])}</Button>;
}

export function FinanceOverview({w}:{w:Workspace}) {
  const {state,go} = w;
  const pnl = state?.runs.filter(succeeded).filter(r=>state.analyses.some(a=>a.id===r.analysis_id && matchesPage('fin/pnl',a,r))).at(-1);
  const rows = topVariances(state,w.period?.currency);
  const accounts = ['revenue','cost','expense','profit'];
  const ask = canAskBusiness(w);
  return <div className="wa-stack">
    <section className="wa-card"><div className="wa-split"><h2>管理利润表摘要</h2><Button variant="link" onClick={()=>go('fin/pnl')}>管理利润表 →</Button></div>
      {!pnl?.result?.rows.length ? <p>本期还没有管理利润表运行。</p> :
        <div className="wa-table"><table aria-label="管理利润表摘要"><thead><tr><th>范围</th><th>情景</th>
          {accounts.map(key=><th key={key}>{labels[key]}</th>)}{ask && <th>核对</th>}</tr></thead>
          <tbody>{pnl.result.rows.slice(0,6).map((row,index)=><tr key={index}>
            <th>{scopeLabel(row)}</th><td>{scenarioNames[String(row.scenario)] ?? String(row.scenario ?? '—')}</td>
            {accounts.map(column=><td key={column}><SourceValue w={w} run={pnl.id} {...{row,index,column}}/></td>)}
            {ask && <td><RunAsk w={w} run={pnl} topic="variance" row={index} column={row.profit!=null?'profit':undefined}>核对利润</RunAsk></td>}</tr>)}</tbody>
        </table>{pnl.result.rows.length>6 && <p>摘要显示前 6 行，完整 {pnl.result.rows.length} 行见管理利润表。</p>}</div>}
    </section>
    <section className="wa-card">
      <div className="wa-split"><h2>金额最大的五项预实差异</h2><Button variant="link" onClick={()=>go('fin/variance')}>预实差异 →</Button></div>
      {rows.length ? <div className="wa-table"><table aria-label="金额最大的五项预实差异"><thead><tr><th>项目与范围</th><th>金额变化</th><th>利润影响</th><th>价格影响</th><th>数量影响</th><th>结构影响</th><th>交互项</th>{ask && <th>解释</th>}</tr></thead>
        <tbody>{rows.map(({run,index,column,row})=>{
          const metric=String(row.metric_label ?? row.metric ?? row.name ?? row.metric_key ?? '');
          const impact = column==='profit_impact' || column==='contribution';
          const columns = [impact?'amount_change':column,impact?column:'profit_impact','price_contribution',
            row.volume_contribution==null?'quantity_contribution':'volume_contribution','mix_contribution','interaction'];
          return <tr key={run.id+':'+index}><th>{labels[metric] ?? (metric || (row.volume_contribution!=null?'价量与结构':'价量差异'))} {scopeLabel(row)}</th>
            {columns.map(key=><td key={key}><SourceValue w={w} run={run.id} row={row} index={index} column={key}/></td>)}
            {ask && <td><RunAsk w={w} run={run} row={index} column={column} topic="variance">为什么</RunAsk></td>}</tr>;
        })}</tbody></table></div> : <p>尚无已完成的预实差异运行。</p>}
    </section>
  </div>;
}

export function Scale({w}: {w:Workspace}) {
  const run = w.state?.runs.filter(succeeded).filter(r=>kindOf(w.state?.analyses.find(a=>a.id===r.analysis_id),r)==='collection_health').at(-1);
  const rows = run?.result?.rows.flatMap((row,index)=>/面积|续约|人均|area|renew|per_(capita|person|head|employee)/i.test(String(row.metric_key)+' '+String(row.metric_label)) ? [{row,index}] : []);
  if (!run || !rows?.length) return <section className="wa-card">回款健康运行里还没有面积、续约或人均指标。 <Button variant="link" onClick={()=>w.go('ops/health')}>查看回款健康</Button></section>;
  const ask = canAskBusiness(w,run);
  return <div className="wa-table"><table><thead><tr><th>城市公司</th><th>指标</th><th>数值</th><th>口径</th>{ask && <th>核对</th>}</tr></thead>
    <tbody>{rows.map(({row,index})=><tr key={index}><td>{String(row.entity ?? '')}</td><th>{String(row.metric_label ?? row.metric_key)}</th>
      <td><Button variant="link" onClick={()=>w.openSource({run_id:run.id,row:index,column:'value'})}>{String(row.display_value ?? row.value)}</Button></td><td>{String(row.formula ?? '')}</td>
      {ask && <td><RunAsk w={w} run={run} row={index} column="value" topic="source">核对口径</RunAsk></td>}</tr>)}</tbody>
  </table></div>;
}
