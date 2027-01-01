import { RiArrowDownSLine, RiFileExcel2Line, RiRefreshLine } from '@remixicon/react';
import { useEffect, useMemo, useState } from 'react';
import { Button, ButtonLink } from '@/components/boardui/base/buttons/button.js';
import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Textarea } from '@/components/ui/textarea.js';
import { useAction, useRead, type Ask } from '../web/api.js';
import type { FinanceRef } from '../types/financeContext.js';
import { useGuidance } from '../web/guidance/contract.js';
import { request, statuses, type Action, type Governance, type Group, type Observation } from './dataIssueApi.js';
import { GovernanceReview } from './GovernanceReview.js';
import './issue-governance.css';

type Props = { base:string; csrfToken:string; manager:boolean; locate:(group:Group) => void; ask?:Ask };
const empty = {status:'', department:'', overdue:'', recurring:''};
const pageSize = 20;
const actionNames = {assign:'分派', submit:'提交复核', return:'退回', close:'核销'};
const noteLabels = {assign:'整改要求', submit:'整改说明', return:'退回原因', close:'核销依据'};
const quantity = (n:number|null) => n == null ? '缺证' : n + ' 处';
const unassigned = '__no_department__';
const matches = (filter:string, value:boolean) => !filter || (filter === 'yes') === value;

function progress({count,baseline_count:base}:Group) {
  if (base == null) return '暂无分派基准';
  if (count == null) return '分派时 ' + quantity(base);
  if (count === base) return '与分派时持平';
  return '较分派时 ' + (count > base ? '+' : '') + (count - base) + ' 处';
}

function counts(groups:Group[]) {
  const result = {'不能计算':0, '影响结果':0, '待复核':0, '已逾期':0, '闭环后复发':0, '缺证':0};
  for (const g of groups) {
    if (g.count === null) result.缺证++;
    else if (g.count > 0 && (g.level === '不能计算' || g.level === '影响结果')) result[g.level]++;
    if (g.status === '待复核') result.待复核++;
    if (g.overdue) result.已逾期++;
    if (g.reopened) result.闭环后复发++;
  }
  return result;
}

type Selection = Extract<FinanceRef, {kind:'issue'|'governance'}>;
export function ReviewQuestions({ask, selection, canDraft=true}: {ask:Ask; selection:Selection; canDraft?:boolean}) {
  const group = selection.kind === 'governance';
  function open(draft:boolean) {
    const question = draft
      ? group
        ? '请在对话中起草本组整改说明，列出分派时的范围、已复核和待核实的位置以及下一步。由我编辑后回到整改跟踪提交。'
        : '请为这条问题起草可编辑的说明，注明原始位置、影响和仍待核实的事项，只保存为说明草稿，留给我在问题清单核对。'
      : group
        ? '请按分派时的原位置或业务键核对本组最新检查，列出未修正或缺证的位置，说明可否核销及依据。请勿代为操作。'
        : '请核对这条问题的原始位置、最新检查、覆盖范围和报表影响，列出需要我核实的事项。请勿代为操作。';
    void ask(question, undefined, {context:{scene:'governance', refs:[selection]}});
  }
  return <div className="wa-actions">
    <Button size="small" variant="secondary" onClick={() => open(false)}>{group ? '核对整改组' : '核对这条问题'}</Button>
    {canDraft && <Button size="small" variant="ghost" onClick={() => open(true)}>起草整改说明</Button>}
  </div>;
}

