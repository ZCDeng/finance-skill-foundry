import { spawn, type ChildProcess } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { createInterface } from 'node:readline';
import { AgentClient, type AgentEvent, type ChatRequest, type History } from './client.js';
import { PRESET_BY_INTENT, type Intent } from './workspace.js';
import type { ProviderStore } from '../credentials.js';

type Draft = {draft?: string; draftReference?: {draftId: string; revision: number}};
type Options = {
  varRoot: string;
  userData: string;
  providers: ProviderStore;
  publish: (id: string, event: AgentEvent) => void;
  onExit: () => void;
};

export class AgentHost {
  private child?: ChildProcess;
  private connection?: Promise<AgentClient>;
  private opened = new Set<string>();
  private drafts = new Map<string, Draft>();
  private live = new Map<string, AgentEvent[]>();

  constructor(private readonly options: Options) {}

  connect(): Promise<AgentClient> {
    if (this.connection) return this.connection;
    this.connection = new Promise<AgentClient>((resolve, reject) => {
      const env: NodeJS.ProcessEnv = {};
      for (const key of ['PATH', 'HOME', 'TMPDIR', 'LANG', 'LC_ALL', 'FOUNDRY_BIN', 'FOUNDRY_FORMULATOR_BIN'])
        if (process.env[key]) env[key] = process.env[key];
      const child = spawn(process.env.FOUNDRY_BIN ?? 'foundry', [
        'agent-serve', '--var', this.options.varRoot, '--host', '127.0.0.1', '--port', '0',
      ], {env, stdio: ['ignore', 'pipe', 'ignore']});
      this.child = child;
      let ready = false;
      const timer = setTimeout(() => {
        child.kill();
        reject(new Error('对话服务启动超时。'));
      }, 15000);
      const lines = createInterface({input: child.stdout});
      lines.on('line', line => {
        try {
          const {port, token} = JSON.parse(line);
          if (!Number.isInteger(port) || port < 1 || port > 65535 ||
              typeof token !== 'string' || !/^[\w-]{32,}$/.test(token)) return;
          clearTimeout(timer);
          lines.close();
          const client = new AgentClient(port, token);
          void client.stream<{parent: string; record: AgentEvent}>('children', undefined, ({parent, record}) => {
            if (this.opened.has(parent)) this.options.publish(parent, record);
          }).catch(() => { /* Persisted child events are reloaded on reconnect. */ });
          ready = true;
          resolve(client);
        } catch { /* The CLI can emit startup diagnostics before the handshake. */ }
      });
      child.once('error', () => reject(new Error('无法启动本地对话服务。')));
      child.once('close', () => {
        clearTimeout(timer);
        if (this.child === child) {
          this.connection = undefined;
          this.child = undefined;
          if (ready) this.options.onExit();
        }
        reject(new Error('本地对话服务已退出。'));
      });
    });
    return this.connection;
  }

  stop() {
    const child = this.child;
    this.child = undefined;
    this.connection = undefined;
    child?.kill();
  }

  async resume(taskId: string) {
    const client = await this.connect();
    const {sessionId} = await client.json<{sessionId: string}>('resume', {taskId});
    return {...await this.show(sessionId), preset: 'analysis'};
  }

  async open(intent: Intent) {
    return {sessionId: randomUUID().replaceAll('-', ''), preset: PRESET_BY_INTENT[intent]};
  }

  private path(id: string) {
    if (!this.opened.has(id)) throw new Error('请先打开当前任务。');
    return 'sessions/' + id;
  }

  async show(id: string, draft?: string, _workspace?: string, _title?: string,
             action?: {submit?: boolean; draftReference?: Draft['draftReference']}) {
    if (!/^[\w-]+$/.test(id)) throw new Error('会话编号无效。');
    this.opened.add(id);
    const draftReference = action?.draftReference;
    if (draft || draftReference) this.drafts.set(id, {draft, draftReference});
    if (action?.submit && draft) {
      const text = draftReference ? `基于修订 ${draftReference.revision}（${draftReference.draftId}）\n${draft}` : draft;
      await this.send(id, {text});
      this.drafts.delete(id);
      return {sessionId: id, submitted: true};
    }
    return {sessionId: id, submitted: false};
  }

  async history(id: string): Promise<History & Draft> {
    const path = this.path(id);
    const history = await (await this.connect()).json<History>(path);
    const live = this.live.get(id);
    const draft = this.drafts.get(id);
    this.drafts.delete(id);
    return {...history, ...draft, ...(live ? {running: true, events: [...history.events, ...live]} : {})};
  }

  async send(id: string, input: ChatRequest) {
    const path = this.path(id);
    const client = await this.connect();
    const model = await this.options.providers.resolve(input.provider, input.model);
    if (this.live.has(id)) throw new Error('本轮尚未结束，请补充说明或停止。');
    const events: AgentEvent[] = [];
    this.live.set(id, events);
    const publish = (event: AgentEvent) => {
      events.push(event);
      this.options.publish(id, event);
    };
    const answering = 'answers' in input;
    const body = answering ? {model, answers: input.answers} : {model, text: input.text};
    void client.stream(path + (answering ? '/answer' : '/turn'), body, publish).catch(() => {
      publish({type: 'error', message: '对话未完成，请重新打开当前任务。'});
      publish({type: 'end', pending: 0});
    }).finally(() => this.live.delete(id));
    return {submitted: true};
  }

  async control(id: string, action: 'steer' | 'stop', text?: string) {
    const path = this.path(id);
    if (action !== 'steer' && action !== 'stop') throw new Error('不支持此操作。');
    return (await this.connect()).json<{ok: boolean}>(path + '/' + action, {text});
  }
}
