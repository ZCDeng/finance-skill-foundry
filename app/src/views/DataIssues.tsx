import { Input } from '@/components/ui/input.js';
import { NativeSelect } from '@/components/ui/native-select.js';
import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { CollectionBudgetMapping, type CollectionBudget } from './CollectionBudgetMapping.js';
import { RiListCheck2 } from '@remixicon/react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { DisclosureSummary } from '../components/Disclosure.js';
import { useRead, type Ask } from '../web/api.js';
import { menuPath, parsePath } from '../web/menu.js';
import { useGuidance } from '../web/guidance/contract.js';
import { request, type Group } from './dataIssueApi.js';
import { IssueGovernance, ReviewQuestions } from './IssueGovernance.js';

export type Issue = {
  id: string; table: string; rule: string; level: string; change: string; count: number;
  rows: (string | number)[]; impact: string; message: string; amount: string | null; unit: string;
  department?: string; draft?: string; reason?: string; link?: string;
  previous_period?: string; previous_count?: number; previous_amount?: string; previous_unit?: string;
  previous_department?: string; version: string; revision: string | number;
};
type Field = { name: string; description: string; example: string | number; requirement: string; impact: string };
type Template = { code: string; name: string; purpose: string; version: string; sheets: { name: string; fields: Field[] }[] };
type Budget = { datasets: Record<string,string>; selection: { budget: string } | null };
type Report = { issues: Issue[]; budgets: Budget | null; collection_budget?: CollectionBudget; comparison_periods?: string[];
  coverage?: {state:string; warnings:string[]} };
type Session = { csrfToken: string; user: { role: string }; workspaceId: string };
type Import = { issues: Issue[]; sheets?: { name: string; row_count: number; excluded_count: number; missing: string[]; unused: string[] }[] };
type Filters = Pick<Issue, 'table'|'level'|'change'> & {department:string};
const labels = { table: '来源表', level: '级别', department: '负责部门', change: '版本对比' };
const empty = { table: '', level: '', department: '', change: '' };
const changes = ['新出现', '仍存在', '需重查', '已消失'];
const focusRules = new Set(['无效日期', '本年收缴率不符', '本年收缴率无法核对', '年化合同额不符', '账单无对应房产', '超期预收']);
function place(issue: Issue, line: string | number) {
  return issue.rule === '无效日期' ? line : String(line).match(/(\d+)\s*行?$/)?.[1] ?? line;
}
const levels = ['不能计算', '影响结果', '提醒'];
const types = { '': '合同、调整、预算或催收成本（Excel）', receivable: '应收明细（CSV）', receipt: '实收明细（CSV）', property: '房产主数据（CSV）' };
const displayMoney = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 2, minimumFractionDigits: 2});

export function BlankTemplates() {
  const base = '/api/import-templates';
  const {data, error} = useRead(base, () => request<Template[]>(base));
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">正在读取空白模板…</p>;
  return <Templates items={data} base={base} blankOnly/>;
}

function Templates({items, base, blankOnly}: {items:Template[]; base:string; blankOnly?:boolean}) {
  return <section className="wa-card">
    <h2>标准导入模板</h2>
    <p>{blankOnly ? '可先下载空白模板，分发给各部门填报。导入月结结果后，可按任务下载预填版，或直接导入已有台账。'
      : '推荐用模板，已有台账也可以直接导入。预填版提供本任务中的城市公司和已确认的标准项目编号。'}</p>
    {items.map(t => <details key={t.code} className="di-template">
      <DisclosureSummary>{t.code}　{t.name} <small> · {t.purpose}</small></DisclosureSummary>
      <div className="wa-actions">
        <span>{t.code === 'T1' ? 'ZIP · 字段说明、CSV 表头和示例' : 'Excel'} · {t.version}</span>
        <a className="wa-link" href={base + '/' + t.code}>下载空白版</a>
        {!blankOnly && <a className="wa-link" href={base + '/' + t.code + '?prefill=true'}>下载预填版</a>}
      </div>
      {t.sheets.map(s => <div key={s.name}>
        <h3>{s.name}</h3>
        <div className="wa-table"><table>
          <thead><tr><th>字段</th><th>填报要求</th><th>示例</th><th>缺少时的影响</th></tr></thead>
          <tbody>{s.fields.map(f => <tr key={f.name}>
            <td>{f.name}{f.description !== f.name && <small> · {f.description}</small>}</td>
            <td>{f.requirement}</td><td>{f.example}</td><td>{f.impact}</td>
          </tr>)}</tbody>
        </table></div>
      </div>)}
    </details>)}
  </section>;
}

