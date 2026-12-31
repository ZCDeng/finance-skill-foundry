// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import DataIssues from '../src/views/DataIssues.js';
import type { Ask } from '../src/web/api.js';
import type { Group, Observation } from '../src/views/dataIssueApi.js';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const base = '/api/tasks/task/data-issues';
const url = base + '/governance';
const issue = {id:'target', rule:'无效日期', table:'月结分录', change:'新出现', message:'核对原始凭证',
  level:'影响结果', rows:['B3','D8'], impact:'期间归属', count:2, amount:'4', unit:'元', version:'v2', revision:'rev1'};
const current:Observation = {period:'2026-08', count:2, checked:true, version:'v2', level:'影响结果'};
const group:Group = {id:'group', table:issue.table, rule:issue.rule, level:issue.level, impact:issue.impact, status:'整改中',
  department:'财务部', owner:'周敏', due:'2026-08-10', overdue:true, recurring:true, reopened:false, occurrences:2,
  accepted:1, count:2, baseline_count:6, version:'v2', token:'observed', can_close:false, blocker:'本版仍有异常',
  issue_ids:['target'], months:[{...current,period:'2026-06', version:null,count:null,checked:false},current],
  checks:[{...current, version:'v1',count:6},current], events:[]};

type Options = {role?:string; groups?:Group[]; issues?:(typeof issue & {draft?:string})[]; conflict?:boolean; ask?:Ask};
function renderTask({role='manager', groups=[group], issues=[issue], conflict=false, ask}:Options = {}) {
  let reads = 0;
  const fetch = vi.fn(async (path:string, options:RequestInit = {}) => {
    const ok = !conflict || options.method !== 'POST';
    const data = !ok ? {detail:'记录已更新'} : options.method === 'POST' ? {ok:true}
      : path === '/api/session' ? {user:{role},workspaceId:'w',csrfToken:'csrf'}
      : path.endsWith('/import-templates') ? []
      : path === url ? {groups,period:'2026-08',periods:['2026-06','2026-08'],as_of:'2026-08-' + (20 + reads++)}
      : {comparison_periods:['2026-07'],issues};
    return {ok, status:ok ? 200 : 409, json:async () => data};
  });
  vi.stubGlobal('fetch',fetch);
  const view = render(<DataIssues taskId="task" ask={ask}/>);
  return {view, reads:() => reads, writes:() => fetch.mock.calls.filter(([,opts]) => opts?.method === 'POST').map(([path,options]) =>
    ({path, csrf:new Headers(options!.headers).get('X-CSRF-Token'), body:JSON.parse(String(options!.body))}))};
}

const button = (name:string|RegExp) => screen.getByRole('button',{name});
const click = (name:string|RegExp) => fireEvent.click(button(name));
const fill = (label:string,value:string) => fireEvent.change(screen.getByLabelText(label), {target:{value}});
async function tracking() {
  fireEvent.click(await screen.findByRole('button',{name:'整改跟踪'}));
  await screen.findByText(/截至 2026-08-20/);
}
async function expand() {
  await tracking();
  click(/无效日期.*期间归属/);
}

it.each(['viewer','admin'])('does not request or expose remediation for %s', async role => {
  const {reads} = renderTask({role, ask:vi.fn()});
  await screen.findByText('数据问题清单');
  click('无效日期');
  expect(screen.queryByRole('button',{name:'核对这条问题'})).toBeNull();
  expect(screen.queryByText('整改跟踪')).toBeNull();
  expect(screen.queryByText('下载整改台账')).toBeNull();
  expect(reads()).toBe(0);
});

it('prefills only the selected issue or group and leaves the decision with the human', async () => {
  const ask = vi.fn<Ask>(async () => {});
  const {writes} = renderTask({ask, groups:[{...group, positions:{target_count:2, targets:['B3','D8'],
    unverified_count:1, unverified:['D8']}}]});
  await screen.findByText('数据问题清单');
  click('无效日期');
  click('核对这条问题');
  click('起草整改说明');
  for (const call of ask.mock.calls) {
    expect(call[2]).toEqual({context:{scene:'governance',refs:[{kind:'issue',issueId:issue.id,revision:issue.revision}]}});
  }
  expect(ask.mock.calls[1][0]).toContain('草稿');
  await expand();
  expect(screen.getByText(/未检出有效日期/).textContent).toContain('D8');
  click('核对整改组');
  click('起草整改说明');
  expect(ask.mock.calls).toHaveLength(4);
  for (const call of ask.mock.calls.slice(2)) {
    expect(call[2]).toEqual({context:{scene:'governance',refs:[{kind:'governance',groupId:group.id,revision:group.token}]}});
  }
  expect(JSON.stringify(ask.mock.calls)).not.toContain(group.owner);
  expect(writes()).toEqual([]);
});

