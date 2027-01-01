import { Checkbox } from '@/components/boardui/base/checkbox/checkbox.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Input } from '@/components/ui/input.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { useEffect, useState } from 'react';
import type { Ask, Session } from '../web/api.js';
import { gapStepProblem, type GapResult, type GapRun } from '../web/guidance/collection.js';
import { useGuidance, type GuideStep } from '../web/guidance/contract.js';
import { CollectionAsk, CollectionSources, type SourceSelection } from './CollectionSources.js';
import { DisclosureSummary } from '../components/Disclosure.js';
import { canEdit, menuPath, parsePath } from '../web/menu.js';
import './collection-toolkit.css';

type Row = Record<string, string | number | boolean | null | undefined>;
type Result = GapResult & {
  checks?:Row[]; history?:Row[]; fees?:string[]; changes?:Row[]; changes_count?:number; exclusions?:Row[];
  due_coverage?:number; receipt_id_available?:boolean; missing?:string[]; unpaid_years?:string[];
  adjustment_status?:string; reconciliation?:Row;
  current?:Row; previous_year?:Row; groups?:Row[]; trend?:Row[]; deposit_status?:string;
  totals?:Row[];
  weekly?:Row[];first_shortfall?:string; warnings?:string[]; provision_change?:string; book_provision?:string;
  window_id?:string; window_version?:number; aging_id?:string; collection_run_id?:string; cash_run_id?:string;
  caliber_version?:number; policy_version?:number; policy_id?:string; finance_basis_id?:string;
  baseline?:Row; result?:Row; method?:string; cash_change?:string; loss_change?:string;
  cohort?:Row; all?:Row[]; recent?:Row[]; yearly?:Row[]; months?:Row[]; comparison?:Row[];
  backtest?:Row[]; long_debt?:Row[]; developer_share?:string; ignored_years?:string[];
  budget?:string; net?:string; spend?:string; allocation?:Row[]; evidence_label?:string;
};
type Run = GapRun & {as_of:string;estimate:boolean;result:Result;inputs:Row;files:Record<string,string[]>};
type State = {
  last?:Run; caliber:{fee_classes:Record<string,string>;ledger_tolerance:string};
  caliber_version?:number; thresholds:{version:number;status:string;values:Record<string,Row>}[];
  forecasts?:{id:string;organization:string;start:string;end:string}[];
  scenarios:Record<string,string[]>; stages:string[]; bands:string[]; budget:{message:string;confirmed?:boolean};
};
const titles: Record<string,string> = {quality:'收费数据质量',advance:'预收健康',gap:'收缴偏差',stress:'行业压力情景',migration:'迁徙率',resources:'催收资源测算'};
const names:Record<string,string> = {
  city:'城市公司',baseline_due:'对照应收',baseline_paid:'对照已收',budget_rows:'预算来源行',budget_cells:'预算单元格',
  rule:'检查项',count:'处数',amount:'金额',rows:'来源行',month:'月份',due:'应收',paid:'已收',bills:'账单数',settled:'已结清',
  bill_id:'应收单号',period:'账期',old_period:'原账期',due_date:'到期日',old_due:'原到期日',net:'净额',old_net:'原净额',
  file:'源文件',line:'行号',exclusion:'剔除原因',cash:'收到现金',advance:'新增预收',arrears:'收以前账期',unmatched:'未匹配',
  released:'前期预收转入',balance:'未收余额',net_paid:'本期账单回款',pdr:'预收依赖度',pcm:'覆盖月数',label_pdr:'按标签计算',
  rolling_pdr:'滚动 12 月依赖度',rate:'收缴率',rate_3:'滚动 3 月收缴率',rate_12:'滚动 12 月收缴率',online_rate:'线上支付占比',
  level:'分组',segment:'范围',signal:'阈值',warning:'连续两期预警',stage:'阶段',volume:'量差',difference:'差异',project:'项目',
  rate_only:'仅有率差',uncompared:'无可比数据',reason:'说明',target:'目标',actual:'实际',expected:'预计',closing:'期末余额',ok:'是否相符',
  cash_13w:'第 13 周末现金',headroom:'距生死线（百分点）',break_even_rate:'生死线收缴率',receivable:'月应收',provision:'坏账准备',revenue:'收入',gross_margin:'毛利率',
  year:'年度',party:'组合',band:'账龄档',periods:'样本期数',remained:'滚入金额',proposal:'建议比例',developer:'开发商欠费',
  as_of:'统计日',saved:'底表欠费',restored:'还原欠费',principal:'分配欠费',spend:'投入',per_10000:'每万元净回收',
  owner:'小业主',related:'关联方',institution:'机构客户',start:'起始月',counterparty:'对手方（产权归属或项目）',
  area:'新增空置面积（㎡）',days:'收款延后天数',months:'持续月数',cost:'每万元欠费的成本（元）',
  pdr_yellow:'依赖度黄线',pdr_red:'依赖度红线',pcm_yellow:'覆盖月数黄线',pcm_red:'覆盖月数红线',
  opening:'期初应收',accrued:'本期应计',waivers:'减免',written_off:'核销',transferred:'转出',other:'其他调整',
};
const rates = new Set(['pdr','rolling_pdr','label_pdr','rate','rate_3','rate_12','online_rate','proposal','target','gross_margin','break_even_rate']);
const amounts = new Set('baseline_due baseline_paid planned adjusted baseline_cash ending_cash due paid cash net old_net advance arrears released unmatched balance net_paid amount volume difference expected actual closing cash_13w headroom receivable provision revenue remained developer saved restored principal spend per_10000'.split(' '));
const money = new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
const percent = new Intl.NumberFormat('zh-CN',{style:'percent',minimumFractionDigits:1,maximumFractionDigits:2});
const bridge = ['cash','advance','arrears','unmatched','released','net_paid'];
const health = ['pdr','rolling_pdr','label_pdr','pcm','rate','rate_3','rate_12','online_rate'];
const thresholds = ['pdr_yellow','pdr_red','pcm_yellow','pcm_red'];
const ledger = ['opening','accrued','paid','waivers','written_off','transferred','other','closing'];
const display = (k:string,v:unknown) => {
  if (v == null || v==='') return '—';
  if (typeof v==='boolean') return v ? '是':'否';
  if (rates.has(k)) return percent.format(Number(v));
  if (amounts.has(k) || k==='pcm') return money.format(Number(v));
  if (k==='party') return names[String(v)] ?? String(v);
  return Array.isArray(v) ? v.join('、') : String(v);
};

