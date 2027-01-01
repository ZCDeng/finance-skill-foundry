// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import DataIssues, { type Issue } from '../src/views/DataIssues.js';
import type { Group } from '../src/views/dataIssueApi.js';
import type { Ask, Workspace } from '../src/web/api.js';
import { pages } from '../src/web/menu.js';
import { GuideContext, type GuideStep, type GuideTarget } from '../src/web/guidance/contract.js';
import { issueTargets } from '../src/web/guidance/issues.js';
import { GuideProgress, GuidedWorkspace } from '../src/web/guidance/Flow.js';
import { GuidePanel } from '../src/web/guidance/Panel.js';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const taskId = '任务/一';
const workspace = {task:{id:taskId}, session:{user:{role:'manager'}}, readOnly:false} as Workspace;
const base = '/api/tasks/' + encodeURIComponent(taskId) + '/data-issues';
const issue:Issue = {id:'target', rule:'无效日期', table:'月结分录', level:'影响结果', change:'新出现',
  message:'核对原始凭证', rows:['B3','D8'], impact:'期间归属', department:'财务部', count:2, amount:null,
  unit:'元', version:'v2', revision:'issue-r1'};
const group:Group = {id:'g1', table:issue.table, rule:issue.rule, level:issue.level, impact:issue.impact,
  status:'整改中', department:'财务部', owner:'周敏', due:'2026-08-10', overdue:true, recurring:true, reopened:false,
  occurrences:2, accepted:1, count:2, baseline_count:6, version:'v2', token:'group-r1', can_close:false, blocker:'',
  issue_ids:[issue.id], months:[], checks:[], events:[],
  positions:{target_count:2, targets:['B3','D8'], unverified_count:1, unverified:['D8']}};

function server(issues:Issue[] = [issue], groups:Group[] = [group], role = 'manager') {
  const get = vi.fn(async (path:string, options:RequestInit = {}) => {
    if (path === '/api/guidance/verify' && options.method === 'POST') {
      const {kind,page} = JSON.parse(String(options.body));
      return {ok:true, json:async () => ({kind,page,proof:'verified'})};
    }
    if (options.method && options.method !== 'GET') throw new Error('unexpected write');
    const data = path === '/api/session' ? {user:{role},workspaceId:'w',csrfToken:'csrf'}
      : path.endsWith('/import-templates') ? []
      : path === base + '/governance' ? {groups,period:'2026-08',periods:[],as_of:'2026-08-20'}
      : path === base || path === base + '?compare_period=2026-07' ? {issues,comparison_periods:['2026-07']} : null;
    if (data == null) throw new Error('unexpected path ' + path);
    return {ok:true, json:async () => data};
  });
  vi.stubGlobal('fetch',get);
  return get;
}

function guide() {
  const reject = vi.fn();
  const ask = vi.fn<Ask>(async () => {});
  const tree = (step?:GuideStep) => <GuideContext.Provider value={{step, reject, start:vi.fn()}}>
    <DataIssues taskId={taskId} ask={ask}/>
  </GuideContext.Provider>;
  const view = render(tree());
  const focus = (target:GuideTarget, id='step') => view.rerender(tree({...target,id,params:target.params!}));
  return {reject, ask, focus, end:() => view.rerender(tree())};
}

it('lists all same-name candidates with distinct labels, exact revisions and no unrequested reads', async () => {
  const get = server([issue, {...issue,id:'twin',revision:0}, {...issue,id:'other',table:'合同台账',rows:['B30']},
    {...issue,id:'unversioned',revision:''}, {...issue,id:'rate',rule:'本年收缴率不符',rows:[3]}]);
  const choices = await issueTargets(workspace,'帮我核对一下无效日期的数据问题');
  expect(choices.map(t => t.params)).toEqual([{issueId:'target',revision:'issue-r1'},
    {issueId:'twin',revision:'0'}, {issueId:'other',revision:'issue-r1'}]);
  expect(new Set(choices.map(t => t.label)).size).toBe(3);
  expect(choices.every(t => t.kind === 'issue' && t.page === 'data/issues')).toBe(true);
  expect(get.mock.calls.map(([path]) => path)).toEqual([base]);
  expect((await issueTargets(workspace,'月结分录 B3 日期问题')).map(t => t.params?.issueId)).toEqual(['target','twin']);
  expect((await issueTargets(workspace,'定位收缴率问题')).map(t => t.params?.issueId)).toEqual(['rate']);
  expect(await issueTargets(workspace,'查找不存在的规则')).toEqual([]);
});

