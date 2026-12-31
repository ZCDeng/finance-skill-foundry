import { RiBarChart2Line, RiCalculatorLine, RiExternalLinkLine, RiPushpinLine, RiLineChartLine } from '@remixicon/react';
import { Button } from '../../components/ui/button.js';
import { OpenWorkbookSource } from '../Preview.js';
import { memo, useContext, useEffect, useState, type ReactNode } from 'react';
import { CARD_ACTION, bridge, type ConversationCardAction, type PinnedCard, type AnalysisState, type Answer } from '../../bridge.js';
import { DisclosureSummary } from '../../components/Disclosure.js';
import { Figure } from '../../components/Figure.js';
import { RankBars, type RankItem } from '../../components/charts/RankBars.js';
import { SmallMultiples } from '../../components/charts/SmallMultiples.js';
import { Sparkline, type SeriesPoint } from '../../components/charts/Sparkline.js';
import { Waterfall, bridgeCloses, type BridgeStep } from '../../components/charts/Waterfall.js';
import { FigureSource } from '../analysis/FigureSource.js';
import { figureSource, type FigureSourceContext, type FigureSourceInfo } from '../analysis/figureSourceInfo.js';
import { matchingRows } from '../analysis/dashboardModel.js';
import { GoalCard, SensitivityCard } from '../analysis/WhatIfCards.js';
import { ScenarioCard } from '../analysis/ScenarioCard.js';
import { scenarioBase } from '../analysis/dashboardScenario.js';
import { whatIfView, WHAT_IF_FLAG } from '../analysis/dashboardWhatIf.js';
import { object, records, string, type Data, type SourceProps } from './conversation.js';

type Props = SourceProps & {card: Data};
function pairs(value: unknown): [string, string][] {
  return Array.isArray(value) ? value.filter(pair =>
    Array.isArray(pair) && typeof pair[0] === 'string' && typeof pair[1] === 'string') : [];
}

// Cards from one tool call share the in-flight read. Never cache a snapshot
// across subsequent turns: superseded datasets and new runs must be visible.
const reads = new Map<string, Promise<Answer<AnalysisState>>>();
function useRunContext(card: Data, taskId: string) {
  const [resolved, setResolved] = useState<{taskId: string; runId: string; context?: FigureSourceContext}>();
  const runId = object(card.source) && card.source.kind !== 'collection' && string(card.source.run_id);
  useEffect(() => {
    if (!runId) return;
    const request = reads.get(taskId) ?? bridge()?.analysisState?.(taskId);
    if (!request) return;
    reads.set(taskId, request);
    let live = true;
    void request.then(result => {
      if (!live) return;
      const state = result.ok && result.value.task_id === taskId ? result.value : undefined;
      const run = state?.runs.find(item => item.id === runId && item.task_id === taskId);
      const context = run && state ? {run, analysis: state.analyses.find(item => item.id === run.analysis_id),
        datasets: state.datasets, superseded: new Set(state.superseded_datasets)} : undefined;
      setResolved({taskId, runId, context});
    }).catch(() => {
      // A saved card can still show its recorded lines without a live workbook.
      if (live) setResolved({taskId, runId});
    }).finally(() => { if (reads.get(taskId) === request) reads.delete(taskId); });
    return () => { live = false; };
  }, [taskId, runId]);
  if (!runId || !bridge()?.analysisState) return undefined;
  return resolved?.taskId === taskId && resolved.runId === runId ? resolved.context : null;
}

function sourceInfo(card: Data, value: string, context?: FigureSourceContext): FigureSourceInfo | undefined {
  if (!object(card.source)) return;
  const source = card.source;
  const display = {metric: string(card.title) || string(card.subject), part: string(card.part), value, facts: pairs(source.facts)};
  const lines = pairs(source.lines);
  if (context) {
    // A projected card may carry just the recorded lines. When its selector
    // identifies a unique row, the workbook resolver can use per-column
    // evidence in preference to the general row citations.
    const pin = object(card.pin) && card.pin.run_id === context.run.id ? card.pin : undefined;
    const match = object(pin?.select) && pin.select.match;
    const rows = object(match) && Object.values(match).every(v => typeof v === 'string')
      ? matchingRows(context.run.result?.rows ?? [], match as Record<string, string>) : [];
    const row = rows.length === 1 ? rows[0] : {};
    const recorded = lines.map(([, text]) => text).join('\n');
    const info = figureSource(context, {...row, source: recorded || row.source}, display);
    return {...info, sources: lines.length ? lines : info.sources};
  }
  return {
    ...display, sources: lines,
    files: records(source.files).map(file => ({
      name: string(file.name), digest: string(file.digest), replaced: file.replaced === true,
    })),
    computed: string(source.computed), stale: source.stale === true, runId: string(source.run_id),
  };
}

