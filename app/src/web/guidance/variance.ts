import type { Workspace } from '../api.js';
import { budgetVariances, matchesPage } from '../analysis.js';
import { currentBusinessRun } from '../BusinessAsk.js';
import { canEdit } from '../menu.js';
import type { GuideStep, GuideTarget } from './contract.js';

type Row = Record<string, unknown>;
type BudgetRow = ReturnType<typeof budgetVariances>[number];
const accounts:Record<string,string[]> = {
  revenue:['营业收入','收入'], cost:['营业成本','成本'], expense:['期间费用','费用'], profit:['利润'],
};
const columns:Record<string,string> = {
  actual:'实际', baseline:'预算', amount_change:'金额变化', profit_impact:'利润影响', contribution:'利润影响',
  total_variance:'总差异', variance:'差异', difference:'差额', delta:'差额',
};
const dimensions = [['project','project_name','项目','项目名称'],['product'],['organization','entity'],['ledger'],['city']];
const metrics = ['metric','metric_label','metric_key','name','management_account','account','account_code','科目'];
const numeric = (v:unknown) => /^[+-]?\d+(?:\.\d+)?$/.test(String(v ?? '').trim());
const words = (row:Row,fields:string[]) => [...new Set(fields.map(f=>row[f])
  .filter(v=>typeof v==='string' || typeof v==='number').map(v=>String(v).trim()).filter(Boolean))];

export const noVariance = '本期没有可核对的预实差异。请先确认实际和预算资料及报告口径，再在「财务分析 → 预实差异」选择「利润为什么没达预算」，核对问题后手动发送。';
export function varianceProblem(w:Workspace) {
  if (!w.period || !w.task || w.task.id!==w.period.task_id) return '请先在首页选择本期月度任务，再核对预实差异。';
  if (w.readOnly || w.mobile || !canEdit(w.session.user.role) || w.session.user.organizations?.length ||
      (w.task.lifecycle_status && w.task.lifecycle_status!=='active') ||
      (!w.period.sample && w.periods.windows.some(p=>p.period===w.period!.period && p.version>w.period!.version)))
    return '请在电脑上使用有权限的财务账号，切换到当前版本后核对预实差异。';
}

export function currentVariances(w:Workspace) {
  if (varianceProblem(w) || !w.state) return [];
  const analyses = new Map(w.state.analyses.map(a=>[a.id,a]));
  return budgetVariances(w.state,w.period?.currency).flatMap(entry=>{
    const {row,run,index}=entry;
    const analysis=analyses.get(run.analysis_id);
    const owner=(run as typeof run & {period_result_id?:string}).period_result_id;
    if (!run.output_hash || run.task_id!==w.task?.id || (owner && owner!==w.period?.id) || run.review_status==='rejected' ||
        !matchesPage('fin/variance',analysis,run) || !currentBusinessRun(w,run) ||
        (row.actual_scenario && !/^(actual|实际|实绩)$/i.test(String(row.actual_scenario)) &&
          row.actual_scenario!==run.finance_scope?.actual?.scenario)) return [];
    const sides=[row,row.actual_scope,row.baseline_scope] as (Row|undefined)[];
    if (sides.some(side=>(side?.period && side.period!==w.period?.period) ||
        (side?.currency && side.currency!==w.period?.currency))) return [];
    const scope=dimensions.map(group=>words(row,group));
    const keys=words(row,metrics);
    const names=keys.flatMap(key=>[key,...(Object.hasOwn(accounts,key) ? accounts[key] : [])]);
    const title=Object.hasOwn(accounts,keys[0]) ? accounts[keys[0]][0] : keys[0] ?? '预实差异';
    const label=[...scope.flat(),title,...words(row,['period','currency','unit']),`第 ${index+1} 行`,run.id.slice(0,8)].join(' · ');
    const measures=Object.keys(columns).filter(key=>numeric(row[key]) && (key!=='contribution' || !numeric(row.profit_impact)));
    const column=measures.includes('amount_change')?'amount_change':entry.column;
    return [{...entry,scope,names,label,measures,column}];
  });
}
export type VarianceRow = ReturnType<typeof currentVariances>[number];
export const measureName=(column:string)=>columns[column];

type Ref = {dataset_id:string; row_index:number; source_locator?:{preview_available?:boolean; kind?:string; excel_range?:string; source_row?:number}};
export function varianceEvidence({row,run}:BudgetRow,column:string):Ref[] {
  // A total can cite the whole group. Never present the other side as evidence for a missing input.
  const specific=(row.evidence as Row | undefined)?.[column];
  const refs=specific ?? (column==='actual' || column==='baseline' ? [] : row.source_rows);
  const bound=new Set(Object.values(run.bindings ?? {}));
  return Array.isArray(refs) && refs.every(r=>r && bound.has(r.dataset_id) && Number.isInteger(r.row_index) && r.row_index>0)
    ? refs : [];
}

