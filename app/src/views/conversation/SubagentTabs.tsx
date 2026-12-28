import type { ReactNode } from 'react';
import { Tab, TabList, TabPanel, Tabs } from '../../components/boardui/base/tabs/tabs.js';
import type { AgentEvent } from '../../../electron/agent/client.js';

export function SubagentTabs({trails, render}: {
  trails: Map<string, AgentEvent[]>; render: (sessionId: string, events: AgentEvent[]) => ReactNode;
}) {
  const sessions = Array.from(trails.keys());
  return <Tabs className="fa-chat-children">
    <TabList aria-label="子任务">{sessions.map((id, i) => <Tab key={id} id={id}>子任务 {i + 1}</Tab>)}</TabList>
    {sessions.map(id => <TabPanel key={id} id={id}>{render(id, trails.get(id)!)}</TabPanel>)}
  </Tabs>;
}
