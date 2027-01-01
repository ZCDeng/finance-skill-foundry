import { Textarea } from '@/components/ui/textarea.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Input } from '@/components/ui/input.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { useState } from 'react';
import { periodPath, request, useAction, useRead, type Workspace } from './api.js';
import { openJournal } from './ProvisionJournals.js';
import { canEdit } from './menu.js';
import { BusinessAsk, canAskBusiness } from './BusinessAsk.js';
import { useGuidance } from './guidance/contract.js';
import type { FinanceRef } from '../types/financeContext.js';

const groups = { owner:'小业主',related:'关联方',institution:'机构客户' };
type Group = keyof typeof groups;
type Rates = Record<string,Record<string,string>>;
type Policy = {id:string;status:string;version:number;effective_period:string;proposed_by?:string;confirmed_by?:string;rates:Rates;
  requires_policy_mapping?:boolean; migration_id?:string; window?:string; source_policy_id?:string; source_version?:number;
  observations?:Row[]; adjustment_reason?:string; mapping?:Row[]; source_window_id?:string; aging_id?:string;
  developer_share?:string;backtest?:Row[];estimate?:boolean};
type Base = {id:string;as_of:string;count:number;buckets:Record<Group,string[]>};
type Row = Record<string,unknown>;
type Provision = {id:string;rows:Row[];total:string|null;book_value?:string;difference?:string;reason?:string;
  window_id?:string;aging_id?:string;policy_id?:string;book_ref?:{basis_id?:string}};
type Aging = {id?:string;window_id?:string;finance_basis_id?:string;scheme?:string;caliber_version?:number;summary:Row;rows:Row[];buckets:Record<string,string>;top:Row[];reconciliation:{ar_gross:Row;ar_over_1y:Row};as_of:string};
const words: Record<string,string> = {
  city:'城市公司',project:'项目',property_id:'房产',bill_id:'账单',period:'账期',due_date:'到期日',fee_item:'收费项目',property_type:'房产类型',space_status:'空间状态',
  bucket:'账龄档',balance:'未收余额',households:'欠费户数',average:'户均欠费',over_3y_ratio:'三年以上占比',opening:'期初余额',
  source_band:'历史分档',original_rate:'原比例',band:'历史分档',periods:'样本期数',amount:'样本金额',
  expected:'预计',actual:'实际',remained:'仍未收回',proposal:'提案比例',estimate:'估算',evidence_label:'证据',
  coverage:'覆盖率',difference:'差额',book_value:'账面数',group:'组合',party:'组合',rate:'计提比例',provision:'估算准备',label:'口径',
};
const levels = ['city','project','property','bill'] as const;
const dimensions = ['city','project','property_id','bill_id'];
const percent=new Intl.NumberFormat('zh-CN',{style:'percent',maximumFractionDigits:2});
const bucketName=(key:string)=>key==='not_due'?'未到期':key;
function display(key:string,value:unknown) {
  if (value==null) return '—';
  if (typeof value==='boolean') return value?'是':'否';
  if (key==='group' || key==='party') return groups[String(value) as Group] ?? String(value);
  if (key==='bucket') return bucketName(String(value));
  if (key==='over_3y_ratio' || key==='coverage') return percent.format(Number(value));
  return String(value);
}

export function Rows({rows,drill,ask}:{rows:Row[]; drill?:(row:Row)=>void; ask?:(index:number)=>React.ReactNode}) {
  const [limit,setLimit] = useState(100);
  if (!rows.length) return <p>当前范围没有记录。</p>;
  const keys = Object.keys(rows[0]).filter(k=>typeof rows[0][k] !== 'object' || rows[0][k] === null);
  return <div className="wa-table"><table><thead><tr>{keys.map(k=><th key={k}>{words[k] ?? k}</th>)}{drill && <th>明细</th>}{ask && <th>核对</th>}</tr></thead>
    <tbody>{rows.slice(0,limit).map((r,i)=><tr key={i}>{keys.map(k=><td key={k} title={String(r[k] ?? '')}>{display(k,r[k])}</td>)}
      {drill && <td><Button variant="link" onClick={()=>drill(r)}>下钻</Button></td>}{ask && <td>{ask(i)}</td>}</tr>)}</tbody></table>
    {rows.length>limit && <BoardButton variant="secondary" onClick={()=>setLimit(limit+100)}>显示更多（共 {rows.length} 行）</BoardButton>}</div>;
}

