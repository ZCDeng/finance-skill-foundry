import { Button as BoardButton } from '@/components/boardui/base/buttons/button.js';
import { Button } from '@/components/ui/button.js';
import { useState } from 'react';
import { RiCheckLine, RiArrowRightLine, RiLockLine, RiUploadCloud2Line } from '@remixicon/react';
import { MonthBrief } from '../views/analysis/MonthBrief.js';
import type { DashboardCard } from '../views/analysis/dashboardModel.js';
import { figureView, rankItems } from '../views/analysis/dashboardViews.js';
import { KeyFigures } from '../views/cockpit/KeyFigures.js';
import { when, type AnalysisState, type BriefLine, type BriefPart, type MonthBrief as Brief } from '../bridge.js';
import { periodPath, request, useAction, useRead, type Workspace } from './api.js';
import { destination, kindOf, progressFor, reconciliation, succeeded, targets, themeOrder } from './analysis.js';
import type { PageId } from './menu.js';

export function EmptyPeriod({w}: {w:Workspace}) {
  const {perform,pending,error} = useAction();
  return <section className="wa-empty">
    <RiUploadCloud2Line size={32} aria-hidden/>
    <h2>还没有月结结果</h2>
    <p>导入本期套表后，就可以核对收入、成本和预算差异。</p>
    {!w.readOnly ? <div className="wa-actions">
      <BoardButton variant="primary" onClick={() => w.go('data')}>导入月结结果</BoardButton>
      <BoardButton variant="secondary" onClick={() => w.go('data/prepare')}>下载空白模板</BoardButton>
      <BoardButton disabled={pending} variant="secondary" onClick={() => void perform(w.sample)}>{pending ? '正在准备示例…' : '打开示例'}</BoardButton>
    </div> : <p>请联系财务经理或分析师导入本期数据。</p>}
    {error && <p role="alert">{error}</p>}
  </section>;
}

function headline(cards:DashboardCard[], state:AnalysisState): BriefPart[] {
  // Prefer a measured change. Never infer that the order of two runs
  // represents a comparable pair of periods.
  const figures = cards.flatMap(card => {
    const run = state.runs.find(r=>r.id===card.run_id);
    const view = card.kind === 'figure' && run && succeeded(run) ? figureView(card,run) : null;
    return view ? [{card,view}] : [];
  });
  const pick = figures.find(({card})=>card.recomputed?.changed && card.recomputed.before?.display) ?? figures[0];
  if (!pick) {
    for (const card of cards) {
      const run = state.runs.find(r=>r.id===card.run_id);
      if (!run || card.kind!=='rank' || !succeeded(run)) continue;
      const {items,unit} = rankItems(card,run);
      if (items.length) return [{text:card.title+'中，'+items[0].label+'为 '},
        {text:items[0].text+unit,ref:{kind:'card',card_id:card.id}}];
    }
    return [];
  }
  const {card,view} = pick;
  const previous = card.recomputed?.before?.display;
  const parts:BriefPart[] = [{text:card.title}];
  if (previous) parts.push({text:'由 '},{text:previous,ref:{kind:'card_before',card_id:card.id}},{text:' 变为 '});
  else parts.push({text:'为 '});
  const unit = typeof view.row.unit==='string' && !view.value.endsWith(view.row.unit) ? view.row.unit : '';
  parts.push({text:card.recomputed?.after.display || view.value+unit,ref:{kind:'card',card_id:card.id}});
  return parts;
}

