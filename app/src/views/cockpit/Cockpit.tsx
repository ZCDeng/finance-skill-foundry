import { useId, type ReactNode } from 'react';
import { RiArrowRightLine, RiCheckboxCircleLine, RiFolderOpenLine, RiListCheck2 } from '@remixicon/react';
import type { OverviewTask, OverviewTodo, TaskRow } from '../../bridge.js';
import { DisclosureSummary } from '../../components/Disclosure.js';
import { Button } from '../../components/ui/button.js';
import { formatPeriod } from '../../lib/period.js';
import { STEP_ICONS } from '../analysis/StepNav.js';
import { sectionOf, stepOf, STEP_WORDS, STEPS, type Step, type StepState } from '../analysis/steps.js';
import { stepLines } from './lines.js';

export const TODO_SHOWN = 3;
const PILLS = 5;

export function currentRow(rows: OverviewTask[], chosen: string | null): OverviewTask | null {
  const picked = chosen ? rows.find((row) => row.task.id === chosen) : undefined;
  if (picked) return picked;
  return rows.reduce<OverviewTask | null>((best, row) => (!best || (row.active_at ?? '') > (best.active_at ?? '') ? row : best), null);
}

export function stepWords(target: string | undefined): string | null {
  if (!target) return null;
  const step = stepOf(sectionOf(target));
  const index = STEPS.findIndex((item) => item.step === step);
  return index < 0 ? null : `${index + 1} ${STEPS[index].label}`;
}

export function TaskName({ task }: { task: TaskRow }) {
  const periodText = task.period ? formatPeriod(task.period) : '';
  const showPeriod = Boolean(periodText) && !task.title.includes(periodText);
  return <>
    <span className="fnd-overview__task-title">{task.title}</span>
    {showPeriod ? <span className="fnd-muted"> · <span className="fnd-period">{periodText}</span></span> : null}
    {task.sample && !task.title.startsWith('示例') ? <span className="fnd-overview__tag">示例</span> : null}
  </>;
}

export function Cockpit({ row, rows, states, onPick, onOpen, onOpenStep, children }: {
  row: OverviewTask; rows: OverviewTask[]; states: Record<Step, StepState> | null;
  onPick(taskId: string): void;
  onOpen(task: TaskRow, target: string): void;
  onOpenStep(task: TaskRow, step: Step): void;
  children?: ReactNode;
}) {
  const id = useId();
  const { task } = row;
  const primaryTodo = row.todo.find((item) => item.target);
  const nextIncompleteStep = states ? STEPS.find(({ step }) => states[step] !== 'done' && states[step] !== 'skipped')?.step : undefined;
  const continueWork = () => {
    if (primaryTodo?.target) onOpen(task, primaryTodo.target);
    else if (nextIncompleteStep) onOpenStep(task, nextIncompleteStep);
    else onOpen(task, 'dashboard');
  };
  return <section className="fnd-cockpit fnd-fold-inset" aria-labelledby={`${id}-task`}>
    <header className="fnd-cockpit__head">
      <div className="fnd-cockpit__name">
        <div className="fnd-cockpit__title-row">
          <div className="fnd-cockpit__title-group">
            <h2 id={`${id}-task`} className="fnd-cockpit__title"><TaskName task={task} /></h2>
            <span className="fnd-cockpit__badge"><RiFolderOpenLine size={13} aria-hidden="true" />当前任务</span>
          </div>
          <Button type="button" size="sm" onClick={continueWork}>
            继续处理<RiArrowRightLine size={14} aria-hidden="true" />
          </Button>
        </div>
        <p className="fnd-cockpit__status">
          <span>{row.building ? '参考结果正在生成' : row.error ? `读取失败：${row.error}` : row.headline?.text ?? ''}</span>
          {row.headline?.detail ? <span className="fnd-muted">（{row.headline.detail}）</span> : null}
          {row.conclusion ? <span className="fnd-overview__conclusion" data-level={row.conclusion.level}>账：{row.conclusion.text}</span> : null}
        </p>
      </div>
    </header>
    {rows.length > 1 ? <div className="fnd-cockpit__switch" role="group" aria-label="切换任务">
        {rows.slice(0, PILLS).map((other) => <button key={other.task.id} type="button" className="fnd-cockpit__pill"
          aria-pressed={other.task.id === task.id} title={other.task.period ? `${other.task.title} · ${formatPeriod(other.task.period)}` : other.task.title}
          onClick={() => onPick(other.task.id)}>{other.task.title}</button>)}
    </div> : null}
    {states ? <Strip row={row} states={states} onOpenStep={onOpenStep} /> : null}
    <div className="fnd-cockpit__body">
      {children}
      <Todos row={row} onOpen={onOpen} />
    </div>
  </section>;
}

function Strip({ row, states, onOpenStep }: { row: OverviewTask; states: Record<Step, StepState>; onOpenStep(task: TaskRow, step: Step): void }) {
  const lines = stepLines(row, states);
  return <div className="fnd-cockpit__strip">
    <ol className="fnd-cockpit__steps">
      {STEPS.map(({ step, label, group }, index) => {
        const Icon = STEP_ICONS[states[step]];
        return <li key={step}>
          <button type="button" className="fnd-cockpit__step" data-state={states[step]} onClick={() => onOpenStep(row.task, step)}
            aria-label={`${index + 1} ${label}（${group}），${STEP_WORDS[states[step]]}：${lines[step]}`}>
            <span className="fnd-cockpit__step-head">
              <Icon className="fnd-cockpit__step-icon" size={14} aria-hidden="true" />
              <span className="fnd-cockpit__step-name">{`${index + 1} ${label}`}</span>
            </span>
            <span className="fnd-cockpit__step-state">{STEP_WORDS[states[step]]}</span>
            <span className="fnd-cockpit__step-line" title={lines[step]}>{lines[step]}</span>
          </button>
        </li>;
      })}
    </ol>
  </div>;
}

function Todos({ row, onOpen }: { row: OverviewTask; onOpen(task: TaskRow, target: string): void }) {
  const id = useId();
  if (row.building || row.error) return null;
  if (!row.todo.length) return <p className="fnd-overview__clear"><RiCheckboxCircleLine size={16} aria-hidden="true" />没有挡住月结的事项。</p>;
  const item = (todo: OverviewTodo, index: number) => <li key={index}>
    <div className="fnd-overview__todo-text">
      <span>{todo.text}{stepWords(todo.target) ? <span className="fnd-overview__tag">{stepWords(todo.target)}</span> : null}</span>
    </div>
    {todo.target ? <Button type="button" size="sm" variant="outline" onClick={() => onOpen(row.task, todo.target!)}>
      去处理<RiArrowRightLine size={13} aria-hidden="true" /><span className="sr-only">：{todo.text}</span>
    </Button> : null}
  </li>;
  const rest = row.todo.slice(TODO_SHOWN);
  return <section className="fnd-cockpit__todos" aria-labelledby={`${id}-todo`}>
    <h3 id={`${id}-todo`} className="fnd-cockpit__h"><RiListCheck2 size={16} aria-hidden="true" />{`等你处理（${row.todo.length}）`}</h3>
    <ul className="fnd-overview__todos">{row.todo.slice(0, TODO_SHOWN).map(item)}</ul>
    {rest.length ? <details className="analysis-details">
      <DisclosureSummary>{`其余 ${rest.length} 条`}</DisclosureSummary>
      <ul className="fnd-overview__todos">{rest.map((todo, index) => item(todo, index + TODO_SHOWN))}</ul>
    </details> : null}
  </section>;
}
