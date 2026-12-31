import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { DisclosureSummary } from '../components/Disclosure.js';
import { useState, type FormEvent } from 'react';
import type { AnalysisRun, FinanceCommand, FinanceContextState } from '../bridge.js';
import { linkedTemplate, succeeded } from './analysis.js';
import { unwrap, useAction, useRead, type CalculationOptions, type Workspace } from './api.js';

const ratios = {
  gross_margin: {name:'毛利率',accounts:['revenue','cost'],signs:{cost:'-1'}},
  expense_ratio: {name:'期间费用率',accounts:['expense'],signs:{}},
  cost_ratio: {name:'营业成本率',accounts:['cost'],signs:{}},
  operating_margin: {name:'管理利润率',accounts:['revenue','cost','expense'],signs:{cost:'-1',expense:'-1'}},
};
export const statementLabels:Record<string,string> = {
  revenue:'营业收入',cost:'营业成本',period_expense:'期间费用',gross_profit:'毛利',operating_profit:'营业利润',
  net_profit:'净利润',ar_end:'期末应收账款',ar_begin:'期初应收账款',provision:'坏账准备',cash_from_sales:'销售商品、提供劳务收到的现金',
};

const drivers = [
  {name:'volume',direct_assumption:true},{name:'price',direct_assumption:true},
  {name:'revenue',formula:'volume * price',depends_on:['volume','price']},
  {name:'collection_rate',direct_assumption:true},
  {name:'cash_receipts',formula:'revenue * collection_rate / 100',depends_on:['revenue','collection_rate']},
];

// The registered engine owns every formula and boundary check. Each input,
// including a zero boundary, needs an actual row in the selected source.
const modelInputs = [
  'opening_cash','opening_receivables','opening_ppe','opening_payables','opening_debt','opening_equity',
  'revenue','customer_receipts','operating_expense','supplier_payments','depreciation','capex',
  'debt_drawdowns','debt_principal_repayments','dividends_paid','closing_restricted_cash',
  ...['inventory_movement','tax_effect','interest_effect','vat_effect','fx_effect','oci_effect',
    'noncash_investing_financing','other_balance_sheet_movements'].map(key=>'boundary.'+key),
];
type FormContext = CalculationOptions['contexts'][number];
type FormDataSource = Pick<FinanceContextState,'datasets'|'scenarios'> & {contexts:FormContext[]};

function linkedInputs(context:FormContext,period:string,form:FormData) {
  const source=String(form.get('source'));
  const {organization,currency,unit}=context.scopes[source];
  const scope={organization,currency,unit};
  if (!organization || !currency || !unit) throw new Error('请先在报告口径中指定组织、币种和单位。');
  const [year,month]=period.split('-').map(Number);
  const prior=new Date(Date.UTC(year,month-2,1)).toISOString().slice(0,7);
  const source_bindings=Object.fromEntries(modelInputs.map(name=>{
    const opening=name.startsWith('opening_');
    return [name,{alias:opening ? form.get('opening') : source, column:form.get('amount'),
      selector:{[String(form.get('input'))]:name},aggregation:'single',scope,period:opening?prior:period,currency,unit}];
  }));
  return {template_id:linkedTemplate,period,scope,source_bindings};
}

type FormProps = {w:Workspace;context:FormContext;data:FormDataSource};
function SourceFields({context,data,w,linked,index=0}:FormProps & {linked?:boolean;index?:number}) {
  const aliases=Object.keys(context.bindings);
  const [alias,setAlias]=useState(aliases.find(key=>key==='actual')??aliases[0]);
  const dataset=(key:string)=>data.datasets.find(ds=>ds.id===context.bindings[key]);
  const options=aliases.map(key=><option key={key} value={key}>{dataset(key)?.name??key} · {key}</option>);
  const columns=dataset(alias)?.schema?.map(c=>c.name)??[];
  const choices=columns.map(key=><option key={key}>{key}</option>);
  const name=(key:string)=>linked?key:key+index;
  return <div className="wa-form">
    <label>来源资料<NativeSelect required name={name('source')} value={alias} onChange={e=>setAlias(e.target.value)}>{options}</NativeSelect></label>
    {w.page.id==='ops/health' ? <>
      <label>匹配列<NativeSelect name="match" required>{choices}</NativeSelect></label>
      <label>收缴率所在行<Input name="label" placeholder="原表中的项目全名" required/></label>
      <label>收缴率列<NativeSelect name="rate" required>{choices}</NativeSelect></label>
    </> : linked ? <>
      <label>期初余额来源<NativeSelect required name="opening" key={alias} defaultValue={alias}>{options}</NativeSelect></label>
      <label>输入名称列<NativeSelect required name="input" defaultValue="input_name">{choices}</NativeSelect></label>
      <label>金额列<NativeSelect required name="amount" defaultValue="amount">{choices}</NativeSelect></label>
    </> : <>
      <label>报表项目<NativeSelect name={name('field')} defaultValue={['revenue','ar_end','cash_from_sales'][index]}>
        {Object.entries(statementLabels).map(([key,title])=><option key={key} value={key}>{title}</option>)}</NativeSelect></label>
      <label>匹配列<NativeSelect name={name('match')} required>{choices}</NativeSelect></label>
      <label>项目名称<Input name={name('label')} placeholder="原表中的项目全名" required/></label>
      <label>本期列<NativeSelect required name={name('value')} defaultValue="amount">{choices}</NativeSelect></label>
      <label>上年同期列<NativeSelect name={name('previous')}><option value="">仅本期</option>{choices}</NativeSelect></label>
    </>}
  </div>;
}

