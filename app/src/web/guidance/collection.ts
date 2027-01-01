import { request, type Workspace } from '../api.js';
import { canEdit } from '../menu.js';
import type { GuideStep, GuideTarget } from './contract.js';

const parts = {difference:'差异',volume:'量差',rate:'率差',due:'实际应收',paid:'实际已收'} as const;
type Part = keyof typeof parts;
const dimensions = ['project','city','level','segment','stage'] as const;
type Dimension = typeof dimensions[number];
type Detail = Record<string,unknown> & {
  budget_cells?: Record<string,string[]>;
  budget_rows?: (string | number)[];
  components?: Record<string,unknown>;
};
export type GapResult = {
  comparison?: string;
  details?: Detail[];
  budget_source?: {sheet:string;year:string;dataset_id:string};
};
export type GapRun = {
  id:string; as_of:string; tool?:string; task_id?:string; period_result_id?:string; finance_basis_id?:string;
  basis_outdated?:boolean; drill_available?:boolean; result:GapResult;
};
type Scope = {taskId:string; windowId?:string; basisId?:string; asOf?:string};
const gapPage = '经营分析 → 收缴偏差';
const noBudget = '此项没有已保存的预算来源。请到「数据 → 数据问题」确认收缴预算，再到「收缴偏差」选择收缴预算作为对照。';
const noBills = '此项没有可下钻的实际账单。请到「收缴偏差」核对所选项目、阶段和实际应收。';

function runProblem(run:GapRun | undefined, scope:Scope) {
  if (!run?.id) return '当前期间没有已保存的收缴偏差结果。请到「'+gapPage+'」选择对照并运行测算。';
  if (run.tool!=='gap' || run.task_id!==scope.taskId || !scope.windowId || run.period_result_id!==scope.windowId)
    return '收缴结果与当前任务或期间版本不符。请到「'+gapPage+'」重新选择。';
  if (scope.asOf && run.as_of!==scope.asOf)
    return '结果统计日与当前期间不符。请到「收缴偏差」核对统计日并重新测算。';
  if (run.basis_outdated || !run.finance_basis_id || !scope.basisId || run.finance_basis_id!==scope.basisId)
    return '收缴结果与当前财务基数不符。请到「财务分析 → 财务基数」核对后，在「收缴偏差」重新测算。';
  if (!run.result?.details?.length) return '已保存结果没有逐项对照。请到「'+gapPage+'」核对收费明细和预算覆盖。';
}

function value(row:Detail, key:Dimension) {
  return String(row[key] ?? '');
}

function hasAmount(row:Detail, part:Part) {
  const amount=row[part];
  return (typeof amount==='number' || typeof amount==='string' && amount.trim()!=='') && Number.isFinite(Number(amount));
}

function evidenceProblem(run:GapRun, row:Detail, view:string) {
  if (view==='bills' && (!run.drill_available || !hasAmount(row,'due'))) return noBills;
  if (view==='budget' && (!run.result.budget_source?.sheet ||
      !(row.budget_rows?.length || Object.values(row.budget_cells ?? {}).some(cells=>cells.length)))) return noBudget;
}

// Check the fresh period result again at display time. The index alone cannot identify a row after a rerun.
export function gapStepProblem(run:GapRun | undefined, scope:Scope, step:GuideStep) {
  const problem=runProblem(run,scope);
  if (problem || !run) return problem;
  const {params:p}=step;
  const row=run.result.details?.[Number(p.index)];
  if (p.tool!=='gap' || p.runId!==run.id || !/^(0|[1-9]\d*)$/.test(p.index) || !row ||
      !['row','budget','bills'].includes(p.view) || dimensions.some(k=>value(row,k)!==p[k]))
    return '所选收缴结果或项目行已变化。请回到「收缴偏差」重新选择。';
  if (p.part ? !Object.hasOwn(parts,p.part) || !hasAmount(row,p.part as Part) : p.view!=='budget')
    return '所选收缴分项已失效。请回到「收缴偏差」重新选择。';
  return evidenceProblem(run,row,p.view);
}