export function AgingPage({w,engine}:{w:Workspace;engine:React.ReactNode}) {
  const guide=useGuidance();
  const practice=guide?.step?.exercise==='reconcile' && w.period?.sample && !w.readOnly;
  const [revision,refresh]=useState(0);
  const build=useAction();
  const [group,setGroup] = useState<Group|'reconcile'>('owner');
  const [where,setWhere] = useState<Record<string,string>>({});
  const [depth,setDepth] = useState(0);
  const detail = canEdit(w.session.user.role);
  const params = new URLSearchParams({group:group === 'reconcile' ? 'owner' : group,level:levels[depth],...where});
  const url = periodPath(w.period!,'aging?'+params);
  const {data,error} = useRead(url,()=>request<Aging>(url),revision);
  // Only the applied filters identify this result. Property and bill details stay in the drill-down.
  const scope:FinanceRef|undefined = data?.id && depth<2 && data.window_id===w.period?.id &&
    w.basis?.status==='confirmed' && data.finance_basis_id===w.basis.id && canAskBusiness(w)
      ? {kind:'aging',agingId:data.id,group:params.get('group')!,level:levels[depth],
        filters:Object.fromEntries(Object.entries(where).filter(([,value])=>value))} : undefined;
  const reconciliationRefs:FinanceRef[] = group==='reconcile' && scope ? [
    ...Object.keys(groups).map(group=>({...scope,group})),
    ...['ar_gross','ar_over_1y'].flatMap(key=>{
      const item=w.basis?.items[key];
      return item?.run_id ? [{kind:'run' as const,runId:item.run_id,row:item.row,column:item.column}] : [];
    }),
  ] : [];
  return <div className="wa-stack">
    <div className="wa-split">
      <span>{w.period!.period} · v{w.period!.version}{w.readOnly?' · 只读':''}
        {data?.scheme && '　'+(data.scheme==='months'?'按月数':'按自然年')+' · 收缴率口径 v'+data.caliber_version}</span>
      {!w.readOnly && w.session.user.role==='manager' &&
        <Button variant="link" onClick={()=>w.go('data/details')}>配置账龄分档与个人客户性质</Button>}
    </div>
    <nav className="wa-tabs wa-sub" aria-label="账龄对象">{Object.entries({...groups,reconcile:'与账面核对'}).map(([k,label])=>
      <button aria-current={group===k?'page':undefined} key={k} onClick={()=>{setGroup(k as typeof group);setDepth(0);setWhere({});}}>{label}</button>)}</nav>
    {group !== 'reconcile' && <form className="wa-actions" key={group} onSubmit={e=>{
      e.preventDefault();setDepth(0);setWhere(Object.fromEntries(new FormData(e.currentTarget)) as Record<string,string>);
    }}>{['city','project','property_type','space_status','fee_item','bucket'].map(k=>
        <Input key={k} aria-label={words[k]} name={k} placeholder={words[k]}/>)}
      <BoardButton type="submit" variant="secondary">筛选</BoardButton></form>}
    {error ? <div className="wa-card">{error}
      {practice && error.includes('请先生成该统计日的账龄底表') ?
        <div className="wa-stack"><p>本次只使用示例账套中已确认的收费明细，按 {w.period!.as_of} 生成底表。</p>
          <BoardButton size="small" variant="secondary" disabled={build.pending} onClick={()=>void build.perform(async()=>{
            await request(periodPath(w.period!,'aging/build'),w.session,{as_of:w.period!.as_of});
            refresh(n=>n+1);
          })}>{build.pending?'正在生成…':'生成示例账龄底表'}</BoardButton>
          {build.error && <div role="alert">{build.error}</div>}
        </div> :
        detail && !w.readOnly && <Button variant="link" onClick={()=>w.go('data/details')}>导入明细并生成底表</Button>}
      </div> :
      !data ? <p role="status">正在读取账龄…</p> : group === 'reconcile' ?
        <><div data-guide-reconciled={scope ? 'true' : undefined}><Rows rows={[{label:'三类合计',...data.reconciliation.ar_gross},{label:'一年以上',...data.reconciliation.ar_over_1y}]}/></div>
          {scope && <BusinessAsk w={w} topic="aging" refs={reconciliationRefs}
            question="请核对三类应收合计和一年以上余额与账面基数的差额，分别标出统计日、口径与证据缺口。缺少账面来源或分档不可比时，不给出差额结论。">核对账面差额</BusinessAsk>}</> :
        <>
          <section className="wa-card"><div className="wa-split"><h2>截至 {data.as_of} · 元</h2>
            {scope && <BusinessAsk w={w} topic="aging" refs={[scope]}/>}</div><Rows rows={[data.summary]}/>
            <Rows rows={Object.entries(data.buckets).map(([bucket,balance])=>({bucket,balance}))}/></section>
          <div className="wa-actions">{levels.slice(0,detail ? depth+1 : 2).map((l,i)=>
            <BoardButton variant="secondary" disabled={i===depth} key={l} onClick={()=>{
              setDepth(i);setWhere(Object.fromEntries(Object.entries(where).filter(([key])=>!dimensions.includes(key)|| dimensions.indexOf(key)<i)));
            }}>{words[dimensions[i]]}</BoardButton>)}</div>
          <Rows rows={data.rows} ask={scope ? index=><BusinessAsk w={w} topic="aging" refs={[{...scope,row:index}]}>核对本行</BusinessAsk> : undefined}
            drill={depth<(detail?3:1) ? row=>{
            const filters = Object.fromEntries(dimensions.slice(0,depth+1).map(k=>[k,String(row[k])]));
            setWhere({...where,...filters});setDepth(depth+1);
          } : undefined}/>
          {detail && data.top.length>0 && <section className="wa-card"><h2>头部欠费房产</h2><Rows rows={data.top}/></section>}
        </>}
    {group==='institution' && !w.readOnly && engine}
  </div>;
}

