import { createContext, useContext, type ReactNode } from 'react';
import { Button } from '@/components/ui/button.js';
import type { AnalysisRun } from '../bridge.js';
import type { FinanceRef } from '../types/financeContext.js';
import type { Workspace } from './api.js';
import { kindOf, succeeded, themeOf } from './analysis.js';
import { canEdit } from './menu.js';

// The page supplies the workspace. Shared result components outside the Web app have no such binding.
const BusinessWorkspace = createContext<Workspace | undefined>(undefined);
export function BusinessAskProvider({w, children}:{w:Workspace; children:ReactNode}) {
  return <BusinessWorkspace.Provider value={w}>{children}</BusinessWorkspace.Provider>;
}
export const useBusinessWorkspace = () => useContext(BusinessWorkspace);

const questions = {
  intake: ['intake','检查这份套表','请核对这份资料的期间、组织、币种、单位及表头。哪些指标可直接计算，哪些只能估算，还缺哪些来源？请指出待核对的表和列。'],
  variance: ['variance','核对预实差异','请核对实际与预算或其他对照的范围、期间、币种和单位，列明两侧出处。各项贡献与总差额能否闭合？请列出残差和缺项。有依据时拆分价格、数量和结构影响，缺少证据时只说明金额变化和待核原因。'],
  contract: ['contract','核对合同到收款','请按项目和合同键核对起费日、应计、开账、开票、入账及收款。重复合同、一对多和未匹配项分别列示，只有可唯一匹配的记录才算差额。哪些还需核实才能认定漏计费？'],
  aging: ['aging','核对账龄可比性','请核对统计日、分档口径和同一债项的可比性，说明样本量、可追踪比例和历史缺口。区分真实回款、账龄重置、调账与换码。证据不足时请列出所需资料。'],
  provision: ['aging','复核准备测算','请核对账龄余额、经理确认的计提政策、生效期、分档及账面准备来源，解释估算与账面的差额。缺档或政策未确认时只列出缺口，不代填比例，不确认政策或过账。'],
  cash: ['cash','核对资金时点','请按实际收付时点核对期初可用现金、到账、刚性付款与受限资金，找出最早出现缺口的周及其金额。区分账期、预收释放和新增现金，列明经理已保存的假设及缺项，不自行设定冲击幅度。'],
  health: ['collection','核对回款指标','请核对所选指标的口径、财务基数和来源，区分当期收缴、清欠、预收释放与实际到账。说明哪些变化有证据，哪些仍需核实。'],
  scenario: ['cash','核对测算依据','请仅复核所选运行的基数、指标和经理已保存的假设，列出可复算的情景与缺失条件。未保存的页面试算不在引用范围内，请勿推断目标、成本或回收率，也不要把预测当成实绩。'],
  source: ['custom','核对数字来源','请核对所选数字的原始资料、行列、期间、计量单位及计算口径，标明可核验部分和证据缺口。'],
  report: ['report','整理成文稿','请根据所选计算起草可编辑的经营分析文稿，分别列出有依据的事实、算术归因、假设和待核判断，保留引用，不签发。'],
} as const;
type Topic = keyof typeof questions;

export function runTopic(w:Workspace, run:AnalysisRun): Topic {
  const kind = kindOf(w.state?.analyses.find(a=>a.id===run.analysis_id),run);
  switch (kind) {
    case 'contract_to_cash': return 'contract';
    case 'receivables_aging': case 'owner_aging': case 'related_aging': return 'aging';
    case 'provision_matrix': return 'provision';
    case 'cash_13_weeks': case 'industry_stress': case 'linked_statements': case 'three_statement': return 'cash';
    case 'collection_health': case 'collection_rate': return 'health';
    case 'driver_model': case 'collection_forecast': case 'what_if': case 'goal_seek': case 'sensitivity': return 'scenario';
    case 'management_pnl': case 'variance': case 'price_quantity': return 'variance';
    default: return w.page.id==='fin/pnl' || w.page.id==='fin/variance' ? 'variance' : 'source';
  }
}

export function canAskBusiness(w:Workspace,run?:AnalysisRun) {
  if (!w.ask || !w.task?.id || w.readOnly || w.mobile || !canEdit(w.session.user.role) || w.session.user.organizations?.length) return false;
  const analysis = run && w.state?.analyses.find(a=>a.id===run.analysis_id);
  if ((w.page.section==='ops' || themeOf(analysis,run)==='operations') && w.basis?.status!=='confirmed') return false;
  return !run || currentBusinessRun(w,run);
}

export function currentBusinessRun(w:Workspace,run:AnalysisRun) {
  const stamped = run as AnalysisRun & {basis_outdated?:boolean; finance_basis_id?:string};
  if (!succeeded(run) || !run.id || (run.task_id && run.task_id!==w.task?.id) || stamped.basis_outdated ||
      (stamped.finance_basis_id && (w.basis?.status!=='confirmed' || stamped.finance_basis_id!==w.basis.id))) return false;
  const replaced = w.state?.superseded_datasets;
  if (!replaced?.length) return true;
  const bindings = run.bindings ?? w.state?.analyses.find(a=>a.id===run.analysis_id)?.bindings;
  return !Object.values(bindings ?? {}).some(id=>replaced.includes(id));
}

type Action = {
  w?:Workspace; topic?:Topic; children?:ReactNode; question?:string; disabled?:boolean;
  variant?:'link'|'outline'|'default'; size?:'sm'|'default'; onOpen?:()=>void;
};

export function BusinessAsk({w,refs,topic='source',children,question,disabled,variant='link',size,onOpen}:Action & {refs:FinanceRef[]}) {
  const workspace=useBusinessWorkspace();
  const active=w ?? workspace;
  if (!active || !refs.length || !canAskBusiness(active)) return null;
  const [scene,label,prompt]=questions[topic];
  return <Button type="button" variant={variant} size={size} disabled={disabled} title="带上所选来源，编辑问题后再发送" onClick={()=>{
    onOpen?.();
    void active.ask(question ?? prompt,undefined,{context:{scene,refs}});
  }}>{children ?? label}</Button>;
}

export function RunAsk({w,run,row,column,extra=[],topic,...action}:Action & {
  run:AnalysisRun; row?:number; column?:string; extra?:FinanceRef[];
}) {
  const workspace=useBusinessWorkspace();
  const active=w ?? workspace;
  if (!active || !canAskBusiness(active,run)) return null;
  const source=row===undefined ? undefined : run.result?.rows[row];
  if (row!==undefined && !source) return null;
  // Only a numeric measure may be resolved as a cell. Source tracing still supports dates and text.
  if (column && !/^[-+]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(String(source?.[column] ?? '').trim())) return null;
  const ref:FinanceRef={kind:'run',runId:run.id,...(row!==undefined?{row}:{}),...(column?{column}:{})};
  return <BusinessAsk w={active} topic={topic ?? runTopic(active,run)} refs={[ref,...extra]} {...action}/>;
}
