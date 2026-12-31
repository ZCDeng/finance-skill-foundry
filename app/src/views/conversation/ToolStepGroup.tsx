import { ToolCallGroup, type ToolCallStatus } from '../../components/affectui/tool-call-card-clean.js';
import { toolLabel } from './toolLabels.js';
import { succeeded, type Tool } from './conversation.js';

function stateOf(tool: Tool, pending: ToolCallStatus): ToolCallStatus {
  if (!tool.result || tool.result.state === 'running') return pending;
  if (succeeded(tool)) return 'success';
  if (tool.result.state === 'interrupted') return 'stopped';
  return 'attention';
}

export function ToolStepGroup({tools, running, stopped}: {tools: Tool[]; running: boolean; stopped?: boolean}) {
  const pending = stopped ? 'stopped' : running ? 'running' : 'incomplete';
  return <ToolCallGroup calls={tools.map(tool => ({
    index: tool.index, name: toolLabel(tool.name), status: stateOf(tool, pending),
  }))}/>;
}