type TableRow=Record<string,unknown>;
type SourceLink=(row:TableRow,index:number,key:string,value:string)=>React.ReactNode;
type RowAction = (row:TableRow,index:number)=>React.ReactNode;
type Selection = {index:number; column?:string; id:string};
function Table({rows,cols,labels={},link,action,selection}:{
  rows?:TableRow[];cols:string[];labels?:Record<string,string>;link?:SourceLink;action?:RowAction;selection?:Selection;
}) {
  const [max,more] = useState(30);
  if (!rows?.length) return <p>暂无记录</p>;
  // Preserve the server's index for both the drill and the assistant after filtering.
  const start=selection?.index ?? 0;
  const visible=rows.slice(start,selection?start+1:max);
  return <div className="wa-table"><table><thead><tr>{action && <th>核对</th>}{cols.map(k=><th key={k}>{labels[k] ?? names[k] ?? k}</th>)}</tr></thead>
    <tbody>{visible.map((r,n)=>{
      const i=start+n;
      return <tr key={i}>{action && <td>{action(r,i)}</td>}{cols.map(k=>{
        const target=selection?.column===k ? selection.id : undefined;
        const cell=r[k];
        const formatted=display(labels[k]==='率差（元）'?'amount':k,cell);
        return <td key={k} data-guide-target={target}>{Array.isArray(cell) ? !cell.length ? '—' :
          <details open={target?true:undefined}><DisclosureSummary>查看 {cell.length} 行</DisclosureSummary>
            {cell.map((line:unknown,index:number)=><div key={index}>{String(line)}</div>)}
          </details> : link?.(r,i,k,formatted) ?? formatted}</td>;
      })}</tr>;
    })}</tbody></table>
    {!selection && rows.length>max && <BoardButton variant="secondary" onClick={()=>more(max+100)}>显示更多（共 {rows.length} 行）</BoardButton>}
  </div>;
}

function gapTitle(row:TableRow,part:string) {
  return [row.city,row.project,row.segment,row.stage,part==='rate'?'率差':names[part],'实际账单'].filter(Boolean).join(' · ');
}

async function api<T>(url:string,init?:RequestInit):Promise<T> {
  const response = await fetch(url,{credentials:'same-origin',...init});
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail==='string'?data.detail:'请核对输入并重试');
  return data;
}

