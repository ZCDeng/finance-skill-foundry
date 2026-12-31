import {
  RiHome5Line, RiFundsLine, RiPieChartLine, RiFolderOpenLine, RiSlideshowLine,
  RiDatabase2Line, RiToolsLine, RiBookOpenLine, RiSettings3Line, RiQuestionLine, RiUserLine,
} from '@remixicon/react';

export type Role = 'admin' | 'manager' | 'analyst' | 'viewer';
export type Candidate = 'A' | 'B' | 'C';
const everyone: Role[] = ['admin', 'manager', 'analyst', 'viewer'];
const staff: Role[] = ['admin', 'manager', 'analyst'];
const oversight: Role[] = ['admin', 'manager'];
export const canEdit = (role: Role) => role === 'manager' || role === 'analyst';
export const roleName = { admin: '组织管理员', manager: '财务经理', analyst: '财务分析师', viewer: '只读查看者' };
export const candidates = { C: 'C · 主题与专题（推荐）', B: 'B · 仅主题', A: 'A · 任务优先' };

export const sections = {
  home: ['工作', '首页', RiHome5Line, everyone],
  fin: ['分析', '财务分析', RiFundsLine, everyone],
  ops: ['分析', '经营分析', RiPieChartLine, everyone],
  topics: ['分析', '专题', RiFolderOpenLine, staff],
  reports: ['交付', '汇报', RiSlideshowLine, everyone],
  data: ['数据与核对', '数据', RiDatabase2Line, staff],
  close: ['数据与核对', '月结工具箱', RiToolsLine, staff],
  library: ['资源', '方法库', RiBookOpenLine, staff],
  admin: ['资源', '管理', RiSettings3Line, oversight],
  guide: ['', '指南', RiQuestionLine, everyone],
  me: ['', '个人设置', RiUserLine, everyone],
} as const;
export type Section = keyof typeof sections;
export const sectionIds = Object.keys(sections) as Section[];

export function primaryMenu(candidate: Candidate, role: Role) {
  return sectionIds.filter(id => {
    if (!sections[id][3].includes(role)) return false;
    if (candidate === 'B') return id !== 'topics';
    return candidate !== 'A' || role === 'viewer' || !['fin','ops','data','close'].includes(id);
  });
}

function page<S extends Section, P extends string>(section: S, slug: P, title: string, group = title,
  tools = '', shortcuts = '', roles: Role[] = sections[section][3]) {
  const prefix = ['fin', 'ops', 'reports', 'close'].includes(section) ? '/w/:ws/p/:period/' :
    ['guide', 'me'].includes(section) ? '/' : '/w/:ws/';
  return {
    section, slug, title, group, icon: sections[section][2], roles,
    path: prefix + section + (slug ? '/' + slug : ''),
    id: (slug ? section + '/' + slug : section) as P extends '' ? S : `${S}/${P}`,
    tools: tools.split(' ').filter(Boolean), shortcuts: shortcuts.split(' ').filter(Boolean),
  };
}