export function IssueGovernance({base, csrfToken, manager, locate, ask}:Props) {
  const url = base + '/governance';
  const {step:current, reject} = useGuidance() ?? {};
  const step = current?.page === 'data/issues' && current.kind === 'governance' ? current : undefined;
  const [revision, setRevision] = useState(0);
  const [filters, setFilters] = useState(empty);
  const [limit, setLimit] = useState(pageSize);
  const [expanded, setExpanded] = useState('');
  const [notice, setNotice] = useState('');
  const {data, error} = useRead(url + '#' + revision, () => request<Governance>(url));
  const summary = useMemo(() => counts(data?.groups ?? []), [data]);
  const departments = useMemo(() => [...new Set(data?.groups.map(g => g.department))].sort(), [data]);
  const groups = useMemo(() => data?.groups.filter(g =>
    (!filters.status || filters.status === g.status) &&
    (!filters.department || filters.department === (g.department || unassigned)) &&
    matches(filters.overdue, g.overdue) && matches(filters.recurring, g.recurring)) ?? [], [data, filters]);

  useEffect(() => {
    if (!step) return;
    if (!data) {
      if (error) reject?.(step.id, '未能读取整改跟踪，请刷新后重试。');
      return;
    }
    const index = data.groups.findIndex(g => g.id === step.params.groupId);
    const group = data.groups[index];
    if (!group || !group.token || group.token !== step.params.revision) {
      setExpanded('');
      reject?.(step.id, '这个整改组已变化或不再可见，请重新查找。');
      return;
    }
    setFilters({...empty, status:group.status, department:group.department || unassigned});
    setLimit(Math.max(pageSize, index + 1));
    setExpanded(group.id);
  }, [step, data, error, reject]);

  function filter(next:typeof empty) {
    setFilters(next);
    setLimit(pageSize);
    setExpanded('');
    setNotice('');
  }
  function refresh(message = '') {
    setNotice(message);
    setRevision(n => n + 1);
  }

  return <section className="wa-card dg" aria-label="整改跟踪">
    <div className="wa-split">
      <h2>整改跟踪</h2>
      <div className="wa-actions">
        <Button size="small" variant="ghost" leadingIcon={RiRefreshLine} disabled={!data && !error}
          onClick={() => refresh()}>刷新</Button>
        <ButtonLink size="small" variant="secondary" leadingIcon={RiFileExcel2Line} href={url + '/export'}>下载整改台账</ButtonLink>
      </div>
    </div>
    {notice && <div role="status" className="wa-notice">{notice}</div>}
    {error && <div role="alert">{error}</div>}
    {!data && !error && <p role="status">正在读取整改记录…</p>}
    {data && <>
      <div className="dg-caption">{data.period || '本任务'} · 截至 {data.as_of} · 共 {data.groups.length} 组
        {data.periods.length > 0 && ' · 跨期统计覆盖最近 ' + data.periods.length + ' 个有记录的期间'}</div>
      <dl className="dg-metrics" aria-label="本任务分组概况">
        {Object.entries(summary).map(([label, n]) => <div key={label} data-warn={n > 0 && ['不能计算','已逾期','闭环后复发'].includes(label)}>
          <dt>{label}</dt><dd>{n}</dd>
        </div>)}
      </dl>
      {data.review && <GovernanceReview key={data.review.token} review={data.review} coverage={data.coverage ?? []}
        manager={manager} csrfToken={csrfToken} refresh={refresh} url={url}/>}
      <div className="dg-filters">
        <NativeSelect aria-label="整改状态" value={filters.status} onChange={e => filter({...filters, status:e.target.value})}>
          <option value="">全部状态</option>
          {statuses.map(s => <option key={s}>{s}</option>)}
        </NativeSelect>
        <NativeSelect aria-label="整改部门" value={filters.department} onChange={e => filter({...filters, department:e.target.value})}>
          <option value="">全部部门</option>
          {departments.map(d => <option value={d || unassigned} key={d}>{d || '未指定部门'}</option>)}
        </NativeSelect>
        <NativeSelect aria-label="逾期情况" value={filters.overdue} onChange={e => filter({...filters, overdue:e.target.value})}>
          <option value="">全部期限</option><option value="yes">已逾期</option><option value="no">未逾期</option>
        </NativeSelect>
        <NativeSelect aria-label="重复发生" value={filters.recurring} onChange={e => filter({...filters, recurring:e.target.value})}>
          <option value="">全部频次</option><option value="yes">重复发生</option><option value="no">未跨期重复</option>
        </NativeSelect>
        <Button size="small" variant="ghost" onClick={() => filter(empty)}>重置筛选</Button>
        <span className="dg-caption" aria-live="polite">{groups.length} 组</span>
      </div>
      {!groups.length && <p>{data.groups.length ? '没有符合筛选条件的整改记录。' : '暂无整改记录。完成检查后可在这里跟踪问题。'}</p>}
      {groups.slice(0,limit).map(g => <article className="dg-group" key={g.id}>
        <div className="dg-row">
          <button type="button" className="dg-toggle" aria-expanded={expanded === g.id}
            onClick={() => setExpanded(expanded === g.id ? '' : g.id)}>
            <RiArrowDownSLine aria-hidden size={18}/>
            <span className="dg-rule">
              <strong>{g.rule}</strong>
              <span>{g.table} · {g.impact || '影响待确认'}</span>
            </span>
            <span className="dg-count">
              <strong data-warn={g.count == null}>{quantity(g.count)}</strong>
              <span>{progress(g)}</span>
              {g.amount != null && <span>金额或差额 {g.amount} {g.unit}</span>}
            </span>
            <span className="dg-owner">
              <span>{[g.department, g.owner].filter(Boolean).join(' · ') || '尚未分派'}</span>
              <span data-warn={g.overdue}>{g.overdue ? '已逾期 · ' : ''}{g.due || '未设期限'}</span>
            </span>
            <span className="dg-tags">
              <b>{g.status}</b>
              {g.level && <span data-warn={g.level === '不能计算' && !!g.count}>{g.level}</span>}
              {g.recurring && <span>重复发生 · {g.occurrences} 期</span>}
              {g.reopened && <span data-warn>闭环后复发</span>}
            </span>
          </button>
          {g.issue_ids.length > 0 && <Button size="small" variant="secondary" onClick={() => locate(g)}>查看明细</Button>}
        </div>
        {expanded === g.id && <div className="dg-detail"
          data-guide-target={step && g.id === step.params.groupId && g.token && g.token === step.params.revision ? step.id : undefined}>
          <div className="dg-history">
            <h3>检查证据</h3>
            <p>{g.baseline_count != null && '分派时 ' + quantity(g.baseline_count) + ' → '}本次 {quantity(g.count)}
              {g.accepted > 0 && ' · 本版已接受 ' + g.accepted + ' 处，仍计入本次处数'}</p>
            {g.count == null && <p data-warn>缺少最新检查证据，不能认定问题已消失。</p>}
            {g.positions && <div>
              <p>原问题位置共 {g.positions.target_count} 处{g.positions.targets.length < g.positions.target_count && '（部分示例）'} · {g.positions.targets.join('、')}</p>
              {g.positions.unverified_count == null ? <p data-warn>缺少完整位置记录，原位置仍待核实。</p> :
                g.positions.unverified_count > 0 ? <p data-warn>未检出有效日期 {g.positions.unverified_count} 处
                  {g.positions.unverified.length < g.positions.unverified_count && '（部分示例）'} · {g.positions.unverified.join('、')}</p>
                  : <p>原位置均已检出有效日期，仍需按整改流程复核。</p>}
            </div>}
            {ask && g.token && (g.version || g.positions) && <ReviewQuestions ask={ask}
              selection={{kind:'governance', groupId:g.id, revision:g.token}}/>}
            {g.months.length > 0 && <History title="各期最近检查" items={g.months}/>}
            <History title="本期历次检查" items={g.checks} versions/>
          </div>
          <div className="dg-work">
            <h3>整改动作</h3>
            <p>归属 · {g.department || '未指定部门'} / {g.owner || '未指定负责人'} · {g.due ? '截止 ' + g.due : '未设期限'}</p>
            <Actions group={g} manager={manager} url={url} csrfToken={csrfToken} refresh={refresh}/>
          </div>
          <Events group={g}/>
        </div>}
      </article>)}
      {groups.length > limit && <Button variant="secondary" size="small" onClick={() => setLimit(n => n + pageSize)}>显示更多分组</Button>}
      <div className="dg-caption dg-foot">台账导出全部分组，不含自由文本说明。各规则的影响金额不跨规则加总。</div>
    </>}
  </section>;
}