function BillChanges({path,run}:{path:string;run:Run}) {
  const first=run.result.changes ?? [];
  const total=run.result.changes_count ?? first.length;
  const [page,setPage]=useState(1);
  const [rows,setRows]=useState(first);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const pages=first.length ? Math.ceil(total/first.length) : 1;
  async function show(n:number) {
    if (busy || n<1 || n>pages) return;
    setBusy(true);
    setError('');
    try {
      const query=new URLSearchParams({run_id:run.id,index:'0',part:'changes',page:String(n),page_size:String(first.length)});
      const next=n===1 ? first : (await api<{rows:Row[]}>(path+'/drill?'+query)).rows;
      setRows(next);
      setPage(n);
    } catch (err) {
      setError(err instanceof Error ? err.message : '读取账单改动失败，请重试。');
    } finally {
      setBusy(false);
    }
  }
  return <>
    {pages>1 && <div className="wa-actions">
      <span aria-live="polite">账单改动共 {total} 张 · 第 {page} / {pages} 页</span>
      <BoardButton size="small" variant="secondary" disabled={busy || page===1} onClick={()=>void show(page-1)}>上一页</BoardButton>
      <BoardButton size="small" variant="secondary" disabled={busy || page===pages} onClick={()=>void show(page+1)}>下一页</BoardButton>
      <BoardButton size="small" variant="ghost" disabled={busy || page===pages} onClick={()=>void show(pages)}>末页</BoardButton>
    </div>}
    {error && <p role="alert">{error}</p>}
    <Table rows={rows} cols={['bill_id','old_period','period','old_due','due_date','old_net','net','line']}/>
  </>;
}

type ToolkitProps = {taskId:string;tool:string;windowId?:string;basisId?:string;readOnly?:boolean;ask?:Ask};
export default function CollectionToolkit(props:ToolkitProps) {
  const requested=props.tool==='advance' ? new URLSearchParams(location.search).get('advance') : null;
  const current=useGuidance()?.step;
  const step=props.tool==='gap' && current?.kind==='collection' && current.page==='ops/gap' ? current : undefined;
  return <ToolkitView key={JSON.stringify([props.taskId,props.tool,props.windowId,requested,step?.id])} {...props} requested={requested} step={step}/>;
}