type Caliber = {confirmed?:{version:number}; effective:{aging_scheme:string;personal_customer_types:string[]}};

function AgingCaliber({w}:{w:Workspace}) {
  const path='/api/tasks/'+encodeURIComponent(w.period!.task_id)+'/billing/collection-caliber';
  const [revision,refresh]=useState(0);
  const {data,error:loadError}=useRead(path,()=>request<Caliber>(path,w.session,{}),revision);
  const {pending,error,notice,perform}=useAction();
  if (loadError) return <p role="alert">{loadError}</p>;
  if (!data) return <p role="status">正在读取收缴率口径…</p>;
  const version=data.confirmed?.version;
  return <form className="wa-card wa-stack" key={version ?? 0} onSubmit={e=>{
    e.preventDefault();
    const fields=new FormData(e.currentTarget);
    const personal=String(fields.get('personal')).split(/[，,、；;\n]/).map(v=>v.trim()).filter(Boolean);
    void perform(async()=>{
      if (!personal.length) throw new Error('至少填写一个个人客户性质取值。');
      await request(path+'-confirm',w.session,{expected_version:version ?? null,
        params:{...data.effective,aging_scheme:fields.get('scheme'),personal_customer_types:[...new Set(personal)]}});
      refresh(v=>v+1);
      w.refresh();
    },'已确认收缴率口径。请按新口径生成底表并重新运行收缴率，原底表保留。');
  }}>
    <h2>收缴率口径 · 账龄与个人客户{version?' · v'+version:' · 待确认'}</h2>
    <div className="wa-form">
      <label>账龄分档<NativeSelect name="scheme" defaultValue={data.effective.aging_scheme}>
        <option value="calendar">自然年（当年、上年、前年、更早）</option>
        <option value="months">月数（每 12 个月一档）</option>
      </NativeSelect></label>
      <label>个人客户性质（多个取值用逗号分隔）
        <Input required name="personal" defaultValue={data.effective.personal_customer_types.join('、')}/></label>
    </div>
    <p>按账单账期分档，未到期单列。关联方产权始终归为关联方。</p>
    <div className="wa-actions"><BoardButton type="submit" variant="secondary" disabled={pending}>确认账龄口径</BoardButton>
      {notice && <span role="status">{notice}</span>}</div>
    {error && <p role="alert">{error}　<Button type="button" variant="link" onClick={()=>refresh(v=>v+1)}>重新读取</Button></p>}
  </form>;
}