// Order is shared by the left rail, tabs, command search and guide links.
export const pages = [
  page('home', '', '首页', undefined, 'month_brief month_brief_word'),
  page('fin', '', '财务概览', undefined, 'drilldown_fact open_source_locator prepare_explanation validate_explanation save_explanation_draft'),
  page('fin','scope','报告口径','口径与映射','finance-profile-confirm finance-profile-revoke finance_context_save finance_profile_status list_finance_context'),
  page('fin','map','科目映射','口径与映射','finance_map_save'),
  page('fin','pnl','管理利润表','管理损益','finance-metric-save run_metric','management-pnl'),
  page('fin','adjust','管理调整','管理损益','finance-adjustment-confirm finance-adjustment-save finance_adjustment_list'),
  page('fin','variance','预实差异','预算与差异','explain_variance','budget-bridge prior-period'),
  page('fin','volume','价量与结构分解','预算与差异','','price-volume'),
  page('fin','waterfall','差异瀑布','预算与差异'),
  page('fin','statements','三大报表比较','报表与比率'),
  page('fin','ratios','财务比率','报表与比率'),
  page('fin','provision','坏账准备测算','资产质量'),
  page('fin','migration','迁徙率','资产质量','roll_rate_run'),
  page('fin','policy','计提政策','资产质量'),
  page('fin','basis','财务基数'),
  page('fin','custom','自定义分析',undefined,'analysis-circle-select analysis-save analysis-script analysis-run analysis-state analysis_requirements_list analysis_requirements_save'),
  page('ops','','经营概览'),
  page('ops','health','回款健康','回款与应收','finance_scenario_run finance_scenario_save','collection-health'),
  page('ops','aging','应收账龄','回款与应收','','aging'),
  page('ops','collection','收缴率','收费与收缴','collection-rollup collection-rollup-list collection-run-list collection-state collection_run collection_run_read'),
  page('ops','advance','预收健康','收费与收缴','prepayment_run prepayment_threshold_propose prepayment-threshold-confirm'),
  page('ops','gap','收缴偏差','收费与收缴','collection_variance_run'),
  page('ops','bills','账单下钻','收费与收缴','collection-drill collection-drill-export'),
  page('ops','caliber','收缴率口径','收费与收缴','collection-caliber-confirm collection_caliber collection_caliber_propose'),
  page('ops','contracts','项目闭环','合同到收款','contract_to_cash_run','contract-to-cash'),
  page('ops','projects','项目对照表','合同到收款','master-map-confirm master-map-export master-map-import master_map_propose master_map_state'),
  page('ops','scale','经营规模'),
  page('ops','cash','13 周现金','现金与预测','','cash-13-weeks'),
  page('ops','drivers','驱动预测','现金与预测'),
  page('ops','statements','三表联动','现金与预测'),
  page('ops','targets','目标倒推与敏感性','目标与情景','','backsolve sensitivity-grid'),
  page('ops','scenarios','情景测算','目标与情景','','collection-scenario'),
  page('ops','stress','行业压力情景','目标与情景','property_stress_run'),
  page('ops','resources','催收资源测算','目标与情景','collection_effort_run'),
  page('ops','custom','自定义分析',undefined,'analysis-save analysis-script analysis-run'),
  page('topics','','专题列表'),
  page('topics',':id','概要'),
  page('topics',':id/data','资料'),
  page('topics',':id/fin','财务分析'),
  page('topics',':id/ops','经营分析'),
  page('topics',':id/drafts','文稿'),
  page('reports','','看板',undefined,'dashboard-carry dashboard-recompute dashboard-save dashboard-snapshot dashboard_read dashboard_propose dashboard_repair_propose dashboard_repair_read answer_cards','dashboard-cards dashboard-by-city'),
  page('reports','drafts','文稿',undefined,'finance-completion-recover finance-completion-recoveries analysis-draft chart_deliverable_save'),
  page('reports','export','导出与写回 Excel',undefined,'analysis-export workbook_apply workbook_bind workbook_inspect workbook_preview workbook_range_preview workbook_read'),
  page('reports','review','外部报告复核',undefined,'report-review'),
  page('reports','archive','归档与版本',undefined,'chart-deliverable-list chart-deliverable-open'),
  page('data','','月结结果',undefined,'finance_source_list finance_source_refresh'),
  page('data','details','业务明细','业务明细','detail-add detail-confirm detail-read detail_list detail_propose dataset-add dataset-read dataset-display-rename'),
  page('data','quality','收费数据质量','业务明细'),
  page('data','background','背景与判断',undefined,'finance_background_list finance_background_save'),
  page('data','structure','表结构',undefined,'structure-acknowledge structure-confirmation-list structure-reject structure-template-disable structure-withdraw structure_proposal_confirm structure_proposal_list structure_template_list','structure'),
  page('data','issues','数据问题',undefined,'data_issues_read data_issue_draft_note data-issue-accept'),
  page('data','prepare','资料准备',undefined,'finance_readiness','readiness'),
  page('close','','核对状态',undefined,'finance-close-status','close-walk'),
  page('close','controls','勾稽控制',undefined,'finance-control-settings-save finance-controls-confirm finance-controls-preview finance-controls-retire finance-controls-sources finance_controls_list finance_controls_propose finance_controls_run finance_controls_save','suggest-controls'),
  page('close','exceptions','差异处置',undefined,'finance-control-confirmation-sheet finance-control-disposition-review finance-control-disposition-save finance_control_finding_save'),
  page('close','reconcile','对账',undefined,'','bank-rec subledger-rec intercompany-rec'),
  page('close','journal','分录与交易复核',undefined,'finance-transaction-review-prepare finance-transaction-review-revoke finance-transaction-review-save','accrual-je depreciation-je'),
  page('close','roll','滚动到下月',undefined,'workbook-rollforward-apply workbook-rollforward-export workbook-rollforward-preview workbook-rollforward-template-save workbook-rollforward-templates'),
  page('close','health','公式体检',undefined,'workbook-health'),
  page('close','legacy','旧版期间流程',undefined,'create emit-brief import lock query-locked re-import record-questions record-reference workpaper'),
  page('library','','分析方法',undefined,'analysis-method-save analysis-method-apply'),
  page('library','skills','财务方法技能',undefined,'method-resource'),
  page('library','reports','报告模板',undefined,'report-template-publish report_template_apply report_template_list'),
  page('library','boards','看板模板'),
  page('library','projects','项目对照表模板',undefined,'master-map-template-delete master-map-template-disable master-map-template-list master-map-template-rename master-map-template-settings'),
  page('admin','','成员与角色',undefined,'','',['admin']),
  page('admin','approval','审批策略',undefined,'finance-rule-epoch-advance'),
  page('admin','audit','审计日志',undefined,'finance-rule-epoch-list'),
  page('admin','models','服务商管理','模型与推理服务','','',['admin']),
  page('admin','models/catalogue','模型目录','模型与推理服务','','',['admin']),
  page('admin','models/policy','调用策略','模型与推理服务','','',['admin']),
  page('admin','models/usage','使用情况','模型与推理服务','','',['admin']),
  page('admin','integrations','集成',undefined,'','',['admin']),
  page('admin','storage','存储与保留',undefined,'','',['admin']),
  page('guide','','指南'),
  page('me','','个人设置'),
  page('me','models','可用模型',undefined,'','',staff),
  page('me','subscriptions','个人订阅'),
];
export const assistantOnly = [
  'analysis-delegate','analysis-job-cancel','analysis-job-output','analysis-job-retry','analysis-jobs','analysis-refresh','analysis-script-start',
  'bash','edit','glob','grep','read','str_replace_editor','write',
  'ask_user_question','create_goal','exit_plan_mode','get_goal','skill','todo_write','update_goal','web_search',
];