function ToolkitView({taskId,tool,windowId,basisId,readOnly,ask,requested,step}:ToolkitProps & {requested:string|null;step?:GuideStep}) {
  const reject=useGuidance()?.reject;
  const [source,setSource]=useState<SourceSelection>();
  const [auth,setAuth]=useState<Session>();
  const [state,setState]=useState<State>();
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const [pending,setPending]=useState(false);
  const [scenario,setScenario]=useState('开发商集中违约');
  const [costRows,setCostRows]=useState(1);
  const [recent,setRecent]=useState(false);
  const [prior,setPrior]=useState<Result>();
  const [baselineOnly,setBaselineOnly]=useState(false);
  const [manual,setManual]=useState(false);
  const [ledgerOpen,setLedgerOpen]=useState(false);
  const path='/api/tasks/'+encodeURIComponent(taskId)+'/collection/'+tool;
  const query=new URLSearchParams();
  if (windowId) query.set('window_id',windowId);
  if (requested) query.set('run_id',requested);
  const readPath=path+(query.size?'?'+query.toString():'');
  const locked=readOnly || !!requested;
  const manager=!locked && auth?.user.role==='manager';
  const route=parsePath(new URL(location.href));
  const context={ws:auth?.workspaceId ?? '',period:route?.period,version:route?.version};
  const differentVersion=(tool==='migration' || tool==='stress') && !!state?.last && !!context.version &&
    state.last.result.window_version!==Number(context.version);
  const result=differentVersion?undefined:state?.last?.result;
  const savedComparison=result?.budget_source ? 'budget' : state?.last?.inputs.comparison==='previous' ? 'previous' : 'year';
  const askResult = !locked && !pending && !state?.last?.basis_outdated && result && !baselineOnly &&
    ['manager','analyst'].includes(auth?.user.role ?? '') ? ask : undefined;
  const reference = (index?:number,part?:string,label?:string) => askResult && state?.last &&
    <CollectionAsk ask={askResult} tool={tool} run={state.last.id} index={index} part={part} label={label}/>;
  const rowAction = (part:string,label:string):RowAction|undefined => askResult && ((_,index)=>reference(index,part,label));
  const guideError=step && (error || (state && auth && (
    !canEdit(auth.user.role) || auth.user.organizations?.length ? '当前身份不能查看收缴明细。' :
    gapStepProblem(state.last,{taskId,windowId,basisId},step))));
  useEffect(()=>{
    if (step && guideError) reject?.(step.id,guideError);
  },[step,guideError,reject]);
  const focus=step && state && auth && !guideError ? step : undefined;
  const index=Number(focus?.params.index);
  const detail=result?.details?.[index];
  const budgetColumn=(detail ? Object.values(detail.budget_cells ?? {}).some(cells=>cells.length) :
    result?.details?.some(r=>r.budget_cells)) ? 'budget_cells' : 'budget_rows';
  const selection=focus && {id:focus.id,index,column:focus.params.view==='row'?focus.params.part:
    focus.params.view==='budget'?budgetColumn:undefined};
  const linkSource:SourceLink=(row,index,part,value)=>{
    const run=state?.last;
    if (!run || row[part]==null) return;
    if (tool==='gap' && part==='budget_cells') {
      const cells=result?.details?.[index].budget_cells;
      if (cells) return <details open={selection?.column===part?true:undefined}><DisclosureSummary>查看单元格</DisclosureSummary>
        {Object.entries(cells).map(([metric,addresses])=><div key={metric}>{metric}　{addresses.join('、')}</div>)}
      </details>;
    }
    if (!run.drill_available) return;
    let title='';
    if (tool==='quality' && ['count','amount'].includes(part)) title=String(row.exclusion)+' · 已剔除账单';
    if (tool==='advance' && bridge.includes(part)) {
      index=row.level ? index+1 : 0;
      title=String(row.segment ?? '合计')+' · '+names[part]+' · 收款明细';
    }
    if (tool==='gap' && ['due','paid','volume','rate','difference'].includes(part))
      title=gapTitle(row,part);
    if (title) return <Button variant="link" className="whitespace-nowrap" aria-label={title+' '+value} onClick={()=>setSource({run:run.id,index,part,title})}>{value}</Button>;
  };
  const hidden=!manager && ['stress','resources'].includes(tool);
  useEffect(()=>{
    const controller=new AbortController();
    const {signal}=controller;
    setSource(undefined);setState(undefined);setError('');setNotice('');setPrior(undefined);
    void Promise.all([api<Session>('/api/session',{signal}),api<State>(readPath,{signal})])
      .then(([session,data])=>{if (!signal.aborted) {setAuth(session);setState(data);}})
      .catch(e=>{if (!signal.aborted) setError(e.message);});
    return ()=>controller.abort();
  },[readPath]);
  async function submit(spec:object, message='计算完成') {
    if (locked || !auth || pending) return;
    setPending(true);setError('');setNotice('');
    try {
      const saved=await api<Run>(readPath,{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':auth.csrfToken},body:JSON.stringify(spec)});
      if (tool==='stress') {setPrior(!baselineOnly && !state?.last?.basis_outdated ? result : undefined); setBaselineOnly(false);}
      const after=new URLSearchParams(query);
      if (saved.tool===tool && saved.id) after.set('run_id',saved.id);
      setState(await api<State>(path+(after.size?'?'+after.toString():'')));
      setNotice(message);
    } catch (e) {setError(e instanceof Error?e.message:'计算失败');}
    finally {setPending(false);}
  }
  const latest=state?.thresholds.at(-1);
  const editParameters=(field:string)=>{
    const rateLabel=({开发商集中违约:'停付比例',降费:'单价下降比例',空置上升:'空置房收缴率',老旧小区改造:'改造期收缴率',业委会换届:'往年欠费免除比例'} as Record<string,string>)[scenario];
    return <label key={field}>{field==='rate'?rateLabel:names[field]}
      <Input required name={field} type={field==='start'?'month':['project','counterparty'].includes(field)?'text':'number'}
        step={['days','months'].includes(field)?1:'any'} min={0} max={field==='rate'?1:undefined}
        placeholder={field==='rate'?'0 到 1':field==='counterparty'?'可填全部关联方':undefined}/></label>;
  };
  return <div className="wa-stack collection-toolkit">
    <section className="wa-card">
      <div className="wa-split"><h2>{titles[tool]}</h2>
        {differentVersion && <span>当前选择的版本没有匹配的已保存结果。</span>}
        {!differentVersion && state?.last && <span>截至 {state.last.as_of} · 元 {state.last.estimate && ' · 估算'} {state.last.basis_outdated && ' · 基于旧财务基数'}</span>}
      </div>
      {askResult && <div className="wa-actions">
        {tool==='advance' ? reference(0,'cash') : tool==='migration' ? reference(undefined,recent?'recent':'all')
          : tool==='stress' ? reference(undefined,'first_shortfall') : reference()}
      </div>}
      {error && <p role="alert" className="wa-error">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {!state && !error && <p>正在读取…</p>}
      {hidden && state && <p>由经理填写测算假设。可以查看已有结果。</p>}
      {locked && state && <p>{requested?'正在查看触发通知的预收健康结果。':'已选择历史版本，只读。'}{!result && '此版本暂无已保存结果。'}
        {requested && <a className="wa-link" href={menuPath('ops/advance',context)}>查看最新结果</a>}</p>}
      {state && !locked && !hidden && <form className="wa-stack" onSubmit={e=>{
        e.preventDefault();
        const fields=Object.fromEntries(new FormData(e.currentTarget));
        const spec:Record<string,unknown>={...fields};
        if ((tool==='stress' || tool==='migration') && context.version) spec.window_version=Number(context.version);
        if (tool==='quality' && ledgerOpen) spec.ledger=Object.fromEntries(ledger.map(k=>[k,fields[k]]));
        if (tool==='resources' && !manual) spec.options=Array.from({length:costRows},(_,i)=>
          Object.fromEntries(['band','stage','cost','rate'].map(k=>[k,fields[k+i]])));
        void submit(spec);
      }}>
        {tool==='quality' && <>
          <p>核对历史账单覆盖、收款异常和账龄变化。只比较最近两次确认的应收明细。</p>
          <Checkbox isSelected={ledgerOpen} onChange={setLedgerOpen}>同时核对总账</Checkbox>
          {ledgerOpen && <div className="wa-form">{ledger.map(k=><label key={k}>{names[k]}<Input name={k} required type="number" step="any"/></label>)}</div>}
        </>}
        {tool==='advance' && <p>按账单账期识别新增预收，押金和保证金不计入。预警需要经理先确认阈值。</p>}
        {tool==='gap' && <div className="wa-actions"><label>下次测算对照<NativeSelect name="comparison" key={state.last?.id}
          defaultValue={savedComparison==='budget' && !state.budget.confirmed ? 'year' : savedComparison}>
          <option value="year">上年同期</option><option value="previous">上期</option><option value="budget" disabled={!state.budget.confirmed}>收缴预算</option>
        </NativeSelect></label>{state.budget.message}<a className="wa-link" href={menuPath('data/issues',context)}>确认收缴预算</a></div>}
        {tool==='migration' && <p>按收款日期还原最多 60 个月末的欠费。有效样本满 12 期的档位才可提议。经理可在计提政策中选择原提案，核对分档并补齐缺项。</p>}
        {tool==='stress' && <>
          <p>情景，不是实际数。请填写冲击幅度。系统使用本期同一统计日的账龄底表和已确认口径的收缴运行，不会写入月结或财务基数。</p>
          <div className="wa-form"><label>情景<NativeSelect name="scenario" value={scenario} onChange={e=>setScenario(e.target.value)}>
            {Object.keys(state.scenarios).map(s=><option key={s}>{s}</option>)}</NativeSelect></label>
            {state.scenarios[scenario]?.map(field=><div key={scenario+field}>{editParameters(field)}</div>)}</div>
          <label>现金预测基准　<NativeSelect name="cash_run_id" required={(state.forecasts?.length ?? 0)>1}><option value="">{state.forecasts?.length===1?'自动使用唯一匹配的预测':state.forecasts?.length?'请选择同基数的预测':'暂无同版本预测，仅估算回款变动'}</option>
            {state.forecasts?.map(f=><option key={f.id} value={f.id}>{f.organization} · {f.start} 至 {f.end} · {f.id.slice(0,8)}</option>)}
          </NativeSelect></label>
        </>}
        {tool==='resources' && <>
          <p>情景，不是实际数。按每处理一万元欠费的成本和回收率分配，同一份欠费不会重复计算。</p>
          <div className="wa-actions">
            <label>催收预算（元）<Input name="budget" required type="number" step="0.01" min="0"/></label>
            <Checkbox isSelected={manual} onChange={setManual}>使用已导入的催收成本表</Checkbox>
            <a className="wa-link" href={menuPath('data/prepare',context)}>下载成本表</a>
          </div>
          {!manual && Array.from({length:costRows},(_,i)=><div key={i} className="wa-form">
            <label>账龄档<NativeSelect name={'band'+i}>{state.bands.map(b=><option key={b}>{b}</option>)}</NativeSelect></label>
            <label>催收阶段<NativeSelect name={'stage'+i}>{state.stages.map(s=><option key={s}>{s}</option>)}</NativeSelect></label>
            <label>单位成本（元）<Input required min="0.01" step="0.01" name={'cost'+i} type="number"/></label>
            <label>预计回收率（0 到 1）<Input required min={0} max={1} step="any" name={'rate'+i} type="number"/></label>
          </div>)}
          {!manual && <div className="wa-actions"><Button variant="link" type="button" onClick={()=>setCostRows(costRows+1)}>增加阶段</Button>
            {costRows>1 && <Button variant="link" type="button" onClick={()=>setCostRows(costRows-1)}>删除末行</Button>}</div>}
        </>}
        <div className="wa-actions"><BoardButton disabled={pending} type="submit" variant="primary">{pending?'正在计算…':tool==='quality'?'检查收费数据':'运行测算'}</BoardButton>
          {tool==='stress' && <BoardButton variant="secondary" type="reset" onClick={()=>{setBaselineOnly(true);setPrior(undefined);setScenario('开发商集中违约');}}>清空假设</BoardButton>}
          <a className="wa-link" href={menuPath(tool==='quality'?'data/details':'data/quality',context)}>{tool==='quality'?'导入业务明细':'查看收费数据质量和费项分类'}</a>
        </div>
      </form>}
    </section>
    {tool==='quality' && state && result && <>
      <section className="wa-card"><div className="wa-split"><h2>检查结果</h2>
        <a className="wa-link" href={menuPath('data/issues',context)}>处理数据问题</a></div>
        <p>到期日完整率 {display('rate',result.due_coverage)} · 调整清单{result.adjustment_status} {!result.receipt_id_available && ' · 未提供收款单号，无法核对重复收款'}</p>
        <Table action={rowAction('checks','核对检查项')} rows={result.checks} cols={['rule','count','amount','rows']}/>
        {result.reconciliation && <Table rows={[result.reconciliation]} cols={['expected','closing','difference','ok']}/>}
      </section>
      <section className="wa-card"><h2>费项分类和总账允许差额</h2>
        <form className="wa-stack" onSubmit={e=>{
          e.preventDefault();const values=new FormData(e.currentTarget);
          const fees=Object.fromEntries((result.fees ?? []).map((fee,i)=>[fee,values.get('fee'+i)]).filter(entry=>entry[1]));
          void submit({action:'classify',fee_classes:fees,ledger_tolerance:values.get('tolerance')},'口径已确认，请重新检查收费数据');
        }}>
          <div className="wa-form">{result.fees?.map((fee,i)=><label key={fee}>{fee}
            <NativeSelect name={'fee'+i} disabled={!manager} defaultValue={state.caliber.fee_classes[fee] ?? ''}>
              <option value="">未归类</option>{['物业费本体','增值服务','代收代缴'].map(c=><option key={c}>{c}</option>)}
            </NativeSelect></label>)}
            <label>允许差额（元）<Input name="tolerance" type="number" min={0} step="0.01" required defaultValue={state.caliber.ledger_tolerance} disabled={!manager}/></label>
          </div>
          {manager && <BoardButton type="submit" variant="secondary" disabled={pending}>确认口径</BoardButton>}
        </form>
      </section>
      <section className="wa-card"><h2>历史覆盖与账龄改动</h2>
        <p>缺少月份　{result.missing?.join('、')||'无'}　仅有未结账单的年份　{result.unpaid_years?.join('、')||'无'}</p>
        {state?.last && <BillChanges key={state.last.id} path={path} run={state.last}/>}
        <details><DisclosureSummary>逐月账单</DisclosureSummary><Table rows={result.history} cols={['month','due','paid','bills','settled']}/></details>
        <details><DisclosureSummary>已剔除账单</DisclosureSummary><Table link={linkSource} action={rowAction('amount','核对剔除')} rows={result.exclusions} cols={['exclusion','count','amount']}/></details>
      </section>
    </>}
    {tool==='advance' && state && <>
      {result?.current && <section className="wa-card"><h2>预收桥</h2>
        <p>现金减新增预收、以前账期回款和未匹配款，再加以前预收转入。</p>
        <Table link={linkSource} rows={[result.current]} cols={bridge}/>
        <p>押金{result.deposit_status}</p>
        <h2>本期与上年同期</h2><Table rows={[result.current,...(result.previous_year?[result.previous_year]:[])]} cols={['month',...health]}/>
        <h2>按城市公司、项目和业态查看</h2>
        <p>选择各段金额可查看对应的收款原始行。</p>
        <Table link={linkSource} action={askResult && ((_,i)=>reference(i+1,'cash','核对到账'))} rows={result.groups} cols={['level','segment',...bridge,'pdr','pcm','rate','signal','warning']}/>
        {result.groups?.some(r=>r.warning) && <p role="alert">预收可能在掩盖收缴下滑，请核对连续两期的回款变化。</p>}
        <details><DisclosureSummary>逐月收缴趋势</DisclosureSummary><Table rows={result.trend} cols={['month',...health]}/></details>
      </section>}
      {!locked && <section className="wa-card"><h2>预警阈值</h2>
        <p>依赖度填 0 到 1 的小数，覆盖期填月数。经理确认后生效。</p>
        <form className="wa-stack" onSubmit={e=>{
          e.preventDefault();const fields=new FormData(e.currentTarget);
          void submit({action:'propose',values:{...latest?.values,[String(fields.get('group'))]:Object.fromEntries(thresholds.map(k=>[k,fields.get(k)]))}},'阈值提案已保存');
        }}>
          <div className="wa-form"><label>业态<NativeSelect name="group">{['住宅','商办','车位','园区'].map(t=><option key={t}>{t}</option>)}</NativeSelect></label>
            {thresholds.map(k=><label key={k}>{names[k]}<Input name={k} required min={0} step="any" type="number"/></label>)}</div>
          <BoardButton disabled={pending} type="submit" variant="secondary">提议阈值</BoardButton>
        </form>
        {latest && <><h3>第 {latest.version} 版 · {latest.status==='confirmed'?'已确认':'待确认'}</h3>
          <Table rows={Object.entries(latest.values).map(([segment,v])=>({segment,...v}))} cols={['segment',...thresholds]}/>
          {manager && latest.status==='proposed' && <BoardButton disabled={pending} variant="secondary" onClick={()=>void submit({action:'confirm',version:latest.version},'阈值已确认，请重新测算')}>确认阈值</BoardButton>}</>}
      </section>}
    </>}
    {tool==='gap' && result && <section className="wa-card">
      <h2>量差和率差</h2><Table rows={result.totals} cols={['stage','volume','rate','difference','rate_only','uncompared']} labels={{rate:'率差（元）'}}/>
      {result.totals?.some(r=>Number(r.rate_only)>0) && <p>率差含仅提供收缴率目标的项。量差和总差异只汇总对照金额完整的项。</p>}
      <h2>逐项对照</h2>
      <p>已保存结果对照　{result.budget_source ? result.budget_source.year+' 年预算 · '+result.budget_source.sheet :
        savedComparison==='previous' ? '上期' : '上年同期'}。选择实际金额、量差、率差或差异可查看本项账单。</p>
      {detail && <p role="status">已定位到 {[detail.city,detail.project,detail.segment,detail.stage].filter(Boolean).join(' · ')}，仅显示所选行。</p>}
      <Table selection={selection} link={linkSource} action={askResult && ((r,i)=>reference(i,r.difference!=null?'difference':r.rate!=null?'rate':undefined,'解释偏差'))} rows={result.details} cols={['level','project','city','segment','stage','due','paid','baseline_due','baseline_paid',
        ...(result.budget_source?['target',budgetColumn]:[]),'volume','rate','difference','reason']}
        labels={{project:'组织',segment:'业态',rate:'率差（元）'}}/>
      {focus?.params.view==='bills' && detail && <CollectionSources ask={askResult} path={path} tool={tool}
        guideId={focus.id} source={{run:focus.params.runId,index,part:focus.params.part,title:gapTitle(detail,focus.params.part)}}/>}
      <details><DisclosureSummary>量差拆分</DisclosureSummary>
        <Table selection={focus && {id:focus.id,index}} rows={result.details?.map(r=>({project:r.project,segment:r.segment,stage:r.stage,...r.components}))} labels={{project:'组织',segment:'业态'}} cols={['project','segment','stage','减免','空置','单价','面积','其他']}/></details>
    </section>}
    {tool==='stress' && result && <section className="wa-card"><h2>{baselineOnly?'基准':state?.last?.inputs.scenario} · {result.evidence_label}</h2>
      {result.missing?.map(m=><p key={m} className="wa-notice">{m}</p>)}
      {result.warnings?.map(m=><p key={m}>{m}</p>)}
      <Table rows={[{stage:'基准',...result.baseline},...(!baselineOnly?[{stage:'本次情景',...result.result}]:[]),
        ...(prior?.result && prior.finance_basis_id===result.finance_basis_id && prior.cash_run_id===result.cash_run_id &&
          prior.aging_id===result.aging_id && prior.collection_run_id===result.collection_run_id && prior.policy_id===result.policy_id
          ?[{stage:'上次情景',...prior.result}]:[])]}
        cols={['stage','cash_13w','headroom','break_even_rate','provision','revenue','gross_margin','receivable','rate','advance']} labels={{advance:'预收余额'}}/>
      {!baselineOnly && <p>预计回款变化 {display('cash',result.cash_change)} 元　风险敞口变化 {display('cash',result.loss_change)} 元　坏账准备变化 {display('cash',result.provision_change)} 元</p>}
      <p>{result.method}</p>
      <details><DisclosureSummary>测算来源 · 期间 v{result.window_version} · 收缴率口径 v{result.caliber_version}</DisclosureSummary>
        <p>账龄底表　{result.aging_id}　收缴运行　{result.collection_run_id}</p>
        <p>财务基数　{result.finance_basis_id}　账面准备　{display('cash',result.book_provision)} 元</p>
        <p>计提政策　{result.policy_version?'v'+result.policy_version:'未确认'}　现金预测　{result.cash_run_id ?? '未选择'}</p>
      </details>
      {result.weekly && !baselineOnly && <>
        <h3>{result.first_shortfall ? '首次周末现金不足 · '+result.first_shortfall : '13 周内各周末现金均不为负'}</h3>
        <Table action={rowAction('weekly','核对本周')} rows={result.weekly} cols={['week_end','planned','adjusted','baseline_cash','ending_cash']}
          labels={{week_end:'周末日期',planned:'预计回款',adjusted:'情景回款',baseline_cash:'基准现金',ending_cash:'情景现金'}}/>
      </>}
    </section>}
    {tool==='resources' && result && <section className="wa-card"><h2>资源分配 · {result.evidence_label}</h2>
      <p>合计投入 {display('spend',result.spend)} 元　预计净回收 {display('net',result.net)} 元</p>
      <Table action={rowAction('allocation','复核分配')} rows={result.allocation} cols={['band','stage','principal','spend','net','per_10000']} labels={{net:'预计净回收'}}/>
    </section>}
    {tool==='migration' && result && <section className="wa-card"><h2>同批欠费的一年后余额</h2>
      <p>一年前 {display('amount',result.cohort?.start)} 元　仍未收回 {display('amount',result.cohort?.remaining)} 元　占比 {display('rate',result.cohort?.rate)}</p>
      <p>未参与计算的年份　{result.ignored_years?.join('、')||'无'}　开发商占比 {display('rate',result.developer_share)}</p>
      <div className="wa-actions"><NativeSelect aria-label="样本区间" value={recent?'recent':'all'} onChange={e=>setRecent(e.target.value==='recent')}>
        <option value="all">全部年份</option><option value="recent">近两年</option></NativeSelect>
        {(recent?result.recent:result.all)?.some(row=>row.proposal!=null) &&
          <BoardButton variant="secondary" disabled={locked || pending} onClick={()=>void submit({action:'propose',id:state?.last?.id,period:recent?'recent':'all'},'历史比例提案已送至计提政策页。请经理带入原提案、补齐分档并填写调整理由后确认。')}>提议计提比例</BoardButton>}
        <a className="wa-link" href={menuPath('fin/policy',context)}>查看计提政策</a></div>
      <Table action={rowAction(recent?'recent':'all','核对本档')} rows={recent?result.recent:result.all} cols={['party','band','periods','amount','remained','rate','proposal']} labels={{rate:'迁徙率'}}/>
      <details><DisclosureSummary>各年迁徙率与新滚入 365 天以上欠费</DisclosureSummary>
        <Table rows={result.yearly} cols={['year','party','band','periods','amount','remained','rate']} labels={{rate:'迁徙率'}}/>
        <Table rows={result.long_debt} cols={['year','party','amount']}/></details>
      <details><DisclosureSummary>还原月末欠费与底表核对</DisclosureSummary><Table rows={result.months} cols={['month','balance','developer']}/>
        <Table rows={result.comparison} cols={['as_of','saved','restored','difference']}/></details>
      <details><DisclosureSummary>前四年预测、最后一年回测</DisclosureSummary><Table rows={result.backtest} cols={['party','band','expected','actual','difference']}/></details>
    </section>}
    {result && ['quality','gap','advance'].includes(tool) && !state?.last?.drill_available &&
      <p>旧版结果仅保留样本，重新运行即可查看完整来源行。</p>}
    {source && state?.last?.id===source.run && <CollectionSources ask={askResult} source={source} path={path} tool={tool} close={()=>setSource(undefined)}/>}
  </div>;
}