export function varianceStepRow(rows:VarianceRow[],step:GuideStep,periodId?:string) {
  const p=step.params;
  return rows.find(r=>p.periodResultId===periodId && r.run.id===p.runId && r.run.output_hash===p.outputHash &&
    String(r.index)===p.row && r.measures.includes(p.column) && (step.kind!=='source' || varianceEvidence(r,p.column).length));
}

const normalize=(s:string)=>s.toLowerCase().replace(/\s+/g,'');
function matchingRows(rows:VarianceRow[],question:string) {
  let q=normalize(question).replace(/对利润的?影响|利润影响|利润贡献/g,'');
  const line=q.match(/第(\d+)行/);
  if (line) {
    rows=rows.filter(r=>r.index+1===Number(line[1]));
    q=q.replace(line[0],'');
  }
  // Prefer a full name over its substring, but retain each explicitly named alternative.
  for (let level=0; level<=dimensions.length; level++) {
    const termsFor=(r:VarianceRow)=>r.scope[level] ?? r.names;
    const terms=[...new Set(rows.flatMap(termsFor).map(normalize))].sort((a,b)=>b.length-a.length);
    const hits=terms.filter(term=>{
      if (!q.includes(term)) return false;
      q=q.replaceAll(term,' ');
      return true;
    });
    if (hits.length) rows=rows.filter(r=>termsFor(r).some(s=>hits.includes(normalize(s))));
  }
  // Unrecognized qualifiers must not silently narrow to an unrelated, unique row.
  const rest=q.replace(/带我|帮我|请|想|我要|去|看一下|看看|一下|查看|打开|定位到?|找到?|查找|核对|核实|分析|解释|追溯|溯源|追踪|下钻|看|查|显示|列出|筛选/g,'')
    .replace(/本期|本月|当月|当前|这个|这项|全部|所有|项目|科目|公司|哪个|哪些|最大|金额|变化|预实|预算|实际|执行|对比|偏差|差异|差额|差距|利润桥/g,'')
    .replace(/来源|证据|依据|来自|哪里|在哪|出处|原始|原格|原表|单元格|明细|原行|数据|数字|数值|数|行|结果|为什么|怎么|没有|没|达到?|原因|准备|草稿|的问题|的|了|与|和|及|[\s\p{P}]/gu,'');
  if (rest || !rows.length) return [];
  if (!question.includes('最大')) return rows;
  const [whole,fraction]=rows[0].value;
  return rows.filter(r=>r.value[0]===whole && r.value[1]===fraction);
}

export async function varianceTargets(w:Workspace,question:string):Promise<GuideTarget[]> {
  const problem=varianceProblem(w);
  if (problem || !w.period) throw new Error(problem);
  if (!w.state) throw new Error('正在读取本期分析，请稍后再核对预实差异。');
  const rows=currentVariances(w);
  if (!rows.length) throw new Error(noVariance);
  const q=normalize(question);
  const matches=matchingRows(rows,q);
  if (!matches.length) throw new Error('本期预实差异没有匹配的项目或科目。请在「财务分析 → 预实差异」核对差异行名称和范围。');
  const source=/来源|原格|原表|原行|单元格|出处|证据|溯源|追溯|下钻|明细|来自|依据/.test(q);
  const targets:GuideTarget[]=[];
  for (const candidate of matches) {
    const {run,row,index,measures,label}=candidate;
    const column=/利润影响|对利润的?影响|利润贡献/.test(q) ? (measures.includes('profit_impact')?'profit_impact':'contribution') :
      /实际(?:金额|数|值|的?来源|的?原格)/.test(q) ? 'actual' :
      /预算(?:金额|数|值|的?来源|的?原格)/.test(q) ? 'baseline' : candidate.column;
    if (!measures.includes(column) || (source && !varianceEvidence(candidate,column).length)) continue;
    targets.push({kind:source?'source':'variance',page:'fin/variance',
      label:`${label} · ${measureName(column)} ${row[column]}${source?' · 来源':''}`,
      params:{runId:run.id,row:String(index),column,periodResultId:w.period.id,outputHash:run.output_hash!},
      instruction:source?'核对来源行与原表位置。选择原格可打开相应资料。':'核对实际、预算和利润影响。可查看来源或准备核对草稿，发送前请复核。'});
  }
  if (!targets.length) throw new Error('所选差异缺少该项金额或对应来源。请在「预实差异」核对实际和预算资料的范围及缺项。');
  return targets;
}
