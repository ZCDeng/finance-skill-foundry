import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Button } from '@/components/ui/button.js';
import { useState } from 'react';
import type { AnalysisRun } from '../bridge.js';
import { Waterfall } from '../components/charts/Waterfall.js';
import { RankBars } from '../components/charts/RankBars.js';
import { CollectionHealthView, isCollectionHealthRun } from '../views/analysis/CollectionHealthView.js';
import { profitBridges } from '../views/analysis/RunPanel.js';
import { GoalCard, SensitivityCard } from '../views/analysis/WhatIfCards.js';
import { ScenarioCard } from '../views/analysis/ScenarioCard.js';
import { whatIfView } from '../views/analysis/dashboardWhatIf.js';
import { scenarioBase } from '../views/analysis/dashboardScenario.js';
import { figureView, rankItems, sameMatch } from '../views/analysis/dashboardViews.js';
import { matchesPage, succeeded, themeOf } from './analysis.js';
import type { Workspace } from './api.js';
import { BasisChanges, difference, SourceValue } from './Finance.js';
import { FinanceCalculations, statementLabels } from './FinanceCalculations.js';
import type { PageId } from './menu.js';
import { canAskBusiness, RunAsk } from './BusinessAsk.js';

export { VarianceResults } from './VarianceResults.js';

export const businessPages = new Set<PageId>(['fin/statements','fin/ratios','fin/volume','fin/waterfall',
  'ops/health','ops/drivers','ops/statements','ops/targets','ops/scenarios']);

export function pageRuns(w:Workspace,id=w.page.id) {
  const definitions=new Map(w.state?.analyses.map(a=>[a.id,a]));
  return w.state?.runs.filter(r=>succeeded(r) && matchesPage(id,definitions.get(r.analysis_id),r))??[];
}

const names:Record<string,string>={
  ...statementLabels, volume:'预计销量',price:'预计单价',collection_rate:'预计回款率',cash_receipts:'预计回款',
  customer_receipts:'客户回款',operating_expense:'经营费用',supplier_payments:'供应商付款',depreciation:'折旧',
  capex:'资本开支',debt_drawdowns:'借入本金',debt_principal_repayments:'偿还本金',dividends_paid:'支付股利',
  closing_restricted_cash:'期末受限现金',net_income:'净利润',cash_flow_operating:'经营现金流量',
  cash_flow_investing:'投资现金流量',cash_flow_financing:'筹资现金流量',total_assets:'资产合计',
  total_liabilities_equity:'负债和权益合计',available_cash:'可用现金',income_statement:'利润表',
  cash_flow:'现金流量表',balance_sheet:'资产负债表',liquidity:'流动性',actual:'实际',budget:'预算',
  opening_balance_sheet:'期初资产负债平衡',closing_balance_sheet:'期末资产负债平衡',cash_reconciliation:'现金勾稽',
  cash_flow_indirect_bridge:'经营现金流间接法核对',restricted_cash_bounds:'受限现金范围',
  nonnegative_operating_balances:'经营余额非负',cash_sufficiency:'现金充足性',
};
for(const [key,label] of Object.entries({cash:'现金',receivables:'应收账款',ppe:'固定资产',payables:'应付账款',debt:'借款',equity:'权益'})){
  names['opening_'+key]='期初'+label;
  names['closing_'+key]='期末'+label;
}
const label=(name:unknown)=>names[String(name)]??String(name??'—');