function selectedRows(rows:Detail[], q:string) {
  const name=(row:Detail,key:Dimension)=>value(row,key).normalize('NFKC').trim().toLowerCase();
  let choices=rows.map((row,index)=>({row,index}));
  // Consume full dimension names first, so 云庭二期 doesn't also select 云庭.
  let rest=q;
  for (const field of ['project','city','segment'] as const) {
    const names=[...new Set(rows.map(row=>name(row,field)).filter(v=>v && rest.includes(v)))];
    const matches=names.sort((a,b)=>b.length-a.length).filter(v=>{
      if (!rest.includes(v)) return false;
      rest=rest.replaceAll(v,' ');
      return true;
    });
    if (matches.length) choices=choices.filter(({row})=>matches.includes(name(row,field)));
  }
  if (rest.includes('项目')) choices=choices.filter(({row})=>row.level==='项目');
  const history=/历史|清欠|往年欠费/.test(rest);
  const current=/当期|本期/.test(rest);
  if (history!==current) choices=choices.filter(({row})=>row.stage===(history?'历史欠费':'当期'));
  // Unknown project text must not silently turn a scoped request into a global ranking.
  const terms=rest
    .replace(/请问|请|帮我|给我|带我|一下|打开|查找|找到?|查看?|看看?|定位|显示|筛选|列出|哪些|哪个|什么|多少|怎么|如何|为什么|核对|核查|取证|追溯|下钻|选择/g,' ')
    .replace(/详情|明细|来源|原始?行|原表|单元格|行号|出处|依据|证据|目标|在哪|来自|哪里|哪行|所有|全部|本期|当期|历史欠费|历史欠款|历史|清欠|往年欠费|实际|收缴率差异?|收缴率?|预算表?|账单|应收|已收/g,' ')
    .split(/率差|量差|偏差|差异|差额|缺口|下降|少收|未达标|拖累|最大|最多|最差|最严重|最负|最低|项目|城市公司|业态|[各负的及和与或是中有吗呢了到去个第几比哪]|[\s\p{P}]+/u).filter(Boolean);
  if (terms.length) choices=choices.filter(({row})=>terms.every(term=>dimensions.some(k=>name(row,k).includes(term))));
  if (!choices.length) throw new Error('未找到匹配的项目或阶段。请到「收缴偏差 → 逐项对照」核对项目、业态和阶段。');
  return {choices,intent:rest};
}

