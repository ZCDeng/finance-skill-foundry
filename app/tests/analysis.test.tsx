// @vitest-environment jsdom
import { press } from './press.js';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const pdfjsMock = vi.hoisted(() => ({
  workerOptions: { workerSrc: '' },
  getDocument: vi.fn(() => ({
    promise: Promise.resolve({
      numPages: 1,
      getPage: async () => ({
        getViewport: () => ({ width: 1, height: 1 }),
        render: () => ({ promise: Promise.resolve(), cancel() {} }),
      }),
    }),
  })),
}));
vi.mock('pdfjs-dist', () => ({
  GlobalWorkerOptions: pdfjsMock.workerOptions,
  getDocument: pdfjsMock.getDocument,
}));
import { Analysis } from '../src/views/Analysis.js';
import { PreferencesProvider } from '../src/components/Preferences.js';
import { DraftBody } from '../src/views/analysis/DraftBody.js';
import { documentFromMarkdown, documentToMarkdown } from '../src/lib/reports/format.js';
import type { Answer, AnalysisDraft, AnalysisRevision, AnalysisRun, AnalysisState, Bridge, DatasetSnapshot, ConversationCardAction, OverviewTask, Preferences, TaskRow } from '../src/bridge.js';
import { acrossElements } from './text-match.js';
import { writeCopy } from '../src/views/analysis/workingCopy.js';
import healthFixture from './fixtures/collection-health-run.json';

const task: TaskRow = { id: 'a'.repeat(32), title: '华东经营分析', period: null, skill_id: null, created_at: '2026-09-05T00:00:00Z', windows: 0 };
const object = { task_id: task.id, schema_version: 1, created_at: task.created_at };
const source: DatasetSnapshot = { ...object, id: 'b'.repeat(32), name: '本月实际', kind: 'table', source_hash: 'c'.repeat(64), source_name: 'actual.csv',
  metadata: { currency: 'CNY', unit: '元' }, schema: [{ name: 'profit', type: 'DECIMAL(38,2)' }], row_count: 1 };
const budgetSource: DatasetSnapshot = { ...source, id: '1'.repeat(32), name: '本月预算', source_hash: '1'.repeat(64), source_name: 'budget.csv' };
const analysis: AnalysisRevision = { ...object, id: 'd'.repeat(32), question: '华东利润分析', sql: 'select profit * ? as profit from actual',
  bindings: { actual: source.id }, parameters: ['0.85'], assumptions: ['回款率 85%'], grain: ['项目'], relationships: [],
  metrics: [{ name: '经营利润', expression: '收入−成本−费用' }, '利润率'] };
const run: AnalysisRun = { ...object, id: 'e'.repeat(32), analysis_id: analysis.id, execution_status: 'succeeded',
  reproducibility_status: 'reproducible', publication_status: 'draft', review_status: 'unreviewed', input_hashes: { [source.id]: source.source_hash },
  result: { columns: [{ name: 'profit', type: 'DECIMAL(38,2)' }], rows: [{ profit: '900719925474099.99' }], row_count: 1, truncated: false } };
const draft: AnalysisDraft = { ...object, id: 'f'.repeat(32), title: '经营简报', body: '利润有所改善。', run_ids: [run.id],
  claims: [{ basis: 'calculation', run_id: run.id, row: 0, column: 'profit', value: '900719925474099.99' }],
  publication_status: 'archived', review_status: 'accepted', limitations: ['业务原因待访谈确认'] };
const initial: AnalysisState = { task_id: task.id, datasets: [source], analyses: [analysis], runs: [run], drafts: [draft], methods: [] };
const success = <T,>(value: T): Answer<T> => ({ ok: true, value });
function mountBridge(overrides: Partial<Bridge> = {}) {
  const api = { analysisState: vi.fn(async () => success(initial)), ...overrides };
  (globalThis as unknown as { foundry: Partial<Bridge> }).foundry = api;
  return api;
}
/** Opens a step, or one of 汇报's three (看板, 文稿, 写回 Excel) by way of 汇报. */
function openTab(name: RegExp) {
  if (/文稿|看板|写回/.test(name.source) && !screen.queryByRole('tab', { name })) openTab(/汇报/);
  fireEvent.click(screen.getByRole('tab', { name }));
}
/** Sets the task scope where it is set now, on 范围, and comes back to 财务分析. */
async function setScope(fields: Record<string, string>) {
  openTab(/范围/);
  await screen.findByRole('region', { name: '分析范围' });
  for (const [label, value] of Object.entries(fields)) fireEvent.change(screen.getByLabelText(`分析范围${label}`), { target: { value } });
  openTab(/财务分析/);
}
function openDraftEditor() {
  openTab(/文稿/);
  const edit = screen.queryByRole('tab', { name: '编辑', selected: false });
  if (edit) fireEvent.click(edit);
}
function openAnalysisEditor() {
  openTab(/财务分析/);
  if (settingsEntryOrDialog()) openFinanceSettings();
  const adjust = screen.queryByText('调整参数、假设与资料');
  if (adjust?.closest('details')) (adjust.closest('details') as HTMLDetailsElement).open = true;
}
/** 自己动手算 holds one fold that picks scope and calculates: 范围与计算, or 计算定义与参数 for a non-finance analysis. */
const SETTINGS = /^(范围与计算|计算定义与参数)$/;
function settingsSummary() {
  return document.querySelector<HTMLElement>('details.analysis-finance-setup > summary');
}
function settingsButton() {
  const summary = settingsSummary();
  if (!summary) throw new Error('no 范围与计算 fold');
  return summary;
}
function settingsEntryOrDialog() {
  return screen.queryByRole('region', { name: SETTINGS }) ?? settingsSummary();
}
async function waitForSettingsButton() {
  await waitFor(() => expect(settingsButton()).toBeTruthy());
}
async function waitForSettingsEntryOrDialog() {
  await waitFor(() => expect(settingsEntryOrDialog()).toBeTruthy());
}
/** Opens the fold as a click on its summary would: the native toggle, then React's onToggle. */
function toggleSettings(open: boolean) {
  const details = settingsButton().parentElement as HTMLDetailsElement;
  details.open = open;
  fireEvent(details, new Event('toggle'));
}
function openFinanceSettings() {
  const existing = screen.queryByRole('region', { name: SETTINGS });
  if (existing) return existing;
  toggleSettings(true);
  return screen.getByRole('region', { name: SETTINGS });
}
function expectFinanceSettingsClosed() {
  expect((settingsButton().parentElement as HTMLDetailsElement).open).toBe(false);
  expect(screen.queryByRole('region', { name: SETTINGS })).toBeNull();
}
function exportDraft() {
  press(screen.getByRole('button', { name: '导出' }));
  fireEvent.click(screen.getByRole('menuitem', { name: /导出文稿/ }));
}
/** 方法库 has no step of its own: the sidebar opens it, as the section prop does here. */
function openMethods() {
  for (const summary of screen.queryAllByText('高级：参数与计算定义')) {
    if (summary.closest('details')) (summary.closest('details') as HTMLDetailsElement).open = true;
  }
}
async function openSourceRefreshDetails() {
  const heading = await screen.findByText('更新 ERP 来源');
  const details = heading.closest('details') as HTMLDetailsElement | null;
  expect(details).toBeTruthy();
  if (!details!.open) fireEvent.click(heading.closest('summary')!);
  expect(details!.open).toBe(true);
  return details!;
}
function sourceRefreshField(label: string) {
  const details = screen.getByText('更新 ERP 来源').closest('details') as HTMLDetailsElement;
  return within(details).getByLabelText(label);
}
function chooseSearchable(label: string, option: RegExp | string) {
  fireEvent.click(screen.getByRole('button', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
}
function deferred<T>() {
  let resolve!: (value: T | PromiseLike<T>) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise; reject = rejectPromise;
  });
  return { promise, resolve, reject };
}
const props = { task, tasks: [task], onPick: vi.fn(), onNew: vi.fn(), onChat: vi.fn() };
afterEach(() => { cleanup(); delete (globalThis as unknown as { foundry?: Bridge }).foundry; vi.clearAllMocks(); vi.useRealTimers(); sessionStorage.clear(); });

describe('every step: its purpose on top, 本期不做 and 下一步', () => {
  /** 总览's month-close blocks for this task: 来源 and 结构 done, 范围 done, 控制 still open. */
  const progress = { task, headline: { state: 'not_ready', text: '' }, conclusion: { level: 'not_assessable', text: '' }, todo: [],
    blocks: [['scope', 'done'], ['source', 'done'], ['structure', 'done'], ['controls', 'blocked'], ['exceptions', 'done']]
      .map(([key, state]) => ({ key, label: key, state })) } as unknown as OverviewTask;
  function mountWithPreferences() {
    let saved: Preferences = { technical: false, brief_open: true, start: 'overview', accent: 'blue', samples_read: [], skipped_steps: {}, people: [], current_person: '', tried: [], tips_open: true, legacy_tools: false };
    const preferencesSet = vi.fn(async (patch: Partial<Preferences>) => success(saved = { ...saved, ...patch }));
    mountBridge({ preferencesGet: vi.fn(async () => success(saved)), preferencesSet });
    render(<PreferencesProvider><Analysis {...props} embedded section="scope" progress={progress} /></PreferencesProvider>);
    return preferencesSet;
  }

  it('says what the step is for, and only the steps after 范围 can be left out this period', async () => {
    mountWithPreferences();
    expect(await screen.findByText('确认算哪个月、哪个组织、什么单位和币种，后面每一步都按这个范围算。')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '本期不做' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '下一步：3 勾稽' }));
    expect(screen.getByRole('tab', { name: '3 勾稽，待处理' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByText('核对套表的勾稽关系和差异，做到「可提交经理复核」。')).toBeTruthy();
  });

  it('marks 勾稽 本期不做 for this task, passes it by, and says the analyses rest on figures it has not checked', async () => {
    const preferencesSet = mountWithPreferences();
    await screen.findByText(/后面每一步都按这个范围算/);
    openTab(/勾稽/);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: '本期不做' })); });
    expect(preferencesSet).toHaveBeenCalledWith({ skipped_steps: { [task.id]: ['close'] } });
    expect(screen.getByRole('tab', { name: '3 勾稽，本期不做' })).toBeTruthy();
    // The step stays open to read; the mark can be taken back.
    expect(screen.getByRole('button', { name: '恢复这一步' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^下一步/ })?.textContent).toBe('下一步：4 财务分析');
    openTab(/范围/);
    fireEvent.click(screen.getByRole('button', { name: '下一步：4 财务分析' }));
    expect(screen.queryByText('未经月结勾稽')).toBeNull();
    openTab(/勾稽/);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: '恢复这一步' })); });
    expect(preferencesSet).toHaveBeenLastCalledWith({ skipped_steps: {} });
    openTab(/财务分析/);
    expect(screen.queryByText('未经月结勾稽')).toBeNull();
  });

  it('offers no 本期不做 where the choice cannot be kept, and no 下一步 after 汇报', async () => {
    mountBridge();
    render(<Analysis {...props} embedded section="drafts" />);
    expect(await screen.findByText('把认可的关键数字和文稿整理好，拿给老板看。')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '本期不做' })).toBeNull();
    expect(screen.queryByRole('button', { name: /^下一步/ })).toBeNull();
  });
});