function Projection({w,run}:{w:Workspace;run:AnalysisRun}) {
  const [selected,choose]=useState('');
  const [target,setTarget]=useState('');
  const [goal,setGoal]=useState<'collection'|'budget'>('collection');
  const entities=[...new Set(run.result?.rows.filter(row=>row.scenario==='本期' && row.entity).map(row=>String(row.entity)))];
  const entity=entities.find(e=>e===selected)??entities[0];
  if (!entity) return <p>回款健康运行中没有本期主体。</p>;
  const match={entity,scenario:'本期'};
  const context={run,analysis:w.state?.analyses.find(a=>a.id===run.analysis_id),datasets:w.state?.datasets??[],
    superseded:new Set(w.state?.superseded_datasets??[])};
  const valid=goal==='budget' || !target || (/^\d+(\.\d+)?$/.test(target) && Number(target)<=100);
  const result=valid ? whatIfView('goal',run,{match,goal,target:target?target+'%':undefined}):null;
  const grid=whatIfView('sensitivity',run,{match});
  const base=scenarioBase(run,match);
  // Attach just the saved inputs behind this entity, never local target or slider values.
  const inputs=w.page.id==='ops/scenarios' ? (base ? [base.margin,base.expense,base.breakEven,base.gap] : [])
    : result && 'goal' in result ? result.basis : [];
  const sourceRows=(run.result?.rows ?? []).flatMap((row,index)=>inputs.some(input=>Object.is(input,row))?[index]:[]);
  return <section className="wa-card wa-stack">
    <div className="wa-form"><label>分析主体<NativeSelect value={entity} onChange={e=>choose(e.target.value)}>
      {entities.map(name=><option key={name}>{name}</option>)}</NativeSelect></label>
      {w.page.id==='ops/targets' && <>
        <label>倒推目标<NativeSelect value={goal} onChange={e=>setGoal(e.target.value as typeof goal)}>
          <option value="collection">收缴率</option><option value="budget">全年收入预算</option></NativeSelect></label>
        {goal==='collection' && <label>目标收缴率（%）<Input value={target} onChange={e=>setTarget(e.target.value)}
          placeholder="留空按生死线倒推" inputMode="decimal"/></label>}
      </>}
    </div>
    {sourceRows.length>0 && sourceRows.length===inputs.length && <div className="wa-actions">
      <RunAsk w={w} run={run} topic="scenario" row={sourceRows[0]} column="value"
        extra={sourceRows.slice(1).map(row=>({kind:'run',runId:run.id,row,column:'value'}))}>核对所选主体的测算依据</RunAsk>
    </div>}
    {w.page.id==='ops/scenarios' ? base ? <ScenarioCard key={entity} base={base} context={context}/>
      : <p>缺少本期毛利率、期间费用率、生死线或收缴率差额。</p> : <>
      {!valid ? <p role="alert">请输入 0 到 100 之间的百分数。</p> : result && 'goal' in result
        ? <GoalCard view={result} context={context}/> : <p>{goal==='budget'?'本次运行缺少全年预算余额或剩余月均目标。':'本次运行缺少生死线或收缴率差额。'}</p>}
      <h2>敏感性分析</h2>
      {grid && 'rows' in grid ? <SensitivityCard view={grid} context={context}/> : <p>本次回款健康运行未生成该主体的敏感性矩阵。</p>}
    </>}
  </section>;
}

function StatementComparison({w,run}:{w:Workspace;run:AnalysisRun}) {
  type Cell={row:Record<string,unknown>;index:number};
  const pairs=new Map<string,{name:string;scope:string;current?:Cell;previous?:Cell}>();
  run.result?.rows.forEach((row,index)=>{
    const key=String(row.metric_key??'');
    const metric=key.replace(/_py$/,'');
    const scope=[row.entity,row.currency,row.unit].filter(Boolean).join(' · ');
    const group=JSON.stringify([row.entity,row.currency,row.unit,metric]);
    const pair=pairs.get(group)??{name:w.basis?.fields[metric]??label(metric),scope};
    if (key.endsWith('_py')) pair.previous={row,index};
    else pair.current={row,index};
    pairs.set(group,pair);
  });
  const value=(cell?:Cell)=>cell ? <SourceValue w={w} run={run.id} {...cell} column="value"/> : '—';
  const ask=canAskBusiness(w,run);
  return <div className="wa-table"><table aria-label={w.page.title}><thead><tr>
    <th>报表项目</th><th>范围</th><th>本期</th><th>上年同期</th><th>同比增减</th>{ask && <th>核对</th>}
  </tr></thead><tbody>{[...pairs].map(([key,pair])=><tr key={key}>
    <th>{pair.name}</th><td>{pair.scope}</td><td>{value(pair.current)}</td><td>{value(pair.previous)}</td>
    <td>{difference(String(pair.previous?.row.value),String(pair.current?.row.value))??'—'}</td>
    {ask && <td>{pair.current?.row.value!=null && pair.previous?.row.value!=null &&
      <RunAsk w={w} run={run} topic="variance" row={pair.current.index} column="value"
        extra={[{kind:'run',runId:run.id,row:pair.previous.index,column:'value'}]}
        question="请核对本期与上年同期的范围、单位和来源，解释同比增减。若两期不可比，请指出限制，不推断经营原因。">核对同比</RunAsk>}</td>}
  </tr>)}</tbody></table></div>;
}