it('keeps a draft editable without copying it into a manager decision', async () => {
  const {writes} = renderTask({ask:vi.fn(), issues:[{...issue, draft:'原说明'}]});
  await screen.findByText('数据问题清单');
  click('无效日期');
  const input = () => screen.getByLabelText('处理内容') as HTMLInputElement;
  expect(input().value).toBe('原说明');
  fill('处理内容','补充说明');
  expect((button('刷新草稿') as HTMLButtonElement).disabled).toBe(true);
  fill('处理方式','accept');
  expect(input().value).toBe('');
  fill('处理方式','draft');
  expect(input().value).toBe('补充说明');
  expect(writes()).toEqual([]);
});

it('loads only on demand, filters in memory and keeps the ledger unfiltered', async () => {
  const {reads} = renderTask({groups:[group,
    {...group,id:'dept',department:'运营部',rule:'其他部门'},
    {...group,id:'late',overdue:false,rule:'尚未逾期'},
    {...group,id:'once',recurring:false,rule:'首次出现'},
    {...group,id:'review',status:'待复核',rule:'等待复核'},
  ]});
  await screen.findByText('数据问题清单');
  click('资料准备');
  expect(reads()).toBe(0);
  await tracking();
  fill('整改状态','整改中');
  fill('整改部门','财务部');
  fill('逾期情况','yes');
  fill('重复发生','yes');
  expect(screen.getAllByRole('article')).toHaveLength(1);
  expect(button(/无效日期.*期间归属/).textContent).toContain('较分派时 -4 处');
  expect(screen.getByRole('link',{name:'下载整改台账'}).getAttribute('href')).toBe(url + '/export');
  expect(screen.getByText(/不含自由文本说明/).textContent).toContain('不跨规则加总');
  click('重置筛选');
  expect(screen.getAllByRole('article')).toHaveLength(5);
  expect(reads()).toBe(1);
});

it('targets exact issue IDs across filters and comparison months, preserving the existing detail view', async () => {
  renderTask({issues:[{...issue, id:'other',table:'其他来源',message:'其他凭证'},issue]});
  await screen.findByLabelText('对比基准');
  fill('对比基准','2026-07');
  await screen.findByText('对比期处数');
  fill('来源表','其他来源');
  await tracking();
  click('查看明细');
  expect((await screen.findByLabelText('问题处理')).textContent).toContain('B3、D8');
  expect(screen.getAllByRole('row')).toHaveLength(2);
  expect(screen.queryByText('对比期处数')).toBeNull();
  expect(screen.queryByText('其他来源')).toBeNull();
  click('退出本组筛选');
  await screen.findByText('对比期处数');
  expect((screen.getByLabelText('来源表') as HTMLSelectElement).value).toBe('其他来源');
});

it('sends CSRF and the observed detail revision, shows conflicts and never reports old amounts as current', async () => {
  const {writes} = renderTask({conflict:true,issues:[issue,{...issue,id:'old',rule:'上期问题',change:'已消失'}]});
  const old = await screen.findByRole('row',{name:/上期问题/});
  const cells = within(old).getAllByRole('cell');
  expect(cells[3].textContent).toBe('0');
  expect(cells[4].textContent).toBe('—');
  click('无效日期');
  fill('处理内容','解释原因');
  click('保存');
  expect((await screen.findByRole('alert')).textContent).toContain('刷新');
  expect(writes()).toEqual([{path:base + '/target',csrf:'csrf',
    body:{action:'draft',value:'解释原因',expected_version:'v2',expected_revision:'rev1'}}]);
  click('重新读取');
  await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
});

it('renders only visible groups and the selected history, keeping missing evidence distinct from zero', async () => {
  const events:Group['events'] = Array.from({length:50},(_,i) => ({actor:'周敏',at:'2026-08-20T07:35:33Z',
    action:'submit',note:'历史说明' + i,department:'财务部',owner:'张伟',due:'2026-08-20',version:'v1',count:5}));
  const {reads} = renderTask({groups:[{...group,events}, ...Array.from({length:120},(_,i) =>
    ({...group,id:String(i),rule:'其他规则' + i,events}))]});
  await tracking();
  expect(screen.queryByText('历史说明49')).toBeNull();
  expect(screen.getAllByRole('article')).toHaveLength(20);
  click(/无效日期.*期间归属/);
  expect(screen.getByLabelText('各期最近检查').textContent).toContain('缺证');
  expect(screen.getByLabelText('本期历次检查').textContent).toContain('版本 v2');
  expect(screen.getByText(/本版已接受 1 处/).textContent).toContain('仍计入本次处数');
  expect(screen.getByLabelText('流转记录').textContent).toContain('张伟');
  expect(screen.getAllByText(/^历史说明/)).toHaveLength(4);
  click('查看更早记录');
  expect(screen.getAllByText(/^历史说明/)).toHaveLength(8);
  click('显示更多分组');
  expect(screen.getAllByRole('article')).toHaveLength(40);
  expect(reads()).toBe(1);
});