function locatorOf(card: Data) {
  const locator = card.locator ?? (object(card.source) && card.source.locator);
  return object(locator) ? locator : undefined;
}

function Lines({rows}: {rows: unknown}) {
  const lines = pairs(rows);
  return lines.length ? <dl className="dashboard-card__beside">
    {lines.map(([label, text], i) => <div key={i}><dt>{label}</dt><dd><Figure text={text}/></dd></div>)}
  </dl> : null;
}

function Amount({card, onSource, taskId}: Props) {
  const text = string(object(card.value) ? card.value.text : card.value);
  const locator = locatorOf(card);
  const context = useRunContext(card, taskId);
  const info = sourceInfo(card, text, context ?? undefined);
  const show = useContext(OpenWorkbookSource);
  const preview = bridge()?.previewOpen;
  const [opening, setOpening] = useState(false);
  const [problem, setProblem] = useState('');
  const ref = info?.references?.length === 1 && !info.stale ? info.references[0] : undefined;
  const direct = !locator && ref?.task === taskId && !!show && !!preview && text && text !== '—';
  async function open() {
    if (!ref || !show || !preview || opening) return;
    setOpening(true);
    setProblem('');
    try {
      const {task, sha256, ...target} = ref;
      const result = await preview(task, sha256, '.xlsx', target);
      if (result.ok) show(result.value);
      else setProblem(result.message);
    } catch {
      setProblem('工作簿暂时无法打开，请重试。');
    } finally { setOpening(false); }
  }
  return <div className="fa-chat-amount">
    <small>{[string(card.subject), string(card.part)].filter(Boolean).join(' · ')}</small>
    {locator && text && text !== '—'
      ? <button type="button" className="fnd-figure-source" aria-label={text + '，打开来源单元格'}
          onClick={() => onSource(locator)}><Figure text={text}/></button>
      : context === null ? <span aria-busy="true" aria-label="正在核对原表"><Figure text={text}/></span>
      : direct ? <div className="flex items-center gap-3">
          <button type="button" className="fnd-figure-source" disabled={opening}
            aria-label={text + '，打开来源单元格'} onClick={() => void open()}><Figure text={text}/></button>
          <FigureSource text={text} info={info} detailsOnly/>
        </div>
      : <FigureSource text={text} info={info}/>}
    {problem && <small role="alert">{problem}</small>}
    {string(card.level_label) && <small>{string(card.level_label)}</small>}
    <Lines rows={card.beside}/>
  </div>;
}

// The compact projection (including collection goals) works without a run.
function WhatIf({card, taskId, onSource}: Props) {
  const context = useRunContext(card, taskId);
  if (context) {
    if (card.kind === 'scenario') {
      const base = scenarioBase(context.run, {entity: string(card.subject), scenario: '本期'});
      if (base) return <ScenarioCard base={base} context={context}/>;
    } else if (object(card.pin) && object(card.pin.select) && object(card.pin.select.match)) {
      const select = card.pin.select;
      const view = whatIfView(card.kind === 'goal' ? 'goal' : 'sensitivity', context.run, {
        match: select.match as Record<string, string>,
        goal: select.goal === 'budget' ? 'budget' : select.goal === 'collection' ? 'collection' : undefined,
        target: string(select.target) || undefined,
      });
      if (view) return 'goal' in view ? <GoalCard view={view} context={context}/> : <SensitivityCard view={view} context={context}/>;
    }
  }
  return <>
    <small>{WHAT_IF_FLAG}</small>
    {card.kind === 'goal' ? <Amount card={card} taskId={taskId} onSource={onSource}/> : <p>{string(card.subject)}</p>}
    {card.kind === 'sensitivity' && <div className="fnd-tablewrap"><table className="analysis-table">
      <thead><tr><th>{string(card.corner)}</th>{Array.isArray(card.columns) &&
        card.columns.map((text, i) => <th key={i}>{string(text)}</th>)}</tr></thead>
      <tbody>{records(card.rows).map((row, i) => <tr key={i}><th>{string(row.label)}</th>
        {records(row.cells).map((cell, j) => <td key={j}><Figure text={string(cell.text)}/></td>)}</tr>)}</tbody>
    </table></div>}
    <Lines rows={card.lines ?? card.basis}/>
    {string(card.caption) && <small>{string(card.caption)}</small>}
  </>;
}

function point(row: Data): row is Data & SeriesPoint {
  return typeof row.label === 'string' && typeof row.text === 'string' && (row.value === null || Number.isFinite(row.value));
}