function Results({w,run}:{w:Workspace;run:AnalysisRun}) {
  const {id}=w.page;
  const result=run.result;
  const rows=result?.rows??[];
  if (!rows.length) return <p>本次运行未返回可用行，请核对范围和输入资料。</p>;
  if (id==='ops/health') return isCollectionHealthRun(run)?
    <CollectionHealthView run={run} technical={[['来源运行',run.id]]} actions={<div className="wa-actions">
      <RunAsk w={w} run={run} topic="health"/>
      <Button variant="link" onClick={()=>w.go('ops/targets')}>目标倒推与敏感性</Button>
      <Button variant="link" onClick={()=>w.go('ops/scenarios')}>情景测算</Button>
      <Button variant="link" onClick={()=>w.go('ops/scale')}>经营规模</Button></div>}/>:
      <p>脚本草稿不能作为正式回款健康结果。请用财务引擎运行。</p>;
  if (id==='fin/waterfall') {
    const bridges=profitBridges(run);
    return bridges.length ? <>{bridges.map(({label,steps,unit,match},i)=>{
      const profit=rows.findIndex(row=>row.metric==='profit' && Object.entries(match).every(([key,v])=>String(row[key]??'')===v));
      return <section className="wa-card" key={i}>
        <Waterfall title={label||'利润差异'} steps={steps} unit={unit}/>
        <RunAsk w={w} run={run} topic="variance" row={profit}>核对利润桥</RunAsk>
      </section>;
    })}</> :
      <p>缺少可闭合的收入、成本、费用或利润行，请在预实差异中核对。</p>;
  }
  const checks=(result as {model_checks?:Record<string,string>[]}).model_checks;
  if (id==='fin/statements') return <StatementComparison w={w} run={run}/>;
  const ratio=id==='fin/ratios',volume=id==='fin/volume';
  const ask=canAskBusiness(w,run);
  const quantity=rows.some(r=>'volume_contribution' in r)?'volume_contribution':'quantity_contribution';
  const columns=ratio ? {numerator:'分子',denominator:'分母',ratio:'比率'} :
    volume ? {actual:'实际',baseline:'预算',total_variance:'金额变化',price_contribution:'价格影响',[quantity]:'数量影响',
      ...(quantity==='volume_contribution'?{mix_contribution:'结构影响'}:{interaction:'交互项'}),residual:'残差'} : {value:'数值'};
  return <>
    <div className="wa-table"><table aria-label={w.page.title}><thead><tr>
      <th>{ratio?'组织与情景':volume?'产品与范围':'项目'}</th><th>口径</th>
      {Object.entries(columns).map(([key,title])=><th key={key}>{title}</th>)}{ask && <th>核对</th>}</tr></thead>
      <tbody>{rows.map((row,index)=>{
        const metric=ratio || volume ? [row.organization,row.product,row.period,row.scenario && label(row.scenario)].filter(Boolean).join(' · ') : label(row.driver);
        const unit=row.driver==='collection_rate'?'%':row.unit;
        const field=ratio?'ratio':volume?'total_variance':'value';
        return <tr key={index}><th>{metric}</th>
          <td>{[row.entity,row.statement && label(row.statement),row.currency,unit,row.formula].filter(Boolean).join(' · ')||'—'}</td>
          {Object.keys(columns).map(column=><td key={column}>{column==='ratio' && row.ratio==null?'分母为零，未计算':
            row.status==='unverified' && (!Array.isArray(row.source_rows)||!row.source_rows.length) ? String(row[column]) :
            <SourceValue w={w} run={run.id} {...{row,index,column}} display={column==='ratio'?row.ratio_display:undefined}/>}</td>)}
          {ask && <td><RunAsk w={w} run={run} row={index} column={row[field]==null?undefined:field}
            topic={volume?'variance':ratio?'source':id==='ops/drivers'?'scenario':'cash'}>
            {volume?'核对价量':ratio?'核对口径':id==='ops/drivers'?'核对假设':'核对资金时点'}
          </RunAsk></td>}</tr>;
      })}</tbody></table></div>
    {checks && <section className="wa-card"><h2>模型勾稽 · {checks.filter(c=>c.status==='pass').length} / {checks.length} 通过</h2>
      <div className="wa-table"><table><thead><tr><th>检查</th><th>结果</th><th>实际值</th><th>预期值</th><th>差额</th></tr></thead>
        <tbody>{checks.map(c=><tr key={c.id}><th>{label(c.id)}</th><td>{c.status==='pass'?'通过':'未通过'}</td>
          <td>{c.actual}</td><td>{c.expected}</td><td>{c.difference}</td></tr>)}</tbody></table></div></section>}
  </>;
}

