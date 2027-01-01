import type { Issue } from '../../views/DataIssues.js';
import { statuses, type Governance } from '../../views/dataIssueApi.js';
import { request, type Workspace } from '../api.js';
import { canEdit } from '../menu.js';
import type { GuideTarget } from './contract.js';

const normalize = (text:string) => text.normalize('NFKC').toLowerCase().trim();
const groupQuestion = /整改|治理|问题组|这组|该组|分派|核销|待复核|退回|逾期|重复发生|复发|未修正位置|负责人/;
const actions = /请问|请|帮我|给我|带我|一下|打开|找到?|查找|查看|看看?|定位到?|显示|筛选|列出|有哪些|哪些|怎么|如何|核对|核查|取证|追溯|在哪[里儿]?/g;
const context = /数据质量|数据问题|问题组?|异常|整改跟踪|整改组?|治理|这组|这条|该组|所有|全部|本期|清单|记录|详情|原始位置|检查证据|负责人|负责部门|[的里吗呢了]|[\s\p{P}]+/u;

// Match literal business names before removing conversational words, which can
// themselves be part of a rule (e.g. 本年收缴率无法核对).
function matches(question:string, id:string, fields:(string | undefined)[], locations:(string | number)[]) {
  const names = fields.filter((v):v is string => !!v).map(normalize).filter(Boolean).sort((a,b) => b.length-a.length);
  let rest = question.replaceAll(normalize(id), ' ');
  for (const name of names) rest = rest.replaceAll(name, ' ');
  const terms = rest.replace(actions,' ').split(context).filter(Boolean);
  return terms.every(term => names.some(name => name.includes(term)) ||
    locations.some(cell => normalize(String(cell)) === term.replace(/^第(\d+)行$/, '$1')));
}

export async function issueTargets(w:Workspace, question:string):Promise<GuideTarget[]> {
  if (!question.trim() || !w.task || w.readOnly || w.session.user.organizations?.length || !canEdit(w.session.user.role)) return [];
  const base = '/api/tasks/' + encodeURIComponent(w.task.id) + '/data-issues';
  const query = normalize(question);
  const targets:GuideTarget[] = [];
  if (groupQuestion.test(query)) {
    const {groups} = await request<Governance>(base + '/governance');
    const status = statuses.find(name => query.includes(name));
    const overdue = query.includes('逾期') ? !query.includes('未逾期') : undefined;
    for (const g of groups) {
      if (!g.id || !g.token || (status && g.status !== status) || (overdue != null && g.overdue !== overdue)) continue;
      const due = g.overdue ? '已逾期' : '未逾期';
      if (!matches(query, g.id, [g.rule, g.table, g.level, g.impact, g.status, g.department, g.owner, due,
        g.recurring ? '重复发生' : '', g.reopened ? '闭环后复发' : '', g.count == null ? '缺证' : '',
        g.positions?.unverified_count ? '未修正位置' : ''],
        g.positions?.targets ?? [])) continue;
      targets.push({kind:'governance', page:'data/issues', params:{groupId:g.id, revision:g.token},
        label:[g.table, g.rule, g.department, g.owner, g.status, g.overdue && due].filter(Boolean).join(' · '),
        instruction:g.version || g.positions ? '查看本组检查证据。需要进一步核实时，点击「核对整改组」。' : '查看本组缺失的检查证据和流转记录。'});
    }
  } else {
    const {issues} = await request<{issues:Issue[]}>(base);
    for (const i of issues) {
      if (!i.id || i.revision == null || i.revision === '') continue;
      if (!matches(query, i.id, [i.rule, i.table, i.level, i.impact, i.department, i.change], i.rows)) continue;
      targets.push({kind:'issue', page:'data/issues', params:{issueId:i.id, revision:String(i.revision)},
        label:[i.table, i.rule, i.department, i.change, i.rows.slice(0,2).join('、')].filter(Boolean).join(' · '),
        instruction:'查看原始位置和影响。需要进一步核实时，点击「核对这条问题」。'});
    }
  }
  const labels = new Set<string>();
  const duplicate = new Set<string>();
  for (const {label} of targets) {
    if (labels.has(label)) duplicate.add(label);
    labels.add(label);
  }
  for (const t of targets) if (duplicate.has(t.label)) t.label += ' · ' + (t.params!.issueId ?? t.params!.groupId);
  return targets;
}
