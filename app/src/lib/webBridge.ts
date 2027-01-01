import type { Answer, Appearance, Bridge, ConversationThread } from '../bridge.js';
import type { AgentEvent } from '../types/agent.js';
import type { ContextReceipt, TurnContext } from '../types/financeContext.js';
import type { ReportImportResult } from './reports/model.js';
import { workspaceRequests, type Session } from '../web/api.js';
import { menuPath, type Role } from '../web/menu.js';

export type WebSession = Session;

type WebBridge = Required<Bridge>;
type Result<K extends keyof WebBridge> = Extract<Awaited<ReturnType<WebBridge[K]>>, { ok: true }>['value'];
type Progress = { task: string; phase: string };

class RequestError extends Error {
  constructor(message: string, readonly refused: boolean) { super(message); }
}

function conflictValue(value: unknown) {
  if (value == null || value === '') return '未填写';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (Array.isArray(value)) return value.length ? value.join('、') : '无';
  return typeof value === 'object' ? '多项设置' : String(value);
}

async function read<T>(response: Response): Promise<T> {
  const data = await response.json().catch(() => undefined);
  if (!response.ok) {
    const detail = data?.detail;
    const message = (typeof detail === 'string' ? detail : detail?.message) || '请求失败（' + response.status + '）';
    if (response.status === 409 && Array.isArray(detail?.differences) && detail.differences.length) {
      const lines = detail.differences.slice(0, 5).map((item: {label:string; current:unknown; submitted:unknown}) =>
        item.label + '（当前为' + conflictValue(item.current) + '，本次为' + conflictValue(item.submitted) + '）');
      throw new RequestError([message, ...lines].join('。'), true);
    }
    throw new RequestError(message, response.status >= 400 && response.status < 500);
  }
  if (data === undefined) throw new Error('服务返回的数据无法读取。');
  return data;
}

// The menu, preferences and conversations boot in parallel. Share their first cookie + CSRF pair.
export const SESSION_EXPIRED = 'foundry:session-expired';
export const SESSION_CHANGED = 'foundry:session-changed';
export class SignInRequired extends Error {}
let session: Promise<WebSession> | undefined;
let switching = false;
const { signal } = workspaceRequests;

function requireCurrent(current: Promise<WebSession>) {
  if (signal.aborted || session !== current) throw new SignInRequired('会话已变化，请重新登录。');
}

// A rotated cookie must never supply credentials to the previous page's callbacks.
// A full navigation also tears down streams, conversations and pending form state.
export function reopenWorkspace(ws?: string) {
  if (signal.aborted) return;
  workspaceRequests.abort();
  window.dispatchEvent(new Event(SESSION_CHANGED));
  location.replace(ws ? menuPath('home', { ws }) : '/');
}

function sameMember(a: WebSession, b: WebSession) {
  return a.workspaceId === b.workspaceId && a.user.id === b.user.id &&
    !!a.mustChangePassword === !!b.mustChangePassword &&
    JSON.stringify(a.user.organizations ?? []) === JSON.stringify(b.user.organizations ?? []);
}

function validateSession(value: WebSession) {
  if (!value.csrfToken) throw new Error('未取得会话凭证，请刷新页面。');
  return value;
}

export async function passwordLogin(login: string, password: string) {
  const response = await fetch('/api/auth/password', {
    method: 'POST', credentials: 'same-origin', cache: 'no-store', redirect: 'error',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ login, password }),
  });
  const value = validateSession(await read<WebSession>(response));
  session = Promise.resolve(value);
  return value;
}

export async function changePassword(currentPassword: string, newPassword: string) {
  const current = webSession();
  const value = validateSession(await post<WebSession>('/api/account/password', { currentPassword, newPassword }));
  requireCurrent(current);
  session = Promise.resolve(value);
  return value;
}

export async function switchRole(role: Role): Promise<void> {
  const current = webSession();
  const previous = await current;
  requireCurrent(current);
  if (switching) throw new Error('正在切换身份，请稍候。');
  if (previous.user.role === role) return;
  if (previous.mustChangePassword || !previous.user.roles?.includes(role)) throw new Error('没有该身份的授权。');
  switching = true;
  try {
    const next = validateSession(await post<WebSession>('/api/account/role', { role }));
    requireCurrent(current);
    if (!sameMember(previous, next) || next.user.role !== role || previous.csrfToken === next.csrfToken) {
      throw new Error('切换后的会话不匹配。');
    }
    // Only a change signal crosses tabs. Never persist a token, member or role here.
    try { localStorage.setItem(SESSION_CHANGED, String(Date.now())); } catch { /* Recheck on focus. */ }
    reopenWorkspace(next.workspaceId);
  } catch (error) {
    // A network failure may have followed Set-Cookie. Do not retry or reuse uncertain credentials.
    if (session === current && !(error instanceof RequestError && error.refused)) reopenWorkspace();
    throw error;
  } finally {
    switching = false;
  }
}