function statementValues(form:FormData,count:number) {
  const values:Record<string,unknown>={};
  for(let i=0;i<count;i++){
    const field=String(form.get('field'+i));
    const match={[String(form.get('match'+i))]:String(form.get('label'+i)).trim()};
    const alias=form.get('source'+i), column=form.get('value'+i),previous=form.get('previous'+i);
    if (Object.hasOwn(values,field)) throw new Error('同一报表项目只能选择一次。');
    if (column===previous) throw new Error('本期和上年同期需选择不同的列。');
    values[field]={alias,match,column};
    if (previous) values[field+'_py']={alias,match,column:previous};
  }
  return values;
}

type CalculationProps = {w:Workspace;onRun:(run:AnalysisRun)=>void};
export function FinanceCalculations({w,onRun}:CalculationProps) {
  const [contextId,select]=useState('');
  const task=w.task!;
  // Only older servers need a separate request. Never fetch a task-wide list
  // while the authorized window is loading, or for an empty set of choices.
  const fallback=w.state && !w.calculationOptions ? task.id+':'+w.period!.id : undefined;
  const result=useRead(fallback,async()=>unwrap(await w.api.financeCall!(task.id,'list-finance-context')) as unknown as FinanceContextState);
  if (result.error) return <p role="alert">{result.error}</p>;
  const data:FormDataSource|undefined=w.calculationOptions && w.state
    ? {...w.calculationOptions,datasets:w.state.datasets} : result.data;
  if (!data) return <p role="status">正在读取已保存的财务范围…</p>;
  const visible=new Set(w.state?.datasets.map(ds=>ds.id));
  const contexts=data.contexts.filter(c=>Object.values(c.bindings).every(id=>visible.has(id)));
  const context=contexts.find(c=>c.id===contextId)??contexts.at(-1);
  if (!context) return <section className="wa-card">请先为本版资料保存财务范围。
    <Button variant="link" onClick={()=>w.go('fin/pnl')}>设置财务范围</Button></section>;
  return <section className="wa-card wa-stack">
    <div className="wa-form"><label>财务范围<NativeSelect value={context.id} onChange={e=>select(e.target.value)}>
      {contexts.map(c=><option value={c.id} key={c.id}>{c.name} · {Object.keys(c.bindings).join('、')}</option>)}</NativeSelect></label></div>
    <CalculationForm key={context.id} {...{w,data,context,onRun}}/>
  </section>;
}

