import type { AnalysisRun } from '../../bridge.js';
import { decimalToFixed, groupDigits } from '../../lib/figures.js';
import { matchingRows } from '../../views/analysis/dashboardModel.js';
import { kindOf, succeeded } from '../analysis.js';
import { currentBusinessRun } from '../BusinessAsk.js';
import type { SignedReport, WindowResult, Workspace } from '../api.js';
import { difference } from '../Finance.js';
import type { PageId } from '../menu.js';

type Row = Record<string, unknown>;
type Run = AnalysisRun & {period_result_id?:string; finance_basis_id?:string; source_hashes?:Record<string,string>};
type Cell = {row:number; column:string; label:string; value:string; detail:string; forecast?:boolean};
type Fact = Cell & {run_id:string; outputHash:string; accepted:boolean};
type Topic = {title:string; page:PageId; gap:string; facts:Fact[]};
type Report = SignedReport & {task_id?:string; period_result_id?:string};
const decimal = (v:unknown) => (typeof v==='number' && Number.isFinite(v)) ||
  (typeof v==='string' && /^[+-]?\d+(?:\.\d+)?$/.test(v));
const filled = (v:unknown):v is string => typeof v==='string' && v.trim()!=='';
function sourced(run:Run, row:Row) {
  const ids=Object.values(run.bindings ?? {});
  return Array.isArray(row.source_rows) && row.source_rows.length>0 &&
    row.source_rows.every(ref=>ref && ids.includes(ref.dataset_id));
}
const inPeriod = (scope:Row, period:WindowResult) =>
  (scope.period==null || scope.period===period.period) && (scope.currency==null || scope.currency===period.currency);

// The period view has already enforced visibility. Never reload a whole task or combine versions.
function usable(w:Workspace, run:Run, operations:boolean) {
  const p=w.period!, state=w.state!;
  if (!currentBusinessRun(w,run) || run.task_id!==p.task_id || run.engine!=='finance' || !run.output_hash ||
      !run.result || run.result.truncated || run.review_status==='rejected' ||
      (run.period_result_id && run.period_result_id!==p.id) ||
      (operations && (!run.finance_basis_id || run.period_result_id!==p.id))) return false;
  if (Object.values(run.finance_scope ?? {}).some(s=>!inPeriod(s,p))) return false;
  const bindings=Object.entries(run.bindings ?? {});
  return bindings.length>0 && bindings.every(([alias,id])=>{
    const dataset=state.datasets.find(d=>d.id===id);
    return dataset && dataset.task_id===p.task_id &&
      !!dataset.data_hash && dataset.data_hash===run.input_hashes?.[alias] &&
      (!run.source_hashes || dataset.source_hash===run.source_hashes[alias]);
  });
}

function collection(run:Run, p:WindowResult):Cell[] {
  const rows=run.result!.rows;
  const cells:Cell[]=[];
  for (const [key, title] of [['collection_rate_current','本年账单收缴率'],['collection_rate_total','综合收缴率（含清欠）']]) {
    const index=rows.findIndex(r=>r.metric_key===key && r.scenario==='本期' && r.entity_origin!=='table' &&
      filled(r.entity) && inPeriod(r,p) && decimal(r.value) && ['ratio','%'].includes(String(r.unit)) &&
      !r.estimate && !(Array.isArray(r.manual_inputs) && r.manual_inputs.length) && sourced(run,r));
    if (index<0) continue;
    const r=rows[index];
    cells.push({row:index,column:'value',label:r.entity+' · '+title,
      value:decimalToFixed(r.value,2,r.unit==='ratio'?100:1)+'%',detail:'本期原值 '+r.value+' '+r.unit});
  }
  return cells;
}

function cash(run:Run, p:WindowResult):Cell[] {
  const result=run.result as AnalysisRun['result'] & {evidence?:{actual_cutoff?:string; scope?:Row}};
  const {actual_cutoff:cutoff,scope}=result?.evidence ?? {};
  if (!scope || !inPeriod(scope,p) || !filled(scope.organization) || !filled(scope.unit) || scope.currency!==p.currency ||
      !cutoff || cutoff.slice(0,7)!==p.period || cutoff>p.as_of) return [];
  // A rolling forecast may extend far beyond this month. Keep only a complete week within it.
  const weeks=(result?.rows ?? []).flatMap((r,row)=>{
    if (!filled(r.week_start) || !filled(r.week_end) || r.week_start.slice(0,7)!==p.period ||
        r.week_end.slice(0,7)!==p.period || !inPeriod(r,p) ||
        Date.parse(r.week_end)-Date.parse(r.week_start)!==6*86400000 ||
        ![r.opening_cash,r.receipts,r.payments,r.closing_cash].every(decimal)) return [];
    const net=difference(String(r.payments),String(r.receipts));
    const movement=difference(String(r.opening_cash),String(r.closing_cash));
    if (difference(net,movement)!=='0') return [];
    return [{row,column:'closing_cash',forecast:true,label:scope.organization+' · '+r.week_end+' 预计周末余额',
      value:groupDigits(String(r.closing_cash))+' '+scope.unit+' '+scope.currency,
      detail:r.week_start+' 至 '+r.week_end+'，期初 '+r.opening_cash+'，收款 '+r.receipts+'，付款 '+r.payments+'。实绩截止 '+cutoff}];
  });
  const firstGap=weeks.find(week=>week.value.startsWith('-'));
  return firstGap ? [firstGap] : weeks.slice(0,1);
}