export function BusinessPage({w}:{w:Workspace}) {
  const [selected,select]=useState('');
  const [recent,setRecent]=useState<AnalysisRun>();
  const {id}=w.page;
  const projection=id==='ops/targets' || id==='ops/scenarios';
  const source=projection?'ops/health':id;
  const runs=pageRuns(w,source);
  if (recent && !runs.some(r=>r.id===recent.id)) runs.push(recent);
  const run=runs.find(r=>r.id===selected)??runs.at(-1);
  const show=(value:AnalysisRun)=>{setRecent(value);select(value.id);};
  return <div className="wa-stack">
    {!projection && id!=='fin/waterfall' && !w.readOnly && <FinanceCalculations w={w} onRun={show}/>}
    {run ? <>
      <div className="wa-form"><label>{projection?'回款健康来源运行':'查看运行'}<NativeSelect value={run.id} onChange={e=>select(e.target.value)}>
        {runs.map(r=><option key={r.id} value={r.id}>{w.state?.analyses.find(a=>a.id===r.analysis_id)?.question} · {r.created_at} · {r.id}</option>)}
      </NativeSelect></label></div>
      <BasisChanges w={w} run={run} onRun={show}/>
      {projection ? <Projection key={run.id} w={w} run={run}/> : <Results w={w} run={run}/>}
    </> : <section className="wa-card">
      {projection ? <>先运行回款健康，再按主体测算。 <Button variant="link" onClick={()=>w.go('ops/health')}>回款健康</Button></> :
        id==='fin/waterfall'?<>先完成预实差异计算。 <Button variant="link" onClick={()=>w.go('fin/variance')}>预实差异</Button></> :
          <>本期暂无{w.page.title}运行。</>}
    </section>}
  </div>;
}

export function ViewerResults({w}:{w:Workspace}) {
  const {page,state,board}=w;
  if (!state || board===undefined) return <p role="status">正在读取认可结果…</p>;
  const runs=new Map(state.runs.map(r=>[r.id,r]));
  const cards=board?.cards.flatMap(card=>{
    const run=runs.get(card.run_id);
    if (!run || card.state!=='accepted' || !succeeded(run)) return [];
    const a=state.analyses.find(item=>item.id===run.analysis_id);
    if (page.id==='fin'||page.id==='ops'){
      if (themeOf(a,run)!==(page.id==='ops'?'operations':'finance')) return [];
    } else if (isCollectionHealthRun(run) && (page.id==='ops/scale'||page.id==='ops/collection')) {
      const metric=card.select.match.metric_key??'';
      if (page.id==='ops/scale' ? !/area|renew|per_(capita|person|head|employee)/.test(metric) : !/^collection_rate_/.test(metric)) return [];
    } else if (!matchesPage(page.id,a,run)) return [];
    if (card.kind==='rank') {
      const {items,unit}=rankItems(card,run);
      return [<section key={card.id} className="wa-card"><RankBars title={card.title+' '+unit} items={items} keepOrder/></section>];
    }
    if (card.kind==='bridge'){
      const bridge=profitBridges(run).find(b=>sameMatch(b.match,card.select.match));
      return bridge ? [<section key={card.id} className="wa-card"><Waterfall title={card.title} steps={bridge.steps} unit={bridge.unit}/></section>] : [];
    }
    const value=figureView(card,run);
    return value ? [<section key={card.id} className="wa-card"><h2>{card.title}</h2>
      <p>{value.subject} · {value.part}</p><strong>{value.value}</strong></section>] : [];
  })??[];
  return cards.length?<div className="wa-stack">{cards}</div>:<p>本期没有已认可的{page.title}结果。</p>;
}