it('uses only the governance GET for group keywords, distinguishing the status, owner and department', async () => {
  const get = server([], [group,{...group,id:'g2',department:'业务部',owner:'陈玲',status:'待复核',overdue:false,positions:null}]);
  expect((await issueTargets(workspace,'核对这组无效日期')).map(t => t.params?.groupId)).toEqual(['g1','g2']);
  expect(await issueTargets(workspace,'查看周敏已逾期的整改组')).toMatchObject([
    {kind:'governance',page:'data/issues',params:{groupId:'g1',revision:'group-r1'}}]);
  expect((await issueTargets(workspace,'业务部待复核整改组')).map(t => t.params?.groupId)).toEqual(['g2']);
  expect((await issueTargets(workspace,'查看整改中的问题')).map(t => t.params?.groupId)).toEqual(['g1']);
  expect((await issueTargets(workspace,'核对整改组未修正位置')).map(t => t.params?.groupId)).toEqual(['g1']);
  expect(get.mock.calls.every(([path]) => path === base + '/governance')).toBe(true);
});

it('does not read records for unavailable workspaces', async () => {
  const get = server();
  for (const w of [{...workspace,task:undefined},{...workspace,readOnly:true},
    {...workspace,session:{...workspace.session,user:{...workspace.session.user,role:'viewer' as const}}},
    {...workspace,session:{...workspace.session,user:{...workspace.session.user,organizations:['华东']}}}]) {
    expect(await issueTargets(w,'查看整改组')).toEqual([]);
  }
  expect(get).not.toHaveBeenCalled();
});

it('leaves a comparison and selects the verified issue past the first 40 without sending any question', async () => {
  const others = Array.from({length:41}, (_,n) => ({...issue, id:'other-'+n, message:'其他凭证', rows:['A'+n]}));
  const get = server([...others, issue, {...issue,id:'other-table',table:'合同台账'}]);
  const {ask,focus,reject,end} = guide();
  fireEvent.change(await screen.findByLabelText('对比基准'), {target:{value:'2026-07'}});
  await screen.findByText('对比期处数');
  fireEvent.change(screen.getByLabelText('来源表'), {target:{value:'合同台账'}});
  const [target] = await issueTargets(workspace,'月结分录 无效日期 D8');
  focus(target);
  const panel = await screen.findByLabelText('问题处理');
  expect(panel.dataset.guideTarget).toBe('step');
  expect(panel.textContent).toContain('核对原始凭证');
  expect(screen.queryByText('对比期处数')).toBeNull();
  expect((screen.getByLabelText('来源表') as HTMLSelectElement).value).toBe('月结分录');
  expect(screen.getByText('B3、D8').closest('tr')?.querySelector('[aria-expanded="true"]')).toBeTruthy();
  expect(reject).not.toHaveBeenCalled();
  expect(ask).not.toHaveBeenCalled();
  fireEvent.click(within(panel).getByRole('button',{name:'核对这条问题'}));
  expect(ask).toHaveBeenCalledExactlyOnceWith(expect.any(String), undefined,
    {context:{scene:'governance',refs:[{kind:'issue',issueId:issue.id,revision:issue.revision}]}});
  end();
  expect(screen.getByLabelText('问题处理').dataset.guideTarget).toBeUndefined();
  expect(get.mock.calls.every(([,o]) => !o?.method || o.method === 'GET')).toBe(true);
});

it('expands only the verified group past the first 20 and rejects a changed token on the same page', async () => {
  const others = Array.from({length:21}, (_,n) => ({...group,id:'group-'+n,positions:null,owner:'王宁'}));
  const groups = [...others, group];
  const get = server([issue], groups);
  const [target] = await issueTargets(workspace,'查看周敏整改组');
  const {ask,focus,reject} = guide();
  fireEvent.click(await screen.findByRole('button',{name:'整改跟踪'}));
  fireEvent.change(await screen.findByLabelText('整改状态'), {target:{value:'已核销'}});
  focus(target);
  const verify = await screen.findByText('核对整改组', {}, {timeout:3000});
  expect(verify.closest('[data-guide-target]')?.textContent).toContain('未检出有效日期 1 处');
  expect(document.querySelectorAll('[data-guide-target]')).toHaveLength(1);
  expect((screen.getByLabelText('整改状态') as HTMLSelectElement).value).toBe('整改中');
  expect(ask).not.toHaveBeenCalled();
  fireEvent.click(verify);
  expect(ask).toHaveBeenCalledExactlyOnceWith(expect.any(String), undefined,
    {context:{scene:'governance',refs:[{kind:'governance',groupId:group.id,revision:group.token}]}});
  groups[21] = {...group,token:'changed'};
  focus(target,'again');
  expect(document.querySelector('[data-guide-target]')).toBeNull();
  await waitFor(() => expect(reject).toHaveBeenCalledWith('again',expect.stringMatching(/变化/)));
  expect(screen.queryByText('核对整改组')).toBeNull();
  expect(get.mock.calls.every(([,o]) => !o?.method || o.method === 'GET')).toBe(true);
});

