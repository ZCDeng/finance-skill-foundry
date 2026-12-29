/** The only process that sees the loopback token is Electron main. */
export type AgentEvent =
  | {type: 'start' | 'thinking' | 'stopped'}
  | {type: 'user' | 'text'; text: string}
  | {type: 'tool'; index: number; name: string}
  | {type: 'result'; index: number; state: string; cards?: Record<string,unknown>[]; filed?: {sha256:string;ext:string;seq?:number}[]; locator?: Record<string,unknown>}
  | {type: 'question'; index: number; args: Record<string, unknown>}
  | {type: 'answer'; answers: unknown[]}
  | {type: 'delivery'; proof: Record<string, unknown>}
  | {type: 'end'; pending: number}
  | {type: 'error'; message: string; code?: string}
  | {type: 'child'; sessionId: string; turn?: number; event: AgentEvent};
export type History = {taskId: string; sessionId: string; seat: string; events: AgentEvent[]; running: boolean; pending: number};
export type ChatRequest = {text: string; provider?: string; model?: string} | {answers: unknown[]; provider?: string; model?: string};

export class AgentClient {
  constructor(private readonly port: number, private readonly token: string) {}

  private async request(path: string, data?: unknown): Promise<Response> {
    const response = await fetch(`http://127.0.0.1:${this.port}/api/${path}`, {
      method: data === undefined ? 'GET' : 'POST', redirect: 'error',
      headers: {Authorization: 'Bearer ' + this.token, 'Content-Type': 'application/json'},
      body: data === undefined ? undefined : JSON.stringify(data),
    });
    if (!response.ok) {
      await response.body?.cancel();
      throw new Error(response.status === 409 ? '当前对话状态已变化，请重新打开。' : '无法访问这项任务的对话。');
    }
    return response;
  }

  async json<T>(path: string, data?: unknown): Promise<T> {
    return (await this.request(path, data)).json() as Promise<T>;
  }

  async stream<T = AgentEvent>(path: string, data: unknown, publish: (event: T) => void) {
    const response = await this.request(path, data);
    if (!response.body || !response.headers.get('content-type')?.startsWith('text/event-stream'))
      throw new Error('未收到对话事件流。');
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let complete = false;
    try {
      while (true) {
        const {done, value} = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, {stream: true});
        let end: number;
        while ((end = buffer.indexOf('\n\n')) >= 0) {
          const frame = buffer.slice(0, end);
          buffer = buffer.slice(end + 2);
          if (!frame.startsWith('data: ')) continue;
          const event = JSON.parse(frame.slice(6));
          publish(event);
          complete = event.type === 'end';
        }
        if (buffer.length > 8 * 1024 * 1024) throw new Error('对话事件过大。');
      }
      if (!complete) throw new Error('对话服务连接中断。');
    } finally {
      await reader.cancel();
    }
  }
}