it('assigns reopened issues with required fields and refreshes the observed version', async () => {
  const {writes} = renderTask({groups:[{...group,reopened:true,status:'待分派',owner:'',department:'',due:'',baseline_count:null}]});
  await expand();
  expect(button(/无效日期.*期间归属/).textContent).toContain('闭环后复发');
  click('分派');
  click('确认分派');
  expect(writes()).toHaveLength(0);
  fill('负责部门','运营部');
  fill('负责人',' 陈玲 ');
  fill('整改期限','2026-08-30');
  fill('整改要求','请重核日期');
  click('确认分派');
  await screen.findByText(/截至 2026-08-21/);
  expect(writes()).toEqual([{path:url + '/group',csrf:'csrf',body:{action:'assign',token:'observed',
    department:'运营部',owner:'陈玲',due:'2026-08-30',note:'请重核日期'}}]);
});

it.each(['整改中','已退回','需重查'] as const)('allows an analyst to submit %s with valid evidence despite remaining issues', async status => {
  const {writes} = renderTask({role:'analyst',groups:[{...group,status}]});
  await expand();
  expect(screen.queryByRole('button',{name:/^(分派|改派|退回|核销)$/})).toBeNull();
  click('提交复核');
  fill('整改说明','已核对日期');
  click('确认提交复核');
  await screen.findByText(/截至 2026-08-21/);
  expect(writes()).toEqual([{path:url + '/group',csrf:'csrf',body:{action:'submit',note:'已核对日期',token:'observed'}}]);
});

it.each([
  {...group,owner:''},
  {...group,status:'需重查' as const,count:null,version:null,checks:[]},
  {...group,status:'本版已接受' as const,accepted:2},
  {...group,status:'待复核' as const,can_close:true, count:0},
])('hides unavailable analyst actions for $status and $count issues', async record => {
  renderTask({role:'analyst',groups:[record]});
  await expand();
  expect(screen.queryByRole('button',{name:/^(分派|改派|提交复核|退回|核销)$/})).toBeNull();
});

it.each([false,true])('requires manager review with evidence gating (can_close=%s)', async closable => {
  const {writes} = renderTask({groups:[{...group,status:'待复核',can_close:closable,blocker:closable?'':'缺少新检查',
    count:closable ? 0 : 2, accepted:0}]});
  await expand();
  expect((button('核销') as HTMLButtonElement).disabled).toBe(!closable);
  if (!closable) expect(screen.getByText('缺少新检查')).toBeTruthy();
  const name = closable ? '核销' : '退回';
  click(name);
  fill(closable ? '核销依据' : '退回原因','  ');
  click('确认' + name);
  await screen.findByRole('alert');
  expect(writes()).toHaveLength(0);
  fill(closable ? '核销依据' : '退回原因','核对结果');
  click('确认' + name);
  await screen.findByText(/截至 2026-08-21/);
  expect(writes()[0].body).toEqual({action:closable ? 'close' : 'return', token:'observed',note:'核对结果'});
});

it('drops an opened group when the task changes and waits for another explicit switch', async () => {
  const {view,reads} = renderTask();
  await expand();
  view.rerender(<DataIssues taskId="different"/>);
  expect(screen.queryByText('检查证据')).toBeNull();
  await screen.findByText('数据问题清单');
  expect(reads()).toBe(1);
});

it('keeps the note on conflict and never replays a stale change automatically', async () => {
  const {writes} = renderTask({conflict:true});
  await expand();
  click('提交复核');
  fill('整改说明','检查主体准确');
  click('确认提交复核');
  expect((await screen.findByRole('alert')).textContent).toContain('刷新');
  expect((screen.getByLabelText('整改说明') as HTMLTextAreaElement).value).toBe('检查主体准确');
  click('重新读取');
  await screen.findByText(/截至 2026-08-21/);
  expect(writes()).toHaveLength(1);
});

it('does not offer assignment for fully accepted exceptions or allow them to be treated as corrected', async () => {
  renderTask({groups:[{...group,accepted:2,status:'本版已接受'}]});
  await expand();
  expect(screen.queryByRole('button',{name:/^(分派|改派|提交复核|核销)$/})).toBeNull();
  expect(screen.getByText(/本版已接受 2 处/).textContent).toContain('仍计入本次处数');
});
