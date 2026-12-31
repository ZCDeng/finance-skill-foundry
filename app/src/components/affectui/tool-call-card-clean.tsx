import {
  RiCheckboxCircleLine, RiErrorWarningLine, RiLoader4Line, RiStopCircleLine, RiTimeLine,
} from '@remixicon/react';
import { Accordion, AccordionItem } from '../boardui/base/accordion/accordion.js';
import './affectui.css';

const states = {
  running: {label: '进行中', Icon: RiLoader4Line},
  success: {label: '已完成', Icon: RiCheckboxCircleLine},
  attention: {label: '需要处理', Icon: RiErrorWarningLine},
  stopped: {label: '已停止', Icon: RiStopCircleLine},
  incomplete: {label: '未完成', Icon: RiTimeLine},
};

export type ToolCallStatus = keyof typeof states;
type ToolCall = {index: number; name: string; status: ToolCallStatus};
const priority: ToolCallStatus[] = ['attention', 'running', 'stopped', 'incomplete'];

function StatusIcon({status}: {status: ToolCallStatus}) {
  const {Icon} = states[status];
  return <Icon aria-hidden="true" size={15} className="fa-affect-icon" data-status={status}/>;
}

export function ToolCallGroup({calls}: {calls: ToolCall[]}) {
  const status = priority.find(state => calls.some(call => call.status === state)) ?? 'success';
  const done = calls.filter(call => call.status === 'success').length;
  const title = <span className="fa-affect-heading" aria-live="polite" aria-atomic="true">
    <StatusIcon status={status}/>
    <span>{calls.length} 项工具 · {states[status].label}</span>
    <span className="fa-affect-progress" aria-hidden="true" data-status={status}>
      <span><span style={{width: (done / calls.length * 100) + '%'}}/></span>
      {done}/{calls.length}
    </span>
  </span>;

  return <Accordion className="fa-affect-tools [&_button]:gap-2 [&_button]:px-3 [&_button]:py-2">
    <AccordionItem id="steps" title={title}>
      <ol>{calls.map(call => <li key={call.index}>
        <span>{call.name}</span>
        <span className="fa-affect-state" data-status={call.status}>
          <StatusIcon status={call.status}/>{states[call.status].label}
        </span>
      </li>)}</ol>
    </AccordionItem>
  </Accordion>;
}