describe('analysis workbench', () => {
  it('shows a complete workbook as sheets instead of an empty flat table', async () => {
    const workbook: DatasetSnapshot = { ...source, name: '月结套表', source_name: '月结.xlsx', kind: 'workbook',
      schema: [], row_count: 0, transformation: { sheet_count: 2 } };
    const analysisReadDataset = vi.fn(async () => success({ ...workbook, workbook: { sheets: [
      { name: '00·封面', rows: 12, columns: 8 }, { name: '04·合并利润表', rows: 40, columns: 7 },
    ] } }));
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [workbook] }), analysisReadDataset });
    render(<Analysis {...props} embedded section="materials" />);
    expect((await screen.findByText('月结套表', { selector: '.fnd-title' })).closest('li')!.textContent).toContain('Excel 工作簿 · 2 张工作表');
    fireEvent.click(screen.getByRole('button', { name: '查看内容：月结套表' }));
    const directory = await screen.findByRole('table', { name: '工作表目录' });
    expect(within(directory).getByText('00·封面')).toBeTruthy();
    expect(within(directory).getByText('04·合并利润表')).toBeTruthy();
    expect(screen.queryByText(/Excel 工作簿 · 0 行/)).toBeNull();
    expect(analysisReadDataset).toHaveBeenCalledWith(task.id, workbook.id);
  });

  it('starts from the user question, then opens the created task with that same question', async () => {
    mountBridge();
    let finish!: () => void;
    const onNew = vi.fn(() => new Promise<void>((resolve) => { finish = resolve; }));
    const onChat = vi.fn();
    const { rerender } = render(<Analysis {...props} task={null} tasks={[]} onNew={onNew} onChat={onChat} />);
    expect(screen.queryByLabelText('期间')).toBeNull();
    fireEvent.change(screen.getByLabelText('你想分析什么？'), { target: { value: '  利润为什么没达标？  ' } });
    fireEvent.click(screen.getByRole('button', { name: '开始分析' }));
    expect(onNew).toHaveBeenCalledWith('利润为什么没达标？');
    rerender(<Analysis {...props} onNew={onNew} onChat={onChat} />);
    await act(async () => finish());
    await waitFor(() => expect(onChat).toHaveBeenCalledExactlyOnceWith('利润为什么没达标？', undefined,
      expect.objectContaining({ submit: true, requestId: expect.any(String), targetTaskId: task.id })));
  });

  it('adds first files after creation even when task props arrive before the create promise finishes', async () => {
    const analysisAddFiles = vi.fn(async () => success([source]));
    mountBridge({ analysisAddFiles });
    let finish!: () => void;
    const onNew = vi.fn(() => new Promise<void>((resolve) => { finish = resolve; }));
    const { rerender } = render(<Analysis {...props} task={null} tasks={[]} onNew={onNew} />);
    fireEvent.click(screen.getByRole('button', { name: '添加资料' }));
    rerender(<Analysis {...props} onNew={onNew} />);
    expect(analysisAddFiles).not.toHaveBeenCalled();
    await act(async () => finish());
    await waitFor(() => expect(analysisAddFiles).toHaveBeenCalledExactlyOnceWith(task.id));
    expect(props.onChat).not.toHaveBeenCalled();
    expect(screen.getByRole('status').textContent).toContain('已加入 1 份资料');
  });

  it('shows service failure with no synthetic results', async () => {
    mountBridge({ analysisState: async () => ({ ok: false, refused: true, message: '分析存储不可读取' }) });
    render(<Analysis {...props} />);
    expect((await screen.findByRole('alert')).textContent).toBe('分析存储不可读取');
    expect(screen.queryByText('900,719,925,474,099.99')).toBeNull();
  });

  it('ignores a delayed response for the previously selected task', async () => {
    const other = { ...task, id: '1'.repeat(32), title: '西南回款' };
    let finish!: (answer: Answer<AnalysisState>) => void;
    mountBridge({ analysisState: vi.fn((id: string) => id === task.id
      ? new Promise<Answer<AnalysisState>>((resolve) => { finish = resolve; })
      : Promise.resolve(success({ ...initial, task_id: other.id, datasets: [{ ...source, task_id: other.id, name: '西南资料' }] }))) });
    const { rerender } = render(<Analysis {...props} />);
    rerender(<Analysis {...props} task={other} tasks={[task, other]} />);
    await screen.findByText('西南资料');
    await act(async () => finish(success(initial)));
    expect(screen.queryByText('本月实际')).toBeNull();
    expect(screen.getByText('西南资料')).toBeTruthy();
  });

  it('preserves exact Decimal text and separates execution, reproducibility, review and publication', async () => {
    mountBridge(); render(<Analysis {...props} />); await screen.findByText('本月实际');
    openAnalysisEditor();
    expect(screen.getByText('900,719,925,474,099.99')).toBeTruthy();
    expect(screen.getByText('指标：经营利润：收入−成本−费用；利润率')).toBeTruthy();
    expect(within(screen.getByLabelText('结果状态')).getByText('计算成功')).toBeTruthy();
    expect(screen.getByText('可复算')).toBeTruthy();
    expect(screen.getByText('未阅')).toBeTruthy();
    const sql = screen.getByLabelText('计算 SQL');
    expect(sql.closest('details')?.open).toBe(false);
  });

  it('reads script analyses without treating them as SQL revisions', async () => {
    const script: AnalysisRevision = { ...analysis, sql: null, engine: 'python', code: 'print("利润 30")' };
    const scriptRun: AnalysisRun = { ...run, engine: 'python', stdout: '利润 30', result: { columns: [], rows: [], row_count: 0, truncated: false },
      reproducibility_status: 'unverified', outputs: [{ path: 'profit.csv', sha256: '9'.repeat(64), artifact_path: 'run_outputs/profit.csv', size: 9 }] };
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [script], runs: [scriptRun] }) });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openAnalysisEditor();
    expect(screen.getByLabelText('脚本计算输出').textContent).toBe('利润 30');
    expect(screen.getByLabelText('脚本计算输出').closest('details')?.open).toBe(false);
    expect(screen.getByText('脚本输出 · 1 行')).toBeTruthy();
    expect(screen.getByText(/profit.csv/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '保存新版并重跑' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '调整或重跑此分析' }));
    await waitFor(() => expect(props.onChat).toHaveBeenCalledWith(expect.stringContaining(analysis.id), undefined));
  });

  it('opens an archived script output through its task and run, and reports a refused opening', async () => {
    const script: AnalysisRevision = { ...analysis, sql: null, engine: 'python', code: 'print("利润 30")' };
    const scriptRun: AnalysisRun = { ...run, engine: 'python', outputs: [{ path: 'profit.csv', sha256: '9'.repeat(64), artifact_path: 'run_outputs/profit.csv', size: 9 }] };
    const analysisOpenOutput = vi.fn(async () => ({ ok: false as const, refused: true, message: '输出文件摘要不匹配' }));
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [script], runs: [scriptRun] }), analysisOpenOutput });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openAnalysisEditor();
    fireEvent.click(screen.getByRole('button', { name: '打开文件 profit.csv' }));
    await waitFor(() => expect(analysisOpenOutput).toHaveBeenCalledWith(task.id, run.id, 'profit.csv'));
    expect((await screen.findByRole('alert')).textContent).toBe('输出文件摘要不匹配');
    expect(screen.queryByText('已打开 profit.csv。')).toBeNull();
  });

  it('saves edits into a successor, runs that successor, and preserves its definition if the run fails', async () => {
    const next = { ...analysis, id: '2'.repeat(32), parameters: ['0.90'], parent_id: analysis.id };
    const analysisSave = vi.fn(async () => success(next));
    const analysisRun = vi.fn(async () => ({ ok: false as const, refused: true, message: '计算超时' }));
    const api = mountBridge({ analysisSave, analysisRun });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openAnalysisEditor();
    fireEvent.change(screen.getByLabelText('参数 · 第 1 项'), { target: { value: '0.90' } });
    fireEvent.click(screen.getByRole('button', { name: '保存新版并重跑' }));
    await waitFor(() => expect(analysisRun).toHaveBeenCalledWith(task.id, next.id));
    expect(analysisSave.mock.calls[0]).toEqual([task.id, expect.objectContaining({ parameters: ['0.90'], parent_id: analysis.id, bindings: analysis.bindings })]);
    expect((await screen.findByRole('alert')).textContent).toBe('计算超时');
    expect(api.analysisState).toHaveBeenCalledTimes(2);
  });
  it('keeps the settings drawer open when save-and-run returns a failed run record', async () => {
    const next = { ...analysis, id: '2'.repeat(32), parameters: ['0.90'], parent_id: analysis.id };
    const failedRun: AnalysisRun = { ...run, id: '3'.repeat(32), analysis_id: next.id, execution_status: 'failed', error: 'SQL 除数为零' };
    const analysisSave = vi.fn(async () => success(next));
    const analysisRun = vi.fn(async () => success(failedRun));
    mountBridge({ analysisSave, analysisRun });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openAnalysisEditor();
    fireEvent.change(screen.getByLabelText('参数 · 第 1 项'), { target: { value: '0.90' } });
    fireEvent.click(screen.getByRole('button', { name: '保存新版并重跑' }));
    await waitFor(() => expect(analysisRun).toHaveBeenCalledWith(task.id, next.id));
    expect((await screen.findByRole('alert')).textContent).toBe('SQL 除数为零');
    expect(screen.getByRole('region', { name: SETTINGS })).toBeTruthy();
    expect(screen.getByRole('region', { name: SETTINGS })).toBeTruthy();
  });

  it('closes the settings drawer when rerunning the current saved version succeeds', async () => {
    const analysisRun = vi.fn(async () => success({ ...run, id: '3'.repeat(32), execution_status: 'succeeded' }));
    mountBridge({ analysisRun });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openAnalysisEditor();
    fireEvent.click(screen.getByRole('button', { name: '重跑当前已保存版本' }));
    await waitFor(() => expect(analysisRun).toHaveBeenCalledWith(task.id, analysis.id));
    await waitFor(() => expectFinanceSettingsClosed());
  });

  it('keeps the settings drawer open when rerunning the current saved version returns a failed run record', async () => {
    const analysisRun = vi.fn(async () => success({ ...run, id: '3'.repeat(32), execution_status: 'failed', error: '计算脚本失败' }));
    mountBridge({ analysisRun });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openAnalysisEditor();
    fireEvent.click(screen.getByRole('button', { name: '重跑当前已保存版本' }));
    await waitFor(() => expect(analysisRun).toHaveBeenCalledWith(task.id, analysis.id));
    expect((await screen.findByRole('alert')).textContent).toBe('计算脚本失败');
    expect(screen.getByRole('region', { name: SETTINGS })).toBeTruthy();
    expect(screen.getByRole('region', { name: SETTINGS })).toBeTruthy();
  });


  it('picks 管理版 or 审计版 as a radio setting apart from the export formats, and exports in the picked version', async () => {
    const analysisExport = vi.fn(async () => success({ path: '/tmp/report.md' }));
    mountBridge({ analysisExport });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openDraftEditor();
    press(screen.getByRole('button', { name: '导出' }));
    const management = await screen.findByRole('menuitemradio', { name: '管理版' });
    expect(management.getAttribute('aria-checked')).toBe('true');
    fireEvent.click(screen.getByRole('menuitemradio', { name: '审计版' }));
    expect(screen.getByRole('menuitemradio', { name: '审计版' }).getAttribute('aria-checked')).toBe('true');
    expect(screen.getAllByRole('separator').length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('menuitem', { name: /导出文稿/ }));
    await waitFor(() => expect(analysisExport).toHaveBeenCalledWith(task.id, draft.id, 'md', 'audit'));
  });

  it('retains run references when revising a draft, resets review, and exports only saved text', async () => {
    const analysisDraft = vi.fn(async () => success({ ...draft, id: '3'.repeat(32), body: '这是我的专业判断。', publication_status: 'draft', review_status: 'unreviewed' }));
    const analysisExport = vi.fn(async () => success({ path: '/tmp/report.md' }));
    mountBridge({ analysisDraft, analysisExport });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openDraftEditor();
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '这是我的专业判断。' } });
    expect((screen.getByLabelText('我的审阅状态') as HTMLSelectElement).value).toBe('unreviewed');
    exportDraft();
    await waitFor(() => expect(analysisExport).toHaveBeenCalledWith(task.id, '3'.repeat(32), 'md', 'management'));
    await waitFor(() => expect(analysisDraft).toHaveBeenCalledWith(task.id, expect.objectContaining({
      parent_id: draft.id, body: '这是我的专业判断。', run_ids: [run.id], claims: draft.claims, review_status: 'unreviewed', publication_status: 'draft',
    })));
  });

  it('retains unsaved draft and parameter edits while checking results in other tabs and versions', async () => {
    const earlier = { ...analysis, id: '8'.repeat(32), parameters: ['0.70'] };
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [earlier, analysis] }) });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openDraftEditor();
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '尚未保存的经营判断。' } });
    openAnalysisEditor();
    fireEvent.change(screen.getByLabelText('参数 · 第 1 项'), { target: { value: '0.93' } });
    // Versions are told apart by their order, not by an identifier prefix.
    chooseSearchable('分析版本', /第 1 版/);
    expect((screen.getByLabelText('参数 · 第 1 项') as HTMLInputElement).value).toBe('0.70');
    chooseSearchable('分析版本', /第 2 版/);
    expect((screen.getByLabelText('参数 · 第 1 项') as HTMLInputElement).value).toBe('0.93');
    openDraftEditor();
    expect((screen.getByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe('尚未保存的经营判断。');
    openTab(/资料/);
    openAnalysisEditor();
    expect((screen.getByLabelText('参数 · 第 1 项') as HTMLInputElement).value).toBe('0.93');
  });

  it('scopes unsaved edits to both task and version when switching tasks', async () => {
    const other = { ...task, id: '9'.repeat(32), title: '西南经营分析' };
    mountBridge({ analysisState: async (id) => success(id === task.id ? initial
      : { ...initial, task_id: other.id, datasets: [{ ...source, task_id: other.id }], drafts: [{ ...draft, task_id: other.id, body: '西南原稿。' }] }) });
    const { rerender } = render(<Analysis {...props} tasks={[task, other]} />); await screen.findByText('本月实际');
    openDraftEditor();
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '仅属于华东的未保存判断。' } });
    rerender(<Analysis {...props} task={other} tasks={[task, other]} />); await screen.findByText('本月实际');
    openDraftEditor();
    expect((screen.getByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe('西南原稿。');
    rerender(<Analysis {...props} tasks={[task, other]} />); await screen.findByText('本月实际');
    openDraftEditor();
    expect((screen.getByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe('仅属于华东的未保存判断。');
  });

  it('refreshes assistant updates on reactivation without replacing the versions being edited', async () => {
    let backend = initial;
    const analysisState = vi.fn(async () => success(backend));
    mountBridge({ analysisState });
    const { rerender } = render(<Analysis {...props} active />); await screen.findByText('本月实际');
    openAnalysisEditor();
    fireEvent.change(screen.getByLabelText('参数 · 第 1 项'), { target: { value: '0.92' } });
    openDraftEditor();
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '返回后还要继续写的判断。' } });
    rerender(<Analysis {...props} active={false} />);
    backend = { ...initial, datasets: [...initial.datasets, { ...source, id: '6'.repeat(32), name: '助手新加预算' }],
      analyses: [...initial.analyses, { ...analysis, id: '7'.repeat(32), question: '助手新计算的预算差异' }],
      drafts: [...initial.drafts, { ...draft, id: '8'.repeat(32), title: '助手新增报告', body: '新的远端正文。' }] };
    expect(analysisState).toHaveBeenCalledTimes(1);
    rerender(<Analysis {...props} active />);
    await waitFor(() => expect(analysisState).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByRole('button', { name: '文稿版本' }));
    expect(await screen.findByRole('option', { name: /助手新增报告/ })).toBeTruthy();
    fireEvent.keyDown(screen.getByLabelText('文稿版本搜索'), { key: 'Escape' });
    expect((screen.getByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe('返回后还要继续写的判断。');
    openAnalysisEditor();
    expect((screen.getByLabelText('参数 · 第 1 项') as HTMLInputElement).value).toBe('0.92');
    // The picker names the version; the result heading is the task name for screen readers, the version question sits in 技术信息.
    expect(screen.getByRole('button', { name: '分析版本' }).textContent).toContain('第 1 版（共 2 版）');
    expect(screen.getByRole('heading', { name: task.title, level: 3 }).className).toBe('sr-only');
    expect(screen.queryByRole('heading', { name: '华东利润分析' })).toBeNull();
    expect([...document.querySelectorAll('.analysis-result .analysis-technical-list')].map((item) => item.textContent).join(' ')).toContain('版本问题华东利润分析');
    fireEvent.click(screen.getByRole('button', { name: '分析版本' }));
    expect(await screen.findByRole('option', { name: /助手新计算的预算差异/ })).toBeTruthy();
    fireEvent.keyDown(screen.getByLabelText('分析版本搜索'), { key: 'Escape' });
    openTab(/资料/);
    expect(screen.getByText('助手新加预算')).toBeTruthy();
    rerender(<Analysis {...props} active />);
    expect(analysisState).toHaveBeenCalledTimes(2);
  });

  it('pins the selected report despite newer drafts and sends a revision-bound handoff', async () => {
    const selected = { ...draft, seq: 17 };
    const latest = { ...draft, id: '8'.repeat(32), parent_id: selected.id, seq: 22, title: '新版草稿', body: '新版内容' };
    const onChat = vi.fn().mockRejectedValueOnce(new Error('请先处理排队的提问'));
    mountBridge();
    render(<Analysis {...props} page="reports/drafts" section="drafts" embedded onChat={onChat}
      workspaceState={{ ...initial, drafts: [selected, latest] }}
      draftRequest={{ count: 1, taskId: task.id, draftId: selected.id }} />);
    expect(await screen.findByText(/已有新版/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '围绕此稿继续分析' }));
    expect(await screen.findByText('请先处理排队的提问')).toBeTruthy();
    expect(onChat).toHaveBeenCalledWith(undefined, selected.id, expect.objectContaining({
      requireAck: true, context: { scene: 'report', refs: [{ kind: 'draft', draftId: selected.id, revision: 17 }] },
    }));
  });

  it('passes the selected report source alongside its exact revision', async () => {
    const selected = { ...draft, seq: 17 };
    const onChat = vi.fn();
    mountBridge();
    render(<Analysis {...props} page="reports/drafts" section="drafts" embedded onChat={onChat}
      workspaceState={{ ...initial, drafts: [selected] }} />);
    const source = await screen.findByText('核对引用计算 1');
    fireEvent.click(source);
    expect(onChat).toHaveBeenCalledWith(expect.any(String), draft.id, expect.objectContaining({
      requireAck: true, context: { scene: 'report', refs: [
        { kind: 'draft', draftId: draft.id, revision: 17 }, { kind: 'run', runId: run.id },
      ] },
    }));
  });

  it('does not open the latest draft when an explicit request is absent from the current view', async () => {
    mountBridge();
    render(<Analysis {...props} page="reports/drafts" section="drafts" embedded workspaceState={initial}
      draftRequest={{ count: 1, taskId: task.id, draftId: '8'.repeat(32) }} />);
    expect((await screen.findByRole('alert')).textContent).toContain('所选修订');
    expect(screen.queryByRole('button', { name: '围绕此稿继续分析' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '查看最新修订' }));
    expect(await screen.findByRole('button', { name: '围绕此稿继续分析' })).toBeTruthy();
  });

  it('lets the user start a blank report when a prior selection is absent from an empty period', async () => {
    mountBridge();
    render(<Analysis {...props} page="reports/drafts" section="drafts" embedded workspaceState={{ ...initial, drafts: [] }}
      draftRequest={{ count: 1, taskId: task.id, draftId: draft.id }} />);
    fireEvent.click(await screen.findByRole('button', { name: '新建空白文稿' }));
    expect((await screen.findByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe('');
    expect(props.onChat).not.toHaveBeenCalled();
  });

  it('only clears the question after acknowledgement and keeps edits made during handoff', async () => {
    const pending = deferred<void>();
    const onChat = vi.fn().mockRejectedValueOnce(new Error('队列暂不可用')).mockReturnValueOnce(pending.promise);
    mountBridge();
    render(<Analysis {...props} onChat={onChat} />);
    await screen.findByText('本月实际');
    const question = screen.getByLabelText('接下来想了解什么？') as HTMLTextAreaElement;
    fireEvent.change(question, { target: { value: '  请复核  ' } });
    fireEvent.click(screen.getByRole('button', { name: '继续分析' }));
    expect(await screen.findByText('队列暂不可用')).toBeTruthy();
    expect(question.value).toBe('  请复核  ');
    expect(onChat).toHaveBeenCalledWith('请复核', undefined, expect.objectContaining({ requireAck: true }));
    fireEvent.click(screen.getByRole('button', { name: '继续分析' }));
    fireEvent.change(question, { target: { value: '请复核后说明差额' } });
    await act(async () => pending.resolve());
    expect(question.value).toBe('请复核后说明差额');
  });

  it('continues analysis with the selected archived draft id', async () => {
    mountBridge(); render(<Analysis {...props} />); await screen.findByText('本月实际');
    openDraftEditor();
    fireEvent.click(screen.getByRole('button', { name: '围绕此稿继续分析' }));
    await waitFor(() => expect(props.onChat).toHaveBeenCalledWith(undefined, draft.id));
  });

  it('does not turn a rejected export into a success message', async () => {
    mountBridge({ analysisExport: async () => ({ ok: false, refused: true, message: '保存位置不可写' }) });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openDraftEditor();
    exportDraft();
    expect((await screen.findByRole('alert')).textContent).toBe('保存位置不可写');
    expect(screen.queryByText(/已导出/)).toBeNull();
  });

  it('shows background content together with the original source hash', async () => {
    const notes = { ...source, id: '4'.repeat(32), kind: 'background', name: '经营说明', source_name: 'notes.md', schema: [], row_count: 0 };
    const analysisReadDataset = vi.fn(async () => success({ ...notes, text: '项目成本增加可能与临时运输有关。' }));
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [notes] }), analysisReadDataset });
    render(<Analysis {...props} />);
    fireEvent.click(await screen.findByRole('button', { name: /经营说明/ }));
    expect(await screen.findByText('项目成本增加可能与临时运输有关。')).toBeTruthy();
    expect(screen.getByText(new RegExp(notes.source_hash))).toBeTruthy();
    expect(analysisReadDataset).toHaveBeenCalledWith(task.id, notes.id);
  });

  it('preserves named parameters, conversion rules and execution limits when making a revision', async () => {
    const named = { ...analysis, parameters: { rate: '0.85' }, conversion_rules: [{ unit: '万元', factor: '10000' }], timeout_seconds: 10, max_rows: 500 };
    const analysisSave = vi.fn(async () => success(named));
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [named] }), analysisSave, analysisRun: async () => success(run) });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openAnalysisEditor();
    fireEvent.change(screen.getByLabelText('参数 · rate'), { target: { value: '0.90' } });
    fireEvent.click(screen.getByRole('button', { name: '保存新版并重跑' }));
    await waitFor(() => expect(analysisSave).toHaveBeenCalledWith(task.id, expect.objectContaining({
      parameters: { rate: '0.90' }, conversion_rules: named.conversion_rules, timeout_seconds: 10, max_rows: 500,
    })));
  });

  it('requires explicit datasets for a saved method rather than silently reusing previous data', async () => {
    const method = { ...object, id: '5'.repeat(32), name: '利润比较法', sql: 'select * from actual', input_contracts: { actual: { schema: source.schema! } } };
    const analysisMethodApply = vi.fn(async () => success(analysis));
    mountBridge({ analysisState: async () => success({ ...initial, methods: [method] }), analysisMethodApply });
    const { rerender } = render(<Analysis {...props} />); await screen.findByText('本月实际');
    rerender(<Analysis {...props} section="methods" />); openMethods();
    const button = screen.getByRole('button', { name: '用这些资料创建分析' });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    chooseSearchable('选择 实际资料', /本月实际/);
    fireEvent.click(button);
    await waitFor(() => expect(analysisMethodApply).toHaveBeenCalledWith(task.id, method.id, { actual: source.id }, []));
  });

  it('labels known method inputs in manager words while submitting original aliases', async () => {
    const method = { ...object, id: '4'.repeat(32), name: '预算差异法', sql: 'select * from actual join budget',
      input_contracts: { actual: { schema: source.schema! }, budget: { schema: budgetSource.schema! } } };
    const analysisMethodApply = vi.fn(async () => success(analysis));
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [source, budgetSource], methods: [method] }), analysisMethodApply });
    const { rerender } = render(<Analysis {...props} />); await screen.findByText('本月实际');
    rerender(<Analysis {...props} section="methods" />); openMethods();
    expect(screen.queryByLabelText('选择 actual 资料')).toBeNull();
    chooseSearchable('选择 实际资料', /本月实际/);
    chooseSearchable('选择 预算资料', /本月预算/);
    fireEvent.click(screen.getByRole('button', { name: '用这些资料创建分析' }));
    await waitFor(() => expect(analysisMethodApply).toHaveBeenCalledWith(task.id, method.id, { actual: source.id, budget: budgetSource.id }, []));
  });

  it('passes this run\'s method parameters as exact strings with explicit names', async () => {
    const method = { ...object, id: '6'.repeat(32), name: '回款情景', sql: 'select profit * $rate from actual', input_contracts: { actual: { schema: source.schema! } } };
    const analysisMethodApply = vi.fn(async () => success(analysis));
    mountBridge({ analysisState: async () => success({ ...initial, methods: [method] }), analysisMethodApply });
    const { rerender } = render(<Analysis {...props} />); await screen.findByText('本月实际');
    rerender(<Analysis {...props} section="methods" />); openMethods();
    chooseSearchable('选择 实际资料', /本月实际/);
    fireEvent.click(screen.getByRole('button', { name: '添加方法参数' }));
    fireEvent.change(screen.getByLabelText('参数 1 的值'), { target: { value: '0.8500000000000001' } });
    fireEvent.change(screen.getByLabelText('参数 1 的名称（可选）'), { target: { value: 'rate' } });
    fireEvent.click(screen.getByRole('button', { name: '用这些资料创建分析' }));
    await waitFor(() => expect(analysisMethodApply).toHaveBeenCalledWith(task.id, method.id, { actual: source.id }, { rate: '0.8500000000000001' }));
  });

  it('builds method parameter fields from the saved contract without exposing old values', async () => {
    const method = { ...object, id: '7'.repeat(32), name: '区域比较', sql: 'select * from actual where region=$1',
      input_contracts: { actual: { schema: source.schema! } }, parameter_contract: [{ parameter: '1', type: 'VARCHAR', source: 'literal' }] };
    const analysisMethodApply = vi.fn(async () => success(analysis));
    mountBridge({ analysisState: async () => success({ ...initial, methods: [method] }), analysisMethodApply });
    const { rerender } = render(<Analysis {...props} />); await screen.findByText('本月实际');
    rerender(<Analysis {...props} section="methods" />); openMethods();
    const input = screen.getByLabelText('参数 1 的值 · 文本') as HTMLInputElement;
    expect(input.value).toBe('');
    expect(screen.queryByRole('button', { name: '添加方法参数' })).toBeNull();
    fireEvent.change(input, { target: { value: '华东' } });
    chooseSearchable('选择 实际资料', /本月实际/);
    fireEvent.click(screen.getByRole('button', { name: '用这些资料创建分析' }));
    await waitFor(() => expect(analysisMethodApply).toHaveBeenCalledWith(task.id, method.id, { actual: source.id }, ['华东']));
  });

  it('returns to the new analysis start without immediately creating an empty task', async () => {
    mountBridge(); render(<Analysis {...props} />); await screen.findByText('本月实际');
    fireEvent.click(screen.getByRole('button', { name: '新建分析任务' }));
    expect(props.onPick).toHaveBeenCalledWith('');
    expect(props.onNew).not.toHaveBeenCalled();
  });

  it('resumes an existing task without forcing the manager to type another question', async () => {
    mountBridge(); render(<Analysis {...props} />); await screen.findByText('本月实际');
    fireEvent.click(screen.getByRole('button', { name: '继续分析' }));
    await waitFor(() => expect(props.onChat).toHaveBeenCalledWith(undefined, undefined));
  });

  it('keeps the complete initial question after creating a task for a cancelled file selection', async () => {
    mountBridge({ analysisAddFiles: async () => success([]) });
    const prompt = '华东本月利润为什么没达标？'.repeat(20);
    const onChat = vi.fn(async () => { throw new Error('会话暂时不可用'); });
    const { rerender } = render(<Analysis {...props} task={null} tasks={[]} onChat={onChat} />);
    fireEvent.change(screen.getByLabelText('你想分析什么？'), { target: { value: prompt } });
    fireEvent.click(screen.getByRole('button', { name: '添加资料' }));
    rerender(<Analysis {...props} onChat={onChat} />);
    await waitFor(() => expect(onChat).toHaveBeenCalledWith(prompt, undefined, expect.objectContaining({ submit: false, targetTaskId: task.id })));
    expect((screen.getByLabelText('接下来想了解什么？') as HTMLTextAreaElement).value).toBe(prompt);
  });

  it('saves a dirty analysis successor before handing its exact revision to the assistant', async () => {
    const next = { ...analysis, id: '2'.repeat(32), parameters: ['0.93'] };
    const analysisSave = vi.fn(async () => success(next));
    mountBridge({ analysisSave });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openAnalysisEditor();
    fireEvent.change(screen.getByLabelText('参数 · 第 1 项'), { target: { value: '0.93' } });
    fireEvent.click(screen.getByRole('button', { name: '与助手调整计算方式' }));
    await waitFor(() => expect(analysisSave).toHaveBeenCalledWith(task.id, expect.objectContaining({ parameters: ['0.93'], parent_id: analysis.id })));
    expect(props.onChat).toHaveBeenCalledWith(expect.stringContaining(next.id), undefined, expect.objectContaining({ targetTaskId: task.id }));
    expect(analysisSave.mock.invocationCallOrder[0]).toBeLessThan(props.onChat.mock.invocationCallOrder[0]);
  });

  it('saves the current draft body before handing it to the assistant', async () => {
    const next = { ...draft, id: '4'.repeat(32), body: '请核实这段新判断。' };
    const analysisDraft = vi.fn(async () => success(next));
    mountBridge({ analysisDraft });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openDraftEditor();
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: next.body } });
    fireEvent.click(screen.getByRole('button', { name: '围绕此稿继续分析' }));
    await waitFor(() => expect(analysisDraft).toHaveBeenCalledWith(task.id, expect.objectContaining({ body: next.body, parent_id: draft.id })));
    expect(props.onChat).toHaveBeenCalledWith(undefined, next.id, expect.objectContaining({ targetTaskId: task.id }));
  });

  it('keeps the edited report on a blocked handoff and retries without saving another revision', async () => {
    const next = { ...draft, id: '4'.repeat(32), seq: 23, body: '交接后还需保留的草稿。' };
    const analysisDraft = vi.fn(async () => success(next));
    const onChat = vi.fn().mockRejectedValueOnce(new Error('请先处理排队的提问')).mockResolvedValueOnce(undefined);
    mountBridge({ analysisDraft });
    render(<Analysis {...props} page="reports/drafts" section="drafts" embedded onChat={onChat} workspaceState={initial} />);
    fireEvent.click(screen.getByRole('tab', { name: '编辑' }));
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: next.body } });
    fireEvent.click(screen.getByRole('button', { name: '围绕此稿继续分析' }));
    expect(await screen.findByText('请先处理排队的提问')).toBeTruthy();
    expect((screen.getByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe(next.body);
    fireEvent.click(screen.getByRole('button', { name: '围绕此稿继续分析' }));
    await waitFor(() => expect(onChat).toHaveBeenCalledTimes(2));
    expect(analysisDraft).toHaveBeenCalledTimes(1);
    expect(onChat.mock.calls[1]).toEqual(onChat.mock.calls[0]);
    expect(onChat.mock.calls[0][2]).toEqual(expect.objectContaining({ requireAck: true,
      context: { scene: 'report', refs: [{ kind: 'draft', draftId: next.id, revision: 23 }] },
    }));
  });

  it('keeps a dirty draft and blocks export when saving that exact version fails', async () => {
    const analysisExport = vi.fn();
    mountBridge({ analysisDraft: async () => ({ ok: false, refused: true, message: '文稿保存失败' }), analysisExport });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openDraftEditor();
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '不能丢失的修改。' } });
    exportDraft();
    expect((await screen.findByRole('alert')).textContent).toBe('文稿保存失败');
    expect(analysisExport).not.toHaveBeenCalled();
    expect((screen.getByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe('不能丢失的修改。');
  });

  it('restores task-scoped working copies after the workspace is remounted', async () => {
    mountBridge();
    const view = render(<Analysis {...props} />); await screen.findByText('本月实际');
    fireEvent.change(screen.getByLabelText('接下来想了解什么？'), { target: { value: '留待补充资料的问题。' } });
    openDraftEditor();
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '需要继续推敲的判断。' } });
    view.unmount();
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    expect((screen.getByLabelText('接下来想了解什么？') as HTMLTextAreaElement).value).toBe('留待补充资料的问题。');
    openDraftEditor();
    expect((screen.getByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe('需要继续推敲的判断。');
  });

  it('supports keyboard navigation across the steps', async () => {
    mountBridge(); render(<Analysis {...props} />); await screen.findByText('本月实际');
    const first = screen.getByRole('tab', { name: /资料/ });
    first.focus(); fireEvent.keyDown(first, { key: 'ArrowRight' });
    expect(screen.getByRole('tab', { name: /范围/ }).getAttribute('aria-selected')).toBe('true');
    expect(document.activeElement).toBe(screen.getByRole('tab', { name: /范围/ }));
  });

  it('embeds an existing task without another task header or composer and exposes materials import', async () => {
    const onSectionChange = vi.fn();
    const analysisAddFiles = vi.fn(async () => success([]));
    mountBridge({ analysisAddFiles });
    render(<Analysis {...props} embedded section="results" onSectionChange={onSectionChange} />);
    await screen.findByText('900,719,925,474,099.99');
    expect(screen.queryByLabelText('接下来想了解什么？')).toBeNull();
    expect(screen.queryByRole('heading', { name: task.title, level: 2 })).toBeNull();
    expect(screen.queryByRole('tab', { name: /方法/ })).toBeNull();
    openTab(/资料/);
    expect(onSectionChange).toHaveBeenCalledWith('materials');
    fireEvent.click(screen.getByRole('button', { name: '添加资料' }));
    await waitFor(() => expect(analysisAddFiles).toHaveBeenCalledWith(task.id));
  });

  it('keeps one successful result visible after a later failure, and opens exact history records', async () => {
    const newer = { ...analysis, id: '1'.repeat(32), question: '新的成本口径' };
    const failed = { ...run, id: '2'.repeat(32), analysis_id: newer.id, execution_status: 'failed', error: '缺少成本列', result: undefined };
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [analysis, newer], runs: [run, failed] }) });
    render(<Analysis {...props} embedded section="results" />);
    await screen.findByText('900,719,925,474,099.99');
    const resultArea = screen.getByText('900,719,925,474,099.99').closest('.analysis-result') as HTMLElement;
    expect(within(resultArea).getAllByRole('table')).toHaveLength(1);
    expect(screen.getByText('900,719,925,474,099.99').closest('td')?.classList.contains('analysis-number')).toBe(true);
    expectFinanceSettingsClosed();
    fireEvent.click(screen.getByRole('button', { name: '查看未完成的计算' }));
    expect((await screen.findByRole('alert')).textContent).toBe('缺少成本列');
    // A failed run shows no result table. The account-map editor is a table of
    // its own elsewhere on the page, so this looks where the result would be.
    expect(document.querySelector('.analysis-result table')).toBeNull();
    expect(screen.getByRole('button', { name: '分析版本' }).textContent).toContain('第 2 版（共 2 版）');
    expect(screen.getByRole('heading', { name: task.title, level: 3 }).className).toBe('sr-only');
    expect(screen.queryByRole('heading', { name: '新的成本口径' })).toBeNull();
    expect([...document.querySelectorAll('.analysis-result .analysis-technical-list')].map((item) => item.textContent).join(' ')).toContain('版本问题新的成本口径');
  });

  it('opens a local evidence panel and returns keyboard focus when it is dismissed', async () => {
    const analysisReadDataset = vi.fn(async () => success({ text: '本次依据内容' }));
    mountBridge({ analysisReadDataset }); render(<Analysis {...props} embedded section="results" />);
    await screen.findByText('900,719,925,474,099.99');
    const trigger = screen.getByRole('button', { name: '查看本次计算依据' });
    fireEvent.click(trigger);
    const panel = screen.getByRole('dialog', { name: '本次计算依据' });
    expect(panel.closest('.analysis-content')).toBeTruthy();
    expect(panel.getAttribute('aria-modal')).toBe('false');
    expect(document.activeElement).toBe(screen.getByRole('button', { name: '关闭计算依据' }));
    fireEvent.click(within(panel).getByRole('button', { name: '查看 本月实际' }));
    await waitFor(() => expect(analysisReadDataset).toHaveBeenCalledWith(task.id, source.id));
    expect(await screen.findByText('本次依据内容')).toBeTruthy();
    fireEvent.keyDown(panel, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: '本次计算依据' })).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it('compares actual saved results without fabricating a derived variance', async () => {
    const earlier = { ...run, id: '9'.repeat(32), result: { ...run.result!, rows: [{ profit: '900719925474000.09' }] } };
    mountBridge({ analysisState: async () => success({ ...initial, runs: [earlier, run] }) });
    render(<Analysis {...props} embedded section="results" />); await screen.findByText('900,719,925,474,099.99');
    fireEvent.click(screen.getByRole('button', { name: '比较版本' }));
    fireEvent.change(screen.getByLabelText('对照结果'), { target: { value: earlier.id } });
    const comparison = screen.getByRole('region', { name: '版本比较' });
    expect(within(comparison).getByText('900,719,925,474,099.99')).toBeTruthy();
    expect(within(comparison).getByText('900,719,925,474,000.09')).toBeTruthy();
    expect(within(comparison).getByText(/未推断业务主键或计算差额/)).toBeTruthy();
    expect(within(comparison).getByText('两次结果没有可对齐的指标，请直接对照下方两张结果表。')).toBeTruthy();
    expect(within(comparison).queryByText('可比较指标没有发现数值变化。')).toBeNull();
  });

  it('uses declared business parameter labels while preserving exact decimal text in a successor', async () => {
    const named: AnalysisRevision = { ...analysis, sql: 'select profit * $Rate from actual', parameters: { rate: '0.85' }, parameter_metadata: [
      { key: 'Rate', label: '回款比例', type: 'decimal', unit: '比例', role: 'business', description: '本次预计能收回的比例', constraints: { min: '0', max: '1' } },
    ] };
    const analysisSave = vi.fn(async () => success(named));
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [named] }), analysisSave, analysisRun: async () => success(run) });
    render(<Analysis {...props} />); await screen.findByText('本月实际'); openAnalysisEditor();
    fireEvent.change(screen.getByLabelText('回款比例（比例）'), { target: { value: '0.8500000000000001' } });
    expect(screen.getByText(/当前结果尚未更新/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '保存新版并重跑' }));
    await waitFor(() => expect(analysisSave).toHaveBeenCalledWith(task.id, expect.objectContaining({ parameters: { rate: '0.8500000000000001' }, parameter_metadata: named.parameter_metadata })));
  });
  it('keeps unsaved SQL business parameter edits after closing and reopening settings', async () => {
    const named: AnalysisRevision = { ...analysis, sql: 'select profit - $overhead from actual', parameters: { overhead: '20.00' }, parameter_metadata: [
      { key: 'Overhead', label: '总部费用分摊', type: 'decimal', unit: '万元', role: 'business' },
    ] };
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [named] }) });
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openAnalysisEditor();
    const dialog = screen.getByRole('region', { name: SETTINGS });
    const overhead = screen.getByLabelText('总部费用分摊（万元）') as HTMLInputElement;
    fireEvent.focus(overhead);
    fireEvent.change(overhead, { target: { value: '30.00' } });
    fireEvent.keyDown(overhead, { key: 'Escape' });
    await waitFor(() => expectFinanceSettingsClosed());
    openFinanceSettings();
    expect((screen.getByLabelText('总部费用分摊（万元）') as HTMLInputElement).value).toBe('30.00');
    expect(screen.queryByText('20.00')).toBeNull();
    expect(dialog.isConnected).toBe(false);
  });

  it('keeps the 范围与计算 line in place while the fold is open and hands focus back to it on Escape', async () => {
    mountBridge();
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openAnalysisEditor();
    expect(settingsButton()).toBeTruthy();
    expect(screen.getByRole('heading', { name: '自己动手算' })).toBeTruthy();
    fireEvent.keyDown(screen.getByRole('region', { name: SETTINGS }), { key: 'Escape' });
    await waitFor(() => expectFinanceSettingsClosed());
    expect(document.activeElement).toBe(settingsButton());
  });


  it('uses declared formula constants while requiring a new business value for method reuse', async () => {
    const method = { ...object, id: '8'.repeat(32), name: '利润比例法', sql: 'select profit * $1 / $2 from actual', inputs: ['actual'],
      parameter_contract: [
        { parameter: '1', type: 'DECIMAL', source: 'parameter', role: 'business' as const,
          metadata: { key: '1', label: '回款比例', type: 'decimal' as const, role: 'business' as const } },
        { parameter: '2', type: 'INTEGER', source: 'literal', role: 'formula_constant' as const, default: '100' },
      ] };
    const analysisMethodApply = vi.fn(async () => success(analysis));
    mountBridge({ analysisState: async () => success({ ...initial, methods: [method] }), analysisMethodApply });
    const { rerender } = render(<Analysis {...props} />); await screen.findByText('本月实际');
    rerender(<Analysis {...props} section="methods" />); openMethods();
    expect((screen.getByLabelText('回款比例') as HTMLInputElement).value).toBe('');
    expect(screen.queryByLabelText(/参数 2 的值/)).toBeNull();
    chooseSearchable('选择 实际资料', /本月实际/);
    expect((screen.getByRole('button', { name: '用这些资料创建分析' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('回款比例'), { target: { value: '85.00000000000001' } });
    fireEvent.click(screen.getByRole('button', { name: '用这些资料创建分析' }));
    await waitFor(() => expect(analysisMethodApply).toHaveBeenCalledWith(task.id, method.id, { actual: source.id }, { '1': '85.00000000000001', '2': '100' }));
  });

  it('reads a saved draft by default and preserves edits between reading and editing', async () => {
    mountBridge(); render(<Analysis {...props} embedded section="drafts" />);
    expect(await screen.findByRole('article', { name: '文稿阅读' })).toBeTruthy();
    expect(screen.queryByLabelText('文稿正文')).toBeNull();
    const toolbar = screen.getByRole('group', { name: '文稿工具栏' });
    expect(within(toolbar).getByRole('heading', { name: /^文稿$/ })).toBeTruthy();
    expect(within(toolbar).getByRole('tablist', { name: '文稿模式' })).toBeTruthy();
    expect(within(toolbar).getByRole('button', { name: '围绕此稿继续分析' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^(编辑文稿|阅读文稿)$/ })).toBeNull();
    openTab(/^编辑$/);
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '经理自己的判断。' } });
    openTab(/^阅读$/);
    expect(within(screen.getByRole('article', { name: '文稿阅读' })).getByText('经理自己的判断。')).toBeTruthy();
    openTab(/^编辑$/);
    expect((screen.getByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe('经理自己的判断。');
  });

  it('refreshes an active workspace once per server change without taking editor focus', async () => {
    vi.useFakeTimers();
    let backend = initial;
    const analysisState = vi.fn(async () => success(backend));
    mountBridge({ analysisState });
    const { rerender } = render(<Analysis {...props} active />);
    await act(async () => { await Promise.resolve(); });
    openDraftEditor();
    const input = screen.getByLabelText('文稿正文');
    fireEvent.change(input, { target: { value: '仍在编辑。' } }); input.focus();
    backend = { ...initial, drafts: [...initial.drafts, { ...draft, id: '7'.repeat(32), title: '助手刚完成的报告' }] };
    await act(async () => { await vi.advanceTimersByTimeAsync(10000); });
    expect(analysisState).toHaveBeenCalledTimes(1);
    await act(async () => {
      window.dispatchEvent(new Event('fnd:server-changed'));
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(analysisState).toHaveBeenCalledTimes(2);
    expect(screen.getByRole('tab', { name: /文稿/ }).textContent).toContain('2');
    expect(screen.getByRole('button', { name: '文稿版本' }).getAttribute('title')).toContain('经营简报');
    expect((screen.getByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe('仍在编辑。');
    expect(document.activeElement).toBe(input);
    rerender(<Analysis {...props} active={false} />);
    await act(async () => {
      window.dispatchEvent(new Event('fnd:server-changed'));
      await vi.advanceTimersByTimeAsync(20000);
    });
    expect(analysisState).toHaveBeenCalledTimes(2);
  });

  it('targets the returned new task even if the user switches tasks while creation is pending', async () => {
    const other = { ...task, id: '6'.repeat(32), title: '另一个任务' };
    const prompt = '只属于新任务的完整问题。';
    let resolve!: (id: string) => void;
    const onNew = vi.fn(() => new Promise<string>((done) => { resolve = done; }));
    mountBridge({ analysisState: async (id) => success({ ...initial, task_id: id }) });
    const onChat = vi.fn(async () => {});
    const { rerender } = render(<Analysis {...props} task={null} onNew={onNew} onChat={onChat} />);
    fireEvent.change(screen.getByLabelText('你想分析什么？'), { target: { value: prompt } });
    fireEvent.click(screen.getByRole('button', { name: '开始分析' }));
    rerender(<Analysis {...props} task={other} onNew={onNew} onChat={onChat} />);
    await act(async () => resolve(task.id));
    await waitFor(() => expect(onChat).toHaveBeenCalledWith(prompt, undefined, expect.objectContaining({ submit: true, targetTaskId: task.id })));
    expect((screen.getByLabelText('接下来想了解什么？') as HTMLTextAreaElement).value).toBe('');
  });

  it('retains the question until handoff succeeds and reuses the first submission request id on retry', async () => {
    const prompt = '失败后仍要继续的问题。';
    const onChat = vi.fn().mockRejectedValueOnce(new Error('暂时断开')).mockResolvedValueOnce(undefined);
    const onNew = vi.fn(async () => task.id);
    mountBridge();
    const { rerender } = render(<Analysis {...props} task={null} onNew={onNew} onChat={onChat} />);
    fireEvent.change(screen.getByLabelText('你想分析什么？'), { target: { value: prompt } });
    fireEvent.click(screen.getByRole('button', { name: '开始分析' }));
    rerender(<Analysis {...props} onNew={onNew} onChat={onChat} />);
    expect((await screen.findByRole('alert')).textContent).toBe('暂时断开');
    expect((screen.getByLabelText('接下来想了解什么？') as HTMLTextAreaElement).value).toBe(prompt);
    fireEvent.click(screen.getByRole('button', { name: '继续分析' }));
    await waitFor(() => expect(onChat).toHaveBeenCalledTimes(2));
    expect(onChat.mock.calls[1][2]).toEqual(onChat.mock.calls[0][2]);
    expect((screen.getByLabelText('接下来想了解什么？') as HTMLTextAreaElement).value).toBe('');
    expect(onNew).toHaveBeenCalledTimes(1);
  });

  it('does not take the reader back to an older draft when its delayed save completes', async () => {
    const other = { ...draft, id: '6'.repeat(32), title: '另一个文稿版本', body: '用户正在核对这一版。' };
    const next = { ...draft, id: '5'.repeat(32), parent_id: draft.id, body: '刚保存的修改。' };
    let finish!: (answer: Answer<AnalysisDraft>) => void;
    mountBridge({ analysisState: async () => success({ ...initial, drafts: [other, draft] }),
      analysisDraft: () => new Promise((resolve) => { finish = resolve; }) });
    render(<Analysis {...props} />); await screen.findByText('本月实际'); openDraftEditor();
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: next.body } });
    fireEvent.click(screen.getByRole('button', { name: '保存文稿新版' }));
    chooseSearchable('文稿版本', /另一个文稿版本/);
    expect(screen.getByRole('article', { name: '文稿阅读' }).textContent).toContain(other.body);
    await act(async () => finish(success(next)));
    expect(screen.getByRole('button', { name: '文稿版本' }).getAttribute('title')).toContain('另一个文稿版本');
    expect(screen.getByRole('article', { name: '文稿阅读' }).textContent).toContain(other.body);
    fireEvent.click(screen.getByRole('button', { name: '文稿版本' }));
    expect(screen.getAllByRole('option', { name: /经营简报/ })).toHaveLength(2);
  });

  it('renders ordinary financial Markdown as safe headings, paragraphs, lists, emphasis, code and tables', async () => {
    const body = '# 经营结论\n本月经营利润为 **250 万元**，计算字段为 `profit`。\n\n- 回款改善\n- 成本下降\n\n1. 核对成本\n2. 跟进回款\n\n| 项目 | 金额 |\n| --- | ---: |\n| 经营利润 | **250** |\n\n<img src=x onerror="alert(1)">';
    mountBridge({ analysisState: async () => success({ ...initial, drafts: [{ ...draft, body }] }) });
    render(<Analysis {...props} embedded section="drafts" />);
    const reading = await screen.findByRole('article', { name: '文稿阅读' });
    expect(within(reading).getByRole('heading', { name: '经营结论' })).toBeTruthy();
    expect(within(reading).getByText('250 万元').tagName).toBe('STRONG');
    expect(within(reading).getByText('profit').tagName).toBe('CODE');
    expect(within(reading).getByText('核对成本').closest('ol')).toBeTruthy();
    expect(within(reading).getByText('回款改善').closest('ul')).toBeTruthy();
    expect(within(reading).getByRole('columnheader', { name: '金额' })).toBeTruthy();
    expect(within(reading).getByRole('cell', { name: '250' }).querySelector('strong')).toBeTruthy();
    expect(reading.querySelector('img, script')).toBeNull();
    expect(within(reading).getByText('<img src=x onerror="alert(1)">')).toBeTruthy();
  });

  it('normalizes draft heading depth without reading headings inside code fences or raw HTML', () => {
    const body = '```md\n# 代码里的标题\n```\n\n## 经营结论\n### 主要驱动\n<img src=x onerror="alert(1)">';
    const view = render(<DraftBody body={body} />);
    expect(screen.getByRole('heading', { name: '经营结论' }).tagName).toBe('H3');
    expect(screen.getByRole('heading', { name: '主要驱动' }).tagName).toBe('H4');
    expect(screen.getByText('# 代码里的标题').tagName).toBe('CODE');
    expect(document.querySelector('img, script')).toBeNull();
    expect(screen.getByText('<img src=x onerror="alert(1)">')).toBeTruthy();

    view.rerender(<DraftBody body={'# 一级结论\n## 二级说明'} />);
    expect(screen.getByRole('heading', { name: '一级结论' }).tagName).toBe('H3');
    expect(screen.getByRole('heading', { name: '二级说明' }).tagName).toBe('H4');
  });

  it('folds only the exact stored evidence appendix suffix while preserving the draft body for editing', async () => {
    const appendix = '## 计算依据附录\n| 项目 | 金额 |\n| --- | ---: |\n| 经营利润 | 250 |';
    const body = `# 经营结论\n本月经营利润为 250 万元。\n\n${appendix}`;
    mountBridge({ analysisState: async () => success({ ...initial, drafts: [{ ...draft, body, evidence_appendix: appendix }] }) });
    render(<Analysis {...props} embedded section="drafts" />);
    const reading = await screen.findByRole('article', { name: '文稿阅读' });
    const main = reading.querySelector('.analysis-draft-main') as HTMLElement;
    expect(within(main).getByText('本月经营利润为 250 万元。')).toBeTruthy();
    expect(within(main).queryByRole('heading', { name: '计算依据附录' })).toBeNull();
    const fold = within(reading).getByText('系统生成计算依据附录').closest('details') as HTMLDetailsElement;
    expect(fold).toBeTruthy();
    fold.open = true;
    expect(within(fold).getByRole('heading', { name: '计算依据附录' })).toBeTruthy();
    openTab(/^编辑$/);
    expect((screen.getByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe(body);
  });

  it('folds a canonical regenerated evidence appendix suffix', async () => {
    const appendix = '## 计算依据附录\n本月利润来自系统证据。';
    const canonicalAppendix = documentToMarkdown(documentFromMarkdown(appendix)).trim();
    const body = `# 经营结论
本月经营利润为 250 万元。

${canonicalAppendix}`;
    mountBridge({ analysisState: async () => success({ ...initial, drafts: [{ ...draft, body, evidence_appendix: appendix }] }) });
    render(<Analysis {...props} embedded section="drafts" />);
    const reading = await screen.findByRole('article', { name: '文稿阅读' });
    const main = reading.querySelector('.analysis-draft-main') as HTMLElement;
    expect(within(main).getByText('本月经营利润为 250 万元。')).toBeTruthy();
    expect(within(main).queryByRole('heading', { name: '计算依据附录' })).toBeNull();
    const fold = within(reading).getByText('系统生成计算依据附录').closest('details') as HTMLDetailsElement;
    expect(fold).toBeTruthy();
    fold.open = true;
    expect(within(fold).getByRole('heading', { name: '计算依据附录' })).toBeTruthy();
  });

  it('keeps a tampered canonical appendix visible inline', async () => {
    const appendix = '## 计算依据附录\n本月利润来自系统证据。';
    const canonicalAppendix = documentToMarkdown(documentFromMarkdown(appendix)).trim();
    const body = `# 经营结论
本月经营利润为 250 万元。

${canonicalAppendix} 已改写`;
    mountBridge({ analysisState: async () => success({ ...initial, drafts: [{ ...draft, body, evidence_appendix: appendix }] }) });
    render(<Analysis {...props} embedded section="drafts" />);
    const reading = await screen.findByRole('article', { name: '文稿阅读' });
    expect(within(reading).getByRole('heading', { name: '计算依据附录' })).toBeTruthy();
    expect(within(reading).getByText(/本月利润来自系统证据。 已改写/)).toBeTruthy();
    expect(within(reading).queryByText('系统生成计算依据附录')).toBeNull();
  });

  it('keeps a similar appendix marker inline when it is not the exact stored suffix', async () => {
    const appendix = '## 计算依据附录\n| 项目 | 金额 |\n| --- | ---: |\n| 经营利润 | 250 |';
    const body = '# 经营结论\n本月经营利润为 250 万元。\n\n## 计算依据附录\n经理手工改写过的依据。';
    mountBridge({ analysisState: async () => success({ ...initial, drafts: [{ ...draft, body, evidence_appendix: appendix }] }) });
    render(<Analysis {...props} embedded section="drafts" />);
    const reading = await screen.findByRole('article', { name: '文稿阅读' });
    expect(within(reading).getByRole('heading', { name: '计算依据附录' })).toBeTruthy();
    expect(within(reading).getByText('经理手工改写过的依据。')).toBeTruthy();
    expect(within(reading).queryByText('系统生成计算依据附录')).toBeNull();
  });

  it('names populated draft controls explicitly without including their contents', async () => {
    mountBridge(); render(<Analysis {...props} embedded section="drafts" />);
    await screen.findByRole('article', { name: '文稿阅读' });
    openTab(/^编辑$/);
    for (const name of ['文稿标题', '文稿正文', '局限与待确认事项（每行一项）', '我的审阅状态']) {
      expect(screen.getByLabelText(name, { exact: true }).getAttribute('aria-label')).toBe(name);
    }
    expect(screen.getByRole('textbox', { name: '文稿正文' })).toBeTruthy();
  });

  it('gives the embedded method library a real accessible panel name without a methods tab', async () => {
    mountBridge(); render(<Analysis {...props} embedded section="methods" />);
    await screen.findByRole('heading', { name: '方法库' });
    expect(screen.queryByRole('tab', { name: /方法/ })).toBeNull();
    expect(screen.getByRole('tabpanel', { name: '方法库' })).toBeTruthy();
  });

  it.each([false, true])('resolves alias-keyed hashes to the exact source version (immutable run bindings: %s)', async (runBindings) => {
    const inputHash = '6'.repeat(64);
    const original = { ...source, name: '八月经营数据', data_hash: inputHash, metadata: { currency: 'CNY', unit: '元' } };
    const replacement = { ...original, id: '8'.repeat(32), source_hash: '9'.repeat(64), data_hash: '5'.repeat(64), metadata: { currency: 'CNY', unit: '万元' } };
    const revised = { ...analysis, id: '7'.repeat(32), bindings: { actual: replacement.id } };
    const actualRun = { ...run, ...(runBindings ? { bindings: { actual: original.id } } : {}), input_hashes: { actual: inputHash } };
    const analysisReadDataset = vi.fn(async () => success({ columns: [], rows: [], text: '原始八月明细' }));
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [original, replacement],
      analyses: [runBindings ? { ...analysis, bindings: revised.bindings } : analysis, revised], runs: [actualRun] }), analysisReadDataset });
    render(<Analysis {...props} embedded section="results" />);
    await screen.findByText('900,719,925,474,099.99');
    fireEvent.click(screen.getByRole('button', { name: '查看本次计算依据' }));
    const evidence = screen.getByRole('dialog', { name: '本次计算依据' });
    fireEvent.click(within(evidence).getByRole('button', { name: '查看 八月经营数据' }));
    await waitFor(() => expect(analysisReadDataset).toHaveBeenCalledExactlyOnceWith(task.id, original.id));
    expect(within(evidence).getByText(original.id)).toBeTruthy();
    expect(within(evidence).getByText(inputHash)).toBeTruthy();
    expect(within(evidence).queryByText(replacement.id)).toBeNull();
    const preview = await screen.findByRole('region', { name: '依据资料预览' });
    expect(within(preview).getByText('unit：元')).toBeTruthy();
    expect(within(preview).queryByText('unit：万元')).toBeNull();
  });

  it('keeps source identifiers visible but prevents opening a snapshot whose data hash differs from the run', async () => {
    const recordedHash = '6'.repeat(64);
    const currentHash = '7'.repeat(64);
    const analysisReadDataset = vi.fn();
    mountBridge({ analysisReadDataset, analysisState: async () => success({ ...initial,
      datasets: [{ ...source, data_hash: currentHash }], runs: [{ ...run, bindings: analysis.bindings, input_hashes: { actual: recordedHash } }] }) });
    render(<Analysis {...props} embedded section="results" />); await screen.findByText('900,719,925,474,099.99');
    fireEvent.click(screen.getByRole('button', { name: '查看本次计算依据' }));
    const panel = screen.getByRole('dialog', { name: '本次计算依据' });
    const open = within(panel).getByRole('button', { name: '查看 本月实际' });
    expect((open as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(open);
    expect(analysisReadDataset).not.toHaveBeenCalled();
    expect(within(panel).getByText(source.id)).toBeTruthy();
    expect(within(panel).getByText(recordedHash)).toBeTruthy();
    expect(within(panel).getByText(/资料内容与这次计算用的版本不一致/)).toBeTruthy();
  });

  it('uses each saved run\'s business labels, exact values, units and structured assumptions in evidence and comparison', async () => {
    const previous: AnalysisRevision = { ...analysis, parameters: { overhead: '20.00' },
      parameter_metadata: [{ key: 'OVERHEAD', label: '历史分摊费用', type: 'decimal', role: 'business', unit: '元' }],
      assumptions: [{ name: '分摊口径', value: '各区域按上月收入分摊' }] };
    const current: AnalysisRevision = { ...analysis, id: '8'.repeat(32), parameters: { overhead: '999.00' },
      parameter_metadata: [{ key: 'overhead', label: '定义中的其他费用', type: 'decimal', role: 'business', unit: '美元' }],
      assumptions: [{ name: '分摊口径', value: '定义中的其他说明' }] };
    const savedRun = { ...run, id: '7'.repeat(32), analysis_id: current.id, parameters: { overhead: '30.00000000000001' },
      parameter_metadata: [{ key: 'Overhead', label: '总部费用分摊', type: 'decimal' as const, role: 'business' as const, unit: '万元' }],
      assumptions: [{ name: '分摊口径', value: '各区域按本月收入分摊' }] };
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [previous, current], runs: [run, savedRun] }) });
    render(<Analysis {...props} embedded section="results" />); await screen.findByText('900,719,925,474,099.99');
    fireEvent.click(screen.getByRole('button', { name: '查看本次计算依据' }));
    const evidence = screen.getByRole('dialog', { name: '本次计算依据' });
    expect(within(evidence).getByText('参数：总部费用分摊：30.00000000000001 万元')).toBeTruthy();
    expect(within(evidence).getByText('假设说明：分摊口径：各区域按本月收入分摊')).toBeTruthy();
    expect(within(evidence).queryByText(/999.00|其他费用|美元/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '关闭计算依据' }));
    fireEvent.click(screen.getByRole('button', { name: '比较版本' }));
    fireEvent.change(screen.getByLabelText('对照结果'), { target: { value: run.id } });
    const comparison = screen.getByRole('region', { name: '版本比较' });
    expect(within(comparison).getByText('参数：总部费用分摊：30.00000000000001 万元')).toBeTruthy();
    expect(within(comparison).getByText('参数：历史分摊费用：20.00 元')).toBeTruthy();
    expect(within(comparison).getByText('假设说明：分摊口径：各区域按上月收入分摊')).toBeTruthy();
    expect(within(comparison).queryByText(/name：|value：|其他费用/)).toBeNull();
  });

  it('keeps original parameter keys when a historical definition has no business metadata', async () => {
    const unknown = { ...analysis, parameters: { overhead: '30.00', legacy_rate: '0.8500000000000001' },
      assumptions: [{ label: '估计依据', description: '经理提供的本次估计' }, { note: '未知结构保持原文' }] };
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [unknown] }) });
    render(<Analysis {...props} embedded section="results" />); await screen.findByText('900,719,925,474,099.99');
    fireEvent.click(screen.getByRole('button', { name: '查看本次计算依据' }));
    const evidence = screen.getByRole('dialog', { name: '本次计算依据' });
    expect(within(evidence).getByText('参数：overhead：30.00；legacy_rate：0.8500000000000001')).toBeTruthy();
    expect(within(evidence).getByText('假设说明：估计依据：经理提供的本次估计；note：未知结构保持原文')).toBeTruthy();
    expect(within(evidence).queryByText(/万元|回款比例/)).toBeNull();
  });

  it('acts on a card in the conversation only for its own task: opens the run it read, and pins it as the manager', async () => {
    const tell = (detail: ConversationCardAction) => window.dispatchEvent(new CustomEvent('foundry:conversation-card', {detail}));
    const saved: unknown[] = [];
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'dashboard-read') return success({ dashboard: null });
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'dashboard-save') {
        saved.push(spec);
        return success({ id: '5'.repeat(32), parent_id: null, created_at: task.created_at, cards: [] });
      }
      return success({});
    });
    mountBridge({ financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    act(() => tell({ action: 'open', taskId: 'f'.repeat(32), kind: 'analysis', runId: run.id, analysisId: analysis.id }));
    expect(screen.getByRole('tab', { name: /文稿/ }).getAttribute('aria-selected')).toBe('true');
    act(() => tell({ action: 'open', taskId: task.id, kind: 'analysis', runId: run.id, analysisId: analysis.id }));
    expect(await screen.findByText('900,719,925,474,099.99')).toBeTruthy();
    expect(screen.getByRole('tab', { name: /财务分析/ }).getAttribute('aria-selected')).toBe('true');
    const card = { kind: 'figure' as const, title: '华东利润', run_id: run.id, select: { match: {}, column: 'profit' } };
    act(() => tell({ action: 'pin', taskId: task.id, card }));
    await waitFor(() => expect(saved).toEqual([{ parent_id: null, cards: [{ ...card, state: 'pinned' }] }]));
    expect(await screen.findByText('已钉到看板，等你在「看板」页认可。')).toBeTruthy();
  });

  it('opens the run a conversation card read even while the results page is already showing another', async () => {
    const tell = (detail: ConversationCardAction) => window.dispatchEvent(new CustomEvent('foundry:conversation-card', {detail}));
    const earlier = { ...run, id: '9'.repeat(32), result: { ...run.result!, rows: [{ profit: '900719925474000.09' }] } };
    mountBridge({ analysisState: async () => success({ ...initial, runs: [earlier, run] }) });
    render(<Analysis {...props} embedded section="results" />);
    await screen.findByText('900,719,925,474,099.99');
    act(() => tell({ action: 'open', taskId: task.id, kind: 'analysis', runId: earlier.id, analysisId: analysis.id }));
    expect(await screen.findByText('900,719,925,474,000.09')).toBeTruthy();
    expect(screen.queryByText('900,719,925,474,099.99')).toBeNull();
  });

  it('opens the run a line of 本月三句话 on 总览 names, the task already open on another run', async () => {
    const earlier = { ...run, id: '9'.repeat(32), result: { ...run.result!, rows: [{ profit: '900719925474000.09' }] } };
    mountBridge({ analysisState: async () => success({ ...initial, runs: [earlier, run] }) });
    const { rerender } = render(<Analysis {...props} embedded section="results" />);
    await screen.findByText('900,719,925,474,099.99');
    // 总览 keeps the run for the task before asking for it, as App does.
    writeCopy(`${task.id}:run`, earlier.id);
    rerender(<Analysis {...props} embedded section="results" runRequest={{ count: 1, taskId: task.id, runId: earlier.id, analysisId: analysis.id }} />);
    expect(await screen.findByText('900,719,925,474,000.09')).toBeTruthy();
    expect(screen.queryByText('900,719,925,474,099.99')).toBeNull();
  });

  it('routes operationsRequest for billing directly to the 收费明细 subview', async () => {
    const billingCall = vi.fn(async (_taskId: string, command: string) => command === 'collection-state'
      ? success({ details: [], caliber: { defaults: { year_start_month: 1, total_method: 'bounded', related_owners: [], exclude_related: false, excluded_fee_items: [] }, confirmed: null, proposed: null, effective: { year_start_month: 1, total_method: 'bounded', related_owners: [], exclude_related: false, excluded_fee_items: [] }, versions: [] }, runs: [] })
      : success([]));
    mountBridge({ analysisState: async () => success(initial), billingCall });
    render(<Analysis {...props} embedded section="operations" operationsRequest={{ count: 1, taskId: task.id, view: 'billing' }} />);
    expect(await screen.findByRole('heading', { name: '收费明细与收缴率' })).toBeTruthy();
    expect(screen.queryByRole('heading', { name: '回款与现金' })).toBeNull();
  });

  it('routes runRequest and conversation-card opens for contract_to_cash to 合同到收款 even after async state load', async () => {
    const tell = (detail: ConversationCardAction) => window.dispatchEvent(new CustomEvent('foundry:conversation-card', { detail }));
    const c2cAnalysis: AnalysisRevision = { ...analysis, id: 'c'.repeat(32), question: '合同到收款', engine: 'finance', finance_spec: { kind: 'contract_to_cash' } };
    const c2cRun = {
      ...run, id: 'd'.repeat(32), analysis_id: c2cAnalysis.id, engine: 'finance',
      result: {
        scenario_kind: 'contract_to_cash',
        columns: [{ name: 'project', type: 'VARCHAR' }, { name: 'c2c_accrued_amount', type: 'DECIMAL' }],
        rows: [{
          row_type: 'project', project_id: 'P0001', project: '海口·云海苑', city: '海口城市公司', c2c_stage: null,
          c2c_accrued_full_amount: '16000', c2c_vacancy_adjustment_amount: '0', c2c_accrued_amount: '16000',
          c2c_billed_gross_amount: '15000', c2c_relief_amount: '0', c2c_billed_net_amount: '15000',
          c2c_under_billed_amount: '1000', c2c_over_billed_amount: '0', c2c_billing_gap_net_amount: '1000',
          c2c_billing_coverage_rate: '0.9375', c2c_collected_amount: '13000', c2c_bill_uncollected_amount: '2000',
          c2c_bill_collection_rate: '0.8667', c2c_collection_basis: 'bill', c2c_billed_ex_tax_amount: '14150.94',
          c2c_recognized_income_amount: '14000', c2c_income_gap_amount: '-150.94', c2c_expected_commission_amount: null,
          c2c_budget_amount: '15000', c2c_budget_gap_amount: '-1000', c2c_budget_completion_rate: '0.9333',
          c2c_time_progress_rate: null, c2c_contract_count: 1, c2c_covered_projects: null, c2c_total_projects: null,
          c2c_fee_mode: '包干制', c2c_notes: null, comparison_status: null, currency: 'CNY', unit: '元',
        }],
        row_count: 1, truncated: false, period: { start: '2026-01-01', end: '2026-08-31' }, as_of: '2026-08-31', unit: '元', unmatched_amount: '0',
      },
    } as unknown as AnalysisRun;
    const gate = deferred<Answer<AnalysisState>>();
    const analysisState = vi.fn(async () => gate.promise);
    mountBridge({
      analysisState,
      billingCall: async () => success([]),
      financeCall: async (_taskId: string, command: string) => {
        if (command === 'list-finance-context') {
          return success({ task_id: task.id, datasets: initial.datasets, contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: [] });
        }
        if (command === 'master-map-state') {
          return success({ status: 'confirmed', current_version: null, confirmed_version: null, snapshot_dataset_id: null, standard_projects: [], template: null, templates: [], by_source: [], counts: { total: 0, mapped: 0, pending: 0, candidate: 0, conflict: 0, needs_allocation: 0, unmatched: 0, excluded: 0, absent: 0, project_count: 1, unmatched_amount: '0' }, filter: 'pending', offset: 0, limit: 100, total: 0, has_more: false, items: [] });
        }
        return success({});
      },
    });
    const { rerender } = render(<Analysis {...props} embedded section="results" />);
    // Listener is registered while view is still null; resolve state afterward, then click conversation card.
    await act(async () => gate.resolve(success({ ...initial, analyses: [...initial.analyses, c2cAnalysis], runs: [...initial.runs, c2cRun] })));
    await screen.findByText('900,719,925,474,099.99');
    act(() => tell({ action: 'open', taskId: task.id, kind: 'analysis', runId: c2cRun.id, analysisId: c2cAnalysis.id }));
    expect(await screen.findByRole('button', { name: '海口·云海苑' })).toBeTruthy();

    // Switch subview back to health first, then issue runRequest without explicit operationsView to prove it routes to 合同到收款.
    rerender(<Analysis {...props} embedded section="operations" operationsRequest={{ count: 1, taskId: task.id, view: 'health' }} />);
    expect(await screen.findByRole('heading', { name: '回款与现金' })).toBeTruthy();
    rerender(<Analysis {...props} embedded section="operations" operationsRequest={{ count: 1, taskId: task.id, view: 'health' }} runRequest={{ count: 1, taskId: task.id, runId: c2cRun.id, analysisId: c2cAnalysis.id }} />);
    expect(await screen.findByRole('button', { name: '海口·云海苑' })).toBeTruthy();
  });

  it('keeps the user on drafts when a finance run refresh finishes after they leave results', async () => {
    const refreshGate = deferred<Answer<AnalysisState>>();
    const analysisState = vi.fn(async () => analysisState.mock.calls.length === 1 ? success({ ...initial, datasets: [source, budgetSource] }) : refreshGate.promise);
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source, budgetSource], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'finance-context-save') return success({ ...object, id: '4'.repeat(32), name: spec?.name, bindings: spec?.bindings, scopes: spec?.scopes, diagnostics: [] });
      if (command === 'run-metric') return success({ ...run, engine: 'finance', finance_context_id: '4'.repeat(32) });
      return success({});
    });
    mountBridge({ analysisState, financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    openFinanceSettings();
    fireEvent.click(screen.getByRole('button', { name: '计算损益表' }));
    await waitFor(() => expect(analysisState).toHaveBeenCalledTimes(2));
    openTab(/文稿/);
    await screen.findByRole('tabpanel', { name: /汇报/ });
    await act(async () => refreshGate.resolve(success({ ...initial, datasets: [source, budgetSource], runs: [{ ...run, engine: 'finance', finance_context_id: '4'.repeat(32) }] })));
    await waitFor(() => expect(screen.getByRole('tab', { name: /文稿/ }).getAttribute('aria-selected')).toBe('true'));
    expect(screen.getByRole('tab', { name: /财务分析/ }).getAttribute('aria-selected')).toBe('false');
  });

  it('keeps the user on drafts when a source refresh finishes after they leave datasets', async () => {
    const refreshGate = deferred<Answer<AnalysisState>>();
    let firstRead = true;
    const analysisState = vi.fn(async () => {
      if (firstRead) { firstRead = false; return success({ ...initial, task_id: task.id }); }
      return refreshGate.promise;
    });
    const financeSourceRefresh = vi.fn(async () => success({ dataset_id: '6'.repeat(32), effective_dataset_id: '6'.repeat(32) }));
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'finance-source-list' ? success({ batches: [] }) : success({}));
    mountBridge({ analysisState, financeSourceRefresh, financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await screen.findByRole('tab', { name: /资料/ }); openTab(/资料/);
    await openSourceRefreshDetails();
    fireEvent.change(sourceRefreshField('账簿'), { target: { value: '经营总账' } });
    fireEvent.change(sourceRefreshField('组织'), { target: { value: '华东' } });
    fireEvent.change(sourceRefreshField('期间'), { target: { value: '2026-09' } });
    fireEvent.change(sourceRefreshField('截止时间'), { target: { value: '2026-09-30T23:59:59+08:00' } });
    fireEvent.click(screen.getByRole('button', { name: /选择文件并刷新/ }));
    await waitFor(() => expect(analysisState).toHaveBeenCalledTimes(2));
    openTab(/文稿/);
    await screen.findByRole('tabpanel', { name: /汇报/ });
    await act(async () => refreshGate.resolve(success({ ...initial, datasets: [{ ...source, id: '6'.repeat(32), name: '刷新后资料' }] })));
    await waitFor(() => expect(screen.getByRole('tab', { name: /文稿/ }).getAttribute('aria-selected')).toBe('true'));
    expect(screen.getByRole('tab', { name: /资料/ }).getAttribute('aria-selected')).toBe('false');
  });

  it('says the ERP source refresh is running and locks it until the file is in', async () => {
    const gate = deferred<Answer<Record<string, unknown>>>();
    const financeSourceRefresh = vi.fn(() => gate.promise);
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'finance-source-list' ? success({ batches: [] }) : success({}));
    mountBridge({ analysisState: async () => success(initial), financeSourceRefresh, financeCall });
    render(<Analysis {...props} embedded section="materials" />);
    await openSourceRefreshDetails();
    fireEvent.change(sourceRefreshField('账簿'), { target: { value: '经营总账' } });
    fireEvent.change(sourceRefreshField('组织'), { target: { value: '华东' } });
    fireEvent.change(sourceRefreshField('期间'), { target: { value: '2026-09' } });
    fireEvent.change(sourceRefreshField('截止时间'), { target: { value: '2026-09-30T23:59:59+08:00' } });
    const refresh = screen.getByRole('button', { name: /选择文件并刷新/ });
    fireEvent.click(refresh);
    expect(await screen.findByText('正在选择文件并刷新来源…')).toBeTruthy();
    expect((refresh as HTMLButtonElement).disabled).toBe(true);
    await act(async () => gate.resolve(success({ cancelled: true })));
    await screen.findByText('已取消刷新。');
    expect(screen.queryByText('正在选择文件并刷新来源…')).toBeNull();
    expect(financeSourceRefresh).toHaveBeenCalledTimes(1);
  });

  it('refreshes an ERP source in a mode the engine accepts, chosen by its Chinese name', async () => {
    const financeSourceRefresh = vi.fn(async (_task: string, _spec: Record<string, unknown>) =>
      success({ dataset_id: '6'.repeat(32), effective_dataset_id: '6'.repeat(32) }));
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'finance-source-list' ? success({ batches: [] }) : success({}));
    mountBridge({ analysisState: async () => success(initial), financeSourceRefresh, financeCall });
    render(<Analysis {...props} embedded section="materials" />);
    await openSourceRefreshDetails();
    fireEvent.change(sourceRefreshField('账簿'), { target: { value: '经营总账' } });
    fireEvent.change(sourceRefreshField('组织'), { target: { value: '华东' } });
    fireEvent.change(sourceRefreshField('期间'), { target: { value: '2026-09' } });
    fireEvent.change(sourceRefreshField('截止时间'), { target: { value: '2026-09-30T23:59:59+08:00' } });
    // The engine takes full_period or incremental and nothing else; the field offers exactly those, by name.
    const mode = sourceRefreshField('刷新模式') as HTMLSelectElement;
    expect(mode.tagName).toBe('SELECT');
    expect(Array.from(mode.options).map((option) => [option.value, option.textContent])).toEqual([['full_period', '整期'], ['incremental', '增量']]);
    expect(mode.value).toBe('full_period');
    // What each mode does to lines missing from the file is said before the click.
    expect(within(sourceRefreshField('刷新模式').closest('details') as HTMLElement).getByText(/整期.*记为已删除.*增量/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /选择文件并刷新/ }));
    await waitFor(() => expect(financeSourceRefresh).toHaveBeenCalledTimes(1));
    expect((financeSourceRefresh.mock.calls[0][1].scope as Record<string, string>).mode).toBe('full_period');
    await screen.findByText(/已发布新来源快照/);
    fireEvent.change(mode, { target: { value: 'incremental' } });
    fireEvent.click(screen.getByRole('button', { name: /选择文件并刷新/ }));
    await waitFor(() => expect(financeSourceRefresh).toHaveBeenCalledTimes(2));
    expect((financeSourceRefresh.mock.calls[1][1].scope as Record<string, string>).mode).toBe('incremental');
  });

  it('does not let a delayed source refresh from the previous task replace the current draft', async () => {
    const other = { ...task, id: '8'.repeat(32), title: '西南经营分析' };
    const refreshGate = deferred<Answer<AnalysisState>>();
    let firstRead = true;
    const otherState = { ...initial, task_id: other.id, datasets: [{ ...source, task_id: other.id, name: '西南资料' }],
      drafts: [{ ...draft, task_id: other.id, body: '西南原稿。' }] };
    const analysisState = vi.fn(async (id: string) => {
      if (id === other.id) return success(otherState);
      if (firstRead) { firstRead = false; return success({ ...initial, task_id: task.id }); }
      return refreshGate.promise;
    });
    const financeSourceRefresh = vi.fn(async () => success({ dataset_id: '6'.repeat(32), effective_dataset_id: '6'.repeat(32) }));
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'finance-source-list' ? success({ batches: [] }) : success({}));
    mountBridge({ analysisState, financeSourceRefresh, financeCall });
    const { rerender } = render(<Analysis {...props} embedded section="results" tasks={[task, other]} />);
    await screen.findByRole('tab', { name: /资料/ }); openTab(/资料/);
    await openSourceRefreshDetails();
    fireEvent.change(sourceRefreshField('账簿'), { target: { value: '经营总账' } });
    fireEvent.change(sourceRefreshField('组织'), { target: { value: '华东' } });
    fireEvent.change(sourceRefreshField('期间'), { target: { value: '2026-09' } });
    fireEvent.change(sourceRefreshField('截止时间'), { target: { value: '2026-09-30T23:59:59+08:00' } });
    fireEvent.click(screen.getByRole('button', { name: /选择文件并刷新/ }));
    await waitFor(() => expect(analysisState).toHaveBeenCalledTimes(2));
    rerender(<Analysis {...props} embedded section="drafts" task={other} tasks={[task, other]} />);
    await screen.findByText('西南原稿。');
    await act(async () => refreshGate.resolve(success({ ...initial, datasets: [{ ...source, id: '6'.repeat(32), name: '刷新后资料' }] })));
    await waitFor(() => expect(screen.getByRole('tab', { name: /文稿/ }).getAttribute('aria-selected')).toBe('true'));
    expect(screen.getByText('西南原稿。')).toBeTruthy();
    expect(screen.queryByText('刷新后资料')).toBeNull();
  });

  it('creates an isolated finance context from registered datasets and runs management P&L', async () => {
    const accountMap = { ...object, id: '9'.repeat(32), name: '标准管理科目映射' };
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source, budgetSource], contexts: [], account_maps: [accountMap], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'analysis-requirements-list') return success({ current: null });
      if (command === 'finance-readiness') return success({});
      if (command === 'analysis-requirements-save') return success({ id: 'req-scope-1', question: task.title, scope: spec?.scope, bindings: spec?.bindings, items: spec?.items });
      if (command === 'finance-context-save') return success({ ...object, id: '4'.repeat(32), name: spec?.name, bindings: spec?.bindings, scopes: spec?.scopes, diagnostics: [] });
      if (command === 'run-metric') return success({ ...run, engine: 'finance', finance_context_id: String(spec?.context_id) });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [source, budgetSource] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    await setScope({ 账簿: '经营总账', 组织: '华东', 期间: '2026-08' });
    await waitForSettingsButton();
    openFinanceSettings();
    // 范围与计算 reads the scope set on 范围 and sends changes back there.
    expect(screen.getByRole('group', { name: '计算用的范围' }).textContent).toContain('期间 2026 年 8 月 · 组织 华东 · 账簿 经营总账');
    expect(screen.queryByLabelText('期间')).toBeNull();
    chooseSearchable('预算资料（可选）', /本月预算/);
    fireEvent.click(screen.getByRole('button', { name: '对比期间设为实际期间上期' }));
    fireEvent.click(screen.getByText('管理科目映射'));
    // The mapping is edited as rows now: one line per account code, with the
    // management account picked rather than typed into a JSON array.
    expect((screen.getByLabelText('第 1 行科目代码') as HTMLInputElement).value).toBe('6001');
    expect((screen.getByLabelText('第 1 行管理科目') as HTMLSelectElement).value).toBe('revenue');
    expect((screen.getByLabelText('第 3 行管理科目') as HTMLSelectElement).value).toBe('expense');
    fireEvent.change(screen.getByLabelText('第 2 行科目代码'), { target: { value: '6402' } });
    expect((screen.getByLabelText('第 2 行科目代码') as HTMLInputElement).value).toBe('6402');
    fireEvent.click(screen.getByRole('button', { name: '已保存映射' }));
    fireEvent.click(await screen.findByRole('option', { name: /标准管理科目映射/ }));
    await waitFor(() => expect(screen.getByRole('button', { name: '已保存映射' }).textContent).toContain('标准管理科目映射'));
    expect(screen.getByText(/计算损益表时使用管理科目映射/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '计算损益表' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'run-metric', { context_id: '4'.repeat(32), metric: { kind: 'management_pnl' } }));
    const requirementsSaveIndex = financeCall.mock.calls.findIndex(([, command]) => command === 'analysis-requirements-save');
    const contextSaveIndex = financeCall.mock.calls.findIndex(([, command]) => command === 'finance-context-save');
    expect(requirementsSaveIndex).toBeGreaterThan(-1);
    expect(contextSaveIndex).toBeGreaterThan(requirementsSaveIndex);
    expect(financeCall).toHaveBeenCalledWith(task.id, 'analysis-requirements-save', expect.objectContaining({
      scope: expect.objectContaining({ ledger: '经营总账', organization: '华东', period: '2026-08' }),
    }));
    expectFinanceSettingsClosed();
    openFinanceSettings();
    expect(screen.getByRole('region', { name: SETTINGS })).toBeTruthy();
    expect(screen.getByText('情景测算').closest('details')?.open).toBe(false);
    expect(financeCall).toHaveBeenCalledWith(task.id, 'finance-context-save', expect.objectContaining({
      bindings: { actual: source.id, budget: budgetSource.id },
      account_map_id: accountMap.id,
      scopes: expect.objectContaining({
        actual: expect.objectContaining({ ledger: '经营总账', organization: '华东', period: '2026-08', scenario: 'actual' }),
        budget: expect.objectContaining({ ledger: '经营总账', organization: '华东', period: '2026-07', scenario: 'budget' }),
      }),
    }));
  });


  it('refreshes the shared task scope when the task refreshes, without replacing unsaved edits for the same version', async () => {
    let backend: AnalysisState = { ...initial, analyses: [], runs: [], drafts: [] };
    const firstRequirements = { id: 'req-refresh-1', question: task.title, scope: { period: '2026-08', organization: '华东' }, bindings: {}, items: [] };
    const refreshedRequirements = { ...firstRequirements, scope: { period: '2026-09', organization: '华东' } };
    let reads = 0;
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'analysis-requirements-list') { reads += 1; return success({ current: reads >= 2 ? refreshedRequirements : firstRequirements }); }
      if (command === 'finance-readiness') return success({});
      return success({});
    });
    mountBridge({ analysisState: vi.fn(async () => success(backend)), financeCall });
    render(<Analysis {...props} embedded section="scope" />);
    expect(await screen.findByDisplayValue('2026-08')).toBeTruthy();

    backend = { ...backend, datasets: [{ ...source, name: '刷新后实际' }] };
    fireEvent.click(screen.getByRole('button', { name: '刷新' }));
    expect(await screen.findByDisplayValue('2026-09')).toBeTruthy();

    fireEvent.change(screen.getByLabelText('分析范围期间'), { target: { value: '2026-10' } });
    fireEvent.click(screen.getByRole('button', { name: '刷新' }));
    await waitFor(() => expect(financeCall.mock.calls.filter(([, command]) => command === 'analysis-requirements-list').length).toBeGreaterThanOrEqual(3));
    expect((screen.getByLabelText('分析范围期间') as HTMLInputElement).value).toBe('2026-10');
  });

  it('keeps finance actions locked when the task scope cannot be read', async () => {
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'analysis-requirements-list') return { ok: false, message: '范围读取失败' } as Answer<never>;
      if (command === 'finance-readiness') return success({});
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [], runs: [], drafts: [] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsEntryOrDialog();
    await screen.findByText('范围读取失败');
    expect((screen.getByRole('button', { name: '计算损益表' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('holds the calculations while the files name a month the task has not confirmed', async () => {
    const blank = { ledger: '', organization: '', period: '', currency: '', unit: '' };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'analysis-requirements-list') return success({ current: null });
      if (command === 'finance-readiness') return success({ proposed_scope: { ...blank, period: '2026-08' }, datasets: [{ dataset_id: source.id, name: '月结', scope: { ...blank, period: '2026-08' }, missing_fields: [], can_run: [], blocked: [],
        scope_sources: { period: { origin: 'title', sheet: '00·封面', text: '2026年08月', sheet_count: 1 } } }], can_run: [], blocked: [], diagnostics: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [], runs: [], drafts: [] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsEntryOrDialog();
    expect((await screen.findAllByText(acrossElements(/资料写的期间是 2026 年 8 月，但任务期间还没确认/))).length).toBeGreaterThan(0);
    const calculate = screen.getByRole('button', { name: '计算损益表' }) as HTMLButtonElement;
    expect(calculate.disabled).toBe(true);
    // Both calculations wait on the same thing, so it is said once, under the buttons, without repeating the months.
    const reason = document.getElementById(calculate.getAttribute('aria-describedby')!)!;
    expect(reason.textContent).toBe('先确认任务期间，资料写的期间见上方提示。');
    expect(screen.getByRole('button', { name: '计算预算差异' }).getAttribute('aria-describedby')).toBe(reason.id);
    // The month is taken on 范围, the one place the scope is set.
    expect(screen.queryByRole('button', { name: '采用资料里的期间 2026-08' })).toBeNull();
    openTab(/范围/);
    fireEvent.click(await screen.findByRole('button', { name: '采用资料里的期间 2026-08' }));
    openTab(/财务分析/);
    await waitForSettingsEntryOrDialog();
    if (!screen.queryByRole('region', { name: SETTINGS })) openFinanceSettings();
    await waitFor(() => expect((screen.getByRole('button', { name: '计算损益表' }) as HTMLButtonElement).disabled).toBe(false));
    expect(screen.queryByText('先确认任务期间，资料写的期间见上方提示。')).toBeNull();
    expect(screen.getByRole('button', { name: '计算损益表' }).hasAttribute('aria-describedby')).toBe(false);
  });

  describe('the calculation buttons in 自己动手算', () => {
    const context = (datasets: DatasetSnapshot[]) => success({ task_id: task.id, datasets, contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics', 'variance'] });
    const actionRow = (dialog: HTMLElement) => within(dialog).getByRole('button', { name: '保存范围' }).parentElement as HTMLElement;
    const order = (dialog: HTMLElement) => within(actionRow(dialog)).getAllByRole('button').map((button) => [button.textContent, button.getAttribute('data-variant')]);

    it('leads with 计算预算差异 when the analysis compares a budget, and keeps both in place once a budget file is chosen', async () => {
      const budgeted: AnalysisRevision = { ...analysis, bindings: { actual: source.id, budget: budgetSource.id } };
      mountBridge({ analysisState: async () => success({ ...initial, datasets: [source, budgetSource], analyses: [budgeted], runs: [], drafts: [] }),
        financeCall: async (_taskId: string, command: string) => command === 'list-finance-context' ? context([source, budgetSource])
          : command === 'analysis-requirements-list' ? success({ current: null }) : success({}) });
      render(<Analysis {...props} embedded section="results" />);
      await waitForSettingsEntryOrDialog();
      const dialog = openFinanceSettings();
      expect(order(dialog)).toEqual([['保存范围', 'outline'], ['计算损益表', 'outline'], ['计算预算差异', 'default']]);
      expect(actionRow(dialog).className).toContain('analysis-actions--end');
      const bridgeButton = within(dialog).getByRole('button', { name: '计算预算差异' }) as HTMLButtonElement;
      expect(bridgeButton.disabled).toBe(true);
      expect(document.getElementById(bridgeButton.getAttribute('aria-describedby')!)!.textContent).toBe('计算预算差异：先选预算资料。');
      await waitFor(() => expect((within(dialog).getByRole('button', { name: '计算损益表' }) as HTMLButtonElement).disabled).toBe(false));
      chooseSearchable('预算资料（可选）', /本月预算/);
      expect(order(dialog)).toEqual([['保存范围', 'outline'], ['计算损益表', 'outline'], ['计算预算差异', 'default']]);
      expect(screen.queryByText(/先选预算资料/)).toBeNull();
      await waitFor(() => expect(bridgeButton.disabled).toBe(false));
      expect(bridgeButton.hasAttribute('aria-describedby')).toBe(false);
    });

    it('leads with 计算损益表 for a profit analysis and does not keep asking for a budget', async () => {
      mountBridge({ analysisState: async () => success({ ...initial, runs: [], drafts: [] }),
        financeCall: async (_taskId: string, command: string) => command === 'list-finance-context' ? context([source])
          : command === 'analysis-requirements-list' ? success({ current: null }) : success({}) });
      render(<Analysis {...props} embedded section="results" />);
      await waitForSettingsEntryOrDialog();
      const dialog = openFinanceSettings();
      expect(order(dialog)).toEqual([['保存范围', 'outline'], ['计算预算差异', 'outline'], ['计算损益表', 'default']]);
      // The missing budget is not a standing line under the main action, but the closed button still says why.
      expect(dialog.querySelector('.analysis-actions-reasons')).toBeNull();
      const bridgeButton = within(dialog).getByRole('button', { name: '计算预算差异' }) as HTMLButtonElement;
      expect(bridgeButton.disabled).toBe(true);
      const reason = document.getElementById(bridgeButton.getAttribute('aria-describedby')!)!;
      expect(reason.textContent).toBe('计算预算差异：先选预算资料。');
      expect(reason.className).toBe('sr-only');
    });

    it('says why the saved-scope reruns are closed, on the line the calculations share', async () => {
      const current = { id: 'legacy-requirements', question: '核对月度利润', scope: { period: '2026-01:2026-08' },
        bindings: { actual: source.id }, items: [{ id: 'monthly_profit', metric: 'operating_profit', periods: ['2026-01', '2026-08'], dimensions: {}, requires_drilldown: true }] };
      const saved = { ...object, id: '4'.repeat(32), name: '2026-08 经营范围', bindings: { actual: source.id }, scopes: { actual: { period: '2026-08' } }, diagnostics: [] };
      mountBridge({ analysisState: async () => success({ ...initial, runs: [], drafts: [] }),
        financeCall: async (_taskId: string, command: string) => command === 'list-finance-context'
          ? success({ task_id: task.id, datasets: [source], contexts: [saved], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] })
          : command === 'analysis-requirements-list' ? success({ current }) : success({}) });
      render(<Analysis {...props} embedded section="results" />);
      await waitForSettingsEntryOrDialog();
      const dialog = openFinanceSettings();
      const line = await within(dialog).findByText('先到第 2 步「范围」处理冲突。');
      for (const name of ['计算损益表', '计算预算差异', '按已保存范围重算损益表', '按已保存范围计算预算差异']) {
        const button = within(dialog).getByRole('button', { name }) as HTMLButtonElement;
        expect(button.disabled, name).toBe(true);
        expect(button.getAttribute('aria-describedby'), name).toBe(line.id);
      }
    });

    it('sends a scope conflict to the 资料 page, where its 清空 button is', async () => {
      const current = { id: 'legacy-requirements', question: '核对月度利润', scope: { period: '2026-01:2026-08' },
        bindings: { actual: source.id }, items: [{ id: 'monthly_profit', metric: 'operating_profit', periods: ['2026-01', '2026-08'], dimensions: {}, requires_drilldown: true }] };
      mountBridge({ analysisState: async () => success({ ...initial, runs: [], drafts: [] }),
        financeCall: async (_taskId: string, command: string) => command === 'list-finance-context' ? context([source])
          : command === 'analysis-requirements-list' ? success({ current }) : success({}) });
      render(<Analysis {...props} embedded section="results" />);
      await waitForSettingsEntryOrDialog();
      openFinanceSettings();
      expect(await screen.findByText('先到第 2 步「范围」处理冲突。')).toBeTruthy();
      expect((screen.getByRole('button', { name: '计算损益表' }) as HTMLButtonElement).disabled).toBe(true);
    });

    it('keeps an unrun version\'s assumptions in the settings until it has run, under 计算定义 rather than the question', async () => {
      const finance: AnalysisRevision = { ...analysis, engine: 'finance', sql: null, operation: 'metric', finance_spec: {}, assumptions: ['回款率 85%。', { name: '分摊口径', value: '按收入' }] };
      let runs: AnalysisRun[] = [];
      mountBridge({ analysisState: async () => success({ ...initial, analyses: [finance], runs, drafts: [] }),
        financeCall: async (_taskId: string, command: string) => command === 'list-finance-context' ? context([source]) : success({}) });
      const { unmount } = render(<Analysis {...props} embedded section="results" />);
      await waitForSettingsEntryOrDialog();
      const dialog = openFinanceSettings();
      const assumption = await within(dialog).findByText(/^假设：/);
      expect(assumption.textContent).toBe('假设：回款率 85%；分摊口径：按收入');
      expect(assumption.className).toBe('analysis-note');
      expect(within(dialog).getByRole('heading', { name: '计算定义' })).toBeTruthy();
      expect(screen.queryByRole('heading', { name: analysis.question })).toBeNull();
      expect(within(dialog).getByRole('button', { name: '调整或重跑此分析' }).parentElement!.className).toBe('analysis-actions');
      unmount();
      runs = [{ ...run, engine: 'finance', analysis_id: finance.id }];
      render(<Analysis {...props} embedded section="results" />);
      await waitForSettingsButton();
      const opened = openFinanceSettings();
      await within(opened).findByRole('heading', { name: '计算定义' });
      expect(within(opened).queryByText(/^假设：/)).toBeNull();
      expect(screen.queryByRole('heading', { name: analysis.question })).toBeNull();
      expect(within(opened).getByRole('button', { name: '调整或重跑此分析' })).toBeTruthy();
    });
  });

  it('folds finance setup by default when an ordinary SQL result already succeeded', async () => {
    const sqlRun: AnalysisRun = { ...run, engine: 'sql' };
    mountBridge({ analysisState: async () => success({ ...initial, runs: [sqlRun] }),
      financeCall: async () => success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: [] }) });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    expectFinanceSettingsClosed();
    const setup = openFinanceSettings();
    expect(setup).toBeTruthy();
  });

  it('shows a pending table structure on its file row and opens the confirmation form under it', async () => {
    const column = (letter: string, display: string, role: string, pair: string | null = null) => ({ letter, header: display, display, role, pair, direction: null });
    const sheet = { sheet: '02·GL科目余额表', decision: 'table', reason: null, header_row: 4, title_rows: [1, 2],
      columns: [column('A', '科目代码', 'account_code'), column('C', '类别', 'category'), column('G', '本期发生额借方', 'debit', 'amount_1'), column('H', '本期发生额贷方', 'credit', 'amount_1')],
      amount_pairs: [{ id: 'amount_1', label: '本期发生额', debit: 'G', credit: 'H', primary: true, direction: { kind: 'by_category', column: 'C' } }],
      excluded_rows: [], fill_down_columns: [], scope_hints: { period: '2026-08', currency: '', unit: '元' },
      preview: [{ row: 4, is_header: true, cells: [{ letter: 'A', text: '科目代码' }] }], confidence: 0.9, blocked_reason: null };
    mountBridge({ analysisState: async () => success(initial), financeCall: async (_taskId: string, command: string) => {
      if (command === 'structure-proposal-list') return success({ proposals: [{ id: 'p1', dataset_id: source.id, revision: 1, structure_state: 'pending_confirmation', sheets: [sheet], template_matches: [] }] });
      if (command === 'structure-confirmation-list') return success({ confirmations: [] });
      if (command === 'finance-source-list') return success({ batches: [] });
      return success({});
    } });
    render(<Analysis {...props} embedded section="materials" />);
    const open = await screen.findByRole('button', { name: `去确认表结构：${source.name}` });
    const row = open.closest('li')!;
    expect(within(row).getByText('待确认')).toBeTruthy();
    expect(open.getAttribute('aria-expanded')).toBe('false');
    expect(within(row).queryByRole('button', { name: /^确认表结构/ })).toBeNull();
    fireEvent.click(open);
    expect(open.getAttribute('aria-expanded')).toBe('true');
    expect(within(row).getByRole('button', { name: /^确认表结构/ })).toBeTruthy();
    expect(screen.queryByText(/待确认表结构 ·/)).toBeNull();
  });

  // The page reads the task back every 5 seconds; that read used to hand the form a new proposal and wipe it.
  it('keeps a half-answered structure form through one server invalidation', async () => {
    vi.useFakeTimers();
    const column = (letter: string, display: string, role: string, pair: string | null = null) => ({ letter, header: display, display, role, pair, direction: null });
    const sheet = { sheet: '02·GL科目余额表', decision: 'table', reason: null, header_row: 4, title_rows: [1, 2],
      columns: [column('A', '科目代码', 'account_code'), column('C', '类别', 'category'), column('G', '本期发生额借方', 'debit', 'amount_1'), column('H', '本期发生额贷方', 'credit', 'amount_1')],
      amount_pairs: [{ id: 'amount_1', label: '本期发生额', debit: 'G', credit: 'H', primary: true, direction: { kind: 'by_category', column: 'C' } }],
      excluded_rows: [], fill_down_columns: [], scope_hints: { period: '2026-08', currency: '', unit: '元' },
      preview: [{ row: 4, is_header: true, cells: [{ letter: 'A', text: '科目代码' }] }], confidence: 0.9, blocked_reason: null };
    const analysisState = vi.fn(async () => success({ ...initial, datasets: initial.datasets.map((row) => ({ ...row })) }));
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'structure-proposal-list') return success({ proposals: [{ id: 'p1', dataset_id: source.id, revision: 1, structure_state: 'pending_confirmation', sheets: [sheet], template_matches: [] }] });
      if (command === 'structure-confirmation-list') return success({ confirmations: [] });
      if (command === 'finance-source-list') return success({ batches: [] });
      return success({});
    });
    mountBridge({ analysisState, financeCall });
    render(<Analysis {...props} embedded section="materials" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    fireEvent.click(screen.getByRole('button', { name: `去确认表结构：${source.name}` }));
    const meaning = screen.getByLabelText('02·GL科目余额表 A 列含义') as HTMLSelectElement;
    fireEvent.change(meaning, { target: { value: 'account_name' } });
    await act(async () => { window.dispatchEvent(new Event('fnd:server-changed')); await vi.advanceTimersByTimeAsync(0); });
    expect(analysisState).toHaveBeenCalledTimes(2);
    expect((screen.getByLabelText('02·GL科目余额表 A 列含义') as HTMLSelectElement).value).toBe('account_name');
    expect(financeCall.mock.calls.filter(([, command]) => command === 'structure-proposal-list')).toHaveLength(1);
  });

  it('reads the structure to-dos again on 刷新, though not on a quiet server refresh', async () => {
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'structure-proposal-list' ? success({ proposals: [] })
      : command === 'structure-confirmation-list' ? success({ confirmations: [] }) : command === 'finance-source-list' ? success({ batches: [] }) : success({}));
    mountBridge({ analysisState: async () => success({ ...initial, datasets: initial.datasets.map((row) => ({ ...row })) }), financeCall });
    render(<Analysis {...props} embedded section="materials" />);
    const listed = () => financeCall.mock.calls.filter(([, command]) => command === 'structure-proposal-list').length;
    await waitFor(() => expect(listed()).toBe(1));
    fireEvent.click(screen.getByRole('button', { name: '刷新' }));
    await waitFor(() => expect(listed()).toBe(2));
  });

  it('keeps a structure to-do on screen when the task lists no files', async () => {
    const orphan = '9'.repeat(32);
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [] }), financeCall: async (_taskId: string, command: string) =>
      command === 'structure-proposal-list' ? success({ proposals: [{ id: 'p9', dataset_id: orphan, revision: 1, structure_state: 'no_table', sheets: [], template_matches: [] }] })
        : command === 'structure-confirmation-list' ? success({ confirmations: [] }) : success({}) });
    render(<Analysis {...props} embedded section="materials" />);
    expect(await screen.findByRole('button', { name: `查看原因：${orphan}` })).toBeTruthy();
    expect(screen.getByText('把手头的资料加进来')).toBeTruthy();
  });

  it('shows 回款健康 on 经营分析 and leaves 财务分析 to the other results', async () => {
    const healthAnalysis = { ...analysis, id: '9'.repeat(32), question: '回款健康', operation: 'scenario' as const, finance_spec: { kind: 'collection_health' } };
    const health = { ...(healthFixture as unknown as AnalysisRun), task_id: task.id, analysis_id: healthAnalysis.id, created_at: '2026-09-06T00:00:00Z' };
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [analysis, healthAnalysis], runs: [run, health] }) });
    const { rerender } = render(<Analysis {...props} embedded section="results" />);
    // The newest run is 回款健康's, yet 财务分析 opens on its own result, counting only its own versions.
    await screen.findByText('900,719,925,474,099.99');
    expect(screen.queryByRole('table', { name: /生死线定位/ })).toBeNull();
    expect(screen.getByText(/第 1 版（共 1 版）/)).toBeTruthy();
    rerender(<Analysis {...props} embedded section="operations" />);
    expect(await screen.findByRole('table', { name: /生死线定位/ })).toBeTruthy();
    expect(screen.queryByText('900,719,925,474,099.99')).toBeNull();
    expect(screen.getByRole('tab', { name: /5 经营分析，已完成/ }).getAttribute('aria-selected')).toBe('true');
  });

  it('shows a 回款健康 script draft on 经营分析, marked as not the engine\'s, and says what holds the engine back', async () => {
    const draft = { ...analysis, id: '8'.repeat(32), question: '回款健康（脚本草稿）', engine: 'python' as const, topic: 'collection_health' as const };
    const drafted = { ...run, id: '7'.repeat(32), analysis_id: draft.id, engine: 'python', created_at: '2026-09-06T00:00:00Z' } as AnalysisRun;
    const progress = { task, todo: [{ kind: 'structure' as const, text: '物业套表.xlsx 的表结构等你确认', target: 'structure' }] };
    const onOpenTarget = vi.fn();
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [analysis, draft], runs: [run, drafted] }) });
    const { rerender } = render(<Analysis {...props} embedded section="operations" progress={progress} onOpenTarget={onOpenTarget} />);
    expect(await screen.findByText('脚本草稿')).toBeTruthy();
    expect(screen.getByRole('button', { name: '确认表结构后用引擎重算' })).toBeTruthy();
    expect(screen.getByText(/先确认 1 份资料的表结构/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '去确认表结构' }));
    expect(onOpenTarget).toHaveBeenCalledWith('structure');
    // 财务分析 keeps to its own results: the draft is 经营分析's.
    rerender(<Analysis {...props} embedded section="results" progress={progress} onOpenTarget={onOpenTarget} />);
    await screen.findByText('900,719,925,474,099.99');
    expect(screen.queryByText('脚本草稿')).toBeNull();
  });

  it('still says a structure holds the engine back when an earlier 回款健康 ran on it', async () => {
    const healthAnalysis = { ...analysis, id: '9'.repeat(32), question: '回款健康', operation: 'scenario' as const, finance_spec: { kind: 'collection_health' } };
    const health = { ...(healthFixture as unknown as AnalysisRun), task_id: task.id, analysis_id: healthAnalysis.id, created_at: '2026-09-06T00:00:00Z' };
    // A corrected workbook came in after the run: its structure waits, so the engine cannot run 回款健康 again yet.
    const progress = { task, todo: [{ kind: 'structure' as const, text: '物业套表（更正）.xlsx 的表结构等你确认', target: 'structure' }] };
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [analysis, healthAnalysis], runs: [run, health] }) });
    render(<Analysis {...props} embedded section="operations" progress={progress} />);
    expect(await screen.findByRole('table', { name: /生死线定位/ })).toBeTruthy();
    expect(screen.getByText(/重算回款健康要用财务引擎算，先确认 1 份资料的表结构/)).toBeTruthy();
  });

  it('keeps 资料 to the files and their sources, with the scope on 范围 and the workbook under 汇报', async () => {
    mountBridge({ analysisState: async () => success(initial),
      financeCall: async (_taskId: string, command: string) => command === 'finance-source-list' ? success({ batches: [] }) : success({}) });
    render(<Analysis {...props} embedded section="materials" />);
    const file = (await screen.findAllByText(source.name)).find((element) => element.closest('.analysis-source-list'))!;
    // The guide entry sits beside the 任务资料 heading, not on a line of its own.
    expect(within(screen.getByRole('heading', { name: '任务资料' }).parentElement!).getByRole('button', { name: '使用指南：资料快照与原文件' })).toBeTruthy();
    expect(file.compareDocumentPosition(screen.getByText('更新 ERP 来源')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByRole('region', { name: '分析范围' })).toBeNull();
    expect(screen.queryByText('写回 Excel', { selector: 'h3, summary, h4' })).toBeNull();
    openTab(/范围/);
    expect(await screen.findByRole('region', { name: '分析范围' })).toBeTruthy();
    openTab(/写回 Excel/);
    expect(screen.getByRole('tab', { name: /汇报/ }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByRole('tab', { name: /写回 Excel/ }).getAttribute('aria-selected')).toBe('true');
  });

  it('puts the result above the finance settings once a result exists, and the settings first before any result', async () => {
    const financeCall = async () => success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: [] });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [{ ...run, engine: 'sql' }] }), financeCall });
    const { unmount } = render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    const result = document.querySelector('.analysis-result')!;
    expect(result.compareDocumentPosition(settingsButton()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    unmount();
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [], runs: [], drafts: [] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsEntryOrDialog();
    const empty = screen.getByRole('heading', { name: '从资料到可检查的结果' });
    const setup = openFinanceSettings();
    expect(setup.compareDocumentPosition(empty) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole('region', { name: SETTINGS })).toBeTruthy();
    // The scope is only read here; it is changed on 范围.
    expect(screen.getByRole('group', { name: '计算用的范围' }).textContent).toContain('还没确认');
    expect(screen.queryByLabelText('账簿')).toBeNull();
  });

  it('says what is running while a finance run is pending and keeps the outcome readable after the settings fold', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id },
      scopes: { actual: { ledger: '总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } } };
    const gate = deferred<Answer<Record<string, unknown>>>();
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'run-metric') return gate.promise;
      if (command === 'finance-adjustment-list') return success({ adjustments: [] });
      if (command === 'chart-deliverable-list') return success({ charts: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [], runs: [], drafts: [] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    const rerun = await screen.findByRole('button', { name: '按已保存范围重算损益表' });
    fireEvent.click(rerun);
    expect(await screen.findByText('正在计算损益表…')).toBeTruthy();
    expect((rerun as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '计算损益表' }) as HTMLButtonElement).disabled).toBe(true);
    // The workbench unmounts with its tab; the run it started does not stop.
    openTab(/资料/);
    openTab(/财务分析/);
    expect(await screen.findByText('正在计算损益表…')).toBeTruthy();
    const again = await screen.findByRole('button', { name: '按已保存范围重算损益表' });
    expect((again as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(again);
    await act(async () => gate.resolve(success({ ...run, engine: 'finance', finance_context_id: context.id })));
    await waitFor(() => expect(screen.queryByText('正在计算损益表…')).toBeNull());
    expect((screen.getByRole('button', { name: '按已保存范围重算损益表' }) as HTMLButtonElement).disabled).toBe(false);
    expect(financeCall.mock.calls.filter(([, command]) => command === 'run-metric')).toHaveLength(1);
  });

  it('keeps the run outcome readable after the settings fold on success', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id },
      scopes: { actual: { ledger: '总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } } };
    const gate = deferred<Answer<Record<string, unknown>>>();
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'run-metric') return gate.promise;
      if (command === 'finance-adjustment-list') return success({ adjustments: [] });
      if (command === 'chart-deliverable-list') return success({ charts: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [], runs: [], drafts: [] }), financeCall });
    // Settle the resolved bootstrap reads before timing the run interaction.
    await act(async () => { render(<Analysis {...props} embedded section="results" />); });
    fireEvent.click(await screen.findByRole('button', { name: '按已保存范围重算损益表' }));
    await screen.findByText('正在计算损益表…');
    await act(async () => gate.resolve(success({ ...run, engine: 'finance', finance_context_id: context.id })));
    const outcome = await screen.findByText('已计算损益表。');
    expectFinanceSettingsClosed();
    expect(document.body.contains(outcome)).toBe(true);
    expect(screen.queryByText('正在计算损益表…')).toBeNull();
  });

  it('opens the folded finance settings from 调整范围 on the scope that result used, once', async () => {
    const scope = (period: string) => ({ ledger: '总账', organization: '华东', period, currency: 'CNY', unit: '元', scenario: 'actual' });
    const julyContext = { ...object, id: '5'.repeat(32), name: '七月经营口径', bindings: { actual: source.id }, scopes: { actual: scope('2026-07') } };
    const augustContext = { ...object, id: '6'.repeat(32), name: '八月经营口径', bindings: { actual: source.id }, scopes: { actual: scope('2026-08') } };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [julyContext, augustContext], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'finance-adjustment-list') return success({ adjustments: [] });
      if (command === 'chart-deliverable-list') return success({ charts: [] });
      if (command === 'run-metric') return success({ ...run, engine: 'finance' });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [{ ...run, engine: 'finance', finance_context_id: julyContext.id }] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'list-finance-context'));
    expectFinanceSettingsClosed();
    fireEvent.click(screen.getByRole('button', { name: '调整范围' }));
    await waitFor(() => expect(screen.getByRole('region', { name: SETTINGS })).toBeTruthy());
    const setup = screen.getByRole('region', { name: SETTINGS });
    expect(document.activeElement).toBe(setup);
    expect(within(setup).getByRole('group', { name: '计算用的范围' }).textContent).toContain('期间 2026 年 7 月');
    fireEvent.click(screen.getByRole('button', { name: '按已保存范围重算损益表' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'run-metric', expect.objectContaining({ context_id: julyContext.id })));
    // A remount with the request already counted must not open the settings again.
    openTab(/文稿/);
    openTab(/财务分析/);
    await waitForSettingsButton();
    expectFinanceSettingsClosed();
  });

  it('keeps the account map and reads a scope saved after mount when 调整范围 opens a result\'s scope', async () => {
    const scope = (period: string) => ({ ledger: '总账', organization: '华东', period, currency: 'CNY', unit: '元', scenario: 'actual' });
    const mapped = { ...object, id: '5'.repeat(32), name: '七月经营口径', bindings: { actual: source.id }, scopes: { actual: scope('2026-07') }, account_map_id: '9'.repeat(32),
      policies: { actual: { field_map: { amount: '本期金额' }, target_unit: '万元' } } };
    const latest = { ...object, id: '6'.repeat(32), name: '八月经营口径', bindings: { actual: source.id }, scopes: { actual: scope('2026-08') } };
    let lists = 0;
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      // The first list predates the assistant saving the July scope.
      if (command === 'list-finance-context') { lists += 1; return success({ task_id: task.id, datasets: [source], contexts: lists === 1 ? [latest] : [mapped, latest], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] }); }
      if (command === 'finance-adjustment-list') return success({ adjustments: [] });
      if (command === 'chart-deliverable-list') return success({ charts: [] });
      if (command === 'finance-context-save') return success({ ...latest, id: '7'.repeat(32) });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [{ ...run, engine: 'finance', finance_context_id: mapped.id }] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    await waitFor(() => expect(lists).toBe(1));
    fireEvent.click(screen.getByRole('button', { name: '调整范围' }));
    await waitFor(() => expect(screen.getByRole('group', { name: '计算用的范围' }).textContent).toContain('期间 2026 年 7 月'));
    // The map is named, not shown as its identifier.
    expect(screen.getByText('计算损益表时使用管理科目映射：已保存的映射。')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '保存范围' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'finance-context-save', expect.objectContaining({
      account_map_id: '9'.repeat(32), policies: { actual: { field_map: { amount: '本期金额' }, target_unit: '万元' } },
    })));
  });

  it('says so when a result\'s scope cannot be found, instead of showing another as if it were that one', async () => {
    const latest = { ...object, id: '6'.repeat(32), name: '八月经营口径', bindings: { actual: source.id }, scopes: { actual: { period: '2026-08' } } };
    mountBridge({ analysisState: async () => success({ ...initial, runs: [{ ...run, engine: 'finance', finance_context_id: '8'.repeat(32) }] }),
      financeCall: async (_taskId: string, command: string) => {
        if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [latest], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
        if (command === 'finance-adjustment-list') return success({ adjustments: [] });
        if (command === 'chart-deliverable-list') return success({ charts: [] });
        return success({});
      } });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    fireEvent.click(screen.getByRole('button', { name: '调整范围' }));
    expect(await screen.findByText('没有找到这条结果用的范围，下面显示的是当前选中的范围。')).toBeTruthy();
  });

  it('keeps a run locked in its own task while another task runs and finishes', async () => {
    const other = { ...task, id: '8'.repeat(32), title: '西南经营分析' };
    const context = (taskId: string) => ({ ...object, task_id: taskId, id: `${taskId.slice(0, 1)}`.repeat(32), name: '口径', bindings: { actual: source.id }, scopes: { actual: { period: '2026-08' } } });
    const gates = new Map<string, ReturnType<typeof deferred<Answer<Record<string, unknown>>>>>();
    const financeCall = vi.fn(async (taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: taskId, datasets: [source], contexts: [context(taskId)], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'run-metric') { const gate = deferred<Answer<Record<string, unknown>>>(); gates.set(taskId, gate); return gate.promise; }
      if (command === 'finance-adjustment-list') return success({ adjustments: [] });
      if (command === 'chart-deliverable-list') return success({ charts: [] });
      return success({});
    });
    mountBridge({ analysisState: async (taskId: string) => success({ ...initial, task_id: taskId, analyses: [], runs: [], drafts: [] }), financeCall });
    const { rerender } = render(<Analysis {...props} tasks={[task, other]} embedded section="results" />);
    fireEvent.click(await screen.findByRole('button', { name: '按已保存范围重算损益表' }));
    await screen.findByText('正在计算损益表…');
    rerender(<Analysis {...props} task={other} tasks={[task, other]} embedded section="results" />);
    await waitFor(() => expect(screen.queryByText('正在计算损益表…')).toBeNull());
    fireEvent.click(await screen.findByRole('button', { name: '按已保存范围重算损益表' }));
    await screen.findByText('正在计算损益表…');
    await act(async () => gates.get(other.id)!.resolve(success({ ...run, engine: 'finance' })));
    rerender(<Analysis {...props} tasks={[task, other]} embedded section="results" />);
    expect(await screen.findByText('正在计算损益表…')).toBeTruthy();
    expect((await screen.findByRole('button', { name: '按已保存范围重算损益表' }) as HTMLButtonElement).disabled).toBe(true);
    expect(financeCall.mock.calls.filter(([taskId, command]) => taskId === task.id && command === 'run-metric')).toHaveLength(1);
  });

  it('keeps a failed finance run\'s notice after switching to materials and back', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id },
      scopes: { actual: { ledger: '总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } } };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'run-metric') return { ok: false, message: '管理科目映射缺少收入科目' } as Answer<never>;
      if (command === 'finance-adjustment-list') return success({ adjustments: [] });
      if (command === 'chart-deliverable-list') return success({ charts: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [], runs: [], drafts: [] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    fireEvent.click(await screen.findByRole('button', { name: '按已保存范围重算损益表' }));
    expect((await screen.findByText('管理科目映射缺少收入科目')).getAttribute('role')).toBe('alert');
    openTab(/资料/);
    await screen.findByRole('tabpanel', { name: /资料/ });
    expect(screen.queryByText('管理科目映射缺少收入科目')).toBeNull();
    openTab(/财务分析/);
    await waitForSettingsEntryOrDialog();
    expect((await screen.findByText('管理科目映射缺少收入科目')).getAttribute('role')).toBe('alert');
  });

  it('keeps the success notice when the first finance run puts its result above the settings', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id },
      scopes: { actual: { ledger: '总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } } };
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: context.id };
    let state: AnalysisState = { ...initial, analyses: [], runs: [], drafts: [] };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'run-metric') { state = { ...initial, runs: [financeRun], drafts: [] }; return success(financeRun); }
      if (command === 'finance-adjustment-list') return success({ adjustments: [] });
      if (command === 'chart-deliverable-list') return success({ charts: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success(state), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    const empty = await screen.findByRole('heading', { name: '从资料到可检查的结果' });
    expect(screen.getByRole('region', { name: SETTINGS }).compareDocumentPosition(empty) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: '按已保存范围重算损益表' }));
    await waitFor(() => expect(document.querySelector('.analysis-result')).toBeTruthy());
    expect(document.querySelector('.analysis-result')!.compareDocumentPosition(settingsButton()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(await screen.findByText('已计算损益表。')).toBeTruthy();
  });

  it('shows a finance run\'s notice only in the task that started it, and still on return', async () => {
    const other = { ...task, id: '8'.repeat(32), title: '西南经营分析' };
    const context = (taskId: string) => ({ ...object, task_id: taskId, id: `${taskId.slice(0, 1)}`.repeat(32), name: '口径', bindings: { actual: source.id }, scopes: { actual: { period: '2026-08' } } });
    const financeCall = vi.fn(async (taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: taskId, datasets: [source], contexts: [context(taskId)], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'run-metric') return success({ ...run, engine: 'finance' });
      if (command === 'finance-adjustment-list') return success({ adjustments: [] });
      if (command === 'chart-deliverable-list') return success({ charts: [] });
      return success({});
    });
    mountBridge({ analysisState: async (taskId: string) => success({ ...initial, task_id: taskId, analyses: [], runs: [], drafts: [] }), financeCall });
    const { rerender } = render(<Analysis {...props} tasks={[task, other]} embedded section="results" />);
    fireEvent.click(await screen.findByRole('button', { name: '按已保存范围重算损益表' }));
    await screen.findByText('已计算损益表。');
    rerender(<Analysis {...props} task={other} tasks={[task, other]} embedded section="results" />);
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(other.id, 'list-finance-context'));
    await screen.findByRole('button', { name: '按已保存范围重算损益表' });
    expect(screen.queryByText('已计算损益表。')).toBeNull();
    rerender(<Analysis {...props} tasks={[task, other]} embedded section="results" />);
    expect(await screen.findByText('已计算损益表。')).toBeTruthy();
  });

  it('replaces the previous finance notice with the running state when a new run starts', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id },
      scopes: { actual: { ledger: '总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } } };
    const gate = deferred<Answer<Record<string, unknown>>>();
    let runs = 0;
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'run-metric') { runs += 1; return runs === 1 ? { ok: false, message: '管理科目映射缺少收入科目' } as Answer<never> : gate.promise; }
      if (command === 'finance-adjustment-list') return success({ adjustments: [] });
      if (command === 'chart-deliverable-list') return success({ charts: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [], runs: [], drafts: [] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    fireEvent.click(await screen.findByRole('button', { name: '按已保存范围重算损益表' }));
    await screen.findByText('管理科目映射缺少收入科目');
    fireEvent.click(screen.getByRole('button', { name: '按已保存范围重算损益表' }));
    expect(await screen.findByText('正在计算损益表…')).toBeTruthy();
    expect(screen.queryByText('管理科目映射缺少收入科目')).toBeNull();
    // A remount while it runs must not bring the replaced failure back.
    openTab(/资料/);
    openTab(/财务分析/);
    expect(await screen.findByText('正在计算损益表…')).toBeTruthy();
    expect(screen.queryByText('管理科目映射缺少收入科目')).toBeNull();
    await act(async () => gate.resolve(success({ ...run, engine: 'finance', finance_context_id: context.id })));
    expect(await screen.findByText('已计算损益表。')).toBeTruthy();
    expect(screen.queryByText('正在计算损益表…')).toBeNull();
  });

  it('keeps a failed adjustment list visible while the panel is folded', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id }, scopes: { actual: { period: '2026-08' } } };
    mountBridge({ analysisState: async () => success({ ...initial, runs: [{ ...run, engine: 'finance' }] }),
      financeCall: async (_taskId: string, command: string) => {
        if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
        if (command === 'finance-adjustment-list') return { ok: false, message: '调整列表读取失败' } as Answer<never>;
        if (command === 'chart-deliverable-list') return success({ charts: [] });
        return success({});
      } });
    render(<Analysis {...props} embedded section="results" />);
    const fold = await screen.findByRole('group', { name: '考核调整' }) as HTMLDetailsElement;
    const alert = await screen.findByText('调整列表读取失败');
    expect(alert.getAttribute('role')).toBe('alert');
    expect(fold.open).toBe(false);
    expect(fold.contains(alert)).toBe(false);
  });

  it('runs a newly saved budget bridge at organization-period grain without account slicing', async () => {
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source, budgetSource], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['variance'] });
      if (command === 'finance-context-save') return success({ ...object, id: '4'.repeat(32), name: spec?.name, bindings: spec?.bindings, scopes: spec?.scopes, diagnostics: [] });
      if (command === 'explain-variance') return success({ ...run, engine: 'finance', finance_context_id: String(spec?.context_id) });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [source, budgetSource] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    await setScope({ 组织: '华东', 期间: '2026-09' });
    await waitForSettingsButton();
    openFinanceSettings();
    chooseSearchable('预算资料（可选）', /本月预算/);
    fireEvent.click(screen.getByRole('button', { name: '计算预算差异' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'explain-variance', expect.objectContaining({
      context_id: '4'.repeat(32), actual_scenario: 'actual', baseline_scenario: 'budget',
      dimensions: ['organization', 'period'],
    })));
    expectFinanceSettingsClosed();
  });

  it('surfaces finance diagnostics, incomplete scope and source-row drilldown errors', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: '4'.repeat(32), completeness: 'incomplete',
      finance_scope: { actual: { ledger: '经营总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } },
      result: { columns: [{ name: 'management_account', type: 'VARCHAR' }, { name: 'profit', type: 'DECIMAL' }],
        rows: [{ management_account: '经营利润', profit: '100.00', source_rows: [{ dataset_id: source.id, row_index: 1 }] }],
        row_count: 1, truncated: false, diagnostics: [{ severity: 'error', code: 'control_total_missing', message: '控制数未提供' }] } };
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'list-finance-context'
      ? success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['drilldown'] })
      : ({ ok: false as const, refused: true, message: 'source evidence row is invalid' }));
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await screen.findByText('范围尚未完成：存在需要处理的诊断。');
    fireEvent.click(screen.getByText('技术信息'));
    expect(screen.getByText(/control_total_missing/)).toBeTruthy();
    await waitFor(() => expect(Array.from((screen.getByLabelText('结果行来源') as HTMLSelectElement).options).map((option) => option.value)).toContain('0'));
    fireEvent.change(screen.getByLabelText('结果行来源'), { target: { value: '0' } });
    await waitFor(() => expect((screen.getByLabelText('结果行来源') as HTMLSelectElement).value).toBe('0'));
    const drilldown = screen.getByRole('button', { name: '查看来源行' }) as HTMLButtonElement;
    await waitFor(() => expect(drilldown.disabled).toBe(false));
    fireEvent.click(drilldown);
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'drilldown-fact', { run_id: financeRun.id, row: 0, offset: 0, limit: 100 }));
    expect((await screen.findByRole('alert')).textContent).toBe('source evidence row is invalid');
  });

  it('shows a manager-first finance budget bridge while keeping raw result fields expandable', async () => {
    const bridgeResult = { method: 'revenue_minus_cost_minus_expense', comparison: { actual_scenario: 'actual', baseline_scenario: 'budget' }, columns: [
        { name: 'ledger', type: 'VARCHAR' }, { name: 'organization', type: 'VARCHAR' }, { name: 'currency', type: 'VARCHAR' },
        { name: 'unit', type: 'VARCHAR' }, { name: 'period', type: 'VARCHAR' }, { name: 'metric', type: 'VARCHAR' },
        { name: 'actual', type: 'DECIMAL' }, { name: 'baseline', type: 'DECIMAL' }, { name: 'amount_change', type: 'DECIMAL' },
        { name: 'profit_impact', type: 'DECIMAL' }, { name: 'contribution', type: 'DECIMAL' }, { name: 'ratio', type: 'DECIMAL' },
        { name: 'ratio_status', type: 'VARCHAR' }, { name: 'favorability', type: 'VARCHAR' },
        { name: 'comparison_status', type: 'VARCHAR' },
      ], rows: [
        { ledger: 'L1', organization: '华东', currency: 'CNY', unit: '万元', period: '2026-09', metric: 'revenue', actual: '120', baseline: '100', amount_change: '20', profit_impact: '20', contribution: '20', ratio: '0.2', ratio_status: 'absolute_baseline', favorability: 'favorable', comparison_status: 'complete' },
        { ledger: 'L1', organization: '华东', currency: 'CNY', unit: '万元', period: '2026-09', metric: 'cost', actual: '70', baseline: '60', amount_change: '10', profit_impact: '-10', contribution: '-10', ratio: '0.166666666666666666666666', ratio_status: 'absolute_baseline', favorability: 'unfavorable', comparison_status: 'complete' },
        { ledger: 'L1', organization: '华东', currency: 'CNY', unit: '万元', period: '2026-09', metric: 'expense', actual: '20', baseline: '15', amount_change: '5', profit_impact: '-5', contribution: '-5', ratio: '0.333333333333333333333333', ratio_status: 'absolute_baseline', favorability: 'unfavorable', comparison_status: 'complete' },
        { ledger: 'L1', organization: '华东', currency: 'CNY', unit: '万元', period: '2026-09', metric: 'profit', actual: '30', baseline: '25', amount_change: '5', profit_impact: '5', contribution: '5', ratio: '0.2', ratio_status: 'absolute_baseline', favorability: 'favorable', comparison_status: 'complete', source_rows: [{ dataset_id: source.id, row_index: 1 }] },
      ], row_count: 4, truncated: false } as AnalysisRun['result'] & { method: string };
    const bridgeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: '4'.repeat(32), completeness: 'not_reconciled', result: bridgeResult };
    mountBridge({ analysisState: async () => success({ ...initial, runs: [bridgeRun] }),
      financeCall: async () => success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['variance'] }) });
    render(<Analysis {...props} embedded section="results" />);
    const bridge = await screen.findByRole('region', { name: '预算差异桥' });
    expect(within(bridge).getByRole('columnheader', { name: '科目' })).toBeTruthy();
    expect(within(bridge).getByRole('columnheader', { name: '科目增减' })).toBeTruthy();
    expect(within(bridge).getByRole('columnheader', { name: '差异贡献' })).toBeTruthy();
    expect(within(bridge).queryByRole('columnheader', { name: 'amount_change' })).toBeNull();
    expect(within(bridge).queryByRole('columnheader', { name: 'profit_impact' })).toBeNull();
    expect(screen.getByText('范围：账簿 L1 · 组织 华东 · 币种 CNY · 单位 万元 · 期间 2026 年 9 月')).toBeTruthy();
    expect(within(bridge).getByRole('cell', { name: '利润' })).toBeTruthy();
    expect(within(bridge).getByRole('cell', { name: '33.33%' })).toBeTruthy();
    const costRow = within(bridge).getAllByRole('row').find((rowElement) => (rowElement.textContent ?? '').includes('成本'));
    expect(costRow?.textContent).toContain('10');
    expect(costRow?.textContent).toContain('(10.00)');
    const raw = screen.getByText('技术信息').closest('details') as HTMLDetailsElement;
    expect(raw.open).toBe(false);
    fireEvent.click(screen.getByText('技术信息'));
    expect(within(raw).getByText('原始结果字段 · 15 列')).toBeTruthy();
    const rawTable = await screen.findByRole('region', { name: '原始计算结果' });
    expect(within(rawTable).getByRole('columnheader', { name: 'amount_change' })).toBeTruthy();
    expect(within(rawTable).getByRole('columnheader', { name: 'profit_impact' })).toBeTruthy();
  });

  it('keeps varying finance dimensions as columns and preserves row order in the manager bridge view', async () => {
    const bridgeResult = { method: 'revenue_minus_cost_minus_expense', comparison: { actual_scenario: 'actual', baseline_scenario: 'budget' }, columns: [
        { name: 'ledger', type: 'VARCHAR' }, { name: 'organization', type: 'VARCHAR' }, { name: 'currency', type: 'VARCHAR' },
        { name: 'unit', type: 'VARCHAR' }, { name: 'period', type: 'VARCHAR' }, { name: 'metric', type: 'VARCHAR' },
        { name: 'actual', type: 'DECIMAL' }, { name: 'baseline', type: 'DECIMAL' }, { name: 'contribution', type: 'DECIMAL' },
        { name: 'ratio', type: 'DECIMAL' },
      ], rows: [
        { ledger: 'L1', organization: '华东', currency: 'CNY', unit: '万元', period: '2026-09', metric: 'profit', actual: '130', baseline: '100', contribution: '30', ratio: '0.3' },
        { ledger: 'L1', organization: '华南', currency: 'CNY', unit: '万元', period: '2026-10', metric: 'profit', actual: '80', baseline: '100', contribution: '-20', ratio: '-0.2' },
      ], row_count: 2, truncated: false } as AnalysisRun['result'] & { method: string; comparison: { actual_scenario: string; baseline_scenario: string } };
    const bridgeRun: AnalysisRun = { ...run, engine: 'finance', result: bridgeResult };
    mountBridge({ analysisState: async () => success({ ...initial, runs: [bridgeRun] }),
      financeCall: async () => success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['variance'] }) });
    render(<Analysis {...props} embedded section="results" />);
    const bridge = await screen.findByRole('region', { name: '预算差异桥' });
    expect(within(bridge).getByRole('columnheader', { name: '组织' })).toBeTruthy();
    expect(within(bridge).getByRole('columnheader', { name: '期间' })).toBeTruthy();
    expect(screen.getByText('范围：账簿 L1 · 币种 CNY · 单位 万元')).toBeTruthy();
    expect(screen.queryByText(/组织 2 项|期间 2 项/)).toBeNull();
    const rows = within(bridge).getAllByRole('row').map((rowElement) => rowElement.textContent ?? '');
    expect(rows[1]).toContain('华东');
    expect(rows[1]).toContain('2026 年 9 月');
    expect(rows[2]).toContain('华南');
    expect(rows[2]).toContain('2026 年 10 月');
  });

  it('shows explicit units for very large finance variance ratios', async () => {
    const bridgeResult = { method: 'revenue_minus_cost_minus_expense', comparison: { actual_scenario: 'actual', baseline_scenario: 'budget' }, columns: [
        { name: 'period', type: 'VARCHAR' }, { name: 'metric', type: 'VARCHAR' }, { name: 'actual', type: 'DECIMAL' },
        { name: 'baseline', type: 'DECIMAL' }, { name: 'contribution', type: 'DECIMAL' }, { name: 'ratio', type: 'DECIMAL' },
      ], rows: [{ period: '2026-09', metric: 'profit', actual: '1000000', baseline: '1', contribution: '999999', ratio: '1000000.1234567890123456789' }],
      row_count: 1, truncated: false } as AnalysisRun['result'] & { method: string; comparison: { actual_scenario: string; baseline_scenario: string } };
    const bridgeRun: AnalysisRun = { ...run, engine: 'finance', result: bridgeResult };
    mountBridge({ analysisState: async () => success({ ...initial, runs: [bridgeRun] }),
      financeCall: async () => success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['variance'] }) });
    render(<Analysis {...props} embedded section="results" />);
    const bridge = await screen.findByRole('region', { name: '预算差异桥' });
    expect(within(bridge).getByRole('cell', { name: '1000000.1234567890123456789 倍' })).toBeTruthy();
  });

  it('uses comparison-aware finance bridge copy for non-budget scenarios', async () => {
    const bridgeResult = { method: 'revenue_minus_cost_minus_expense', comparison: { actual_scenario: 'actual_2026', baseline_scenario: 'actual_2025' }, columns: [
        { name: 'period', type: 'VARCHAR' }, { name: 'metric', type: 'VARCHAR' }, { name: 'actual', type: 'DECIMAL' },
        { name: 'baseline', type: 'DECIMAL' }, { name: 'contribution', type: 'DECIMAL' }, { name: 'ratio', type: 'DECIMAL' },
      ], rows: [{ period: '2026-09', metric: 'profit', actual: '120', baseline: '100', contribution: '20', ratio: '0.2' }],
      row_count: 1, truncated: false } as AnalysisRun['result'] & { method: string; comparison: { actual_scenario: string; baseline_scenario: string } };
    const bridgeRun: AnalysisRun = { ...run, engine: 'finance', result: bridgeResult };
    mountBridge({ analysisState: async () => success({ ...initial, runs: [bridgeRun] }),
      financeCall: async () => success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['variance'] }) });
    render(<Analysis {...props} embedded section="results" />);
    expect(await screen.findByRole('region', { name: '对照损益差异桥' })).toBeTruthy();
    expect(screen.queryByRole('region', { name: '预算差异桥' })).toBeNull();
    const bridge = screen.getByRole('region', { name: '对照损益差异桥' });
    expect(within(bridge).getByRole('columnheader', { name: 'actual_2026' })).toBeTruthy();
    expect(within(bridge).getByRole('columnheader', { name: '对照（actual_2025）' })).toBeTruthy();
  });

  it('passes edited materiality to preparation, recheck, and finance draft save', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_scope: { actual: { currency: 'CNY', unit: '元' } } };
    const financeDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id], materiality: {
      absolute: '5000', relative: { threshold: '0.2', denominator: 'actual_abs', negative_policy: 'signed' },
    } };
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'prepare-explanation') return success({ facts: [{ id: 'fact-profit', run_id: financeRun.id, row: 0, column: 'profit', label: '利润', display_value: '10000' }] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [], coverage: { required: 1, cited: 1 } });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      if (command === 'save-explanation-draft') return success({ ...financeDraft, ...spec, id: '9'.repeat(32) });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [financeDraft] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    expect(await screen.findByText(/检查通过/)).toBeTruthy();
    openTab(/^编辑$/);

    fireEvent.change(screen.getByLabelText('重要性绝对金额'), { target: { value: '12000.50' } });
    expect(screen.getByText(/按运行结果原币原单位判断：CNY\/元/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('相对重要性阈值'), { target: { value: '0.1' } });
    chooseSearchable('相对分母', /按较大金额/);
    chooseSearchable('负数比较规则', /按绝对值比较/);
    expect(screen.getByRole('button', { name: '相对分母' }).textContent).toBe('按较大金额');
    expect(screen.getByRole('button', { name: '负数比较规则' }).textContent).toBe('按绝对值比较');

    expect(screen.getByText(/待重检/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '重检当前正文' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'prepare-explanation', expect.objectContaining({
      materiality: { absolute: '12000.50', relative: { threshold: '0.1', denominator: 'max_abs', negative_policy: 'absolute' } },
    })));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'validate-explanation', expect.objectContaining({
      materiality: { absolute: '12000.50', relative: { threshold: '0.1', denominator: 'max_abs', negative_policy: 'absolute' } },
    })));
    fireEvent.click(screen.getByRole('button', { name: '保存文稿新版' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'save-explanation-draft', expect.objectContaining({
      materiality: { absolute: '12000.50', relative: { threshold: '0.1', denominator: 'max_abs', negative_policy: 'absolute' } },
    })));
  });

  it('keeps unsaved materiality edits when switching away from the draft tab', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_scope: { actual: { currency: 'CNY', unit: '元' }, budget: { currency: 'JPY', unit: '千元' } } };
    const financeDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id], materiality: { absolute: '5000' } };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [financeDraft] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    expect(await screen.findByText(/检查通过/)).toBeTruthy();
    openTab(/^编辑$/);
    fireEvent.change(screen.getByLabelText('重要性绝对金额'), { target: { value: '12345' } });
    openTab(/财务分析/);
    openTab(/文稿/);

    expect((await screen.findByLabelText('重要性绝对金额') as HTMLInputElement).value).toBe('12,345');
    expect(screen.getByText(/CNY\/元；JPY\/千元/)).toBeTruthy();
    expect(screen.getByText(/待重检/)).toBeTruthy();
  });

  it('saves manager edits on finance drafts through the finance draft command', async () => {
    const financeRun = { ...run, engine: 'finance' };
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => command === 'list-finance-context'
      ? success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['drafts'] })
      : success({ ...draft, ...spec, id: '4'.repeat(32), review_status: spec?.review_status ?? 'unreviewed' }));
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [{ ...draft, run_ids: [financeRun.id] }] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />); await screen.findByText('文稿');
    openTab(/^编辑$/);
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '经理调整后的判断。' } });
    fireEvent.click(screen.getByRole('button', { name: '保存文稿新版' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'save-explanation-draft', expect.objectContaining({
      parent_id: draft.id, body: '经理调整后的判断。', run_ids: [financeRun.id], review_status: 'unreviewed',
    })));
  });

  it.each([true, false])('loads completion recovery into an editable, recheckable copy (existing draft: %s)', async (hasDraft) => {
    const financeRun = { ...run, id: 'r-recovered', engine: 'finance', result: { ...run.result!, rows: [{ profit: '88' }] } };
    const oldClaims = [{ basis: 'calculation', run_id: run.id, row: 0, column: 'profit', value: '900719925474099.99' }];
    const recoveryClaims = [{ basis: 'calculation', run_id: financeRun.id, row: 0, column: 'profit', value: '88' }];
    const recovery = {
      operation_id: 'op-1',
      status: 'repair_available',
      revision: 2,
      title: '恢复的经营说明',
      body: '恢复正文 {{fact:fact-recovered}}。',
      limitations: ['等待销售确认'],
      run_ids: [financeRun.id],
      fact_ids: ['fact-recovered'],
      claims: [{ ...recoveryClaims[0], value: '99' }],
      materiality: { absolute: '9000' },
      requirements_id: 'req-recovered',
      parent_id: null,
      validation_error: { code: 'claim_value_mismatch', message: 'claim value differs', details: [{ run_id: financeRun.id, row: 0, column: 'profit', expected: '99', actual: '88' }] },
      updated_at: '2026-09-06T10:00:00Z',
    };
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'finance-completion-recoveries') return success({ recoveries: [
        recovery,
        { operation_id: 'op-empty', status: 'failed', body: '' },
        { operation_id: 'op-running', status: 'running', body: '仍在运行' },
      ] });
      if (command === 'prepare-explanation') return success({ facts: [{ id: 'fact-recovered', run_id: financeRun.id, row: 0, column: 'profit', label: '恢复利润', display_value: '88' }] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      if (command === 'finance-completion-recover') return success({ ...draft, ...(spec?.draft as Record<string, unknown>), id: '9'.repeat(32) });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [run, financeRun], drafts: hasDraft ? [{ ...draft, fact_ids: ['fact-old'], claims: oldClaims, run_ids: [run.id] }] : [] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    await screen.findByText('可恢复的未保存文稿 · 1 条');
    expect(screen.getByText(/可修复/)).toBeTruthy();
    expect(screen.getByText(/填报 99，结果 88/)).toBeTruthy();
    fireEvent.click(screen.getByText('可恢复的未保存文稿 · 1 条'));
    fireEvent.click(screen.getByRole('button', { name: '载入可编辑副本' }));
    expect((await screen.findByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe('恢复正文 {{fact:fact-recovered}}。');
    expect(screen.getByText(/已载入未保存恢复稿/)).toBeTruthy();
    expect(screen.getByText(/待重检/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '采用引用 1 的结果值' }));
    fireEvent.change(screen.getByLabelText('重要性绝对金额'), { target: { value: '12000' } });
    fireEvent.click(screen.getByRole('button', { name: '重检当前正文' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'prepare-explanation', expect.objectContaining({
      run_ids: [financeRun.id],
      materiality: { absolute: '12000' },
    })));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'validate-explanation', expect.objectContaining({
      body: '恢复正文 {{fact:fact-recovered}}。',
      run_ids: [financeRun.id],
      fact_ids: ['fact-recovered'],
      claims: recoveryClaims,
      materiality: { absolute: '12000' },
    })));
    fireEvent.click(screen.getByRole('button', { name: '保存文稿新版' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'finance-completion-recover', expect.objectContaining({
      operation_id: 'op-1', revision: 2, draft: expect.objectContaining({
      title: '恢复的经营说明',
      body: '恢复正文 {{fact:fact-recovered}}。',
      run_ids: [financeRun.id],
      fact_ids: ['fact-recovered'],
      claims: recoveryClaims,
      materiality: { absolute: '12000' },
      requirements_id: 'req-recovered',
      review_status: 'unreviewed',
    }) })));
    const recoverySave = financeCall.mock.calls.find(([, command]) => command === 'finance-completion-recover')?.[2]?.draft as Record<string, unknown>;
    expect(recoverySave).not.toHaveProperty('parent_id');
    expect(recoverySave.fact_ids).not.toContain('fact-old');
    expect(recoverySave.claims).not.toEqual(oldClaims);
  });

  it('does not overwrite current unsaved draft input with completion recoveries', async () => {
    const financeRun = { ...run, engine: 'finance' };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'finance-completion-recoveries') return success({ recoveries: [{ operation_id: 'op-1', status: 'awaiting_input', title: '恢复稿', body: '恢复正文' }] });
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [{ ...draft, run_ids: [financeRun.id] }] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    await screen.findByText('可恢复的未保存文稿 · 1 条');
    openTab(/^编辑$/);
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '当前经理正在编辑。' } });
    fireEvent.click(screen.getByText('可恢复的未保存文稿 · 1 条'));
    expect((screen.getByRole('button', { name: '载入可编辑副本' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe('当前经理正在编辑。');
  });

  it('keeps restored local draft edits stale instead of validating the saved old body on remount', async () => {
    const financeRun = { ...run, engine: 'finance' };
    sessionStorage.setItem(`foundry.analysis.working-copy.v1:${task.id}:draft:${draft.id}`, JSON.stringify({
      title: draft.title,
      body: '本地恢复的未保存正文。',
      limitations: draft.limitations.join('\n'),
      review: draft.review_status,
      materiality: { absolute: '0', denominator: 'baseline_abs', negativePolicy: 'absolute', relative: '' },
    }));
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'finance-completion-recoveries') return success({ recoveries: [] });
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [{ ...draft, run_ids: [financeRun.id] }] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    expect((await screen.findByLabelText('文稿正文') as HTMLTextAreaElement).value).toBe('本地恢复的未保存正文。');
    expect(screen.getByText(/待重检/)).toBeTruthy();
    expect(screen.queryByText(/检查通过/)).toBeNull();
    expect(financeCall.mock.calls.some(([, command]) => command === 'validate-explanation')).toBe(false);
  });

  it('auto-checks finance drafts, marks edits stale, rechecks current body, and still saves quality warnings', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: 'ctx-a',
      finance_scope: { actual: { ledger: '总账', organization: '华东', period: '2026-09', currency: 'CNY', unit: '元' } } };
    const checkedDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id], quality: { status: 'passed', issues: [] } };
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'prepare-explanation') return success({ facts: [{ id: 'fact-profit', run_id: financeRun.id, row: 0, column: 'profit', label: '经营利润', display_value: '900719925474099.99', unit: '元', scope: { organization: '华东', period: '2026-09' } }], required_fact_ids: ['fact-profit'], business_contexts: [] });
      if (command === 'validate-explanation' && spec?.draft_id && !spec?.body) return success({ status: 'pass', issues: [], coverage: { required: 1, cited: 1 },
        checks: { numbers: { status: 'pass' }, coverage: { status: 'pass' }, provenance: { status: 'not_assessed' } } });
      if (command === 'validate-explanation') return success({ status: 'issues', issues: [{ severity: 'error', code: 'number_mismatch', message: '正文数字与引用事实不一致' }], coverage: { required: 1, cited: 0 } });
      if (command === 'drilldown-fact') return success({ run_id: financeRun.id, row: 0, rows: [
        { source: { dataset_id: source.id, row_index: 1 }, source_hash: source.source_hash, data: { customer: 'A客户', profit: '900719925474099.99' }, voucher_detail_available: true },
      ], total: 2, offset: 0, has_more: false, message: '已定位到利润来源行' });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      if (command === 'save-explanation-draft') return success({ ...checkedDraft, ...spec, id: '7'.repeat(32) });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [checkedDraft] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    expect(await screen.findByText(/检查通过/)).toBeTruthy();
    expect(screen.getByText('数字与口径')).toBeTruthy();
    expect(screen.getByText('来源追溯')).toBeTruthy();
    expect(screen.getByText('尚未核对')).toBeTruthy();
    fireEvent.click(screen.getByText('可引用事实 · 1 条'));
    expect(screen.getByText(/经营利润 · 900719925474099.99 · 元/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '下钻此事实来源' }));
    expect(await screen.findByText(/已定位到利润来源行 · 2 行/)).toBeTruthy();
    expect(await screen.findByRole('region', { name: '事实来源行' })).toBeTruthy();
    expect(screen.getByRole('cell', { name: 'A客户' })).toBeTruthy();
    openTab(/^编辑$/);
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '利润为 1 元，需要复核。' } });
    expect(screen.getByText(/待重检/)).toBeTruthy();
    expect(screen.queryByText(/检查通过/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '重检当前正文' }));
    expect(await screen.findByText(/正文数字与引用事实不一致/, { selector: 'summary' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '保存文稿新版' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'save-explanation-draft', expect.objectContaining({
      body: '利润为 1 元，需要复核。', review_status: 'unreviewed',
    })));
    const saveCall = financeCall.mock.calls.find(([, command]) => command === 'save-explanation-draft');
    expect(saveCall?.[2]).not.toHaveProperty('fact_ids');
  });

  it('keeps draft requirements collapsed until the manager expands them', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: 'ctx-a' };
    const currentRequirements = {
      id: 'req-current',
      question: '解释收入和利润缺口',
      scope: { organization: '华宸物业', period: '2026-08', currency: 'CNY', unit: '万元' },
      bindings: {},
      items: [{ id: 'req_1', metric: 'profit', label: '利润', dimensions: {}, requires_drilldown: false }],
    };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'analysis-requirements-list') return success({ requirements: [currentRequirements], current: currentRequirements });
      if (command === 'finance-completion-recoveries') return success({ recoveries: [] });
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [{ ...draft, run_ids: [financeRun.id], requirements_id: 'req-current' }] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    const summary = await screen.findByText('本次分析要求', { selector: 'summary' });
    const details = summary.closest('details') as HTMLDetailsElement;
    expect(details.open).toBe(false);
    fireEvent.click(summary);
    expect(details.open).toBe(true);
    expect(await screen.findByLabelText('用户问题')).toBeTruthy();
    expect((screen.getByLabelText('用户问题') as HTMLTextAreaElement).value).toBe('解释收入和利润缺口');
  });

  it('names only the open checks in one line and keeps all seven statuses folded below', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance' };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'finance-completion-recoveries') return success({ recoveries: [] });
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'needs_attention', issues: [],
        checks: { numbers: { status: 'pass' }, coverage: { status: 'needs_attention' }, provenance: { status: 'pass' } },
        status_dimensions: { execution: { status: 'pass' }, numeric_citation: { status: 'pass' }, source_validation: { status: 'not_configured' }, professional_review: { status: 'unreviewed' } },
      });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [{ ...draft, run_ids: [financeRun.id] }] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    const summary = await screen.findByLabelText('待处理核对');
    expect(summary.textContent).toBe('待处理：问题覆盖仍有缺口 · 尚未独立核验 · 待专业复核');
    const checks = screen.getByLabelText('分项核对状态');
    const dimensions = screen.getByLabelText('四项独立核验状态');
    expect(checks.closest('details')).toBe(dimensions.closest('details'));
    expect(checks.closest('details')?.open).toBe(false);
    expect(within(checks).getByText('仍有缺口')).toBeTruthy();
    expect(within(dimensions).getByText('待专业复核')).toBeTruthy();
    expect(screen.getAllByLabelText('四项独立核验状态')).toHaveLength(1);
  });

  it('names the four verification states one by one when nothing is open, with the caveat on screen', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance' };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'finance-completion-recoveries') return success({ recoveries: [] });
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [],
        checks: { numbers: { status: 'pass' }, coverage: { status: 'pass_with_accepted_estimates' }, provenance: { status: 'pass' } },
        status_dimensions: { execution: { status: 'pass' }, numeric_citation: { status: 'pass' }, source_validation: { status: 'pass' }, professional_review: { status: 'reviewed' } } });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [{ ...draft, run_ids: [financeRun.id] }] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    const summary = await screen.findByLabelText('待处理核对');
    expect(summary.textContent).toBe('计算成功 · 引用值一致 · 源数据核验通过 · 已专业复核');
    expect(screen.queryByText(/均已通过/)).toBeNull();
    const caveat = screen.getByText('计算成功和引用值一致分别记录；源数据核验只覆盖已声明的核验区域。专业判断仍需复核。');
    expect(caveat.closest('details')).toBeNull();
    expect(screen.getByText('问题覆盖已核对，其中含经理已接受的估算。')).toBeTruthy();
    expect(within(screen.getByLabelText('分项核对状态')).getByText('已核对（含已接受的估算）')).toBeTruthy();
  });

  it('puts every pre-publication check after the text in one section, with the check state in the toolbar', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance' };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'finance-completion-recoveries') return success({ recoveries: [] });
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [],
        checks: { numbers: { status: 'pass' }, coverage: { status: 'pass' }, provenance: { status: 'pass' } } });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [{ ...draft, run_ids: [financeRun.id] }] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    const checks = await screen.findByRole('region', { name: '发布前检查' });
    expect(await within(checks).findByRole('region', { name: '文稿质量检查' })).toBeTruthy();
    const materiality = within(checks).getByText(/^重要性阈值/);
    expect(materiality.textContent).toBe('重要性阈值 · 绝对 0');
    expect(materiality.closest('details')?.open).toBe(false);
    expect(within(checks).getByText(/^引用的计算与依据/)).toBeTruthy();
    const document = screen.getByRole('region', { name: '财务文稿工作区' });
    expect(document.compareDocumentPosition(checks) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(await within(document).findByText(/检查：通过/)).toBeTruthy();
  });

  it('shows paragraph advice separately from passed financial checks and clears it after edits', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance' };
    const first = '收入同比增长主要来自华东区域的新项目；成本控制良好。';
    const second = '利润率提升来自费用率下降；华南区域仍需关注回款。';
    const body = ['账套：华宸物业；组织：华东区域', '', '## 一、结论', '', first, '', second].join('\n');
    const position = (text: string) => Array.from(body.slice(0, body.indexOf(text))).length;
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'finance-completion-recoveries') return success({ recoveries: [] });
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [],
        checks: { numbers: { status: 'pass' }, coverage: { status: 'pass' }, provenance: { status: 'pass' } },
        readability: { status: 'suggestions', issues: [
          { code: 'dense_paragraph', message: '这一段包含多个主题，建议分段。', position: position(first) },
          { code: 'dense_paragraph', message: '这一段包含多个主题，建议分段。', position: position(second) },
        ] },
      });
      return success({});
    });
    const scrollIntoView = vi.spyOn(HTMLElement.prototype, 'scrollIntoView');
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [{ ...draft, body, run_ids: [financeRun.id] }] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    const advice = await screen.findByRole('region', { name: '正文阅读建议' });
    expect(within(advice).getAllByText(/这一段包含多个主题，建议分段。/)).toHaveLength(1);
    expect(within(advice).getByText(/· 2 段/)).toBeTruthy();
    expect(within(advice).getByText(/^「一、结论」第 1 段 · 收入同比增长/)).toBeTruthy();
    expect(within(advice).getByText(/^「一、结论」第 2 段 · 利润率提升/)).toBeTruthy();
    expect(screen.getByText('当前文稿数字、单位和引用未发现问题。')).toBeTruthy();
    expect(within(screen.getByLabelText('分项核对状态')).getAllByText('已核对')).toHaveLength(3);
    fireEvent.click(screen.getByRole('tab', { name: '打印预览' }));
    fireEvent.click(within(advice).getByRole('button', { name: /^定位到「一、结论」第 2 段/ }));
    expect(screen.getByRole('tab', { name: '阅读' }).getAttribute('aria-selected')).toBe('true');
    const reading = screen.getByRole('article', { name: '文稿阅读' });
    await waitFor(() => expect(reading.querySelector('p[data-located="true"]')?.textContent).toBe(second));
    expect(scrollIntoView).toHaveBeenCalledWith({ block: 'center' });
    scrollIntoView.mockRestore();
    openTab(/^编辑$/);
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '修改后的短结论。' } });
    expect(screen.queryByRole('region', { name: '正文阅读建议' })).toBeNull();
  });

  it('archives the current version from the document toolbar', async () => {
    const analysisDraft = vi.fn(async () => success({ ...draft, id: '3'.repeat(32), publication_status: 'archived' }));
    mountBridge({ analysisState: async () => success({ ...initial, drafts: [{ ...draft, publication_status: 'draft' }] }), analysisDraft });
    render(<Analysis {...props} embedded section="drafts" />);
    const toolbar = await screen.findByRole('group', { name: '文稿工具栏' });
    fireEvent.click(within(toolbar).getByRole('button', { name: '归档此版' }));
    await waitFor(() => expect(analysisDraft).toHaveBeenCalledWith(task.id, expect.objectContaining({ publication_status: 'archived' })));
    const prepublish = screen.getByRole('region', { name: '发布前检查' });
    expect(within(prepublish).queryByRole('button', { name: /归档/ })).toBeNull();
  });

  it('groups duplicate quality issues while leaving every source detail expandable', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance' };
    const duplicateIssues = Array.from({ length: 120 }, (_, index) => ({
      severity: 'error',
      code: 'unknown_fact',
      origin: 'claim_binding',
      message: '引用已失效',
      excerpt: `正文片段 ${index + 1}`,
    }));
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'finance-completion-recoveries') return success({ recoveries: [] });
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'issues', issues: duplicateIssues, coverage: { required: 120, cited: 0 } });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [{ ...draft, run_ids: [financeRun.id] }] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    expect(await screen.findByText(/需要复核/)).toBeTruthy();
    const issueSummary = screen.getByText(/引用已不属于当前计算结果 · 120 条原始问题/, { selector: 'summary' });
    expect(issueSummary.textContent).toContain('引用已不属于当前计算结果');
    const grouped = issueSummary.closest('details') as HTMLDetailsElement;
    expect(grouped.open).toBe(false);
    fireEvent.click(issueSummary);
    expect(grouped.open).toBe(true);
    expect(await screen.findByText('对应片段：正文片段 1')).toBeTruthy();
    expect(screen.getByText('对应片段：正文片段 120')).toBeTruthy();
    const firstRawSummary = screen.getByText('原始问题 1', { selector: 'summary' });
    const firstRaw = firstRawSummary.closest('details') as HTMLDetailsElement;
    fireEvent.click(firstRawSummary);
    expect(firstRaw.open).toBe(true);
    expect(within(firstRaw).getByText(/"message": "引用已失效"/)).toBeTruthy();
    expect(screen.queryByText(/当前文稿数字、单位和引用未发现问题/)).toBeNull();
  });

  it('saves only explicitly cited finance facts and does not promote prepared facts automatically', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance' };
    const financeDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id], body: '利润引用 {{fact:fact-body}}。', fact_ids: ['fact-draft'] };
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'prepare-explanation') return success({ facts: [
        { id: 'fact-body', run_id: financeRun.id, row: 0, column: 'profit', label: '正文事实', display_value: '90' },
        { id: 'fact-optional', run_id: financeRun.id, row: 1, column: 'profit', label: '可选事实', display_value: '80' },
      ] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      if (command === 'save-explanation-draft') return success({ ...financeDraft, ...spec, id: '8'.repeat(32) });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [financeDraft] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    await screen.findByText(/检查通过/);
    openTab(/^编辑$/);
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '利润引用 {{fact:fact-body}}，并沿用经理口径。' } });
    fireEvent.click(screen.getByRole('button', { name: '保存文稿新版' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'save-explanation-draft', expect.objectContaining({
      fact_ids: ['fact-draft', 'fact-body'],
    })));
    const saveCall = financeCall.mock.calls.find(([, command]) => command === 'save-explanation-draft');
    expect(saveCall?.[2]).not.toEqual(expect.objectContaining({ fact_ids: expect.arrayContaining(['fact-optional']) }));
  });

  it.each(['finance', 'structured_aggregate'])('distinguishes generated appendix issues and keeps save available for %s', async (engine) => {
    const financeRun: AnalysisRun = { ...run, engine };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'needs_attention', issues: [
        { code: 'uncited_number', severity: 'error', origin: 'generated_appendix', excerpt: '自动附表金额' },
        { code: 'unknown_fact', severity: 'error', origin: 'claim_binding' },
      ] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    expect(await screen.findByText(/自动附表中的数字与计算依据尚未对应/)).toBeTruthy();
    expect(screen.getByText(/对应片段：自动附表金额/)).toBeTruthy();
    expect(screen.getByText(/引用绑定 · 需修正/)).toBeTruthy();
    openTab(/^编辑$/);
    fireEvent.change(screen.getByRole('textbox', { name: '文稿正文' }), { target: { value: '利润有所改善，业务原因待进一步确认。' } });
    expect((screen.getByRole('button', { name: '保存文稿新版' }) as HTMLButtonElement).disabled).toBe(false);
  });

  it('clears saved quality details while automatic validation is pending, then shows the real validation result', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance' };
    const checkedDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id], quality: { status: 'pass', issues: [],
      checks: { numbers: { status: 'pass' }, coverage: { status: 'pass' }, provenance: { status: 'pass' } } } };
    let resolveCheck!: (value: Answer<Record<string, unknown>>) => void;
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'finance-completion-recoveries') return success({ recoveries: [] });
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return new Promise<Answer<Record<string, unknown>>>((resolve) => { resolveCheck = resolve; });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [checkedDraft] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    await screen.findByText(/检查中/);
    expect(screen.queryByText('数字与口径')).toBeNull();
    expect(screen.queryAllByText('已核对')).toHaveLength(0);

    await act(async () => resolveCheck(success({ status: 'pass', issues: [], checks: { numbers: { status: 'pass' }, coverage: { status: 'pass' }, provenance: { status: 'pass' } } })));
    expect(await screen.findByText(/检查通过/)).toBeTruthy();
    expect(screen.getByText('数字与口径')).toBeTruthy();
    expect(screen.getAllByText('已核对')).toHaveLength(3);
  });

  it('clears existing quality details during manual recheck and does not restore them after failure', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance' };
    const checkedDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id], quality: { status: 'pass', issues: [],
      checks: { numbers: { status: 'pass' }, coverage: { status: 'pass' }, provenance: { status: 'pass' } } } };
    let resolveCheck!: (value: Answer<Record<string, unknown>>) => void;
    let validationCalls = 0;
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'finance-completion-recoveries') return success({ recoveries: [] });
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') {
        validationCalls += 1;
        if (validationCalls === 1) return success({ status: 'pass', issues: [], checks: { numbers: { status: 'pass' }, coverage: { status: 'pass' }, provenance: { status: 'pass' } } });
        return new Promise<Answer<Record<string, unknown>>>((resolve) => { resolveCheck = resolve; });
      }
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [checkedDraft] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    expect(await screen.findByText(/检查通过/)).toBeTruthy();
    expect(screen.getByText('数字与口径')).toBeTruthy();
    expect(screen.getAllByText('已核对')).toHaveLength(3);

    fireEvent.click(screen.getByRole('button', { name: '重检当前正文' }));
    await screen.findByText(/检查中/);
    expect(screen.queryByText('数字与口径')).toBeNull();
    expect(screen.queryAllByText('已核对')).toHaveLength(0);
    await act(async () => resolveCheck({ ok: false, refused: true, message: '校验服务暂不可用' }));
    expect(await screen.findByText(/暂不可检查/)).toBeTruthy();
    expect(screen.queryByText('数字与口径')).toBeNull();
    expect(screen.queryAllByText('已核对')).toHaveLength(0);
  });

  it('invalidates an in-flight quality check when the draft body changes', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance' };
    let resolveCheck!: (value: Answer<Record<string, unknown>>) => void;
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return new Promise<Answer<Record<string, unknown>>>((resolve) => { resolveCheck = resolve; });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [{ ...draft, run_ids: [financeRun.id] }] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    await screen.findByText(/检查中/);
    openTab(/^编辑$/);
    fireEvent.change(screen.getByLabelText('文稿正文'), { target: { value: '检查未完成时修改正文。' } });
    expect(screen.getByText(/待重检/)).toBeTruthy();
    await act(async () => resolveCheck(success({ status: 'pass', issues: [] })));
    expect(screen.queryByText(/检查通过/)).toBeNull();
    expect(screen.getByText(/待重检/)).toBeTruthy();
  });

  it('does not show a green quality state for non-pass statuses without issues', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance' };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'needs_attention', issues: [], coverage: { required: 1, cited: 1 } });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [{ ...draft, run_ids: [financeRun.id] }] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    expect(await screen.findByText(/需要复核/)).toBeTruthy();
    expect(screen.queryByText(/检查通过/)).toBeNull();
  });

  it('ignores stale draft quality responses after switching draft versions', async () => {
    const second = { ...draft, id: '7'.repeat(32), title: '第二版', body: '第二版正文。' };
    let resolveFirst!: (value: Answer<Record<string, unknown>>) => void;
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation' && spec?.draft_id === draft.id) return new Promise<Answer<Record<string, unknown>>>((resolve) => { resolveFirst = resolve; });
      if (command === 'validate-explanation') return success({ status: 'issues', issues: [{ severity: 'warning', message: '第二版需要补引用' }] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, drafts: [draft, second] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    await screen.findByText('第二版');
    chooseSearchable('文稿版本', /经营简报/);
    await screen.findByText('经营简报');
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'validate-explanation', expect.objectContaining({ draft_id: draft.id, materiality: { absolute: '0' } })));
    chooseSearchable('文稿版本', /第二版/);
    await screen.findByText(/第二版需要补引用/, { selector: 'summary' });
    await act(async () => resolveFirst(success({ status: 'pass', issues: [] })));
    expect(screen.queryByText(/检查通过/)).toBeNull();
    expect(screen.getByText(/第二版需要补引用/, { selector: 'summary' })).toBeTruthy();
  });

  it('saves finance background with editable scope and lists applicability', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: 'ctx-a', bindings: { actual: source.id },
      finance_scope: { actual: { ledger: '总账', organization: '华东', period: '2026-09', currency: 'CNY', unit: '元' } } };
    const financeDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id] };
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [{ id: 'bg-old', label: '季节性', text: '春节备货提前', basis: 'professional_judgment', scope: spec?.scope, effective_from: '2026-09' }] });
      if (command === 'finance-background-save') return success({ id: 'bg-new', ...spec });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [financeDraft] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    await screen.findByText('财务背景与经理判断');
    fireEvent.click(screen.getByText('财务背景与经理判断'));
    await waitFor(() => expect((screen.getByLabelText('背景组织') as HTMLInputElement).value).toBe('华东'));
    fireEvent.change(screen.getByLabelText('标题'), { target: { value: '销售节奏' } });
    fireEvent.change(screen.getByLabelText('背景正文'), { target: { value: '大客户提前下单，收入确认前置。' } });
    fireEvent.change(screen.getByLabelText('依据类型'), { target: { value: 'source_fact' } });
    chooseSearchable('背景授权资料', /本月实际/);
    fireEvent.change(screen.getByLabelText('背景段落编号'), { target: { value: '1' } });
    fireEvent.change(screen.getByLabelText('适用期间范围开始'), { target: { value: '2026-09' } });
    fireEvent.click(screen.getByRole('button', { name: '保存背景' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'finance-background-save', expect.objectContaining({
      context_id: 'ctx-a', label: '销售节奏', text: '大客户提前下单，收入确认前置。', basis: 'source_fact',
      scope: expect.objectContaining({ ledger: '总账', organization: '华东', period: '2026-09' }), effective_from: '2026-09',
      dataset_id: source.id, paragraph: 1,
    })));
    expect(screen.getByText('已保存财务背景。')).toBeTruthy();
    expect(screen.getByText('销售节奏')).toBeTruthy();
    expect(screen.getByText(/大客户提前下单/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('依据类型'), { target: { value: 'external_reference' } });
    expect(screen.getByLabelText('背景外部来源')).toBeTruthy();
    expect(screen.getByLabelText('背景查询日期')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('标题'), { target: { value: '政策依据' } });
    fireEvent.change(screen.getByLabelText('背景正文'), { target: { value: '税费政策引用外部公开说明。' } });
    fireEvent.change(screen.getByLabelText('背景外部来源'), { target: { value: '财政部公开资料' } });
    fireEvent.change(screen.getByLabelText('背景查询日期'), { target: { value: '2026-09-06' } });
    fireEvent.click(screen.getByRole('button', { name: '保存背景' }));
    await waitFor(() => expect(financeCall.mock.calls.some(([, command, spec]) => command === 'finance-background-save'
      && (spec as Record<string, unknown>)?.basis === 'external_reference')).toBe(true));
    const externalSave = financeCall.mock.calls.find(([, command, spec]) => command === 'finance-background-save'
      && (spec as Record<string, unknown>)?.basis === 'external_reference')?.[2] as Record<string, unknown>;
    expect(externalSave.external_reference).toEqual({ title: '财政部公开资料', retrieved_at: '2026-09-06' });
    expect(externalSave).not.toHaveProperty('source');
    expect(externalSave).not.toHaveProperty('retrieved_at');
    expect(externalSave).not.toHaveProperty('dataset_id');
    fireEvent.click(screen.getByRole('button', { name: '刷新适用背景' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'finance-background-list', expect.objectContaining({ context_id: 'ctx-a' })));
    expect(await screen.findByText('季节性')).toBeTruthy();
    // The scope line appears twice: the folded 适用范围 summary and the applicability list.
    expect(screen.getAllByText(acrossElements(/账簿 总账 · 组织 华东 · 期间 2026 年 9 月/)).length).toBeGreaterThanOrEqual(2);
  });


  it('keeps unknown finance background unit and currency visible and saved', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: 'ctx-unknown', bindings: { actual: source.id },
      finance_scope: { actual: { ledger: '总账', organization: '华东', period: '2026-09', currency: 'USDX', unit: '箱' } } };
    const financeDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id] };
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'prepare-explanation') return success({ facts: [] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      if (command === 'finance-background-save') return success({ id: 'bg-unknown', ...spec });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [financeDraft] }), financeCall });
    render(<Analysis {...props} embedded section="drafts" />);
    await screen.findByText('财务背景与经理判断');
    fireEvent.click(screen.getByText('财务背景与经理判断'));
    await waitFor(() => expect((screen.getByLabelText('背景组织') as HTMLInputElement).value).toBe('华东'));
    fireEvent.click(screen.getByText(/^适用范围 ·/));
    expect(screen.getByRole('button', { name: '背景单位' }).textContent).toContain('箱');
    expect(screen.getByRole('button', { name: '背景币种' }).textContent).toContain('USDX');
    fireEvent.click(screen.getByRole('button', { name: '背景币种' }));
    expect(screen.getByRole('option', { name: /USDX/ })).toBeTruthy();
    expect(screen.getByRole('option', { name: /人民币/ })).toBeTruthy();
    fireEvent.change(screen.getByLabelText('背景正文'), { target: { value: '客户按箱结算，币种来自历史背景引用。' } });
    fireEvent.click(screen.getByRole('button', { name: '保存背景' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'finance-background-save', expect.objectContaining({
      context_id: 'ctx-unknown', text: '客户按箱结算，币种来自历史背景引用。',
      scope: expect.objectContaining({ ledger: '总账', organization: '华东', period: '2026-09', unit: '箱', currency: 'USDX' }),
    })));
  });

  it('confirms a pending management adjustment from the results sidebar without auto-rerunning', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id },
      scopes: { actual: { ledger: '总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } } };
    const pending = { id: 'adj-pending', label: '总部费用调整', include_in_management_pnl: false, amount: '5', profit_impact: '5' };
    const confirmed = { ...pending, id: 'adj-confirmed', parent_id: pending.id, include_in_management_pnl: true };
    let included = false;
    const confirmGate = deferred<Answer<Record<string, unknown>>>();
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'finance-adjustment-list') return success({ adjustments: included ? [confirmed] : [pending] });
      if (command === 'finance-adjustment-confirm') return confirmGate.promise;
      if (command === 'run-metric') return success({ ...run, engine: 'finance', finance_context_id: context.id });
      return success({});
    });
    mountBridge({ analysisState: async () => success(initial), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await screen.findByRole('group', { name: '考核调整' });
    expect(await screen.findByText('总部费用调整 · 待确认')).toBeTruthy();
    expect(screen.getByText(/1 条待确认/).closest('summary')).toBeTruthy();
    expect((screen.getByRole('group', { name: '考核调整' }) as HTMLDetailsElement).open).toBe(false);
    fireEvent.click(await screen.findByRole('button', { name: '确认纳入' }));
    await waitFor(() => expect((screen.getByRole('button', { name: '确认中…' }) as HTMLButtonElement).disabled).toBe(true));
    expect(financeCall.mock.calls.some(([, command]) => command === 'run-metric')).toBe(false);
    included = true;
    await act(async () => confirmGate.resolve(success(confirmed)));
    await waitFor(() => expect(screen.getByText('已确认纳入考核。')).toBeTruthy());
    expect(financeCall).toHaveBeenCalledWith(task.id, 'finance-adjustment-confirm', { id: pending.id });
    expect(financeCall.mock.calls.filter(([, command]) => command === 'run-metric')).toEqual([]);
    expect(screen.queryByRole('button', { name: '确认纳入' })).toBeNull();
    const checkbox = await screen.findByRole('checkbox', { name: '总部费用调整' });
    expect(checkbox.getAttribute('aria-checked')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: '重算' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'run-metric', {
      context_id: context.id, metric: { kind: 'management_pnl' }, adjustment_ids: [confirmed.id],
    }));
    fireEvent.click(checkbox);
    fireEvent.click(screen.getByRole('button', { name: '重算' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'run-metric', {
      context_id: context.id, metric: { kind: 'management_pnl' }, adjustment_ids: [],
    }));
  });

  it('keeps a pending adjustment unincluded when confirm fails', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id },
      scopes: { actual: { ledger: '总账', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } } };
    const pending = { id: 'adj-pending', label: '总部费用调整', include_in_management_pnl: false };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'finance-adjustment-list') return success({ adjustments: [pending] });
      if (command === 'finance-adjustment-confirm') return { ok: false as const, refused: true, message: '当前会话无权确认该调整' };
      return success({});
    });
    mountBridge({ analysisState: async () => success(initial), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await screen.findByRole('button', { name: '确认纳入' });
    fireEvent.click(screen.getByRole('button', { name: '确认纳入' }));
    expect((await screen.findByRole('alert')).textContent).toContain('当前会话无权确认该调整');
    expect((screen.getByRole('button', { name: '确认纳入' }) as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByRole('checkbox', { name: '总部费用调整' })).toBeNull();
    expect(financeCall.mock.calls.some(([, command]) => command === 'run-metric')).toBe(false);
  });

  it('hides a pending parent once a confirmed child exists', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id },
      scopes: { actual: { ledger: '总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } } };
    const pending = { id: 'adj-pending', label: '总部费用调整', include_in_management_pnl: false };
    const confirmed = { ...pending, id: 'adj-confirmed', parent_id: pending.id, include_in_management_pnl: true };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'finance-adjustment-list') return success({ adjustments: [pending, confirmed] });
      return success({});
    });
    mountBridge({ analysisState: async () => success(initial), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await screen.findByRole('group', { name: '考核调整' });
    expect(await screen.findByRole('checkbox', { name: '总部费用调整' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '确认纳入' })).toBeNull();
  });

  it('hides superseded rows from both the pending list and the rerun checklist', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id },
      scopes: { actual: { ledger: '总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } } };
    const replacedPending = { id: 'adj-old-pending', label: '旧的待确认调整', include_in_management_pnl: false, superseded_by: 'adj-a' };
    const confirmedA = { id: 'adj-a', label: '总部费用调整', include_in_management_pnl: true, superseded_by: 'adj-d' };
    const confirmedD = { id: 'adj-d', label: '总部费用调整（修订）', include_in_management_pnl: true, parent_id: 'adj-a' };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'finance-adjustment-list') return success({ adjustments: [replacedPending, confirmedA, confirmedD] });
      if (command === 'run-metric') return success({ ...run, engine: 'finance', finance_context_id: context.id });
      return success({});
    });
    mountBridge({ analysisState: async () => success(initial), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await screen.findByRole('group', { name: '考核调整' });
    expect(await screen.findByRole('checkbox', { name: '总部费用调整（修订）' })).toBeTruthy();
    expect(screen.getAllByRole('checkbox')).toHaveLength(1);
    expect(screen.queryByRole('checkbox', { name: '总部费用调整' })).toBeNull();
    expect(screen.queryByText(/旧的待确认调整/)).toBeNull();
    expect(screen.queryByRole('button', { name: '确认纳入' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '重算' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'run-metric', {
      context_id: context.id, metric: { kind: 'management_pnl' }, adjustment_ids: [confirmedD.id],
    }));
  });

  it('refreshes finance source files through the native bridge and keeps duplicate batches visible', async () => {
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'finance-source-list'
      ? success({ batches: [{ id: '7'.repeat(32), created_at: task.created_at, source_name: '金蝶导出', dataset_id: null, effective_dataset_id: source.id, row_count: 1, publication_status: 'published' }] })
      : success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: [] }));
    const financeSourceRefresh = vi.fn(async () => success({ dataset_id: '8'.repeat(32), effective_dataset_id: '8'.repeat(32) }));
    mountBridge({ analysisState: async () => success(initial), financeCall, financeSourceRefresh });
    render(<Analysis {...props} embedded section="materials" />);
    await openSourceRefreshDetails();
    fireEvent.change(sourceRefreshField('账簿'), { target: { value: '经营总账' } });
    fireEvent.change(sourceRefreshField('组织'), { target: { value: '华东' } });
    fireEvent.change(sourceRefreshField('期间'), { target: { value: '2026-08' } });
    fireEvent.change(sourceRefreshField('截止时间'), { target: { value: '2026-08-31' } });
    fireEvent.click(screen.getByRole('button', { name: /选择文件并刷新/ }));
    await waitFor(() => expect(financeSourceRefresh).toHaveBeenCalledWith(task.id, expect.objectContaining({
      product: 'file', version: 'export', file_identity_policy: 'snapshot_only',
      scope: expect.objectContaining({ ledger_id: '经营总账', organization_id: '华东', period: '2026-08', currency: 'CNY' }),
    })));
    expect(screen.getByText(/已发布新来源快照/)).toBeTruthy();
    fireEvent.click(screen.getByText(/来源刷新批次/));
    expect(screen.getByText(/沿用/)).toBeTruthy();
  });

  it('keeps ERP source refresh behind an on-demand disclosure in the materials empty state', async () => {
    const emptyState: AnalysisState = { ...initial, datasets: [], analyses: [], runs: [], drafts: [] };
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'finance-source-list'
      ? success({ batches: [] })
      : success({ task_id: task.id, datasets: [], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: [] }));
    mountBridge({ analysisState: async () => success(emptyState), financeCall });
    render(<Analysis {...props} embedded section="materials" />);
    expect(await screen.findByRole('heading', { name: '把手头的资料加进来' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '添加资料' })).toBeTruthy();
    expect(screen.getByRole('button', { name: /与助手讨论/ })).toBeTruthy();
    const details = screen.getByText('更新 ERP 来源').closest('details') as HTMLDetailsElement | null;
    expect(details).toBeTruthy();
    expect(details!.open).toBe(false);
    expect(within(details!).getByLabelText('账簿').closest('details')).toBe(details);
  });

  it('inspects, binds, previews and applies an Excel collaboration workbook', async () => {
    const workbook = { ...source, id: '7'.repeat(32), source_name: 'plan.xlsx', name: '预算工作簿', metadata: { source_file: 'source.xlsx' } };
    const refreshedWorkbook = { ...workbook, id: '8'.repeat(32), name: '预算工作簿 · 经理刷新' };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'finance-source-list') return success({ batches: [] });
      if (command === 'workbook-inspect') return success({ sheet_names: ['Sheet1'], tables: ['OutputTable'], named_ranges: [], unsupported_features: [] });
      if (command === 'workbook-bind') return success({ id: 'bind-1' });
      if (command === 'workbook-read') return success({ rows: [{ amount: '10.00' }], diagnostics: [] });
      if (command === 'workbook-preview') return success({ patch_id: 'patch-1', patch: { cells: [{ cell: 'B2', field: 'amount', old_value: '-1000', new_value: '1250000.5', conflict: true }] } });
      if (command === 'workbook-apply') return success({ artifact_path: 'finance/workbook_outputs/files/out.xlsx' });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [source, workbook, refreshedWorkbook] }), financeCall });
    render(<Analysis {...props} embedded section="workbook" />);
    await screen.findByText('写回 Excel');
    fireEvent.click(screen.getByRole('button', { name: /检查结构/ }));
    await screen.findByText(/工作表：Sheet1/);
    fireEvent.change(screen.getByLabelText('表格名称'), { target: { value: 'OutputTable' } });
    fireEvent.change(screen.getByLabelText('用途'), { target: { value: 'output' } });
    fireEvent.click(screen.getByRole('button', { name: '保存绑定' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'workbook-bind', expect.objectContaining({
      source: { kind: 'table', name: 'OutputTable' }, writable: true,
    })));
    chooseSearchable('工作簿资料', /经理刷新/);
    fireEvent.click(screen.getByRole('button', { name: '读取区域' }));
    await screen.findByText('10.00');
    expect(financeCall).toHaveBeenCalledWith(task.id, 'workbook-read', { binding_id: 'bind-1', dataset_id: refreshedWorkbook.id });
    fireEvent.click(screen.getByRole('button', { name: '预览写回' }));
    await screen.findByText('B2');
    const previewTable = screen.getByRole('table', { name: '写回预览' });
    expect(within(previewTable).getByRole('columnheader', { name: '原值' })).toBeTruthy();
    expect(within(previewTable).queryByRole('columnheader', { name: 'old_value' })).toBeNull();
    expect(within(previewTable).getByRole('cell', { name: '是' })).toBeTruthy();
    // Write-back values are what the cells will hold: set as figures, never regrouped or put in parentheses.
    expect(within(previewTable).getByRole('cell', { name: '-1000' }).querySelector('.fnd-figure--negative')).toBeTruthy();
    expect(within(previewTable).getByRole('cell', { name: '1250000.5' })).toBeTruthy();
    expect(financeCall).toHaveBeenCalledWith(task.id, 'workbook-preview', expect.objectContaining({ binding_id: 'bind-1', dataset_id: refreshedWorkbook.id }));
    expect((screen.getByLabelText(/B2 · 原值/) as HTMLSelectElement).value).toBe('keep');
    fireEvent.change(screen.getByLabelText(/B2 · 原值/), { target: { value: 'apply' } });
    fireEvent.click(screen.getByRole('button', { name: '生成工作簿' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'workbook-apply', { patch_id: 'patch-1', resolutions: { B2: 'apply' } }));
  });

  it('says what the Excel panel is doing and locks it until the foundry answers', async () => {
    const workbook = { ...source, id: '7'.repeat(32), source_name: 'plan.xlsx', name: '预算工作簿', metadata: { source_file: 'source.xlsx' } };
    const gate = deferred<Answer<Record<string, unknown>>>();
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'finance-source-list') return success({ batches: [] });
      if (command === 'workbook-inspect') return gate.promise;
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [source, workbook] }), financeCall });
    render(<Analysis {...props} embedded section="workbook" />);
    await screen.findByText('写回 Excel');
    const inspect = screen.getByRole('button', { name: /检查结构/ });
    fireEvent.click(inspect);
    const panel = screen.getByRole('region', { name: '写回 Excel' });
    expect((await within(panel).findByRole('status')).textContent).toBe('正在检查工作簿结构…');
    expect((inspect as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(inspect);
    expect(financeCall.mock.calls.filter(([, command]) => command === 'workbook-inspect')).toHaveLength(1);
    await act(async () => gate.resolve(success({ sheet_names: ['Sheet1'], tables: [], named_ranges: [], unsupported_features: [] })));
    await within(panel).findByText(/工作表：Sheet1/);
    expect(within(panel).queryByText('正在检查工作簿结构…')).toBeNull();
    expect((inspect as HTMLButtonElement).disabled).toBe(false);
  });

  it('ignores stale Excel writeback previews after the target snapshot changes', async () => {
    const workbook = { ...source, id: '7'.repeat(32), source_name: 'plan.xlsx', name: '预算工作簿', metadata: { source_file: 'source.xlsx' } };
    const refreshedWorkbook = { ...workbook, id: '8'.repeat(32), name: '预算工作簿 · 经理刷新' };
    let resolvePreview!: (value: Answer<Record<string, unknown>>) => void;
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'finance-source-list') return success({ batches: [] });
      if (command === 'workbook-preview') {
        return new Promise<Answer<Record<string, unknown>>>((resolve) => { resolvePreview = resolve; });
      }
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [source, workbook, refreshedWorkbook] }), financeCall });
    render(<Analysis {...props} embedded section="workbook" />);
    await screen.findByText('写回 Excel');
    fireEvent.change(screen.getByLabelText('绑定编号'), { target: { value: 'bind-1' } });
    fireEvent.click(screen.getByRole('button', { name: '预览写回' }));
    chooseSearchable('工作簿资料', /经理刷新/);
    await act(async () => resolvePreview(success({ patch_id: 'old-patch', patch: { cells: [
      { cell: 'Z9', field: 'amount', old_value: '1.00', new_value: '2.00', conflict: true },
    ] } })));
    expect(financeCall).toHaveBeenCalledWith(task.id, 'workbook-preview', expect.objectContaining({ binding_id: 'bind-1', dataset_id: workbook.id }));
    expect(screen.queryByText('Z9')).toBeNull();
    expect((screen.getByRole('button', { name: '生成工作簿' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('uses explicit actual and budget scope aliases for budget bridge reruns even when they are stored out of order', async () => {
    const customContext = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { budget: budgetSource.id, actual: source.id },
      scopes: { budget: { ledger: '经营总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'prior-plan' },
        actual: { ledger: '经营总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'current' } } };
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'list-finance-context'
      ? success({ task_id: task.id, datasets: [source, budgetSource], contexts: [customContext], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['variance'] })
      : success({}));
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [source, budgetSource] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    openFinanceSettings();
    await screen.findByText('八月经营口径');
    fireEvent.click(screen.getByRole('button', { name: '按已保存范围计算预算差异' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'explain-variance', expect.objectContaining({
      context_id: customContext.id, actual_scenario: 'current', baseline_scenario: 'prior-plan',
      dimensions: ['organization', 'period'],
    })));
  });

  it('rejects ambiguous budget bridge contexts instead of guessing scenario label order', async () => {
    const customContext = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { current: source.id, plan: budgetSource.id },
      scopes: { current: { ledger: '经营总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'current' },
        plan: { ledger: '经营总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'prior-plan' } } };
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'list-finance-context'
      ? success({ task_id: task.id, datasets: [source, budgetSource], contexts: [customContext], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['variance'] })
      : success({}));
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [source, budgetSource] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    openFinanceSettings();
    await screen.findByText('八月经营口径');
    fireEvent.click(screen.getByRole('button', { name: '按已保存范围计算预算差异' }));
    expect((await screen.findByRole('alert')).textContent).toContain('实际资料和预算资料');
    expect(financeCall).not.toHaveBeenCalledWith(task.id, 'explain-variance', expect.anything());
  });

  it('drops stale source-row drilldown when the selected finance run changes', async () => {
    const firstRun: AnalysisRun = { ...run, id: '5'.repeat(32), engine: 'finance', finance_context_id: 'ctx-a',
      result: { columns: [{ name: 'management_account', type: 'VARCHAR' }], rows: [{ management_account: 'revenue', source_rows: [{ dataset_id: source.id, row_index: 1 }] }], row_count: 1, truncated: false } };
    const secondRun: AnalysisRun = { ...firstRun, id: '6'.repeat(32), created_at: '2026-09-06T00:00:00Z',
      result: { columns: [{ name: 'management_account', type: 'VARCHAR' }], rows: [{ management_account: 'cost', source_rows: [{ dataset_id: source.id, row_index: 2 }] }], row_count: 1, truncated: false } };
    let backend: AnalysisState = { ...initial, runs: [firstRun] };
    let resolveDrilldown!: (value: Answer<Record<string, unknown>>) => void;
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['drilldown'] });
      if (command === 'drilldown-fact') return new Promise<Answer<Record<string, unknown>>>((resolve) => { resolveDrilldown = resolve; });
      return success({});
    });
    mountBridge({ analysisState: vi.fn(async () => success(backend)), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await screen.findByText('第 1 行 · revenue');
    await waitFor(() => expect(Array.from((screen.getByLabelText('结果行来源') as HTMLSelectElement).options).map((option) => option.value)).toContain('0'));
    fireEvent.change(screen.getByLabelText('结果行来源'), { target: { value: '0' } });
    await waitFor(() => expect((screen.getByLabelText('结果行来源') as HTMLSelectElement).value).toBe('0'));
    fireEvent.click(screen.getByRole('button', { name: '查看来源行' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'drilldown-fact', { run_id: firstRun.id, row: 0, offset: 0, limit: 100 }));
    backend = { ...initial, runs: [firstRun, secondRun] };
    fireEvent.click(screen.getByRole('button', { name: '刷新' }));
    await screen.findByText('第 1 行 · cost');
    await act(async () => resolveDrilldown(success({ run_id: firstRun.id, row: 0, rows: [], total: 1, offset: 0, has_more: false, message: '旧运行来源' })));
    expect(screen.queryByText(/旧运行来源/)).toBeNull();
    expect((screen.getByLabelText('结果行来源') as HTMLSelectElement).value).toBe('');
  });

  it('describes a finance-engine analysis as the finance engine and names its source columns in Chinese', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: '4'.repeat(32), result: {
      columns: [{ name: 'ledger', type: 'VARCHAR' }, { name: 'organization', type: 'VARCHAR' }, { name: 'metric', type: 'VARCHAR' },
        { name: 'actual', type: 'DECIMAL' }, { name: 'baseline', type: 'DECIMAL' }, { name: 'amount_change', type: 'DECIMAL' },
        { name: 'contribution', type: 'DECIMAL' }, { name: 'ratio', type: 'DECIMAL' }, { name: 'ratio_status', type: 'VARCHAR' }],
      rows: [{ ledger: '经营总账', organization: '华东', metric: 'revenue', actual: '120.00', baseline: '100.00', amount_change: '20.00',
        contribution: '20.00', ratio: '0.2', ratio_status: 'ok', source_rows: [{ dataset_id: source.id, row_index: 1 }] }],
      row_count: 1, truncated: false } };
    const financeAnalysis: AnalysisRevision = { ...analysis, engine: 'finance', sql: null, operation: 'variance',
      finance_spec: { context_id: '4'.repeat(32), actual_scenario: 'actual', baseline_scenario: 'budget' } };
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'list-finance-context'
      ? success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['drilldown'] })
      : success({}));
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [financeAnalysis], runs: [financeRun] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    openFinanceSettings();
    await screen.findByText(/财务引擎/);
    // Scenario results and accounts with no lines carry no source rows, so the note never promises every row.
    expect(screen.queryByText(/每一行都可以查看来源行/)).toBeNull();
    expect(screen.getByText(/有来源的结果行/)).toBeTruthy();
    expect(screen.queryByText(/这项分析使用脚本计算/)).toBeNull();
    expect(screen.queryByText('高级：查看计算脚本')).toBeNull();
    expect(screen.getByText('高级：计算定义')).toBeTruthy();
    const column = screen.getByLabelText('来源列（可选）') as HTMLSelectElement;
    const options = Array.from(column.options).slice(1);
    // The choice reads in the words of the tables above it; the value sent is still the column's own name.
    expect(options.map((option) => option.value)).toEqual(['ledger', 'organization', 'metric', 'actual', 'baseline', 'amount_change', 'contribution', 'ratio', 'ratio_status']);
    expect(options.map((option) => option.textContent).filter((text) => /^[a-z_]+$/.test(text ?? ''))).toEqual([]);
    expect(options.map((option) => option.textContent)).toEqual(expect.arrayContaining(['账簿', '组织', '科目增减', '差异贡献', '差异率']));
  });

  it('names a finance metric run\'s source columns in Chinese too', async () => {
    const metricRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: '4'.repeat(32), result: {
      columns: ['management_account', 'amount', 'signed_amount', 'numerator', 'denominator', 'ratio_exact', 'display_value', 'row_count']
        .map((name) => ({ name, type: 'VARCHAR' })),
      rows: [{ management_account: '营业收入', amount: '120.00', signed_amount: '120.00', numerator: '120.00', denominator: '100.00', ratio_exact: '1.2',
        display_value: '120%', row_count: 3, source_rows: [{ dataset_id: source.id, row_index: 1 }] }],
      row_count: 1, truncated: false } };
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'list-finance-context'
      ? success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['drilldown'] })
      : success({}));
    mountBridge({ analysisState: async () => success({ ...initial, runs: [metricRun] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    const column = await screen.findByLabelText('来源列（可选）') as HTMLSelectElement;
    const options = Array.from(column.options).slice(1);
    expect(options.map((option) => option.value)).toEqual(['management_account', 'amount', 'signed_amount', 'numerator', 'denominator', 'ratio_exact', 'display_value', 'row_count']);
    expect(options.map((option) => option.textContent).filter((text) => /[A-Za-z_]/.test(text ?? ''))).toEqual([]);
  });

  it('passes structured aggregate excluded-detail section through the Analysis drilldown IPC wiring', async () => {
    const structuredRun: AnalysisRun = { ...run, engine: 'structured_aggregate', result: {
      columns: [{ name: 'metric', type: 'VARCHAR' }, { name: 'amount', type: 'DECIMAL' }, { name: 'excluded_source_rows', type: 'JSON' }],
      rows: [{ metric: '收入', amount: '120' }],
      detail_rows: [{ customer: '客户甲', amount: '120', source_rows: [{ dataset_id: source.id, row_index: 1 }] }],
      excluded_detail_rows: [{ customer: '客户乙', amount: '5', excluded_source_rows: [{ dataset_id: source.id, row_index: 2 }] }],
      row_count: 1, truncated: false,
      provenance: { mode: 'executor_verified_source_map', status: 'verified', plan_hash: 'p1', data_hash: 'd1', source_hash: 's1' },
    } };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['drilldown'] });
      if (command === 'drilldown-fact') return success({ run_id: structuredRun.id, row: 0, rows: [], total: 0, offset: 0, has_more: false, message: '剔除明细来源' });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [{ ...analysis, engine: 'structured_aggregate', sql: '', aggregate_plan: { group_by: ['region'] } }], runs: [structuredRun] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await screen.findByText('来源可追溯：执行器已核对来源映射；这不代表业务判断已经通过。');
    openFinanceSettings();
    expect(screen.getByText('高级：查看汇总规则')).toBeTruthy();
    expect(screen.queryByText('高级：查看计算脚本')).toBeNull();
    await waitFor(() => expect(Array.from((screen.getByLabelText('结果行来源') as HTMLSelectElement).options).map((option) => option.value)).toContain('excluded_detail_rows:0'));
    fireEvent.change(screen.getByLabelText('结果行来源'), { target: { value: 'excluded_detail_rows:0' } });
    await waitFor(() => expect((screen.getByLabelText('结果行来源') as HTMLSelectElement).value).toBe('excluded_detail_rows:0'));
    fireEvent.click(screen.getByRole('button', { name: '查看来源行' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'drilldown-fact', {
      run_id: structuredRun.id, row: 0, section: 'excluded_detail_rows', offset: 0, limit: 100,
    }));
  });

  it('runs baseline and delayed child scenarios from a saved finance context', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id, budget: budgetSource.id },
      scopes: { actual: { ledger: '经营总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } } };
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source, budgetSource], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['scenarios'] });
      if (command === 'finance-scenario-save') return success({ ...object, id: spec?.parent_id ? '6'.repeat(32) : spec?.kind === 'cash_13_weeks' ? '7'.repeat(32) : '5'.repeat(32), ...spec });
      if (command === 'finance-scenario-run') return success({ ...run, engine: 'finance', finance_context_id: context.id });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [source, budgetSource] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    openFinanceSettings();
    await screen.findByText('情景测算');
    fireEvent.change(screen.getByLabelText('账龄日期'), { target: { value: '2026-08-31' } });
    fireEvent.click(screen.getByRole('button', { name: '应收状态筛选' }));
    fireEvent.click(screen.getByRole('option', { name: /争议应收/ }));
    fireEvent.click(screen.getByRole('button', { name: /计算基准情景/ }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'finance-scenario-run', { scenario_id: '5'.repeat(32) }));
    expect(financeCall).toHaveBeenCalledWith(task.id, 'finance-scenario-save', expect.objectContaining({
      context_id: context.id, kind: 'receivables_aging', inputs: expect.objectContaining({ as_of: '2026-08-31', invoices_alias: 'actual',
        status_filter: expect.objectContaining({ field: 'invoice_status', include: ['disputed'] }) }),
    }));
    openFinanceSettings();
    expect((screen.getByRole('button', { name: '计算延迟回款情景' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('情景类型'), { target: { value: 'cash_13_weeks' } });
    expect((screen.getByRole('button', { name: '计算延迟回款情景' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('期初现金'), { target: { value: '5000000.00' } });
    fireEvent.change(screen.getByLabelText('预测开始日'), { target: { value: '2026-09-01' } });
    fireEvent.change(screen.getByLabelText('实际收支截止日'), { target: { value: '2026-08-31' } });
    fireEvent.click(screen.getByRole('button', { name: /计算基准情景/ }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'finance-scenario-save', expect.objectContaining({
      context_id: context.id, kind: 'cash_13_weeks', inputs: expect.objectContaining({ opening_cash: '5000000.00', start_date: '2026-09-01', actual_cutoff: '2026-08-31', scenario: { delay_receipts_days: 0 } }),
    })));
    openFinanceSettings();
    await waitFor(() => expect((screen.getByRole('button', { name: '计算延迟回款情景' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: '计算延迟回款情景' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'finance-scenario-save', expect.objectContaining({
      parent_id: '7'.repeat(32), changes: { scenario: expect.objectContaining({ delay_receipts_days: 14 }) },
    })));
  });

  it('opens the chosen workbook input of a calculated fact using its original evidence index', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: 'ctx-a',
      result: { columns: [], rows: [{ entity: '宁波城市公司', metric_label: '风险雷达得分' }], row_count: 1, truncated: false } };
    const checkedDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id] };
    const sourceLocatorOpen = vi.fn(async () => success({ status: 'locator_forbidden' }));
    const ref = (column: string, cell: string) => ({ column, source_locator: { kind: 'xlsx', excel_range: '城市明细!' + cell, preview_available: true } });
    const fact = { id: 'risk', run_id: financeRun.id, row: 0, column: 'value', label: 'risk_score / value / 本期', display_value: '0 分',
      source_trace: { source_locator: { kind: 'pdf' }, source_rows: [
        { source_locator: { kind: 'pdf' } }, ref('col_K_营业利润', 'K10'), ref('col_E_营业收入', 'E10')] } };
    const financeCall = vi.fn(async (_id: string, command: string) => success(command === 'prepare-explanation' ? { facts: [fact] } : {}));
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [checkedDraft] }), financeCall, sourceLocatorOpen });
    render(<Analysis {...props} embedded section="drafts" />);
    fireEvent.click(await screen.findByText('可引用事实 · 1 条'));
    expect(screen.getByText(/宁波城市公司.*风险雷达得分.*0 分/)).toBeTruthy();
    expect(screen.getByRole('button', { name: '打开原文定位' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /工作簿来源/ }));
    fireEvent.click(await screen.findByRole('option', { name: /营业收入.*城市明细!E10/ }));
    fireEvent.click(screen.getByRole('button', { name: '打开所选来源' }));
    await waitFor(() => expect(sourceLocatorOpen).toHaveBeenCalledWith(task.id, { fact_id: 'risk', source_index: 2 }));
    expect(await screen.findByText('无权打开')).toBeTruthy();
    expect(sourceLocatorOpen).toHaveBeenCalledTimes(1);
  });

  it('opens a cited fact through the dedicated locator channel, not deliverable preview', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: 'ctx-a' };
    const checkedDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id], quality: { status: 'passed', issues: [] } };
    const sourceLocatorOpen = vi.fn(async () => success({
      status: 'ok',
      viewer: 'workbook' as const,
      page: { sheet: '费用' } as import('../src/bridge.js').WorkbookPage,
      task: task.id,
      sha256: source.source_hash,
      locator: { kind: 'xlsx', excel_range: '费用!D18', preview_available: true },
      preview: { available: true, handle: 'h'.repeat(64) },
    }));
    const onLocatorPreview = vi.fn();
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'prepare-explanation') return success({ facts: [{ id: 'fact-expense', run_id: financeRun.id, row: 0, column: 'expense', label: '费用', display_value: '20' }] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [], coverage: { required: 1, cited: 1 } });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [checkedDraft] }), financeCall, sourceLocatorOpen });
    render(<Analysis {...props} embedded section="drafts" onLocatorPreview={onLocatorPreview} />);
    fireEvent.click(await screen.findByText('可引用事实 · 1 条'));
    fireEvent.click(screen.getByRole('button', { name: '打开原文定位' }));
    await waitFor(() => expect(sourceLocatorOpen).toHaveBeenCalledWith(task.id, { fact_id: 'fact-expense' }));
    await waitFor(() => expect(onLocatorPreview).toHaveBeenCalledWith({ task: task.id, sha256: source.source_hash, page: { sheet: '费用' }, excel_range: '费用!D18' }));
    const handed = onLocatorPreview.mock.calls[0][0] as Record<string, unknown>;
    expect(handed).not.toHaveProperty('origin');
    expect(handed).not.toHaveProperty('file');
    expect(handed).not.toHaveProperty('allowedRoot');
    expect(financeCall.mock.calls.some(([, command]) => command === 'drilldown-fact')).toBe(false);
  });

  it('shows 无权打开 without navigating when the locator is forbidden', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: 'ctx-a' };
    const checkedDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id], quality: { status: 'passed', issues: [] } };
    const sourceLocatorOpen = vi.fn(async () => success({ status: 'locator_forbidden' }));
    const onLocatorPreview = vi.fn();
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'prepare-explanation') return success({ facts: [{ id: 'fact-expense', run_id: financeRun.id, row: 0, column: 'expense', label: '费用', display_value: '20' }] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      if (command === 'drilldown-fact') return success({ run_id: financeRun.id, row: 0, rows: [], total: 0, offset: 0, has_more: false, message: '来源行' });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [checkedDraft] }), financeCall, sourceLocatorOpen });
    render(<Analysis {...props} embedded section="drafts" onLocatorPreview={onLocatorPreview} />);
    fireEvent.click(await screen.findByText('可引用事实 · 1 条'));
    fireEvent.click(screen.getByRole('button', { name: '打开原文定位' }));
    expect(await screen.findByText('无权打开')).toBeTruthy();
    expect(onLocatorPreview).not.toHaveBeenCalled();
    expect(financeCall.mock.calls.some(([, command]) => command === 'drilldown-fact')).toBe(false);
  });

  it('shows a fixed sentence, never main\'s text, when the locator channel fails', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: 'ctx-a' };
    const checkedDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id], quality: { status: 'passed', issues: [] } };
    const sourceLocatorOpen = vi.fn(async () => ({ ok: false as const, refused: false, message: 'preview_unavailable' }));
    const onLocatorPreview = vi.fn();
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'prepare-explanation') return success({ facts: [{ id: 'fact-expense', run_id: financeRun.id, row: 0, column: 'expense', label: '费用', display_value: '20' }] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [checkedDraft] }), financeCall, sourceLocatorOpen });
    render(<Analysis {...props} embedded section="drafts" onLocatorPreview={onLocatorPreview} />);
    fireEvent.click(await screen.findByText('可引用事实 · 1 条'));
    fireEvent.click(screen.getByRole('button', { name: '打开原文定位' }));
    expect((await screen.findByRole('alert')).textContent).toContain('预览暂不可用');
    expect(onLocatorPreview).not.toHaveBeenCalled();
  });

  it('opens an archived PDF locator through reportSource instead of drilldown, on the cited page', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: 'ctx-a' };
    const archived = { id: 'src-pdf', name: '费用明细.pdf', sha256: source.source_hash, format: 'pdf' as const };
    const checkedDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id], quality: { status: 'passed', issues: [] },
      document: { schema_version: 1, template_version: 'annual-v1', metadata: { company: '华东', period: '2026-08', currency: 'CNY', unit: '元' },
        content: [{ type: 'paragraph', content: [{ type: 'text', text: '利润有所改善。' }] }], sources: [archived] } };
    const sourceLocatorOpen = vi.fn(async () => success({
      status: 'ok',
      viewer: 'pdf' as const,
      // The dataset id is not a report source id; only the hash ties the two together.
      locator: { kind: 'pdf', dataset_id: source.id, source_hash: source.source_hash, page: 2, preview_available: true },
      preview: { available: true, handle: 'h'.repeat(64) },
    }));
    const reportSource = vi.fn(async () => success({ source: archived, data_base64: btoa('%PDF-1.4\n') }));
    const getPage = vi.fn(async () => ({
      getViewport: () => ({ width: 1, height: 1 }),
      render: () => ({ promise: Promise.resolve(), cancel() {} }),
    }));
    pdfjsMock.getDocument.mockImplementationOnce(() => ({ promise: Promise.resolve({ numPages: 3, getPage }) }));
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'prepare-explanation') return success({ facts: [{ id: 'fact-pdf', run_id: financeRun.id, row: 0, column: 'expense', label: '费用', display_value: '20' }] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      if (command === 'drilldown-fact') return success({ run_id: financeRun.id, row: 0, rows: [], total: 0, offset: 0, has_more: false });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [checkedDraft] }), financeCall, sourceLocatorOpen, reportSource });
    render(<Analysis {...props} embedded section="drafts" />);
    fireEvent.click(await screen.findByText('可引用事实 · 1 条'));
    fireEvent.click(screen.getByRole('button', { name: '打开原文定位' }));
    await waitFor(() => expect(reportSource).toHaveBeenCalledWith(task.id, archived.id));
    expect(reportSource).not.toHaveBeenCalledWith(task.id, source.id);
    await waitFor(() => expect(getPage).toHaveBeenCalledWith(2));
    expect(await screen.findByText('2/3')).toBeTruthy();
    expect(financeCall.mock.calls.some(([, command]) => command === 'drilldown-fact')).toBe(false);
  });

  it('says 该页未归档 when no report source carries the locator hash, instead of guessing from the dataset id', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: 'ctx-a' };
    const checkedDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id], quality: { status: 'passed', issues: [] } };
    const sourceLocatorOpen = vi.fn(async () => success({
      status: 'ok',
      viewer: 'pdf' as const,
      locator: { kind: 'pdf', dataset_id: source.id, source_hash: source.source_hash, preview_available: true },
      preview: { available: true, handle: 'h'.repeat(64) },
    }));
    const reportSource = vi.fn(async () => success({ source: { id: source.id, name: 'x.pdf', sha256: source.source_hash, format: 'pdf' as const }, data_base64: btoa('%PDF-1.4\n') }));
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'prepare-explanation') return success({ facts: [{ id: 'fact-pdf', run_id: financeRun.id, row: 0, column: 'expense', label: '费用', display_value: '20' }] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      if (command === 'drilldown-fact') return success({ run_id: financeRun.id, row: 0, rows: [], total: 0, offset: 0, has_more: false, message: '已定位到费用来源行' });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [checkedDraft] }), financeCall, sourceLocatorOpen, reportSource });
    render(<Analysis {...props} embedded section="drafts" />);
    fireEvent.click(await screen.findByText('可引用事实 · 1 条'));
    fireEvent.click(screen.getByRole('button', { name: '打开原文定位' }));
    expect(await screen.findByText('该页未归档')).toBeTruthy();
    expect(reportSource).not.toHaveBeenCalled();
    expect(await screen.findByText(/已定位到费用来源行/)).toBeTruthy();
  });

  it('keeps the snapshot row when a locator is unavailable or the page was not archived', async () => {
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: 'ctx-a' };
    const checkedDraft: AnalysisDraft = { ...draft, run_ids: [financeRun.id], quality: { status: 'passed', issues: [] } };
    const sourceLocatorOpen = vi.fn(async () => success({
      status: 'ok',
      locator: { kind: 'pdf', preview_available: false },
      preview: { available: false, handle: 'h'.repeat(64) },
    }));
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'prepare-explanation') return success({ facts: [{ id: 'fact-expense', run_id: financeRun.id, row: 0, column: 'expense', label: '费用', display_value: '20' }] });
      if (command === 'validate-explanation') return success({ status: 'pass', issues: [] });
      if (command === 'finance-background-list') return success({ backgrounds: [] });
      if (command === 'drilldown-fact') return success({ run_id: financeRun.id, row: 0, rows: [
        { source: { dataset_id: source.id, row_index: 1 }, source_hash: source.source_hash, data: { expense: '20' }, voucher_detail_available: false },
      ], total: 1, offset: 0, has_more: false, message: '已定位到费用来源行' });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun], drafts: [checkedDraft] }), financeCall, sourceLocatorOpen });
    render(<Analysis {...props} embedded section="drafts" />);
    fireEvent.click(await screen.findByText('可引用事实 · 1 条'));
    fireEvent.click(screen.getByRole('button', { name: '打开原文定位' }));
    expect(await screen.findByText('该页未归档')).toBeTruthy();
    expect(await screen.findByText(/已定位到费用来源行/)).toBeTruthy();
  });

  it('archives the current result chart and reopens the stored series without rerunning', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id },
      scopes: { actual: { ledger: '总账', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } } };
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: context.id };
    const listed = { id: 'chart-1', label: '管理口径损益', run_id: financeRun.id, series: { columns: ['profit'], rows: [{ profit: '30' }] } };
    let saved = false;
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'finance-adjustment-list') return success({ adjustments: [] });
      if (command === 'chart-deliverable-list') return success({ charts: saved ? [listed] : [] });
      if (command === 'chart-deliverable-save') { saved = true; return success(listed); }
      if (command === 'chart-deliverable-open') return success(listed);
      if (command === 'run-metric') return success(financeRun);
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, runs: [financeRun] }), financeCall });
    // 归档图 is 汇报's: archived beside the drafts it goes into, not in 财务分析.
    render(<Analysis {...props} embedded section="drafts" />);
    await screen.findByRole('group', { name: '归档图' });
    fireEvent.click(screen.getByRole('button', { name: '归档当前结果图' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'chart-deliverable-save', { run_id: financeRun.id }));
    expect(await screen.findByText('已归档当前结果图。')).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: '打开' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'chart-deliverable-open', { id: listed.id }));
    expect(screen.getByText('30')).toBeTruthy();
    expect(financeCall.mock.calls.filter(([, command]) => command === 'run-metric')).toEqual([]);
  });

  it('keeps 归档当前结果图 locked while a calculation started on 财务分析 is still running', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id },
      scopes: { actual: { ledger: '总账', organization: '华东', period: '2026-08', currency: 'CNY', unit: '元', scenario: 'actual' } } };
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: context.id };
    const gate = deferred<Answer<Record<string, unknown>>>();
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [context], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'run-metric') return gate.promise;
      if (command === 'finance-adjustment-list') return success({ adjustments: [] });
      if (command === 'chart-deliverable-list') return success({ charts: [] });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, analyses: [], runs: [financeRun], drafts: [] }), financeCall });
    render(<Analysis {...props} embedded section="results" />);
    // A result is already there, so the settings are folded; the rerun is inside them.
    await waitFor(() => openFinanceSettings());
    fireEvent.click(await screen.findByRole('button', { name: '按已保存范围重算损益表' }));
    await screen.findByText('正在计算损益表…');
    // The chart archived now would be the previous result's, not the one being calculated.
    openTab(/文稿/);
    await screen.findByRole('group', { name: '归档图' });
    expect((screen.getByRole('button', { name: '归档当前结果图' }) as HTMLButtonElement).disabled).toBe(true);
    await act(async () => gate.resolve(success({ ...financeRun })));
    await waitFor(() => expect((screen.getByRole('button', { name: '归档当前结果图' }) as HTMLButtonElement).disabled).toBe(false));
    expect(financeCall.mock.calls.filter(([, command]) => command === 'chart-deliverable-save')).toEqual([]);
  });

  it('records a workbook circle-select as an invoice-basis revision', async () => {
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id } };
    const workbook = { ...source, id: '7'.repeat(32), source_name: 'plan.xlsx', name: '预算工作簿', metadata: { source_file: 'source.xlsx' } };
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: context.id };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'workbook-inspect') return success({ sheet_names: ['Sheet1'], tables: ['OutputTable'], named_ranges: [], unsupported_features: [] });
      if (command === 'workbook-bind') return success({ id: 'bind-1' });
      if (command === 'analysis-circle-select') return success({ id: 'req-new', change_reason: '改成开票口径' });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [source, workbook], runs: [financeRun] }), financeCall });
    render(<Analysis {...props} embedded section="workbook" />);
    await screen.findByText('写回 Excel');
    fireEvent.click(screen.getByRole('button', { name: /检查结构/ }));
    await screen.findByText(/工作表：Sheet1/);
    fireEvent.change(screen.getByLabelText('表格名称'), { target: { value: 'OutputTable' } });
    fireEvent.click(screen.getByRole('button', { name: '保存绑定' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'workbook-bind', expect.objectContaining({
      source: { kind: 'table', name: 'OutputTable' },
    })));
    fireEvent.click(screen.getByRole('button', { name: '改成开票口径' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'analysis-circle-select', expect.objectContaining({
      kind: 'workbook', binding_id: 'bind-1', instruction: '改成开票口径', context_id: context.id,
    })));
    expect(await screen.findByText('已按圈选生成开票口径修订。')).toBeTruthy();
  });

  it('uses the latest finance context for workbook circle-select', async () => {
    const oldContext = { ...object, id: '3'.repeat(32), name: '旧口径' };
    const context = { ...object, id: '4'.repeat(32), name: '八月经营口径', bindings: { actual: source.id } };
    const workbook = { ...source, id: '7'.repeat(32), source_name: 'plan.xlsx', name: '预算工作簿', metadata: { source_file: 'source.xlsx' } };
    const oldRun: AnalysisRun = { ...run, id: '1'.repeat(32), engine: 'finance', finance_context_id: oldContext.id };
    const financeRun: AnalysisRun = { ...run, engine: 'finance', finance_context_id: context.id };
    const financeCall = vi.fn(async (_taskId: string, command: string) => {
      if (command === 'workbook-inspect') return success({ sheet_names: ['Sheet1'], tables: ['OutputTable'], named_ranges: [], unsupported_features: [] });
      if (command === 'workbook-bind') return success({ id: 'bind-1' });
      if (command === 'analysis-circle-select') return success({ id: 'req-new', change_reason: '改成开票口径' });
      return success({});
    });
    mountBridge({ analysisState: async () => success({ ...initial, datasets: [source, workbook], runs: [oldRun, financeRun] }), financeCall });
    render(<Analysis {...props} embedded section="workbook" />);
    await screen.findByText('写回 Excel');
    fireEvent.click(screen.getByRole('button', { name: /检查结构/ }));
    await screen.findByText(/工作表：Sheet1/);
    fireEvent.change(screen.getByLabelText('表格名称'), { target: { value: 'OutputTable' } });
    fireEvent.click(screen.getByRole('button', { name: '保存绑定' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'workbook-bind', expect.objectContaining({
      source: { kind: 'table', name: 'OutputTable' },
    })));
    fireEvent.click(screen.getByRole('button', { name: '改成开票口径' }));
    await waitFor(() => expect(financeCall).toHaveBeenCalledWith(task.id, 'analysis-circle-select', expect.objectContaining({
      kind: 'workbook', binding_id: 'bind-1', context_id: context.id,
    })));
  });

});

