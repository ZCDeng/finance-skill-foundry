import { contextBridge, ipcRenderer, webUtils } from 'electron';

/**
 * The bridge.
 *
 * One method per channel and nothing more. The channel names are written out
 * here rather than imported from `ipc/contract.js`: a sandboxed preload can only
 * require `electron` and a few built-ins, and a relative require throws
 * `module not found` while the bridge silently never appears. A test reads this
 * file and compares the literals against CHANNELS, so a renamed channel fails
 * the suite instead of failing at runtime in a packaged build.
 */
const api = {
  providersList: () => ipcRenderer.invoke('providers:list'),
  providerSave: (input: unknown) => ipcRenderer.invoke('providers:save', input),
  providerDelete: (id: string) => ipcRenderer.invoke('providers:delete', id),
  providerDiscoverModels: (id: unknown, model: string) => ipcRenderer.invoke('providers:discover', id, model),
  providerPreflight: (id: unknown, model: string) => ipcRenderer.invoke('providers:preflight', id, model),
  reportImport: (task: string, options?: unknown) => ipcRenderer.invoke('report:import', task, options),
  reportSource: (task: string, sourceId: string) => ipcRenderer.invoke('report:source', task, sourceId),
  reportPreview: (task: string, document: unknown, title: string) => ipcRenderer.invoke('report:preview', task, document, title),
  reportCancel: (task: string) => ipcRenderer.invoke('report:cancel', task),
  onReportProgress: (cb: (progress: { task: string; phase: string }) => void) => {
    const relay = (_event: unknown, progress: { task: string; phase: string }) => cb(progress);
    ipcRenderer.on('report:progress', relay);
    return () => { ipcRenderer.off('report:progress', relay); };
  },
  analysisOpenOutput: (task: string, runId: string, output: string) => ipcRenderer.invoke('analysis:open-output', task, runId, output),
  analysisState: (task: string) => ipcRenderer.invoke('analysis:state', task),
  analysisAddFiles: (task: string) => ipcRenderer.invoke('analysis:add-files', task),
  reportTemplatePublish: (task: string) => ipcRenderer.invoke('report-template:publish', task),
  analysisReadDataset: (task: string, id: string) => ipcRenderer.invoke('analysis:read-dataset', task, id),
  analysisSave: (task: string, spec: unknown) => ipcRenderer.invoke('analysis:save', task, spec),
  analysisRun: (task: string, id: string) => ipcRenderer.invoke('analysis:run', task, id),
  analysisDraft: (task: string, spec: unknown) => ipcRenderer.invoke('analysis:draft', task, spec),
  analysisExport: (task: string, id: string, format: string, mode?: 'management' | 'audit') => ipcRenderer.invoke('analysis:export', task, id, format, mode),
  analysisMethodSave: (task: string, id: string, name: string) => ipcRenderer.invoke('analysis:method-save', task, id, name),
  analysisMethodApply: (task: string, id: string, bindings: unknown, parameters: unknown = []) => ipcRenderer.invoke('analysis:method-apply', task, id, bindings, parameters),
  financeCall: (task: string, command: string, spec?: unknown) => ipcRenderer.invoke('finance:call', task, command, spec),
  financeSourceRefresh: (task: string, spec: unknown) => ipcRenderer.invoke('finance:source-refresh', task, spec),
  rollforwardExport: (task: string, runId: string, name?: string) => ipcRenderer.invoke('rollforward:export', task, runId, name),
  dashboardExport: (task: string, format: string, snapshot: unknown) => ipcRenderer.invoke('dashboard:export', task, format, snapshot),
  timingLog: (entry: unknown) => ipcRenderer.invoke('timing:log', entry),
  appearanceGet: () => ipcRenderer.invoke('appearance:get'),
  appearanceSet: (appearance: string) => ipcRenderer.invoke('appearance:set', appearance),
  windowFullScreen: (on: boolean) => ipcRenderer.invoke('window:full-screen', on),
  firstLookGet: () => ipcRenderer.invoke('first-look:get'),
  firstLookDone: () => ipcRenderer.invoke('first-look:done'),
  preferencesGet: () => ipcRenderer.invoke('preferences:get'),
  preferencesSet: (patch: unknown) => ipcRenderer.invoke('preferences:set', patch),
  appInfo: () => ipcRenderer.invoke('app:info'),
  appRevealData: () => ipcRenderer.invoke('app:reveal-data'),
  tasks: (lifecycle?: string) => ipcRenderer.invoke('foundry:tasks', lifecycle),
  task: (id: string) => ipcRenderer.invoke('foundry:task', id),
  gallery: () => ipcRenderer.invoke('foundry:gallery'),
  overview: () => ipcRenderer.invoke('foundry:overview'),
  libraryDetail: (task: string, draft: string) => ipcRenderer.invoke('foundry:library-detail', task, draft),
  libraryFile: (task: string, file: unknown, action: 'open' | 'reveal') =>
    ipcRenderer.invoke('foundry:library-file', task, file, action),
  deliverableText: (task: string, sha: string) =>
    ipcRenderer.invoke('foundry:deliverable-text', task, sha),
  deliverableOpen: (task: string, sha: string, ext: string) =>
    ipcRenderer.invoke('foundry:deliverable-open', task, sha, ext),
  analysisExportOpen: (task: string, sha: string, format: string) =>
    ipcRenderer.invoke('analysis:export-open', task, sha, format),
  exportWorkbook: (task: string, window: string) =>
    ipcRenderer.invoke('foundry:export-workbook', task, window),
  taskRename: (task: string, title: string) => ipcRenderer.invoke('foundry:task-rename', task, title),
  taskArchive: (task: string) => ipcRenderer.invoke('foundry:task-archive', task),
  taskTrash: (task: string) => ipcRenderer.invoke('foundry:task-trash', task),
  taskRestore: (task: string) => ipcRenderer.invoke('foundry:task-restore', task),
  taskPurge: (task: string) => ipcRenderer.invoke('foundry:task-purge', task),
  taskEmpty: (lifecycle: string, ids: string[]) => ipcRenderer.invoke('foundry:task-empty', lifecycle, ids),
  taskSample: () => ipcRenderer.invoke('foundry:task-sample'),
  taskSampleReference: (rebuild?: boolean) => ipcRenderer.invoke('foundry:task-sample-reference', rebuild === true),
  taskSampleNext: () => ipcRenderer.invoke('foundry:task-sample-next'),
  taskSampleRemove: () => ipcRenderer.invoke('foundry:task-sample-remove'),
  templatesExport: () => ipcRenderer.invoke('foundry:templates-export'),
  taskSampleBilling: (task: string) => ipcRenderer.invoke('foundry:task-sample-billing', task),
  billingAdd: (task: string, kind: string) => ipcRenderer.invoke('billing:add', task, kind),
  billingCall: (task: string, command: string, spec?: unknown) => ipcRenderer.invoke('billing:call', task, command, spec),
  billingDrillExport: (task: string, spec: unknown) => ipcRenderer.invoke('billing:drill-export', task, spec),
  masterMapImport: (task: string, spec?: unknown) => ipcRenderer.invoke('master-map:import', task, spec),
  masterMapExport: (task: string, spec?: unknown) => ipcRenderer.invoke('master-map:export', task, spec),
  taskNew: (title: string, period: string) =>
    ipcRenderer.invoke('foundry:task-new', title, period),
  harnessStatus: () => ipcRenderer.invoke('harness:status'),
  harnessOpen: (intent: string, task: string, seed?: unknown) =>
    ipcRenderer.invoke('harness:open', intent, task, seed),
  formulatorLaunch: () => ipcRenderer.invoke('formulator:launch'),
  formulatorStop: () => ipcRenderer.invoke('formulator:stop'),
  formulatorStatus: () => ipcRenderer.invoke('formulator:status'),
  sourceLocatorOpen: (task: string, spec: unknown) =>
    ipcRenderer.invoke('source-locator:open', task, spec),
  previewOpen: (task: string, sha: string, ext: string, source?: unknown) =>
    ipcRenderer.invoke('preview:open', task, sha, ext, source),
  previewPage: (task: string, sha: string, request: unknown) =>
    ipcRenderer.invoke('preview:page', task, sha, request),
  previewClose: () => ipcRenderer.invoke('preview:close'),
  agentHistory: (id: string) => ipcRenderer.invoke('agent:history', id),
  agentSend: (id: string, input: unknown) => ipcRenderer.invoke('agent:send', id, input),
  agentControl: (id: string, action: string, text?: string) => ipcRenderer.invoke('agent:control', id, action, text),
  agentAttach: (task: string, files: File[]) => ipcRenderer.invoke('agent:attach', task, files.map(file => webUtils.getPathForFile(file))),
  onAgentEvent: (cb: (id: string, event: unknown) => void) => {
    const relay = (_e: unknown, id: string, event: unknown) => cb(id, event);
    ipcRenderer.on('agent:event', relay);
    return () => { ipcRenderer.off('agent:event', relay); };
  },
  paneVisible: (screen: string) => ipcRenderer.invoke('pane:visible', screen),
  /**
   * A channel main pushes on (see `PUSHED` in reads.test.ts). Returns its own unsubscribe, because a
   * renderer that re-subscribed on every effect run would stack listeners and
   * report one refusal several times.
   */
  onHarnessRefused: (cb: (reason: string) => void) => {
    const relay = (_event: unknown, reason: string) => cb(reason);
    ipcRenderer.on('harness:refused', relay);
    return () => {
      ipcRenderer.off('harness:refused', relay);
    };
  },
  onHarnessExited: (cb: () => void) => {
    const relay = () => cb();
    ipcRenderer.on('harness:exited', relay);
    return () => {
      ipcRenderer.off('harness:exited', relay);
    };
  },
  /** A click on a card in the assistant's answer, already checked by the host. */
  onHarnessCardAction: (cb: (action: unknown) => void) => {
    const relay = (_event: unknown, action: unknown) => cb(action);
    ipcRenderer.on('harness:card-action', relay);
    return () => {
      ipcRenderer.off('harness:card-action', relay);
    };
  },
};

export type PreloadAPI = typeof api;

contextBridge.exposeInMainWorld('foundry', api);
