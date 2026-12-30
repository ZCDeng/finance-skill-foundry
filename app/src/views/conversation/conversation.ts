import type { AgentEvent } from '../../types/agent.js';
import type { Bridge } from '../../bridge.js';

export type ConversationHistory = Extract<Awaited<ReturnType<NonNullable<Bridge['agentHistory']>>>, {ok: true}>['value'];
export type Shortcut = ConversationHistory['shortcuts'][number];
export type DraftReference = NonNullable<ConversationHistory['draftReference']>;
export type Data = Record<string, unknown>;
export type SourceProps = {taskId: string; onSource: (locator: Data) => void};
export type Tool = {index: number; name: string; result?: Extract<AgentEvent, {type: 'result'}>};

export function succeeded(tool: Tool) {
  return tool.result?.state === 'success';
}

export function object(value: unknown): value is Data {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
export function records(value: unknown): Data[] {
  return Array.isArray(value) ? value.filter(object) : [];
}
export function string(value: unknown) {
  return typeof value === 'string' ? value : '';
}

export interface Turn {
  user?: string;
  author?: string;
  text: string;
  tools: Tool[];
  questions: Data[];
  delivery?: Data;
  children: Map<string, AgentEvent[]>;
  thinking?: boolean;
  error?: string;
  stopped?: boolean;
}

function answerText(answer: unknown): string {
  if (Array.isArray(answer)) return answer.map(answerText).filter(Boolean).join('、');
  return string(answer);
}

// The durable log omits start/end. A user entry (including a resumed answer)
// starts a new turn and a new tool index space in both representations.
export function turnsOf(events: AgentEvent[]) {
  const turns: Turn[] = [];
  const trails = new Map<string, AgentEvent[]>();
  let turn: Turn | undefined;
  for (const event of events) {
    if (event.type === 'end') { turn = undefined; continue; }
    if (event.type === 'start') { turn = undefined; continue; }
    // Children have their own stream. They can finish after their parent
    // ended or while the user has already started another turn.
    if (event.type === 'child') {
      const trail = trails.get(event.sessionId);
      if (trail) { trail.push(event.event); continue; }
      const owner = (typeof event.turn === 'number' ? turns[event.turn] : undefined) ?? turn ?? turns.at(-1);
      if (owner) {
        const next = [event.event];
        trails.set(event.sessionId, next);
        owner.children.set(event.sessionId, next);
        continue;
      }
    }
    if (!turn || event.type === 'user' || event.type === 'answer') {
      turn = {text: '', tools: [], questions: [], children: new Map()};
      turns.push(turn);
    }
    turn.thinking = event.type === 'thinking';
    switch (event.type) {
      case 'user': turn.user = event.text; if (event.author) turn.author=event.author; break;
      case 'answer': turn.user = answerText(event.answers) || '已提交回答'; break;
      case 'text': turn.text += event.text; break;
      case 'delivery': turn.delivery = event.proof; break;
      case 'tool': turn.tools.push({index: event.index, name: event.name}); break;
      case 'result': {
        const tool = turn.tools.find(step => step.index === event.index);
        if (tool) tool.result = event;
        break;
      }
      case 'question': turn.questions[event.index] = event.args; break;
      case 'error': turn.error = event.message; break;
      case 'stopped': turn.stopped = true; break;
      case 'child': {
        const trail = [event.event];
        trails.set(event.sessionId, trail);
        turn.children.set(event.sessionId, trail);
        break;
      }
    }
  }
  return turns;
}

export function append(history: ConversationHistory, event: AgentEvent): ConversationHistory {
  return {...history, events: [...history.events, event],
    turnAuthor: event.type === 'user' ? event.author : ['start','end','stopped'].includes(event.type) ? undefined : history.turnAuthor,
    running: event.type === 'start' ? true : event.type === 'end' || event.type === 'stopped' ? false : history.running,
    pending: event.type === 'end' ? event.pending : event.type === 'answer' ? 0 : history.pending};
}

// The history snapshot may already include events received over the live stream.
// Match only the overlap, never deduplicate repeated text inside a stream.
export function reconcile(history: ConversationHistory, queued: AgentEvent[]) {
  const events = history.events;
  let count = Math.min(events.length, queued.length);
  while (count > 0 && !queued.slice(0, count).every((event, i) =>
    JSON.stringify(event) === JSON.stringify(events[events.length - count + i]))) count--;
  return queued.slice(count).reduce(append, history);
}