export type Page = typeof pages[number];
export type PageId = Page['id'];
export type Location = { ws: string; period?: string; topic?: string; version?: string };
export function menuPath(id: PageId, context: Location) {
  const item = pages.find(row => row.id === id)!;
  const path = item.path.replace(':ws', encodeURIComponent(context.ws))
    .replace(':period', context.period || 'current').replace(':id', encodeURIComponent(context.topic ?? ''));
  const params = new URLSearchParams();
  if (context.period && !item.path.includes(':period')) params.set('period', context.period);
  if (context.version) params.set('version', context.version);
  return path + (params.size ? '?' + params : '');
}
export function parsePath(url: URL) {
  const linkedTopic = (url.searchParams.has('advance') || url.searchParams.has('report')) &&
    /^[a-f0-9]{32}$/.test(url.searchParams.get('topic') ?? '') ? url.searchParams.get('topic')! : '';
  const parts = url.pathname.replace(/\/$/, '').split('/');
  if (url.searchParams.get('certified_source')) {
    return {page: pages.find(p=>p.id==='me/subscriptions')!,ws: parts[1]==='w' ? parts[2] : '',
      period:url.searchParams.get('period') ?? '',version:url.searchParams.get('version') ?? '',topic:''};
  }
  if (url.pathname === '/') {
    const page = url.searchParams.has('report') ? 'reports/drafts' :
      url.searchParams.has('advance') ? 'ops/advance' : 'home';
    return {page:pages.find(p=>p.id===page)!, ws:'', topic:linkedTopic,
      period:url.searchParams.get('period') ?? '', version:url.searchParams.get('version') ?? ''};
  }
  for (const page of pages) {
    const pattern = page.path.split('/');
    const vars: Record<string,string> = {};
    if (pattern.length !== parts.length || !pattern.every((s,i) => {
      if (!s.startsWith(':')) return s === parts[i];
      try { vars[s] = decodeURIComponent(parts[i]); } catch { return false; }
      return !!vars[s] && !/[\/\\]/.test(vars[s]);
    })) continue;
    return { page, ws: vars[':ws'] ?? '', topic: vars[':id'] ?? (page.id==='reports/drafts' ? linkedTopic : ''),
      period: vars[':period'] === 'current' ? '' : vars[':period'] || url.searchParams.get('period') || '',
      version: url.searchParams.get('version') || '' };
  }
  return null;
}
export const modelPages = {
  providers: 'admin/models',
  models: 'admin/models/catalogue',
  policy: 'admin/models/policy',
  usage: 'admin/models/usage',
} as const satisfies Record<string, PageId>;

export function modelTab(id: PageId) {
  return (Object.keys(modelPages) as (keyof typeof modelPages)[]).find(tab => modelPages[tab] === id);
}

export type Go = (id: PageId, context?: Partial<Location>) => void;