function History({title, items, versions}: {title:string; items:Observation[]; versions?:boolean}) {
  const [limit, setLimit] = useState(6);
  return <section className="dg-evidence" aria-label={title}>
    <h4>{title}</h4>
    {!items.length && <p>暂无检查记录</p>}
    {items.length > limit && <Button size="small" variant="ghost" onClick={() => setLimit(n => n + 6)}>查看更早检查</Button>}
    {items.slice(-limit).map((item, index) => {
      const order = items.length - Math.min(items.length,limit) + index;
      const checked = item.checked && item.count != null;
      return <div key={order} className="dg-check" data-warn={!checked}>
        <span>{versions ? (order === items.length - 1 ? '最新' : '前 ' + (items.length - 1 - order) + ' 次') : item.period}</span>
        <strong>{checked ? quantity(item.count) : '缺证'}</strong>
        <span>{checked ? (item.count === 0 ? '未发现异常' : item.level) : '无法核实'}</span>
        {item.amount != null && <span className="dg-missing">金额或差额 {item.amount} {item.unit}</span>}
        {item.blocker && <span className="dg-missing">{item.blocker}</span>}
        {versions && item.version && <code>版本 {item.version}</code>}
      </div>;
    })}
  </section>;
}

function Events({group}: {group:Group}) {
  const [limit, setLimit] = useState(4);
  return <section className="dg-events" aria-label="流转记录">
    <h4>流转记录</h4>
    {!group.events.length && <p>尚无整改动作</p>}
    {group.events.slice(-limit).reverse().map((event,index) => <div key={index}>
      <div className="wa-split">
        <strong>{actionNames[event.action]} · {event.actor}</strong>
        <time dateTime={event.at}>{new Date(event.at).toLocaleString('zh-CN')}</time>
      </div>
      <p>{event.note}</p>
      <div className="dg-caption">{[event.department, event.owner, event.due, quantity(event.count)].filter(Boolean).join(' · ')}</div>
      {event.version && <code>版本 {event.version}</code>}
    </div>)}
    {group.events.length > limit && <Button size="small" variant="ghost" onClick={() => setLimit(n => n + 4)}>查看更早记录</Button>}
  </section>;
}