describe('wait timing', () => {
  type Entry = { kind: string; outcome: string; waitMs: number; engineMs: number | null };
  /** The renderer's clock, moved forward by hand inside a mocked call so a test can say where time went. */
  function skewedClock() {
    const real = performance.now.bind(performance);
    let skew = 0;
    vi.spyOn(performance, 'now').mockImplementation(() => real() + skew);
    return (ms: number) => { skew += ms; };
  }
  afterEach(() => { vi.restoreAllMocks(); });

  it('logs 保存口径并运行 as one wait that ends after the page is read back', async () => {
    const advance = skewedClock();
    const refreshGate = deferred<Answer<AnalysisState>>();
    const analysisState = vi.fn(async () => analysisState.mock.calls.length === 1 ? success(initial) : refreshGate.promise);
    const financeCall = vi.fn(async (_taskId: string, command: string, spec?: Record<string, unknown>) => {
      if (command === 'list-finance-context') return success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: ['metrics'] });
      if (command === 'finance-context-save') { advance(100); return success({ ...object, id: '4'.repeat(32), name: spec?.name, bindings: spec?.bindings, scopes: spec?.scopes, diagnostics: [] }); }
      if (command === 'run-metric') { advance(300); return success({ ...run, engine: 'finance', finance_context_id: '4'.repeat(32), duration_seconds: 0.412 }); }
      return success({});
    });
    const timingLog = vi.fn(async (_entry: Entry) => success({ written: true }));
    mountBridge({ analysisState, financeCall, timingLog } as Partial<Bridge>);
    render(<Analysis {...props} embedded section="results" />);
    await waitForSettingsButton();
    openFinanceSettings();
    fireEvent.click(screen.getByRole('button', { name: '计算损益表' }));
    await waitFor(() => expect(analysisState).toHaveBeenCalledTimes(2));
    expect(timingLog).not.toHaveBeenCalled();
    advance(2_000);
    await act(async () => refreshGate.resolve(success(initial)));
    await waitFor(() => expect(timingLog).toHaveBeenCalledTimes(1));
    const [entry] = timingLog.mock.calls[0];
    expect(entry).toEqual({ kind: 'finance.pnl', outcome: 'ok', waitMs: expect.any(Number), engineMs: 412 });
    // Both calls and the read-back: without the refresh it would be about 400 ms.
    expect(entry.waitMs).toBeGreaterThanOrEqual(2_400);
  });

  it('times a materials import after it is read back, and a closed dialog as cancelled', async () => {
    const analysisAddFiles = vi.fn(async () => analysisAddFiles.mock.calls.length === 1 ? success([source]) : success([]));
    const timingLog = vi.fn(async (_entry: Entry) => success({ written: true }));
    const api = mountBridge({ analysisAddFiles, timingLog } as Partial<Bridge>);
    render(<Analysis {...props} embedded section="materials" />);
    await screen.findByText('本月实际');
    fireEvent.click(screen.getByRole('button', { name: '添加资料' }));
    await waitFor(() => expect(timingLog).toHaveBeenCalledTimes(1));
    expect(api.analysisState).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole('button', { name: '添加资料' }));
    await waitFor(() => expect(timingLog).toHaveBeenCalledTimes(2));
    expect(timingLog.mock.calls.map(([entry]) => [entry.kind, entry.outcome, entry.engineMs])).toEqual([
      ['materials.import', 'ok', null], ['materials.import', 'cancelled', null]]);
  });

  it('times a source refresh and a rerun under their own kinds, with the engine time a run reports', async () => {
    const analysisRun = vi.fn(async () => analysisRun.mock.calls.length === 1
      ? success({ ...run, duration_seconds: 1.25 }) : { ok: false as const, refused: true, message: '计算超时' });
    const financeSourceRefresh = vi.fn(async () => success({ cancelled: true }));
    const financeCall = vi.fn(async (_taskId: string, command: string) => command === 'finance-source-list' ? success({ batches: [] })
      : command === 'list-finance-context' ? success({ task_id: task.id, datasets: [source], contexts: [], account_maps: [], scenarios: [], metric_definitions: [], capabilities: [] })
      : success({}));
    const timingLog = vi.fn(async (_entry: Entry) => success({ written: true }));
    mountBridge({ analysisRun, financeSourceRefresh, financeCall, timingLog } as Partial<Bridge>);
    render(<Analysis {...props} />); await screen.findByText('本月实际');
    openAnalysisEditor();
    fireEvent.click(screen.getByRole('button', { name: '重跑当前已保存版本' }));
    await waitFor(() => expect(timingLog).toHaveBeenCalledTimes(1));
    openAnalysisEditor();
    fireEvent.click(screen.getByRole('button', { name: '重跑当前已保存版本' }));
    await waitFor(() => expect(timingLog).toHaveBeenCalledTimes(2));
    openTab(/资料/);
    await openSourceRefreshDetails();
    fireEvent.change(sourceRefreshField('账簿'), { target: { value: '经营总账' } });
    fireEvent.change(sourceRefreshField('组织'), { target: { value: '华东' } });
    fireEvent.change(sourceRefreshField('期间'), { target: { value: '2026-09' } });
    fireEvent.change(sourceRefreshField('截止时间'), { target: { value: '2026-09-30T23:59:59+08:00' } });
    fireEvent.click(screen.getByRole('button', { name: /选择文件并刷新/ }));
    await waitFor(() => expect(timingLog).toHaveBeenCalledTimes(3));
    expect(timingLog.mock.calls.map(([entry]) => [entry.kind, entry.outcome, entry.engineMs])).toEqual([
      ['analysis.run', 'ok', 1250], ['analysis.run', 'error', null], ['source.refresh', 'cancelled', null]]);
  });
});