it('rechecks an already loaded issue and rejects stale or missing IDs without selecting a namesake', async () => {
  const issues = [issue,{...issue,id:'twin'}];
  server(issues);
  const [target] = await issueTargets(workspace,'无效日期');
  const {ask,focus,reject} = guide();
  await screen.findByText('数据问题清单');
  issues[0] = {...issue,revision:'changed'};
  focus(target);
  await waitFor(() => expect(reject).toHaveBeenCalledWith('step',expect.stringMatching(/变化/)));
  issues.shift();
  focus(target,'missing');
  await waitFor(() => expect(reject).toHaveBeenCalledWith('missing',expect.stringMatching(/变化/)));
  expect(document.querySelector('[data-guide-target]')).toBeNull();
  expect(screen.queryByLabelText('问题处理')).toBeNull();
  expect(ask).not.toHaveBeenCalled();
});

it('rejects a change in session role before reading the governance ledger', async () => {
  const get = server([issue],[group],'viewer');
  const {focus,reject} = guide();
  focus({kind:'governance',page:'data/issues',label:'整改',params:{groupId:group.id,revision:group.token}});
  await waitFor(() => expect(reject).toHaveBeenCalledWith('step',expect.stringMatching(/角色/)));
  expect(get.mock.calls.find(([path]) => path.endsWith('/governance'))).toBeUndefined();
  expect(document.querySelector('[data-guide-target]')).toBeNull();
});

it.each([
  ['核对数据问题', 'issue', {issueId:issue.id,revision:issue.revision}, '核对这条问题'],
  ['查看整改跟踪', 'governance', {groupId:group.id,revision:group.token}, '核对整改组'],
] as const)('integrates the “%s” shortcut with the guided workspace and its verification contract', async (shortcut,kind,params,action) => {
  const calls = server([{...issue,id:'other',table:'其他来源'},issue],[{...group,id:'other',table:'其他来源'},group]);
  const ask = vi.fn<Ask>(async () => {});
  const go = vi.fn();
  const w:Workspace = {...workspace,go,page:pages.find(p => p.id === 'data/issues')!,
    period:{id:'window',task_id:taskId,period:'2026-08',version:1,as_of:'2026-08-31',currency:'CNY',
      unit:'元',close_status:'preliminary_closed',source_system:'月结',imported_by:'测试'}};
  render(<GuidedWorkspace w={w} launch={vi.fn()} close={vi.fn()}>
    <GuidePanel w={w} initial=""/>
    <GuideProgress/>
    <main className="wa-page" data-guide-page="data/issues"><DataIssues taskId={taskId} ask={ask}/></main>
  </GuidedWorkspace>);
  fireEvent.click(screen.getByRole('button',{name:shortcut}));
  const choices = await screen.findAllByText('定位到这里');
  expect(choices).toHaveLength(2);
  expect(go).not.toHaveBeenCalled();
  fireEvent.click(choices[1]);
  await screen.findByText('完成引导', {}, {timeout:3000});
  expect(go).toHaveBeenCalledWith('data/issues');
  expect(screen.getByText(action).closest('[data-guide-target].wa-guided-focus')).toBeTruthy();
  const posts = calls.mock.calls.filter(([,options]) => options?.method === 'POST');
  expect(posts.map(([path]) => path)).toEqual(['/api/guidance/verify','/api/guidance/verify']);
  expect(posts.map(([,options]) => JSON.parse(String(options!.body)))).toEqual([
    {kind,page:'data/issues',params,taskId,periodResultId:'window'},
    {kind,page:'data/issues',params,taskId,periodResultId:'window',proof:'verified'},
  ]);
  expect(ask).not.toHaveBeenCalled();
});