export function webSession(credential?: string): Promise<WebSession> {
  if (signal.aborted) return Promise.reject(new SignInRequired('会话已变化，正在重新打开工作空间。'));
  if (session && !credential) return session;
  const pending = fetch('/api/session', {
    cache: 'no-store', credentials: 'same-origin', redirect: 'error',
    ...(credential ? { headers: { Authorization: 'Bearer ' + credential } } : {}),
  }).then(async response => {
    if (response.status === 401) throw new SignInRequired(credential ? '成员凭证无效，请重试。' : '请先登录。');
    return validateSession(await read<WebSession>(response));
  }).catch(error => {
    if (session === pending) session = undefined;
    throw error;
  });
  session = pending;
  return pending;
}

export async function webRead<T>(url: string): Promise<T> {
  const current = webSession();
  const previous = await current;
  requireCurrent(current);
  const response = await fetch(url, { signal, cache: 'no-store', credentials: 'same-origin', redirect: 'error' });
  checkSession(response, current);
  const value = await read<T>(response);
  requireCurrent(current);
  if (url === '/api/session' && !switching) {
    const next = validateSession(value as WebSession);
    if (!sameMember(previous, next) || previous.user.role !== next.user.role || previous.csrfToken !== next.csrfToken) {
      reopenWorkspace(next.workspaceId);
      throw new SignInRequired('会话已变化。');
    }
  }
  return value;
}

/** Refresh grants after self-edit without changing the active role or rotating the cookie. */
export async function refreshRoles() {
  const current = webSession();
  const previous = await current;
  requireCurrent(current);
  const next = await webRead<WebSession>('/api/session');
  requireCurrent(current);
  if (switching) throw new Error('正在切换身份，请稍候。');
  if (JSON.stringify(previous.user.roles) === JSON.stringify(next.user.roles)) return previous;
  session = Promise.resolve(next);
  return next;
}

function checkSession(response: Response, current: Promise<WebSession>, rotation = false) {
  if (response.status === 401 && session === current && !signal.aborted && (!switching || rotation)) {
    session = undefined;
    window.dispatchEvent(new Event(SESSION_EXPIRED));
  }
}

export async function webWrite<T = void>(url: string, method: 'POST' | 'DELETE', body?: Record<string, unknown>) {
  return post<T>(url, body, method);
}

async function post<T>(url: string, payload: FormData | File | Record<string, unknown> | undefined, method = 'POST'): Promise<T> {
  const current = webSession();
  const { csrfToken } = await current;
  requireCurrent(current);
  const rotation = url === '/api/account/role';
  if (switching && !rotation) throw new Error('正在切换身份，请稍候。');
  const put = payload instanceof File;
  const binary = put || payload instanceof FormData;
  const response = await fetch(url, {
    method: put ? 'PUT' : method, signal, credentials: 'same-origin', redirect: 'error',
    headers: { 'X-CSRF-Token': csrfToken, ...(!binary && payload !== undefined && { 'Content-Type': 'application/json' }) },
    body: binary ? payload : JSON.stringify(payload),
  });
  checkSession(response, current, rotation);
  const value = response.status === 204 ? undefined as T : await read<T>(response);
  requireCurrent(current);
  return value;
}

async function answer<T>(work: () => Promise<T>): Promise<Answer<T>> {
  try { return { ok: true, value: await work() }; }
  catch (error) {
    return { ok: false, refused: error instanceof RequestError && error.refused,
      message: error instanceof Error ? error.message : '服务连接失败，请重试。' };
  }
}

function selectFiles(accept: string, multiple = false): Promise<File[]> {
  return new Promise((resolve, reject) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.multiple = multiple;
    input.accept = accept;
    input.hidden = true;
    document.body.append(input);
    const finish = () => { input.remove(); resolve(Array.from(input.files ?? [])); };
    input.onchange = finish;
    input.oncancel = finish;
    try { input.click(); } catch (error) { input.remove(); reject(error); }
  });
}

function multipart(file: File) {
  const data = new FormData();
  data.append('file', file);
  return data;
}