function periodBrief(state:AnalysisState, groups:ReturnType<typeof themeOrder>, viewer:boolean, todos:string[]): Brief {
  const line = (key:BriefLine['key'], label:string, parts:BriefPart[]):BriefLine =>
    ({key,label,parts,text:parts.map(p=>p.text).join('')});
  const financial = headline(groups[0],state);
  const operating = headline(groups[1],state);
  const runOf = (kind:string) => [...state.runs].reverse().find(r=>succeeded(r) && !('basis_outdated' in r && r.basis_outdated)
    && kindOf(state.analyses.find(a=>a.id===r.analysis_id),r)===kind);
  if (!financial.length && !viewer) {
    const run = runOf('management_pnl');
    const rows = run?.result?.rows ?? [];
    for (const scenario of ['actual','budget']) {
      const matches = rows.filter(r=>r.scenario===scenario && r.profit!=null);
      if (run && matches.length===1) financial.push({text:scenario==='actual'?'实际利润为 ':(financial.length?'，':'')+'预算利润为 '},
        {text:String(matches[0].profit)+(matches[0].unit ?? ''),ref:{kind:'row',run_id:run.id,match:{scenario},column:'profit',metric:'利润'}});
    }
  }
  const change:BriefPart[] = financial.length ? financial : [{text:viewer?'本期尚无已认可的财务数字':'本期尚无财务结果'}];
  if (operating.length) change.push({text:'，'},...operating);
  change.push({text:'。'});
  const health = runOf('collection_health');
  const scores = health?.result?.rows.filter(row=>row.metric_key==='risk_score' && row.scenario==='本期'
    && row.value!=null && Number.isFinite(Number(row.value))) ?? [];
  const severity = ['green','yellow','orange','red'];
  const risk = scores.sort((a,b)=>severity.indexOf(String(b.level))-severity.indexOf(String(a.level))
    || Number(b.value)-Number(a.value))[0];
  const riskParts:BriefPart[] = risk && health ? [
    {text:String(risk.entity)+'的回款风险评分为 '},
    {text:String(risk.display_value ?? risk.value), ref:{kind:'row',run_id:health.id,metric:'回款风险评分',
      match:{entity:String(risk.entity),scenario:'本期',metric_key:'risk_score',
        ...(risk.entity_origin ? {entity_origin:String(risk.entity_origin)} : {})},column:'value'}},
    {text:risk.level_label ? '，风险等级为'+risk.level_label+'。':'。'},
  ] : [{text:viewer?'本期尚无已认可的回款风险评分。':'本期尚无可用的回款风险评分。'}];
  const signed = [...state.drafts].reverse().find(d=>d.publication_status==='published');
  const waiting = viewer ? (signed ? '本期已签发《'+signed.title+'》。':'本期尚无已签发文稿。')
    : todos.length ? todos.join('；')+'。' : '本期暂无待处理事项。';
  return {schema_version:1,signature:'',worded:null,lines:[
    line('change','本期变化',change),line('risk','回款风险',riskParts),line('waiting',viewer?'汇报':'待处理',[{text:waiting}]),
  ]};
}

