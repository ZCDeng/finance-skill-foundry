import { Accordion, AccordionItem } from '../../components/boardui/base/accordion/accordion.js';
import { succeeded, type Tool } from './conversation.js';

function stateOf(tool: Tool, running: boolean) {
  if (!tool.result) return running ? '进行中' : '未完成';
  if (succeeded(tool)) return '已完成';
  if (tool.result.state === 'interrupted') return '已停止';
  if (tool.result.state === 'running' && running) return '进行中';
  return '需要处理';
}

export function ToolStepGroup({tools, running}: {tools: Tool[]; running: boolean}) {
  const statuses = tools.map(tool => stateOf(tool, running));
  const status = statuses.includes('需要处理') ? '需要处理' : statuses.find(value => value !== '已完成') ?? '已完成';
  return <Accordion className="fa-chat-tools">
    <AccordionItem id="steps" title={`${tools.length} 项工具 · ${status}`}>
      <ol>{tools.map(({index, name}, i) => <li key={index}><span>{name}</span><span>{statuses[i]}</span></li>)}</ol>
    </AccordionItem>
  </Accordion>;
}