type ActionProps = Pick<Props,'csrfToken'|'manager'> & {group:Group; url:string; refresh:(notice?:string) => void};
function Actions({group:g, manager, url, csrfToken, refresh}:ActionProps) {
  const [action, setAction] = useState<Action>();
  const {pending,error,perform} = useAction();
  const actions:Action[] = [];
  const inProgress = ['整改中','已退回','需重查'].includes(g.status);
  const checked = g.count != null && !!g.version && g.checks.at(-1)?.checked;
  if (inProgress && g.owner && checked) actions.push('submit');
  if (manager && g.status === '待复核') actions.push('close','return');
  if (manager && g.count != null && g.count > g.accepted) actions.push('assign');
  const label = (a:Action) => a === 'assign' && g.owner ? '改派' : actionNames[a];
  return <>
    {g.blocker && <p className="dg-blocker">{g.blocker}</p>}
    {inProgress && !g.owner && <p>请先由经理指定负责人，再提交复核。</p>}
    {inProgress && g.owner && !checked && <p>需补充最新检查后再提交复核。</p>}
    {!!actions.length && <div className="wa-actions dg-actions">
      {actions.map((a,i) => <Button key={a} size="small" variant={(action ? action === a : i === 0) ? 'primary' : 'secondary'}
        aria-pressed={action === a} disabled={pending || (a === 'close' && !g.can_close)}
        onClick={() => setAction(a)}>{label(a)}</Button>)}
    </div>}
    {action === 'close' && <p className="dg-caption">仅核销本组整改，不修改原表、应收余额或财务口径。</p>}
    {action && <form key={action} className="dg-form" onSubmit={e => {
      e.preventDefault();
      const fields = new FormData(e.currentTarget);
      const value = (key:string) => String(fields.get(key) ?? '').trim();
      void perform(async () => {
        const assignment = action === 'assign' ? {department:value('department'), owner:value('owner'), due:value('due')} : {};
        if (!value('note') || Object.values(assignment).some(v => !v)) throw new Error('请填写完整信息，不能只填空格。');
        await request(url + '/' + encodeURIComponent(g.id), {
          method:'POST', headers:{'X-CSRF-Token':csrfToken, 'Content-Type':'application/json'},
          body: JSON.stringify({action, token:g.token, note:value('note'), ...assignment}),
        });
        refresh(g.rule + ' · 已' + label(action));
      });
    }}>
      {action === 'assign' && <>
        <div className="dg-fields">
          <label>负责部门<Input required maxLength={80} name="department" defaultValue={g.department}/></label>
          <label>负责人<Input required maxLength={80} name="owner" defaultValue={g.owner} placeholder="填写姓名"/></label>
          <label>整改期限<Input required name="due" type="date" defaultValue={g.due}/></label>
        </div>
        <div className="dg-caption">姓名仅用于记录归属，不发送通知或授予权限。</div>
      </>}
      <label>{noteLabels[action]}<Textarea required maxLength={1000} rows={2} name="note"/></label>
      <div className="wa-actions">
        <Button type="submit" size="small" disabled={pending}>{pending ? '保存中…' : '确认' + label(action)}</Button>
        <Button variant="ghost" size="small" disabled={pending} onClick={() => setAction(undefined)}>取消</Button>
      </div>
      {error && <div role="alert">{error} <Button size="small" variant="secondary" onClick={() => refresh()}>重新读取</Button></div>}
    </form>}
  </>;
}