type Props = {taskId:string; ask?:Ask};
export default function DataIssues({taskId, ask}:Props) {
  return <IssueWorkspace key={taskId} taskId={taskId} ask={ask}/>;
}

type View = 'issues' | 'tracking' | 'prepare';
function IssueWorkspace({taskId, ask}:Props) {
  const base = '/api/tasks/' + encodeURIComponent(taskId);
  const templates = base + '/import-templates';
  const issues = base + '/data-issues';
  const {step:current, reject} = useGuidance() ?? {};
  const step = current?.page === 'data/issues' && (current.kind === 'issue' || current.kind === 'governance') ? current : undefined;
  const [guideId, setGuideId] = useState(step?.id);
  const [session, setSession] = useState<Session>();
  const [report, setReport] = useState<Report>();
  const [items, setItems] = useState<Template[]>([]);
  const [view, setView] = useState<View>(() => step?.kind === 'governance' ? 'tracking' :
    !step && location.pathname.endsWith('/prepare') ? 'prepare' : 'issues');
  const [target, setTarget] = useState<{rule:string; table:string; ids:Set<string>}>();
  const detailSection = useRef<HTMLElement>(null);
  const [kind, setKind] = useState('');
  const [filename, setFilename] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState('');
  const [filters, setFilters] = useState<Filters>(empty);
  const [comparison, setComparison] = useState('');
  const comparePeriod = target ? '' : comparison;
  const [selected, setSelected] = useState('');
  const [limit, setLimit] = useState(40);
  const [revision, setRevision] = useState(0);
  const manager = session?.user.role === 'manager';
  const canEdit = manager || session?.user.role === 'analyst';
  const tracking = canEdit && view === 'tracking';

  // A new step must check a fresh current-period response, including when
  // navigation stays on this page. Ending the guide leaves the selection intact.
  useEffect(() => {
    if (!step || step.id === guideId) return;
    setGuideId(step.id);
    setSession(undefined);
    setReport(undefined);
    setError('');
    setComparison('');
    setTarget(undefined);
    setSelected('');
    setView(step.kind === 'governance' ? 'tracking' : 'issues');
  }, [step, guideId]);

  useEffect(() => {
    const controller = new AbortController();
    const {signal} = controller;
    setError('');
    setReport(undefined);
    void request<Session>('/api/session', {signal}).then(async auth => {
      const [data, specs] = await Promise.all([
        request<Report>(issues + (comparePeriod ? '?compare_period=' + encodeURIComponent(comparePeriod) : ''), {signal}),
        ['manager','analyst'].includes(auth.user.role) ? request<Template[]>(templates, {signal}) : [],
      ]);
      if (!signal.aborted) {
        setSession(auth);
        setReport(data);
        setItems(specs);
      }
    }).catch(err => { if (!signal.aborted) setError(String(err.message)); });
    return () => controller.abort();
  }, [templates, issues, revision, comparePeriod, guideId]);

  useEffect(() => {
    if (!step || step.id !== guideId || comparePeriod || target) return;
    if (!report) {
      if (error) reject?.(step.id, '未能读取当前数据问题，请刷新后重试。');
      return;
    }
    if (!canEdit) {
      reject?.(step.id, '当前角色无法核对数据问题或整改组。');
      return;
    }
    if (step.kind !== 'issue') return;
    const index = report.issues.findIndex(row => row.id === step.params.issueId);
    const row = report.issues[index];
    if (!row || !step.params.revision || row.revision == null || String(row.revision) !== step.params.revision) {
      setSelected('');
      reject?.(step.id, '这条问题已变化或不再可见，请重新查找。');
      return;
    }
    setFilters({table:row.table, level:row.level, change:row.change, department:row.department ?? ''});
    setLimit(Math.max(40, index + 1));
    setSelected(row.id);
  }, [step, guideId, comparePeriod, target, report, error, canEdit, reject]);

  useEffect(() => {
    if (target && report) {
      detailSection.current?.focus({preventScroll:true});
      detailSection.current?.scrollIntoView({block:'start'});
    }
  }, [target, report]);

  async function post<T>(url: string, body: FormData | object, done: (value:T) => string) {
    if (!session || pending) return;
    setPending(true);
    setError('');
    setNotice('');
    try {
      const headers = new Headers({'X-CSRF-Token': session.csrfToken});
      if (!(body instanceof FormData)) headers.set('Content-Type','application/json');
      const result = await request<T>(url, {method:'POST', headers, body: body instanceof FormData ? body : JSON.stringify(body)});
      setNotice(done(result));
      setRevision(n => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : '操作失败，请重试');
    } finally {
      setPending(false);
    }
  }

  const rows = useMemo(() => (report?.issues ?? []).filter(row => target ? target.ids.has(row.id) :
    (Object.keys(filters) as (keyof Filters)[]).every(k => !filters[k] || row[k] === filters[k]))
    .sort((a,b) => levels.indexOf(a.level) - levels.indexOf(b.level) || changes.indexOf(a.change) - changes.indexOf(b.change)),
  [report, filters, target]);
  const detail = rows.find(r => r.id === selected);
  const focus = new Map<string, {count:number; first:string}>();
  for (const row of rows) {
    if (!focusRules.has(row.rule) || ['已消失','需重查'].includes(row.change) || row.reason) continue;
    const group = focus.get(row.rule);
    if (group) group.count += row.count;
    else focus.set(row.rule, {count:row.count, first:row.id});
  }
  const budgets = report?.budgets;
  const budget = report?.collection_budget;
  const url = parsePath(new URL(location.href));
  const context = {ws: session?.workspaceId ?? '', period: url?.period, version: url?.version, topic: url?.topic};
  const options = (key:keyof Filters) => [...new Set((report?.issues ?? []).map(r => r[key]).filter(Boolean))];
  const switchView = (next:View) => {setView(next); setError(''); setNotice(''); setTarget(undefined); setSelected('');};
  const locate = (group:Group) => {
    switchView('issues');
    setTarget({rule:group.rule, table:group.table, ids:new Set(group.issue_ids)});
    setSelected(group.issue_ids[0]);
    setLimit(40);
    setRevision(n => n + 1);
  };
  return <div className="wa-stack di-page">
    <style>{`
      .di-page{min-width:0}
      .di-page .di-template{border-top:1px solid color-mix(in srgb,currentColor 14%,transparent);padding:14px 0}
      .di-page .wa-actions{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
      .di-page .di-template[open] .wa-actions{margin:15px 0}
      .di-page .wa-table{max-width:100%;overflow:auto;margin:12px 0}
      .di-page table{width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}
      .di-page td,.di-page th{padding:9px 11px;text-align:left}
      .di-page small{font-weight:400;opacity:.8}
      .di-page input,.di-page select{max-width:100%}
      .di-page .di-review{margin:12px 0;border-inline-start:3px solid currentColor;padding:4px 16px;overflow-wrap:anywhere}
      .di-page .di-file{position:relative;overflow:hidden}
      .di-page .di-file input{position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:pointer}
      .di-page .di-file:focus-within{outline:2px solid var(--fnd-accent-text)}
      .di-page .di-reason{max-width:100%;flex:1 1 18em}
      .di-page .di-num{text-align:right}
      .di-page .di-tabs{gap:4px}
      .di-page .di-tabs [aria-current="page"]{font-weight:600}
    `}</style>
    {canEdit && <nav aria-label="资料与问题" className="wa-actions di-tabs">
      {(['issues','tracking','prepare'] as const).map(tab => <BoardButton key={tab} size="small"
        leadingIcon={tab === 'tracking' ? RiListCheck2 : undefined} disabled={pending}
        variant={view === tab ? 'primary' : tab === 'tracking' ? 'secondary' : 'ghost'}
        aria-current={view === tab ? 'page' : undefined} onClick={() => switchView(tab)}>
        {{issues:'数据问题', tracking:'整改跟踪', prepare:'资料准备'}[tab]}
      </BoardButton>)}
    </nav>}
    {error && <div role="alert" className="wa-error">{error} <Button variant="link" onClick={() => setRevision(n => n + 1)}>重新读取</Button>
      {comparePeriod && <Button variant="link" onClick={() => setComparison('')}>返回本期</Button>}</div>}
    {notice && <div role="status">{notice}</div>}
    {!report && !error && <p role="status">正在读取资料…</p>}
    {tracking && session && (!step || step.id === guideId) && <IssueGovernance key={guideId} base={issues} csrfToken={session.csrfToken} manager={manager} locate={locate} ask={ask}/>}
    {report && canEdit && <section className="wa-card" hidden={tracking}>
      <h2>导入并检查</h2>
      <p>收费明细请删除姓名、电话和证件号列。个人信息检查只覆盖表头，请自行核查备注。</p>
      <form className="wa-actions" onSubmit={e => {
        e.preventDefault();
        const form = e.currentTarget;
        void post<Import>(templates, new FormData(form), result => {
          form.reset();
          setFilename('');
          setKind('');
          setFilters(empty);
          setComparison('');
          switchView('issues');
          return '已导入' + (result.sheets?.map(s => ' ' + s.name + ' ' + s.row_count + ' 行（排除 ' + s.excluded_count + ' 行）').join('、') ?? '收费明细') +
            '，发现 ' + result.issues.length + ' 条问题记录。';
        });
      }}>
        <NativeSelect aria-label="导入类型" name="kind" value={kind} onChange={e => {setKind(e.target.value);setFilename('');}}>
          {Object.entries(types).map(([id,name]) => <option value={id} key={id}>{name}</option>)}
        </NativeSelect>
        <label className="wa-input di-file">选择文件
          <input required key={kind} aria-label="选择台账" name="file" type="file" accept={kind ? '.csv' : '.xlsx'}
            onChange={e => setFilename(e.target.files?.[0]?.name ?? '')}/>
        </label>
        <span aria-live="polite" style={{overflowWrap:'anywhere'}}>{filename || '未选择文件'}</span>
        <BoardButton disabled={pending} type="submit" variant="primary">{pending ? '正在处理…' : '导入检查'}</BoardButton>
        <a className="wa-link" href={menuPath('data/details', context)}>其他台账与多文件导入</a>
      </form>
      {budget?.kind && <CollectionBudgetMapping key={budget.dataset_id+'-'+budget.key}
        budget={budget} base={templates} manager={manager} pending={pending}
        save={(spec,message)=>void post(templates+'/collection-budget',spec,()=>message)}/>}
      {budgets && Object.keys(budgets.datasets).length > 0 && <div className="wa-actions">
        <b>比较预算</b><span>{budgets.selection?.budget ?? '等待经理选定'}</span>
        {manager && Object.keys(budgets.datasets).filter(b => b !== '滚动预测').map(b =>
          <BoardButton key={b} disabled={pending || b === budgets.selection?.budget} variant="secondary" onClick={() =>
            void post(templates + '/budget', {budget:b}, () => '比较预算已选定为' + b)}>选择{b}</BoardButton>)}
        {budgets.datasets['滚动预测'] && <small>滚动预测已单独保存</small>}
        {budgets.selection && <a className="wa-link" href={menuPath('fin/variance', context)}>按选定预算分析预实差异</a>}
      </div>}
    </section>}
    {report && view === 'prepare' && canEdit ? <Templates items={items} base={templates}/> :
      report && !tracking && <section className="wa-card" ref={detailSection} tabIndex={-1}>
      <div className="wa-split">
        <h2>数据问题清单</h2>
        {canEdit && !target && <a className="wa-link" href={issues + '/export?' + new URLSearchParams({...filters, compare_period: comparePeriod})}>导出 Excel</a>}
      </div>
      {target && canEdit ? <div className="wa-actions">
        <strong>{target.table} · {target.rule}（本组 {rows.length} 条）</strong>
        <BoardButton size="small" variant="secondary" onClick={() => switchView('tracking')}>返回整改跟踪</BoardButton>
        <Button variant="link" onClick={() => switchView('issues')}>退出本组筛选</Button>
      </div> : <div className="wa-actions">
        {canEdit && !!report.comparison_periods?.length && <label>对比基准 <NativeSelect value={comparePeriod}
          onChange={e => {setComparison(e.target.value); setSelected(''); setLimit(40); setFilters(empty);}}>
          <option value="">本期上一版</option>
          {report.comparison_periods.map(month => <option key={month} value={month}>{month}</option>)}
        </NativeSelect></label>}
        {(Object.keys(labels) as (keyof Filters)[]).map(key => <NativeSelect key={key} aria-label={labels[key]}
          value={filters[key]} onChange={e => {setFilters({...filters, [key]:e.target.value}); setSelected(''); setLimit(40);}}>
          <option value="">全部{labels[key]}</option>
          {options(key).map(value => <option key={value} value={value}>{value}</option>)}
        </NativeSelect>)}
        <span>共 {rows.length} 条</span>
      </div>}
      {comparePeriod && <p>按各期最近一次检查对比。本期没有检查的来源不计入已消失。</p>}
      {report.coverage?.warnings.map(warning => <p key={warning} className="wa-notice">{warning}</p>)}
      {focus.size > 0 && <div className="wa-notice wa-quality-alert" role="region" aria-label="待核查异常">
        <strong>待核查异常</strong>
        <div className="wa-actions">{Array.from(focus, ([rule, group]) =>
          <Button key={rule} variant="link" aria-pressed={detail?.rule===rule} onClick={()=>setSelected(group.first)}>{rule}（{group.count} 处）</Button>)}</div>
      </div>}
      {detail && <aside className="di-review" aria-label="问题处理"
        data-guide-target={canEdit && !comparePeriod && !target && step?.kind === 'issue' && step.id === guideId &&
          detail.id === step.params.issueId && detail.revision != null && String(detail.revision) === step.params.revision ? step.id : undefined}>
        <div className="wa-split"><b>{detail.table} · {detail.rule}</b>
          <Button variant="link" onClick={() => setSelected('')}>收起</Button></div>
        <p>{detail.change === '已消失' && '上次检查记录：'}{detail.message}　影响{detail.impact}。</p>
        {detail.rows.length > 0 && <p>{detail.rule === '无效日期'
          ? detail.rows.length < detail.count ? '单元格（前 100 处）' : '单元格'
          : '所在行'} {detail.rows.join('、')}</p>}
        {detail.previous_count != null && <p>上次检查（{detail.previous_period || '上一版'}）共 {detail.previous_count} 处
          {detail.previous_amount != null && '，金额 ' + displayMoney.format(Number(detail.previous_amount)) + ' ' + detail.previous_unit}
          {detail.previous_department && '，负责部门 ' + detail.previous_department}。</p>}
        {detail.reason && <p>经理已接受 · {detail.reason}</p>}
        {detail.draft && <p>说明草稿 · {detail.draft}</p>}
        {ask && canEdit && !comparePeriod && detail.revision != null && detail.revision !== '' && <ReviewQuestions ask={ask}
          selection={{kind:'issue',issueId:detail.id,revision:String(detail.revision)}}
          canDraft={!['已消失','需重查'].includes(detail.change)}/>}
        {detail.link && <a className="wa-link" href={menuPath(detail.link === 'master-map' ? 'ops/projects' : 'close/controls', context)}>
          前往{detail.link === 'master-map' ? '项目对照表' : '勾稽控制'}</a>}
        {canEdit && !['已消失','需重查'].includes(detail.change) && <form key={detail.id} className="wa-actions" onSubmit={e => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          void post(issues + '/' + detail.id, {...Object.fromEntries(form),
            expected_version:detail.version, expected_revision:detail.revision}, () => '已保存处理记录');
        }}>
          <DecisionFields detail={detail} manager={manager} refresh={ask && !comparePeriod ? () => setRevision(n => n + 1) : undefined}/>
          <BoardButton type="submit" variant="secondary" disabled={pending}>保存</BoardButton>
        </form>}
      </aside>}
      {!rows.length ? <p>{report.issues.length ? '没有符合筛选条件的问题。' : report.coverage?.state === 'complete'
        ? '已完成的检查中未发现异常。' : '当前范围暂无问题记录，无法据此判断全部资料是否正常。'}</p> :
        <div className="wa-table"><table><thead><tr>{['规则','来源表','级别','处数','金额或差额','位置','影响分析','负责部门','版本对比',...(comparePeriod ? ['对比期处数','对比期金额'] : []),'处理'].map(l => <th key={l}>{l}</th>)}</tr></thead>
          <tbody>{rows.slice(0,limit).map(r => <tr key={r.id}>
            <td><Button variant="link" aria-expanded={r.id === selected} onClick={() => setSelected(selected === r.id ? '' : r.id)}>{r.rule}</Button></td>
            <td>{r.table}</td><td>{r.level}</td><td className="di-num">{r.change === '需重查' ? '—' : r.change === '已消失' ? 0 : r.count}</td>
            <td className="di-num">{r.amount == null || r.change === '已消失' ? '—' : displayMoney.format(Number(r.amount)) + ' ' + r.unit}</td>
            <td>{r.rows.slice(0,2).map(line => place(r, line)).join('、') || '—'}{r.rows.length > 2 && '…'}</td><td>{r.impact}</td>
            <td>{r.department || '—'}</td><td>{r.change}</td>
            {comparePeriod && <><td className="di-num">{r.previous_count ?? '—'}</td>
              <td className="di-num">{r.previous_amount == null ? '—' : displayMoney.format(Number(r.previous_amount)) + ' ' + r.previous_unit}</td></>}
            <td>{['已消失','需重查'].includes(r.change) ? '—' : r.reason ? '已接受' : r.draft ? '已起草' : '待处理'}</td>
          </tr>)}</tbody>
        </table></div>}
      {rows.length > limit && <BoardButton variant="secondary" onClick={() => setLimit(n => n + 80)}>显示更多</BoardButton>}
    </section>}
  </div>;
}

function DecisionFields({detail, manager, refresh}:{detail:Issue; manager:boolean; refresh?():void}) {
  const [action, setAction] = useState('draft');
  const [values, setValues] = useState<Record<string,string>>({draft:detail.draft ?? ''});
  const dirty = Object.entries(values).some(([key, value]) => value !== (key === 'draft' ? detail.draft ?? '' : ''));
  return <>
    <NativeSelect name="action" aria-label="处理方式" value={action} onChange={e => setAction(e.target.value)}>
      <option value="draft">起草说明</option>
      {manager && <option value="department">指定负责部门</option>}
      {manager && !detail.link && <option value="accept">接受并记录原因</option>}
    </NativeSelect>
    <Input name="value" className="di-reason" required maxLength={action === 'department' ? 80 : 1000}
      aria-label="处理内容" placeholder="填写说明、负责部门或接受原因" value={values[action] ?? ''}
      onChange={e => setValues({...values, [action]:e.target.value})}/>
    {refresh && action === 'draft' && <Button type="button" variant="link" disabled={dirty} onClick={refresh}>刷新草稿</Button>}
  </>;
}