// Small files use multipart. The signed PUT path streams large files without
// constructing a second in-memory buffer or sending credentials to another origin.
const DIRECT_TRANSFER = 10 * 1024 * 1024;
async function presign(method: 'GET' | 'PUT', name: string): Promise<string> {
  const params = new URLSearchParams({ method, name });
  const signed = await post<{ method: string; url: string }>('/api/blobs/presign?' + params, {});
  const url = new URL(signed.url, location.origin);
  if (signed.method !== method || url.origin !== location.origin || url.pathname !== '/api/blobs/transfer') {
    throw new Error('文件传输地址无效。');
  }
  return url.href;
}

async function upload(files: File[]) {
  const paths: string[] = [];
  for (const file of files) {
    const result = file.size >= DIRECT_TRANSFER
      ? await post<{ path: string }>(await presign('PUT', file.name), file)
      : await post<{ path: string }>('/api/files', multipart(file));
    if (!result.path) throw new Error('上传后未获得文件标识。');
    paths.push(result.path);
  }
  return paths;
}

type Download = {
  download_url?: string; path?: string; opened?: string; shown?: string;
  filename?: string; cancelled?: boolean;
};

// Stream through the browser download manager, including large drill-down workbooks.
async function download(result: Download) {
  if (result.cancelled) return;
  const path = result.path || result.opened || result.shown;
  const href = result.download_url || (path && await presign('GET', path));
  if (!href) throw new Error('没有可下载的文件。');
  const url = new URL(href, location.origin);
  if (url.origin !== location.origin || !url.pathname.startsWith('/api/')) throw new Error('下载地址无效。');
  const link = document.createElement('a');
  link.href = url.href;
  link.download = result.filename || '';
  document.body.append(link);
  link.click();
  link.remove();
}

const threads = (task: string) => '/api/tasks/' + encodeURIComponent(task) + '/threads';
const reports = (task: string) => '/api/tasks/' + encodeURIComponent(task) + '/reports/';