export function Home({w}: {w: Workspace}) {
  const {task,period,state,board,go,session,basis,progress} = w;
  const viewer = session.user.role === 'viewer' || session.user.role === 'admin';
  const confirmed = basis?.status === 'confirmed';
  const [stamp,setStamp] = useState(0);
  const {perform,pending,error} = useAction();
  const owners = useRead(!viewer && period ? period.id : undefined, () =>
    request<{owners:Record<string,string>}>(periodPath(period!,'owners')),stamp);
  const groups = themeOrder(board?.cards.filter(c => c.state === 'accepted') ?? [],state?.runs ?? [],state?.analyses ?? []);
  const cards = groups.flat();
  const imported = !!period && !period.warnings?.some(r => typeof r === 'object' && r.blocking);
  const steps = progressFor(state,cards,imported,confirmed,!!w.collection);
  const todos: {text:string; to:PageId; approval:boolean}[] = (progress?.todo ?? []).map(t => ({
    text:t.text,to:targets[t.target ?? t.kind] ?? 'close',approval:['review','signoff','structure'].includes(t.kind),
  }));
  if (!viewer && (!confirmed || basis?.proposal)) {
    const manager = session.user.role === 'manager';
    todos.unshift({text:manager ? '确认本期财务基数' : basis?.proposal ? '财务基数待经理确认' : '提议本期财务基数',
      to:'fin/basis',approval:manager});
  }
  const events = [
    ...state?.drafts.map(d => ({date:d.created_at,title:'文稿 · '+d.title})) ?? [],
    ...state?.runs.map(r => ({date:r.created_at,title:(state.analyses.find(a => a.id === r.analysis_id)?.question ?? '分析运行')+' · '+r.execution_status})) ?? [],
    ...w.publications?.map(p => ({date:p.published_at,title:p.published_by+' 发布了 '+p.title})) ?? [],
  ].sort((a,b) => b.date.localeCompare(a.date)).slice(0,5);
  return <div className="wa-stack">
    {!viewer && <section className="wa-card">
      <div className="wa-split"><h2>本期进度</h2><span>{steps.filter(s => s.done).length} / 4 项完成</span></div>
      <ol className="wa-progress">{steps.map(({step,label,done,to},i) => {
        const locked = step === 'operations' && !confirmed;
        const owner = owners.data?.owners[step] ?? '';
        return <li key={step} data-state={done ? 'done' : locked ? 'blocked' : 'ready'}>
          <button disabled={locked} onClick={() => go(to)}>
            <i>{done ? <RiCheckLine size={15}/> : locked ? <RiLockLine size={14}/> : i+1}</i><b>{label}</b>
            {!locked && <RiArrowRightLine size={14}/>}
          </button>
          <span>{locked ? '等待财务基数' : done ? '已完成' : '待处理'}</span>
          <label>负责人 <input key={owner} aria-label={label+'负责人'} defaultValue={owner} disabled={session.user.role !== 'manager' || w.readOnly || pending || !owners.data}
            placeholder="待指定" maxLength={100} onKeyDown={e => {if (e.key === 'Enter') e.currentTarget.blur();}}
            onBlur={e => {
              const value = e.currentTarget.value.trim();
              if (value === owner) return;
              void perform(async () => { await request(periodPath(period!,'owners'),session,{step,owner:value}); setStamp(n=>n+1); });
            }}/></label>
          {step === 'import' && <Button variant="link" onClick={() => go('close')}>{reconciliation(progress)}</Button>}
        </li>;
      })}</ol>
      {(error || owners.error) && <p role="alert">{error || owners.error}</p>}
    </section>}
    <div className={viewer ? 'wa-stack' : 'wa-panels'}>
      {!viewer && <section className="wa-card"><h2>我的待办</h2>
        {!todos.length && <p>暂无待办</p>}
        {todos.map((t,i) => <button className="wa-row" key={i} onClick={() => go(t.to)}>
          <span>{t.approval ? '待审批' : '待处理'}</span>{t.text}<RiArrowRightLine size={15}/></button>)}
      </section>}
      <section className="wa-card">
        {task && state ? <MonthBrief taskId={task.id} board={board ?? null} runs={state.runs} analyses={state.analyses}
          datasets={state.datasets} superseded={state.superseded_datasets ?? []} readOnly={w.readOnly} expanded
          supplied={periodBrief(state,groups,viewer,todos.map(t=>t.text))} refreshKey={period?.id ?? ''}
          onOpen={t => go(targets[t] ?? 'reports')} onOpenResult={run => go(destination(run,state))}/> : <h2>本月三句话</h2>}
      </section>
    </div>
    <section className="wa-card"><div className="wa-split"><h2>关键数字</h2><Button variant="link" onClick={() => go('reports')}>打开看板 →</Button></div>
      {board && cards.some(c=>c.kind === 'figure') ? <KeyFigures board={{...board,cards}} view={state ?? null} onBoard={() => go('reports')}/> : <p>本期还没有已认可的数字卡片。</p>}
    </section>
    {viewer ? <section className="wa-card"><Button variant="link" onClick={() => go('reports/drafts')}>查看已发布文稿</Button></section>
      : <section className="wa-card"><h2>团队动态</h2>
        {!events.length && <p>本期还没有分析或发布记录。</p>}
        {events.map((e,i) => <div className="wa-split" key={i}><span>{e.title}</span><time>{when(e.date)}</time></div>)}
      </section>}
  </div>;
}