function CalculationForm({w,data,context,onRun}:FormProps & CalculationProps) {
  const [count,setCount]=useState(1);
  const {pending,perform,error}=useAction();
  const id=w.page.id,linked=id==='ops/statements',forecast=linked || id==='ops/drivers';
  const health=id==='ops/health';
  const scenarios=data.scenarios.filter(s=>s.context_id===context.id && s.kind===(health?'collection_health':'driver_model') &&
    ((s.template_id??(s.inputs as Record<string,unknown>)?.template_id)===linkedTemplate)===linked);
  const call=async(command:FinanceCommand,spec:Record<string,unknown>)=>unwrap(await w.api.financeCall!(w.task!.id,command,spec));
  async function calculate(form:FormData) {
    const context_id=context.id;
    if (id==='fin/statements') return call('run-metric',{context_id,metric:{kind:'statement_read',values:statementValues(form,count)}});
    if (id==='fin/ratios'){
      const ratio=ratios[form.get('ratio') as keyof typeof ratios];
      return call('run-metric',{context_id,question:ratio.name,metric:{kind:'ratio',numerator_accounts:ratio.accounts,
        denominator_accounts:['revenue'],account_signs:ratio.signs}});
    }
    if (id==='fin/volume') {
      const {actual,budget}=context.scopes;
      return call('explain-variance',{context_id,kind:'price_quantity',method:form.get('method'),
        actual_scenario:actual?.scenario??'actual',baseline_scenario:budget?.scenario??'budget',
        dimensions:form.get('method')==='volume_mix_price'?[]:[form.get('product')],
        field_map:{product:form.get('product'),quantity:form.get('quantity'),price:form.get('price')},
        quantity_unit_field:form.get('quantity_unit')});
    }
    if (health) {
      const alias=String(form.get('source0'));
      const name=context.scopes[alias]?.organization;
      if (typeof name!=='string' || !name) throw new Error('请先明确本期组织范围。');
      const basis=w.basis as (typeof w.basis & {entities?:Record<string,object>});
      const keys=Object.keys(basis?.entities?.[name]??basis?.items??{});
      if (basis?.status!=='confirmed'||!keys.length) throw new Error('请先确认本期财务基数。');
      const values={...Object.fromEntries(keys.map(key=>[key,{basis:key}])),
        collection_rate_current:{alias,match:{[String(form.get('match'))]:String(form.get('label')).trim()},column:form.get('rate')}};
      const saved=await call('finance-scenario-save',{context_id,kind:'collection_health',label:w.page.title,
        inputs:{entities:[{name,values,sensitivity:true}]}});
      return call('finance-scenario-run',{scenario_id:saved.id});
    }
    const inputs=linked ? linkedInputs(context,w.period!.period,form) : {
      drivers,values:{volume:form.get('volume'),price:form.get('price'),collection_rate:form.get('collection_rate')},
    };
    const saved=await call('finance-scenario-save',{context_id,kind:'driver_model',label:w.page.title,inputs});
    return call('finance-scenario-run',{scenario_id:saved.id});
  }
  function finish(result:Record<string,unknown>){
    const run=result as unknown as AnalysisRun;
    w.refresh();
    if (!succeeded(run)) throw new Error(run.error || '运行失败，请核对资料和口径。');
    onRun(run);
  }
  function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault();
    const form=new FormData(e.currentTarget);
    void perform(async()=>finish(await calculate(form)));
  }
  return <>
    <form className="wa-stack" onSubmit={submit}>
      {id==='fin/statements' && <>
        <p>从利润表、资产负债表或现金流量表中选取项目。每个项目必须唯一匹配实际数据的一行。</p>
        {Array.from({length:count},(_,index)=><SourceFields key={index} {...{w,context,data,index}}/>)}
        <div className="wa-actions">
          <Button type="button" variant="link" disabled={count>=Object.keys(statementLabels).length} onClick={()=>setCount(count+1)}>添加报表项目</Button>
          {count>1 && <Button type="button" variant="link" onClick={()=>setCount(count-1)}>移除末项</Button>}
        </div>
      </>}
      {id==='fin/ratios' && <div className="wa-form"><label>财务比率<NativeSelect name="ratio">
        {Object.entries(ratios).map(([key,r])=><option key={key} value={key}>{r.name}</option>)}</NativeSelect></label></div>}
      {id==='fin/volume' && <div className="wa-form">
        <label>分解口径<NativeSelect name="method">
          <option value="quantity_then_price">先量后价</option><option value="base_weights_with_interaction">基期权重，单列交互项</option>
          <option value="volume_mix_price">数量、结构、价格</option></NativeSelect></label>
        {Object.entries({product:'产品列',quantity:'数量列',price:'价格列',quantity_unit:'数量单位列'}).map(([key,name])=>
          <label key={key}>{name}<Input required name={key} defaultValue={key}/></label>)}
      </div>}
      {health && <>
        <p>财务指标取自本期已确认基数。请选择本年账单收缴率的来源，以便计算生死线差额和敏感性矩阵。</p>
        <SourceFields {...{w,context,data}}/>
      </>}
      {id==='ops/drivers' && <>
        <p>销量 × 单价得到预计收入，再乘以回款率得到预计回款。输入仅用作预测假设。</p>
        <div className="wa-form"><label>预计销量<Input required name="volume" type="number" min="0" step="any"/></label>
          <label>预计单价<Input required name="price" type="number" min="0" step="any"/></label>
          <label>预计回款率（%）<Input required name="collection_rate" type="number" min="0" max="100" step="any"/></label></div>
      </>}
      {linked && <>
        <p>按登记模板联动利润表、现金流量表和资产负债表。期初余额取上月，其他输入取本月。两份资料需使用同名列。</p>
        <SourceFields {...{w,data,context}} linked/>
        <details><DisclosureSummary>查看 16 项必填输入和 8 项模型边界</DisclosureSummary>
          <p>每个输入名称应唯一匹配一行。边界项目需要明确的零值来源。</p>
          <p>{modelInputs.join('、')}</p></details>
      </>}
      <div className="wa-actions"><BoardButton type="submit" variant="primary" disabled={pending}>
        {id==='fin/statements'?'比较报表':id==='fin/ratios'?'计算比率':id==='fin/volume'?'分解价量差异':health?'计算回款健康':linked?'运行三表联动':'运行驱动预测'}
      </BoardButton></div>
    </form>
    {(forecast||health) && !!scenarios.length && <div className="wa-actions">{scenarios.map(s=>
      <BoardButton key={String(s.id)} variant="secondary" disabled={pending}
        onClick={()=>void perform(async()=>finish(await call('finance-scenario-run',{scenario_id:s.id})))}>
        运行已保存方案 · {String(s.label)} · {String(s.created_at??s.id)}</BoardButton>)}</div>}
    {error && <p role="alert">{error}</p>}
  </>;
}