export async function collectionTargets(w:Workspace,question:string):Promise<GuideTarget[]> {
  if (w.readOnly || w.mobile || !canEdit(w.session.user.role) || w.session.user.organizations?.length)
    throw new Error('当前身份不能查看收缴明细。请联系工作空间管理员核对权限。');
  if (!w.period || !w.task || w.task.id!==w.period.task_id || (w.task.lifecycle_status && w.task.lifecycle_status!=='active'))
    throw new Error('请先在首页选择对应的月度任务和期间版本，再查看收缴偏差。');
  if (!w.period.sample && w.periods?.windows.some(p=>p.period===w.period!.period && p.version>w.period!.version))
    throw new Error('所选期间已有新版本。请在首页选择最新版本，再核对收缴偏差。');
  if (w.basis?.status!=='confirmed' || !w.basis.id)
    throw new Error('财务基数尚未确认。请先到「财务分析 → 财务基数」核对。');
  const decline=/收缴率.*(?:下降|下滑|降幅|跌幅)|(?:降幅|跌幅).*收缴率/.test(question);
  const path='/api/tasks/'+encodeURIComponent(w.task.id)+'/collection/gap?'+new URLSearchParams({window_id:w.period.id});
  type Change={declined:boolean;rank:number;points:string};
  const {last,rateChanges}=await request<{last?:GapRun;rateChanges?:Record<number,Change>}>(path+(decline?'&rate_changes=true':''));
  const problem=runProblem(last,{taskId:w.task.id,windowId:w.period.id,basisId:w.basis.id,asOf:w.period.as_of});
  if (problem || !last) throw new Error(problem);
  const compare=last.result.comparison;
  if ((decline && !rateChanges) || (/同比|上年同期/.test(question) && compare!=='year') ||
      (/环比|上期/.test(question) && compare!=='previous'))
    throw new Error('对照口径不匹配。请在收缴偏差中先选择上年同期或上期并完成测算。');
  const normalized=question.normalize('NFKC').trim().toLowerCase()
    .replace(/同比|环比|上年同期|上期|相关|降幅|跌幅|下滑/g,' ');
  const {choices:matched,intent:q}=selectedRows(last.result.details!,normalized);
  if (/预算/.test(q) && !last.result.budget_source) throw new Error(noBudget);
  const bills=/账单|下钻|实际(?:来源|明细|原始?行)|应收明细/.test(q);
  const budget=/预算.*(?:来源|原始?行|原表|出处|单元格|行号|取证|依据|证据|在哪|来自|哪行)|预算表|核对预算|查看预算$/.test(q);
  const views=budget && /账单/.test(q)?['bills','budget']:[budget?'budget':bills?'bills':'row'];
  const metrics:Part[]=[];
  if (/率差/.test(q)) metrics.push('rate');
  if (/量差/.test(q)) metrics.push('volume');
  if (/实际应收|应收账单/.test(q)) metrics.push('due');
  if (/实际已收|已收账单/.test(q)) metrics.push('paid');
  const worst=/最大|最多|最差|最严重|最负|最低/.test(q);
  let choices=matched;
  if (decline) {
    choices=choices.filter(({index})=>rateChanges?.[index]?.declined);
    if (!choices.length) throw new Error('所选范围没有可比的收缴率下降记录。请核对当期与对照期的应收和已收。');
    if (worst) {
      const rank=choices.reduce((best,{index})=>Math.min(best,rateChanges![index].rank),Infinity);
      choices=choices.filter(({index})=>rateChanges![index].rank===rank);
    }
    metrics.push('paid');
  } else if (worst || /负偏差|负差异|少收|未达标/.test(q)) {
    const key=metrics.length===1 && (metrics[0]==='rate' || metrics[0]==='volume') ? metrics[0] : 'difference';
    choices=choices.filter(({row})=>hasAmount(row,key) && Number(row[key])<0);
    if (!choices.length) throw new Error('当前范围没有可比较的负'+parts[key]+'。请在「收缴偏差 → 逐项对照」核对对照口径与缺项。');
    if (worst) {
      const min=choices.reduce((v,{row})=>Math.min(v,Number(row[key])),0);
      choices=choices.filter(({row})=>Number(row[key])===min);
    }
  }
  const targets:GuideTarget[]=[];
  for (const {row,index} of choices) for (const view of views) {
    if (evidenceProblem(last,row,view)) continue;
    const scope=Object.fromEntries(dimensions.map(k=>[k,value(row,k)]));
    const name=[...new Set([scope.level,scope.city,scope.project,scope.segment,scope.stage].filter(Boolean))].join(' · ');
    const instruction=view==='budget'?'核对已保存对照的预算工作表和来源位置。':view==='bills'?
      '对照所选分项的实际账单。展开「原始行」可核对源文件中的记录。':'核对选中金额和对照口径。点击实际金额可查看计入的账单。';
    const fallback=(['difference','rate','paid','due'] as const).find(k=>hasAmount(row,k));
    for (const part of metrics.length?metrics:[fallback]) {
      if (part ? !hasAmount(row,part) : view!=='budget') continue;
      const label=[name || '第 '+(index+1)+' 项',
        decline && (compare==='year'?'同比':'比上期') + ' ' + rateChanges![index].points + ' 个百分点',
        part && parts[part]+' '+row[part]+' 元',
        view==='budget'?'预算来源':view==='bills'?'实际账单':''].filter(Boolean).join(' · ');
      targets.push({kind:'collection',page:'ops/gap',label,instruction,
        params:{tool:'gap',runId:last.id,index:String(index),view,...scope,...(part?{part}:{})}});
    }
  }
  if (!targets.length) throw new Error(budget?noBudget:bills?noBills:
    '所选范围没有可核对的分项。请到「收缴偏差 → 逐项对照」查看缺项说明。');
  return targets;
}