export function createWebBridge(): WebBridge {
  const drafts = new Map<string, {task: string; period?: string; draft?: string; draftContext?: TurnContext}>();
  const pending = new Map<string, { payload: string; requestId: string }>();
  const listeners = new Set<(progress: Progress) => void>();
  const rpc = <T>(method: keyof WebBridge, args: unknown[]) => post<T>('/api/bridge/' + method, { args });
  const call = <T>(method: keyof WebBridge, args: unknown[]) => answer(() => rpc<T>(method, args));
  const save = <T>(method: keyof WebBridge, args: unknown[]) => answer(async () => {
    const result = await rpc<T & Download>(method, args);
    await download(result);
    return result;
  });

  async function withProgress<T>(task: string, work: () => Promise<T>): Promise<T> {
    let finished = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      try {
        const progress = await read<Progress>(await fetch(reports(task) + 'progress', { cache: 'no-store' }));
        if (!finished && progress.task === task && progress.phase) listeners.forEach(cb => cb(progress));
      } catch { /* Only the operation's own response determines success or failure. */ }
      if (!finished && listeners.size) timer = setTimeout(poll, 800);
    };
    if (listeners.size) timer = setTimeout(poll, 500);
    try { return await work(); }
    finally { finished = true; clearTimeout(timer); }
  }

  return {
    agentResume: (...args) => call('agentResume', args),
    agentContext: (task, context) => answer(() =>
      post<ContextReceipt>('/api/tasks/' + encodeURIComponent(task) + '/assistant-context', context)),
    agentThreads: (task, period) => answer(async () => {
      return webRead<ConversationThread[]>(threads(task) + (period ? '?periodResultId=' + encodeURIComponent(period) : ''));
    }),
    agentThreadCreate: (task, options) => answer(() => post<ConversationThread>(threads(task), options)),
    agentHistory: id => answer(async () => {
      const incoming = drafts.get(id);
      const history = await rpc<Result<'agentHistory'>>('agentHistory', [id]);
      if (!incoming || incoming !== drafts.get(id)) return history;
      if (id !== history.sessionId || incoming.task !== history.taskId ||
          (history.periodResultId ?? undefined) !== incoming.period) throw new Error('对话与所选任务或版本不匹配。');
      drafts.delete(id);
      return {...history, draft: incoming.draft, draftContext: incoming.draftContext};
    }),
    agentControl: (...args) => call('agentControl', args),
    providersList: (...args) => call('providersList', args),
    providerDiscoverModels: (profile, model) => call('providerDiscoverModels', [profile, model]),
    providerPreflight: (profile, model) => call('providerPreflight', [profile, model]),
    reportSource: (...args) => call('reportSource', args),
    reportPreview: (...args) => call('reportPreview', args),
    reportCancel: (...args) => call('reportCancel', args),
    analysisOpenOutput: (...args) => save('analysisOpenOutput', args),
    analysisState: (...args) => call('analysisState', args),
    analysisReadDataset: (...args) => call('analysisReadDataset', args),
    analysisSave: (...args) => call('analysisSave', args),
    analysisRun: (...args) => call('analysisRun', args),
    analysisDraft: (...args) => call('analysisDraft', args),
    analysisMethodSave: (...args) => call('analysisMethodSave', args),
    analysisMethodApply: (...args) => call('analysisMethodApply', args),
    financeCall: (...args) => call('financeCall', args),
    sourceLocatorOpen: (...args) => call('sourceLocatorOpen', args),
    rollforwardExport: (...args) => save('rollforwardExport', args),
    dashboardExport: (...args) => save('dashboardExport', args),
    timingLog: (...args) => call('timingLog', args),
    firstLookGet: (...args) => call('firstLookGet', args),
    firstLookDone: (...args) => call('firstLookDone', args),
    appInfo: (...args) => call('appInfo', args),
    tasks: (...args) => call('tasks', args),
    task: (...args) => call('task', args),
    gallery: (...args) => call('gallery', args),
    overview: (...args) => call('overview', args),
    libraryDetail: (...args) => call('libraryDetail', args),
    libraryFile: (...args) => save('libraryFile', args),
    analysisExportOpen: (...args) => save('analysisExportOpen', args),
    deliverableText: (...args) => call('deliverableText', args),
    deliverableOpen: (...args) => save('deliverableOpen', args),
    exportWorkbook: (...args) => call('exportWorkbook', args),
    taskRename: (...args) => call('taskRename', args),
    taskArchive: (...args) => call('taskArchive', args),
    taskTrash: (...args) => call('taskTrash', args),
    taskRestore: (...args) => call('taskRestore', args),
    taskPurge: (...args) => call('taskPurge', args),
    taskEmpty: (...args) => call('taskEmpty', args),
    taskNew: (...args) => call('taskNew', args),
    taskSample: (...args) => call('taskSample', args),
    taskSampleReference: (...args) => call('taskSampleReference', args),
    taskSampleNext: (...args) => call('taskSampleNext', args),
    taskSampleRemove: (...args) => call('taskSampleRemove', args),
    templatesExport: (...args) => save('templatesExport', args),
    taskSampleBilling: (...args) => call('taskSampleBilling', args),
    billingCall: (...args) => call('billingCall', args),
    billingDrillExport: (...args) => save('billingDrillExport', args),
    masterMapExport: (...args) => save('masterMapExport', args),
    harnessStatus: (...args) => call('harnessStatus', args),
    harnessOpen: (intent, task, seed, signal) => answer(async () => {
      const result = await rpc<Result<'harnessOpen'>>('harnessOpen', [intent, task, ...(seed ? [seed] : [])]);
      if (signal?.aborted) throw new Error('已取消打开对话。');
      const draft = result.draft ?? seed?.verbatim;
      if (!result.submitted && (draft || seed?.context)) {
        const incoming = {task, period: result.periodResultId ?? seed?.context?.periodResultId, draft, draftContext: seed?.context};
        drafts.set(result.sessionId, incoming);
        signal?.addEventListener('abort', () => {
          if (drafts.get(result.sessionId) === incoming) drafts.delete(result.sessionId);
        }, {once: true});
      }
      return result;
    }),
    previewOpen: (...args) => call('previewOpen', args),
    previewPage: (...args) => call('previewPage', args),
    previewClose: (...args) => call('previewClose', args),

    preferencesGet: () => call('preferencesGet', []),
    preferencesSet: patch => call('preferencesSet', [patch]),
    appearanceGet: () => appearance(),
    appearanceSet: value => appearance(value),
    windowFullScreen: on => answer(async () => {
      const was = Boolean(document.fullscreenElement);
      if (on && !was) await document.documentElement.requestFullscreen();
      if (!on && was) await document.exitFullscreen();
      return { was };
    }),

    analysisAddFiles: task => answer(async () => {
      const files = await selectFiles('.csv,.xlsx,.xls,.json,.md,.txt', true);
      return files.length ? rpc('analysisAddFiles', [task, await upload(files)]) : [];
    }),
    agentAttach: (task, dropped, sessionId) => answer(async () => {
      const files = dropped.length ? dropped : await selectFiles('.csv,.xlsx,.docx,.pdf', true);
      if (files.length > 32) throw new Error('一次最多加入 32 个附件。');
      if (files.some(file => !/\.(xlsx|csv|docx|pdf)$/i.test(file.name))) throw new Error('请选择 Excel、CSV、PDF 或 Word 文件。');
      return files.length ? rpc('agentAttach', [task, await upload(files), ...(sessionId ? [sessionId] : [])]) : [];
    }),
    billingAdd: (task, kind) => answer(async () => {
      const files = await selectFiles('.csv', true);
      return files.length ? rpc('billingAdd', [task, kind, await upload(files)]) : { cancelled: true };
    }),
    financeSourceRefresh: (task, spec) => answer(async () => {
      const [file] = await selectFiles('.csv,.xlsx,.json');
      if (!file) return { cancelled: true };
      const [path] = await upload([file]);
      return rpc('financeSourceRefresh', [task, { ...spec, path }]);
    }),
    masterMapImport: (task, spec) => answer(async () => {
      const [file] = await selectFiles('.xlsx');
      if (!file) return { cancelled: true };
      const [path] = await upload([file]);
      return rpc('masterMapImport', [task, { ...spec, path }]);
    }),
    reportTemplatePublish: task => answer(async () => {
      const [file] = await selectFiles('.docx,.xlsx');
      if (!file) return { cancelled: true };
      const [path] = await upload([file]);
      return rpc('reportTemplatePublish', [task, { path, name: file.name, label: file.name.replace(/\.[^.]+$/, '') }]);
    }),
    reportImport: (task, options) => answer(async () => {
      if (options?.sourceId) return withProgress(task, () => rpc<ReportImportResult>('reportImport', [task, options]));
      const [file] = await selectFiles('.docx,.pdf,.html,.md,.xlsx,.pptx');
      if (!file) return { cancelled: true, warnings: [] };
      if (file.size >= DIRECT_TRANSFER) {
        const [path] = await upload([file]);
        return withProgress(task, () => rpc<ReportImportResult>('reportImport', [task, { ...options, path, name: file.name }]));
      }
      const data = multipart(file);
      for (const [key, value] of Object.entries(options ?? {})) {
        if (value !== undefined) data.append(key, String(value));
      }
      return withProgress(task, () => post<ReportImportResult>(reports(task) + 'import', data));
    }),
    analysisExport: (...args) => withProgress(args[0], () => save<Record<string, unknown>>('analysisExport', args)),
    onReportProgress: cb => {
      listeners.add(cb);
      return () => { listeners.delete(cb); };
    },

    agentSend: async (id, input) => {
      const content = 'text' in input ? { text: input.text } : { answers: input.answers };
      const data = { ...content, model_profile_id: input.provider, model: input.model, purpose: input.purpose, context: input.context };
      // A lost acknowledgement should not create a second turn. Identical text after a
      // successful submission is a new turn, even if it was sent immediately afterwards.
      const payload = JSON.stringify(data);
      const previous = pending.get(id);
      const turn = previous?.payload === payload ? previous : {
        payload, requestId: Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join(''),
      };
      pending.set(id, turn);
      const result = await call<Result<'agentSend'>>('agentSend', [id, { ...data, requestId: turn.requestId }]);
      if ((result.ok || result.refused) && pending.get(id) === turn) pending.delete(id);
      return result;
    },
    onAgentEvent: (cb, sessionId) => {
      if (!sessionId) throw new Error('请选择要连接的对话。');
      let source: EventSource | undefined;
      let closed = false;
      void webSession().then(() => {
        if (closed) return;
        // EventSource reconnects with Last-Event-ID. A session switch closes this instance.
        source = new EventSource('/api/children?sessionId=' + encodeURIComponent(sessionId));
        source.onmessage = message => {
          let frame: { sessionId: string; event: AgentEvent };
          try { frame = JSON.parse(message.data); } catch { return; }
          if (!closed && frame?.sessionId === sessionId && frame.event?.type) cb(sessionId, frame.event);
        };
      }).catch(() => {
        if (!closed) cb(sessionId, { type: 'error', message: '无法连接对话服务，请刷新重试。' });
      });
      return () => { closed = true; source?.close(); };
    },
  };

  function appearance(value?: Appearance) {
    return answer(async () => {
      const result = await rpc<{ appearance: Appearance }>(
        value ? 'appearanceSet' : 'appearanceGet', value ? [value] : [],
      );
      const root = document.documentElement;
      if (result.appearance === 'system') delete root.dataset.theme;
      else root.dataset.theme = result.appearance;
      // index.html reads this copy before the first paint.
      try { localStorage.setItem('foundry:appearance', result.appearance); } catch { /* The account setting still applies after load. */ }
      return result;
    });
  }
}
