import registry from '../../../foundry/resources/tool_contracts/scenes.json';
import { Button } from '@/components/ui/button.js';
import { FollowPractice } from '../views/guide/FollowPractice.js';
import { useGuidance } from './guidance/contract.js';
import { available, practice } from './guidance/plans.js';
import { TEMPLATES } from '../views/analysis/dashboardTemplates.js';
import { pages, sections, type PageId } from './menu.js';
import { useRead, unwrap, type Workspace } from './api.js';

export const lessons: {title:string;appliesTo:PageId;body:string}[] = [
  {title:'从华宸物业 8 月开始',appliesTo:'data',body:'点「打开示例」，进入华宸物业 8 月。使用自己的数据时，一次选择全套文件，填写期间、截至日、币种、单位和来源系统。审后调整请重新导入并切换到新版本。'},
  {title:'核对资料与导入问题',appliesTo:'data/issues',body:'检查未识别列、缺少的台账和受影响的金额。到「表结构」核对提议，再到「业务明细」补充应收、实收和房产主数据。'},
  {title:'确定报告口径',appliesTo:'fin/scope',body:'核对组织、情景、期间和单位。在「科目映射」把科目对应到管理口径，保存本次分析范围。'},
  {title:'算管理损益',appliesTo:'fin/pnl',body:'选实际和预算资料，在「范围与计算」运行管理利润表。点金额追溯来源，调整只用于管理口径。'},
  {title:'看预算差异',appliesTo:'fin/variance',body:'选择比较期间并计算预实差异。回到财务概览，点「为什么」，核对助手引用的行列后再采用解释。'},
  {title:'估算坏账准备',appliesTo:'fin/provision',body:'先在业务明细生成账龄底表。按组合、分档提议计提政策，经理确认后再测算。估算和分录草稿均不会过账。'},
  {title:'确认财务基数',appliesTo:'fin/basis',body:'从成功运行选取实际数。核对每项来源和单位，提议后由财务经理确认。期间版本更新时重新确认。'},
  {title:'检查经营风险',appliesTo:'ops/health',body:'财务基数确认后，打开回款健康查看风险雷达，再看应收账龄、收费与收缴、合同到收款及现金预测。遇到旧基数标记时先重算。'},
  {title:'从项目查到账单',appliesTo:'ops/aging',body:'切换小业主、关联方、机构客户，选择城市和项目。经理和分析师可以继续查看房产与账单。在「与账面核对」检查差额。'},
  {title:'发布专题结论',appliesTo:'topics',body:'创建「华东利润」，引用 8 月的月结结果，在专题内分析。到「文稿」归档图表，再从「概要」发布到所选期间。'},
  {title:'整理汇报',appliesTo:'reports',body:'先看财务结果，再看经营情况。核对卡片来源、认可后进入汇报模式，或导出一页纸。已发布文稿和历史版本可在汇报中查看。'},
  {title:'运行勾稽与处置差异',appliesTo:'close/controls',body:'选择已确认的控制并运行。华宸物业 8 月示例的参考数为 83 条控制、79 条相符、4 处差异。以当前运行记录为准。到「差异处置」核对原因、处置和复核人。'},
  {title:'银行对账与分录',appliesTo:'close/reconcile',body:'选择银行对账，在右侧助手核对资料和指令后发送。到「分录与交易复核」起草计提或折旧分录，交给经理复核。'},
  {title:'滚动到下月',appliesTo:'close/roll',body:'选 8 月套表，指定 9 月，逐项核对期末到期初的映射。预览后生成并下载新副本，原套表保留。'},
];
export function Guide({w}:{w:Workspace}) {
  const guidance=useGuidance();
  const template = w.page.id==='library/projects'?'master-map-template-list':'report-template-list';
  const data = useRead(w.task && ['library/reports','library/projects'].includes(w.page.id) ? template+w.task.id : undefined, async()=>{
    const result = unwrap(await w.api.financeCall!(w.task!.id,template,{}));
    return (result.templates ?? []) as {label?:string;name?:string;template_id:string}[];
  });
  if (w.page.id==='library/skills') return <div className="wa-card">{registry.methods.map(([name,scene,shortcutId],i)=>
    <button className="wa-row" key={name} disabled={!w.task || w.readOnly} onClick={()=>void w.ask('请按财务方法 '+name+' 说明适用范围、所需资料和核对步骤。',undefined,
        {context:{scene,...(shortcutId && {shortcutId})}})}>F{String(i+1).padStart(2,'0')}　{name}</button>)}</div>;
  if (w.page.id==='library/boards') return <div className="wa-stack">{TEMPLATES.map(t=>
    <section key={t.id} className="wa-card"><h2>{t.title}</h2><p>{t.summary}</p><p>{t.needs}</p><Button variant="link" onClick={()=>w.go('reports')}>打开看板</Button></section>)}</div>;
  if (w.page.section==='library') return <section className="wa-card">
    {w.page.id==='library/reports' && <p>本月结论 → 财务结果 → 经营情况 → 风险与待决事项</p>}
    {data.error && <p role="alert">{data.error}</p>}
    {!data.data?.length && <p>当前没有可用的模板。</p>}
    {data.data?.map(t=><p key={t.template_id}>{t.label ?? t.name ?? t.template_id}</p>)}
    <Button variant="link" onClick={()=>w.go(w.page.id==='library/projects'?'ops/projects':'reports/drafts')}>打开模板管理</Button>
  </section>;
  return <div className="wa-stack">
    {guidance && available(w) && w.period && <section className="wa-card wa-stack">
      <h2>实操练习 · 回款健康</h2>
      <p>在当前期间练习核对异常和应收账龄。展开问题、切换账龄对象后，引导会检查结果。不会自动写入资料。</p>
      <Button variant="outline" onClick={()=>guidance.start(practice())}>开始回款练习</Button>
    </section>}
    <FollowPractice w={w}/>{lessons.map(({title,body,appliesTo},i)=>{
    const p = pages.find(row=>row.id===appliesTo)!;
    return <section key={title} className="wa-card">
      <h2>{String(i+1).padStart(2,'0')}　{title}</h2><p>{body}</p>
      <Button variant="link" disabled={!p.roles.includes(w.session.user.role)} onClick={()=>w.go(appliesTo)}>适用位置　{[...new Set([sections[p.section][1],p.group,p.title])].join(' › ')} →</Button>
    </section>;
  })}</div>;
}