export function BuildAging({w}:{w:Workspace}) {
  const {pending,error,perform,notice} = useAction();
  const [meta,setMeta] = useState<Base>();
  if (!w.period || w.readOnly || !canEdit(w.session.user.role)) return null;
  return <>
  {w.session.user.role==='manager' && <AgingCaliber key={w.period.id} w={w}/>}
  <form className="wa-card wa-stack" onSubmit={e=>{
    e.preventDefault(); const form = new FormData(e.currentTarget);
    void perform(async()=>{
      const file = form.get('invoices') as File;
      const invoices = file?.size ? JSON.parse(await file.text()) : undefined;
      if (invoices && !Array.isArray(invoices)) throw new Error('发票台账应为 JSON 数组。');
      setMeta(await request<Base>(periodPath(w.period!,'aging/build'),w.session,{as_of:form.get('as_of'),invoices}));
    },'已生成欠费账龄底表。');
  }}>
    <h2>欠费账龄底表</h2><p>请先确认应收、实收、房产主数据和收缴率口径。可以同时加入机构客户发票台账。</p>
    <div className="wa-form"><label>统计日<Input required type="date" name="as_of" defaultValue={w.period.as_of}/></label>
      <label>发票台账（可选）<input name="invoices" type="file" accept=".json"/></label></div>
    <BoardButton type="submit" variant="secondary" disabled={pending}>生成底表</BoardButton>
    {notice && meta && <p role="status">{notice}{meta.as_of} · {meta.count} 条未收记录</p>}{error && <p role="alert">{error}</p>}
  </form></>;
}

const historyBands = ['未满1年','1–2年','2–3年','3年以上'];
function RateField({group,bucket,index,source}:{group:string;bucket:string;index:number;source?:Policy}) {
  const original=source?.rates[group] ?? {};
  const suggested=group==='institution'?'':historyBands[index-1];
  const [band,setBand]=useState(original[suggested] != null?suggested:'');
  const field=group+':'+bucket;
  return <label>{bucketName(bucket)}
    {Object.keys(original).length>0 && <NativeSelect name={'source:'+field} aria-label={groups[group as Group]+bucketName(bucket)+'来源'}
      value={band} onChange={e=>setBand(e.target.value)}>
      <option value="">手工补齐</option>
      {Object.entries(original).map(([key,value])=><option key={key} value={key}>{key} · {value}</option>)}
    </NativeSelect>}
    <Input key={band} name={field} aria-label={groups[group as Group]+bucketName(bucket)+'比例'} defaultValue={original[band] ?? ''}
      type="number" min={0} max={1} step="any" required/>
  </label>;
}

function PolicyForm({base,period,source,submit,pending}:{base:Base;period:string;source?:Policy;
  submit:(action:string,body:unknown)=>void;pending:boolean}) {
  return <form className="wa-card wa-stack" onSubmit={e=>{
    e.preventDefault();
    const form=new FormData(e.currentTarget);
    const rates:Rates={},mapping:Rates={};
    for (const [group,buckets] of Object.entries(base.buckets)) {
      rates[group]={};
      for (const bucket of buckets) {
        const key=group+':'+bucket;
        rates[group][bucket]=String(form.get(key));
        const band=form.get('source:'+key);
        if (band) (mapping[group]??={})[bucket]=String(band);
      }
    }
    submit('propose',{effective_period:form.get('effective_period'),rates,aging_id:base.id,
      ...(source?{source_policy_id:source.id,mapping,adjustment_reason:form.get('adjustment_reason')}:{})});
  }}>
    <div className="wa-split"><h2>{source?'补齐历史提案 v'+source.version:'按组合提议计提比例'}</h2>
      <label>生效期间 <Input required type="month" name="effective_period" defaultValue={period}/></label></div>
    <p>按 {base.as_of} 底表逐档填写 0 至 1 之间的比例，不预设缺档比例。</p>
    {source && <p className="wa-notice">已按年限顺序带入有样本的比例。迁徙率按到期天数分档，与账单账期和机构发票分档有差别，请逐档核对来源。未到期和机构档需手工选择或补齐。</p>}
    {(Object.keys(groups) as Group[]).map(group=><div key={group}>
      <h3>{groups[group as Group]}</h3>
      <div className="wa-form" style={{gridTemplateColumns:'repeat(auto-fit,minmax(min(100%,184px),1fr))'}}>{base.buckets[group].map((bucket,index)=>
        <RateField key={bucket} group={group} bucket={bucket} index={index} source={source}/>)}</div>
    </div>)}
    {source && <label className="wa-stack">分档补齐与比例调整理由
      <Textarea name="adjustment_reason" maxLength={500} rows={2} required/></label>}
    <div className="wa-actions"><BoardButton type="submit" variant="primary" disabled={pending}>
      {source?'保存补齐后的政策提案':'提议计提政策'}</BoardButton><span>经理确认后生效。</span></div>
  </form>;
}