function variance(run:Run, p:WindowResult):Cell[] {
  const metrics = {profit:'利润',revenue:'收入',cost:'成本',expense:'费用'};
  const cells:Cell[]=[];
  for (const [row,r] of run.result!.rows.entries()) {
    const actual=r.actual_scope as Row|undefined, budget=r.baseline_scope as Row|undefined;
    if (!actual || !budget || !inPeriod(r,p) || actual.period!==p.period || budget.period!==p.period ||
        actual.currency!==p.currency || !filled(actual.unit) || !filled(actual.organization) ||
        ['organization','ledger','currency','unit'].some(k=>actual[k]!==budget[k] || (r[k]!=null && r[k]!==actual[k])) ||
        !['actual','实际'].includes(String(r.actual_scenario)) || !['budget','预算'].includes(String(r.baseline_scenario)) ||
        r.comparison_status!=='complete' || !sourced(run,r) || !Object.hasOwn(metrics,String(r.metric)) ||
        ![r.actual,r.baseline,r.amount_change].every(decimal)) continue;
    const delta=difference(String(r.baseline),String(r.actual));
    if (!delta || difference(delta,String(r.amount_change))!=='0') continue;
    cells.push({row,column:'amount_change',label:actual.organization+' · '+metrics[r.metric as keyof typeof metrics]+'（实际减预算）',
      value:groupDigits(delta)+' '+actual.unit+' '+p.currency,detail:'实际 '+r.actual+'，预算 '+r.baseline+'，差额 '+r.amount_change});
    if (r.metric==='profit') return cells.slice(-1);
  }
  return cells.slice(0,1);
}

export function factStatus(f:Fact) {
  const status=f.accepted?'看板已认可':'运行结果待复核';
  return f.forecast?'预测，'+status:status;
}

export function meetingEvidence(w:Workspace) {
  const p=w.period!, state=w.state!;
  const confirmed=w.basis?.status==='confirmed' && !!w.basis.id;
  const analyses=new Map(state.analyses.map(a=>[a.id,a]));
  const latest=new Map<string,Run>();
  for (const run of state.runs) {
    if (succeeded(run)) latest.set(kindOf(analyses.get(run.analysis_id),run),run);
  }

  function topic(title:string,page:PageId,kind:string,read:(run:Run,p:WindowResult)=>Cell[],missing:string):Topic {
    const run=latest.get(kind);
    const ops=page.startsWith('ops/');
    if (ops && !confirmed) return {title,page:'fin/basis',facts:[],gap:'财务基数尚未确认，暂不引用经营数字。'};
    if (!run) return {title,page,facts:[],gap:missing};
    if (!usable(w,run,ops)) return {title,page,facts:[],gap:'运行或来源与本版不符，请核对资料并重新计算。'};
    const rows=run.result!.rows;
    const facts=read(run,p).map(cell=>{
      const accepted=!!w.board?.cards.some(card=>{
        if (card.kind!=='figure' || card.state!=='accepted' || card.run_id!==run.id ||
            card.accepted?.run_id!==run.id || card.recompute_failed || card.select.column!==cell.column) return false;
        const matches=matchingRows(rows,card.select.match);
        return matches.length===1 && matches[0]===rows[cell.row];
      });
      return {...cell,accepted,run_id:run.id,outputHash:run.output_hash!};
    });
    return {title,page,facts,gap:missing};
  }
  const topics=[
    topic('收缴','ops/health','collection_health',collection,'缺少可追溯的本期收缴率，请核对账单范围及清欠口径。'),
    topic('现金流','ops/cash','cash_13_weeks',cash,'本月缺少可核对的完整周预测，请核对收付日期和期初可用现金。'),
    topic('预实差异','fin/variance','variance',variance,'未找到同期间、同口径的完整预实对照，请核对实际与预算两侧。'),
  ];
  const reports=(w.reports ?? []).filter((r:Report)=>r.id && r.content_hash && r.published_at &&
    (!r.task_id || r.task_id===p.task_id) && (!r.period_result_id || r.period_result_id===p.id));
  const pending:string[]=[];
  if (!confirmed) pending.push('请财务经理确认本期财务基数。');
  else if (w.basis?.proposal) pending.push('本稿沿用已确认的财务基数，请经理核对新提议。');
  if (topics[1].facts.some(f=>f.value.startsWith('-'))) pending.push('请确认预计资金缺口的补足方案、负责人和到账日期。');
  if (w.progress?.task?.id===p.task_id && w.progress.task.period===p.period) {
    for (const item of w.progress.todo ?? []) {
      // Dispositions can still await external confirmation. Keep the subject, never copy an unchecked amount.
      if (item.kind==='exceptions') {
        const subject=item.text.includes('：') ? item.text.split('：')[0] : '未结差异';
        pending.push('指定跟进人和回复日期，核对「'+subject+'」。');
      }
    }
  }
  if (!reports.length) pending.push('本版暂无已签发文稿，请确定复核人和定稿时间。');
  if (!pending.length) pending.push('请确认是否还有需会上决定的事项，并补充负责人和期限。');

  const title=(p.sample?'示例 · ':'')+p.period+' · v'+p.version+' 经营会汇报草稿';
  const text=[title,...topics.map(t=>t.title+'　'+(t.facts.length ?
    t.facts.map(f=>f.label+' '+f.value+'（'+factStatus(f)+'）').join('，')+'。' : t.gap)),
    '待决事项', ...pending.map(v=>'· '+v),
    ...(reports.length?['参考本版已签发文稿《'+reports[0].title+'》，引用前请核对原文。']:[])].join('\n');
  return {title,text,topics,reports,pending};
}
