import registry from '../../../../foundry/resources/guided_pages.json';
import type { Workspace } from '../api.js';
import { pages, canEdit, type PageId } from '../menu.js';
import type { GuidePlan, GuideTarget } from './contract.js';
import { issueTargets } from './issues.js';
import { collectionTargets } from './collection.js';
import { varianceTargets } from './variance.js';

const destinations = pages.filter(p => registry.page.includes(p.id));
export const view = (page:PageId, instruction?:string):GuideTarget =>
  ({kind:'page',page,label:pages.find(p=>p.id===page)!.title,instruction});

export function available(w:Workspace) {
  return !w.mobile && !w.session.user.organizations?.length && !w.readOnly && canEdit(w.session.user.role)
    && w.page.section !== 'topics';
}

export function validate(w:Workspace, target:GuideTarget) {
  if (!registry[target.kind]?.includes(target.page)) throw new Error('此操作不在允许的页面范围内。');
  const admin = target.kind==='admin';
  if (w.session.user.organizations?.length || (admin ? w.session.user.role!=='admin' : !available(w)))
    throw new Error('当前身份或版本不支持此操作，请切换到有权限的最新版本。');
  if (admin) return;
  if ((!w.task || !w.period) && !['home','data','data/prepare'].includes(target.page))
    throw new Error('请先选择有效的月度资料，或在首页打开示例。');
  if (target.page.startsWith('ops') && w.basis?.status!=='confirmed')
    throw new Error('本期财务基数尚未确认，请先由财务经理核对。');
}

export function practice():GuidePlan {
  return {title:'跟着做 · 回款健康', steps:[
    {...view('data/issues','在问题清单中展开一条异常，查看原始位置和影响范围。'),exercise:'issue'},
    view('fin/basis','核对收入、成本和应收基数。未确认时请联系财务经理。'),
    view('ops/health','对照回款与损益，找出影响现金回收的项目。'),
    {...view('ops/aging','在账龄对象中选择「与账面核对」，查看三类合计和一年以上的差额。'),exercise:'reconcile'},
    view('reports','查看看板的数字来源和认可状态，区分实际结果和情景。'),
  ]};
}

export function briefing(w:Workspace):GuidePlan {
  const steps = [view('data/issues','先查看影响本期数字的异常，记录尚未核实的事项。')];
  if (w.basis?.status==='confirmed') {
    steps.push(view('ops/gap','检查收缴偏差的比较口径，缺少预算时保留缺口。'),
      view('ops/cash','核对现金流预测的期间和假设。'));
  } else steps.push(view('fin/basis','经营分析暂不可用。可以继续准备草稿，标明尚未核实的数字。'));
  steps.push(view('fin/variance','对比实际与预算，检查主要科目的差异和依据。'));
  steps.push({kind:'brief',page:'reports',label:'经营会汇报草稿',instruction:'核对引用和缺失项，编辑本地草稿。离开前请保留需要的内容。'});
  return {title:'准备经营汇报',steps};
}

export function single(target:GuideTarget):GuidePlan {
  return {title:target.label,steps:[target]};
}
export const shortcuts = ['核对数据问题','查看整改跟踪','收缴偏差','预算差异','带我学回款健康','准备经营汇报'];

const inquiry = /数据问题|异常|账单无对应房产|无效日期|不符|整改|治理|逾期|待复核|作废单|红字冲销|核销|重复发生/;
const collecting = /收缴负?偏差|收缴量差|收缴差异|收缴率差|收缴率.*(?:下降|下滑|降幅|跌幅)|收缴缺口|收缴差额|实际账单|收缴.*账单|收缴.*预算/;
const variance = /预实|预算差异|预算偏差|预算执行|实际.*预算|(?:利润|收入|成本|费用).*预算/;

export function fallbackPage(q:string) {
  if (inquiry.test(q)) return view('data/issues');
  if (collecting.test(q)) return view('ops/gap');
  if (variance.test(q)) return view('fin/variance');
}

function currentPeriod(w:Workspace, input:string) {
  const selected = w.period;
  return input.replace(/(?:(\d{4})[-年/]|(今年|去年))?(1[0-2]|0?[1-9])月|(?:\d{4}-\d{2})\b/g, (match,year,relative,month)=>{
    const y=year ?? (relative ? new Date().getFullYear()-(relative==='去年'?1:0) : selected?.period.slice(0,4));
    const period=month ? String(y)+'-'+String(month).padStart(2,'0') : match;
    if (selected?.period!==period) throw new Error('所选期间与问题不一致，请先在顶部切换至 '+period+'，再查找。');
    return '';
  }).trim();
}

export async function findPlans(w:Workspace, input:string):Promise<GuidePlan[]> {
  const q=currentPeriod(w,input.normalize('NFKC').trim());
  if (!q) return [];
  if (/重置密码|切换身份|禁用成员|变更权限|自动.{0,4}(发送|导入|导出|审批|确认|提交|发布|签发|核销|删除)|^(请|帮我|请帮我)?(核销|发布|审批|签发|删除|上传|导出|保存|发送|确认基数)/.test(q))
    throw new Error('引导只能查看和准备草稿。敏感操作须由本人在业务页面完成。');
  if (!available(w)) throw new Error('请使用有权限的财务身份打开当前月度版本。');
  const actions = q.split(/[,，]?\s*(?:然后|接着|最后|再(?=看|核对|打开|查看|到|去))\s*/).filter(Boolean);
  if (actions.length>1) {
    if (actions.length>6) throw new Error('请分批核对，每次最多安排六个步骤。');
    const steps:GuideTarget[]=[];
    for (const action of actions) {
      const options=await findPlans(w,action.replace(/^先/, ''));
      if (options.length!==1 || options[0].steps.length!==1 || options[0].steps[0].kind==='brief')
        throw new Error('“'+action+'”没有唯一目标。请单独查找并选择记录。');
      steps.push(options[0].steps[0]);
    }
    return [{title:'按顺序核对',steps}];
  }
  if (/(练习|教学|教我|跟着做|带我学|培训)/.test(q)) return [practice()];
  if (/经营会|经营汇报|汇报材料|汇报草稿|准备汇报/.test(q)) return [briefing(w)];
  const exact = destinations.find(p=>p.title===q.replace(/^(请|帮我|带我|去|打开|前往|查看)+/, ''));
  if (exact && !shortcuts.includes(q)) return [single(view(exact.id))];
  const suggested = fallbackPage(q);
  if (suggested) {
    validate(w,suggested);
    const resolver = suggested.page==='data/issues' ? issueTargets : suggested.page==='ops/gap' ? collectionTargets : varianceTargets;
    const choices = await resolver(w,q);
    if (!choices.length) throw new Error('本版没有匹配记录，请检查筛选条件、资料和计算结果。');
    return choices.map(single);
  }
  const keyword = q.replace(/^(请|帮我|带我|去|打开|前往|查看|看看|核对|定位)+/, '').trim();
  return keyword ? destinations.filter(p => p.title.includes(keyword) || keyword.includes(p.title) || p.group.includes(keyword))
    .map(p=>single(view(p.id))) : [];
}