export function ProvisionPage({w}:{w:Workspace}) {
  return <PolicyWorkspace key={w.period?.id+':'+w.page.id} w={w}/>;
}

function PolicyWorkspace({w}:{w:Workspace}) {
  const {session,period:p} = w;
  const [stamp,setStamp] = useState(0);
  const base = useRead(p?.id,()=>request<Base>(periodPath(p!,'aging/base')),stamp);
  const policies = useRead(p?.id,()=>request<{policies:Policy[]}>(periodPath(p!,'provision-policy')),stamp);
  const [result,setResult] = useState<Provision>();
  const [sourceId,setSourceId]=useState('');
  const {perform,pending,error,notice} = useAction();
  if (!p) return null;
  const manager=session.user.role==='manager';
  const history=[...(policies.data?.policies ?? [])].reverse();
  const historical=history.filter(row=>row.requires_policy_mapping && (!row.source_window_id || row.source_window_id===p.id));
  const source=manager?historical.find(row=>row.id===sourceId):undefined;
  const editing = w.page.id==='fin/policy';
  const confirmed = policies.data?.policies.filter(policy=>policy.status==='confirmed' && policy.effective_period<=p.period)
    .sort((a,b)=>b.effective_period.localeCompare(a.effective_period) || b.version-a.version)[0];
  const askResult = result?.id && result.window_id===p.id && base.data && result.aging_id===base.data.id &&
    w.basis?.status==='confirmed' && w.basis.id && result.book_ref?.basis_id===w.basis.id &&
    confirmed && result.policy_id===confirmed.id && !pending && canAskBusiness(w);
  const submit = (action:string,body:unknown) => void perform(async ()=>{
    await request(periodPath(p,'provision-policy/'+action),session,body);
    setSourceId('');
    setStamp(n=>n+1);
  },action==='confirm'?'政策已确认。':'已提交政策提议。');
  const calculate = () => void perform(async()=>{
    setResult(await request<Provision>(periodPath(p,'provision'),session,{as_of:base.data?.as_of}));
  });
  const propose = (action:'adjustment'|'journal') => void perform(async () => {
    const created=await request<{id:string}>(periodPath(p,'provision/'+encodeURIComponent(result!.id)+'/'+action),session,{});
    if (action==='journal') openJournal(w,created.id);
    else w.go('fin/adjust');
  });
  return <div className="wa-stack">
    {(error || policies.error) && <p role="alert">{error || policies.error}</p>}{notice && <p role="status">{notice}</p>}
    {base.error && <section className="wa-card">{base.error}　{!w.readOnly && <Button variant="link" onClick={()=>w.go('data/details')}>导入业务明细并生成底表</Button>}</section>}
    {editing ? <>
      {base.data && !w.readOnly && <>
        {manager && historical.length>0 && <label>提案来源　<NativeSelect value={source?.id ?? ''}
          onChange={e=>setSourceId(e.target.value)}>
          <option value="">手工填写</option>
          {historical.map(row=><option key={row.id} value={row.id}>带入迁徙率提案 v{row.version} · {row.effective_period} · {row.window==='recent'?'近两年':'全部年份'}</option>)}
        </NativeSelect></label>}
        <PolicyForm key={base.data.id+':'+source?.id} period={p.period} base={base.data} pending={pending}
          source={source} submit={submit}/>
      </>}
      {history.map(policy=>{
        const raw=policy.requires_policy_mapping;
        const replaced=history.some(other=>!other.requires_policy_mapping && other.effective_period===policy.effective_period && other.version>policy.version);
        const status=raw?'历史提案 · 需补齐分档':policy.status==='confirmed'?'已确认':replaced?'已被替换':'待确认';
        return <section key={policy.id} className="wa-card wa-stack">
          <h2>{policy.effective_period} 起 · v{policy.version} · {status}</h2>
          <p>提议人　{policy.proposed_by ?? '—'}　 确认人　{policy.confirmed_by ?? '—'}</p>
          {policy.migration_id && <p>来源迁徙率运行 {policy.migration_id}
            {policy.source_version && ' · 原提案 v'+policy.source_version}
            {raw && ' · '+(policy.window==='recent'?'近两年':'全部年份')+(policy.estimate?' · 估算':'')}</p>}
          {raw && policy.migration_id && policy.source_window_id===p.id && w.basis?.status==='confirmed' &&
            <BusinessAsk w={w} topic="aging" refs={[{kind:'collection_toolkit',tool:'migration',runId:policy.migration_id,part:policy.window}]}>
              核对迁徙样本</BusinessAsk>}
          {raw && <p>开发商占比 {policy.developer_share==null?'—':percent.format(Number(policy.developer_share))}　{policy.backtest?.length?'已完成回测':'暂无回测结果'}</p>}
          {raw && policy.observations?.length ? <Rows rows={policy.observations}/> :
            <Rows rows={Object.entries(policy.rates).flatMap(([group,rates])=>Object.entries(rates).map(([bucket,rate])=>({group,bucket,rate})))}/>}
          {raw && !!policy.backtest?.length && <Rows rows={policy.backtest}/>}
          {policy.adjustment_reason && <p>调整理由　{policy.adjustment_reason}</p>}
          {policy.mapping && <Rows rows={policy.mapping}/>}
          {!raw && policy.status==='proposed' && !replaced && !w.readOnly && manager &&
            <div className="wa-actions"><BoardButton variant="secondary" disabled={pending || !base.data}
              onClick={()=>submit('confirm',{id:policy.id})}>确认计提政策</BoardButton></div>}
        </section>;
      })}
    </> : <>
      <section className="wa-card"><h2>坏账准备测算 · 估算</h2>
        <p>{confirmed ? '采用已确认政策 · '+confirmed.effective_period+' v'+confirmed.version : '计提政策待确认'}　<Button variant="link" onClick={()=>w.go('fin/policy')}>查看计提政策</Button></p>
        <BoardButton variant="primary" disabled={pending || !base.data || w.readOnly} onClick={calculate}>{confirmed ? '测算坏账准备' : '查看分档余额'}</BoardButton>
      </section>
      {result && <section className="wa-card wa-stack">
        {result.reason && <p>{result.reason}</p>}
        <p>估算合计　{result.total ?? '计提政策待确认'}　 账面准备　{result.book_value??'—'}　 差额　{result.difference??'—'}</p>
        {askResult && <BusinessAsk w={w} topic="provision" refs={[{kind:'run',runId:result.id}]}/>}
        <Rows rows={result.rows} ask={askResult ? row=><BusinessAsk w={w} topic="provision"
          refs={[{kind:'run',runId:result.id,row,column:result.rows[row].provision==null?'balance':'provision'}]}>核对分档</BusinessAsk> : undefined}/>
        {!w.readOnly && result.difference != null && Number(result.difference)!==0 && <div className="wa-actions">
          <BoardButton variant="secondary" disabled={pending} onClick={()=>propose('adjustment')}>提议管理调整</BoardButton>
          <BoardButton variant="secondary" disabled={pending} onClick={()=>propose('journal')}>起草补提分录</BoardButton>
          <span>需经理确认，不会过账。</span></div>}
      </section>}
    </>}
  </div>;
}