function chartOf(card: Data, title: string) {
  const unit = string(card.unit);
  if (card.kind === 'bridge' || card.kind === 'waterfall') {
    const steps = records(card.steps);
    if (steps.every((step): step is Data & BridgeStep => point(step) && step.value !== null &&
      (step.kind === 'total' || step.kind === 'delta')) && bridgeCloses(steps))
      return <Waterfall title={title} steps={steps} unit={unit}/>;
  }
  if (card.kind === 'rank') {
    const items = records(card.items);
    const ref = card.reference;
    const reference = object(ref) && typeof ref.value === 'number' ? {value: ref.value, label: string(ref.label)} : undefined;
    if (items.length && items.every((item): item is Data & RankItem => point(item) && item.value !== null))
      return <RankBars title={title} items={items} reference={reference} keepOrder/>;
  }
  if (card.kind === 'trend' || card.kind === 'sparkline') {
    const points = records(card.points);
    if (points.length && points.every(point)) return <Sparkline title={title} points={points} width={320} height={76}/>;
  }
  if (card.kind === 'small_multiples') {
    const series = records(card.series).map(item => ({label: string(item.label), points: records(item.points).filter(point)}));
    if (series.length && series.every(item => item.points.length)) return <SmallMultiples title={title} series={series}/>;
  }
  return null;
}

export const AnswerCard = memo(function AnswerCard({card, taskId, onSource}: Props) {
  const title = string(card.title) || '分析结果';
  const locator = locatorOf(card);
  let body: ReactNode;
  if (card.kind === 'figure') body = <Amount card={card} taskId={taskId} onSource={onSource}/>;
  else if (card.kind === 'compare') body = records(card.items).map((item, i) => <Amount key={i} card={item} taskId={taskId} onSource={onSource}/>);
  else if (['goal', 'sensitivity', 'scenario'].includes(string(card.kind)))
    body = <WhatIf card={card} taskId={taskId} onSource={onSource}/>;
  else {
    const chart = chartOf(card, title);
    if (!chart) return <small>{title} · 图表数据不完整</small>;
    const points = records(card.kind === 'rank' ? card.items : card.kind === 'bridge' || card.kind === 'waterfall'
      ? card.steps : card.kind === 'trend' || card.kind === 'sparkline' ? card.points : []).filter(point);
    const linked = points.filter(item => locatorOf(item));
    body = <>
      {string(card.subject) && <small>{string(card.subject)}</small>}
      {locator ? <button type="button" className="fa-chat-chart" aria-label={title + '，打开来源单元格'}
        onClick={() => onSource(locator)}>{chart}<small>查看来源单元格 {string(locator.excel_range)}</small></button> : chart}
      {points.length > 0 && !linked.length && <details className="fa-result-values">
        <DisclosureSummary tone="quiet">查看图表数值 · {points.length} 项</DisclosureSummary>
        <dl>{points.map((item, i) => <div key={i}><dt>{string(item.label)}</dt>
          <dd><Figure text={string(item.text) || '—'}/></dd></div>)}</dl>
      </details>}
      {linked.map((item, i) => <button key={i} type="button" className="fnd-figure-source"
        onClick={() => onSource(locatorOf(item)!)}>{string(item.label)} <Figure text={string(item.text)}/></button>)}
      {card.kind !== 'bridge' && string(card.unit) && <small>单位 · {string(card.unit)}</small>}
    </>;
  }
  const source = object(card.source) ? card.source : {};
  const runId = string(source.run_id);
  const dispatch = (detail: ConversationCardAction) => window.dispatchEvent(new CustomEvent(CARD_ACTION, { detail }));
  const pin = object(card.pin) && card.pin.run_id === runId && object(card.pin.select)
    && object(card.pin.select.match) && Object.values(card.pin.select.match).every(value => typeof value === 'string')
    && ['figure', 'rank', 'bridge', 'goal', 'sensitivity'].includes(string(card.pin.kind))
    ? {kind:card.pin.kind, title, run_id:runId, select:card.pin.select} as PinnedCard : null;
  const Icon = card.kind === 'figure' ? RiCalculatorLine : card.kind === 'trend' || card.kind === 'sparkline' ? RiLineChartLine : RiBarChart2Line;
  return <section className="fa-chat-card fa-result-card" aria-label={title}>
    <h4><Icon size={17} aria-hidden/>{title}</h4>
    {body}
    {/^[a-f0-9]{32}$/.test(runId) && <div className="fa-result-actions">
      <Button type="button" size="chip" variant="outline" onClick={() => dispatch(source.kind === 'collection'
        ? {action: 'open', taskId, kind: 'collection', runId}
        : {action: 'open', taskId, kind: 'analysis', runId, analysisId: string(source.analysis_id) || null})}><RiExternalLinkLine size={14} aria-hidden/>打开结果</Button>
      {pin && <Button type="button" size="chip" variant="outline" onClick={() => dispatch({action: 'pin', taskId, card: pin})}><RiPushpinLine size={14} aria-hidden/>钉到看板</Button>}
    </div>}
  </section>;
});
