// @vitest-environment jsdom
import { createHash, webcrypto } from 'node:crypto';
import { StrictMode } from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AgentEvent, History } from '../src/types/agent.js';
import { ConversationPane } from '../src/views/conversation/ConversationPane.js';
import { turnsOf } from '../src/views/conversation/conversation.js';
import { press } from './press.js';
import health from './fixtures/collection-health-run.json';

const shortcuts = Array.from({length: 22}, (_, i) => ({
  id: String(i), label: i ? `指令 ${i}` : '预算利润桥', section: '经营分析',
  keywords: i ? [] : ['budget'], prompt: i ? `提问 ${i}` : '解释利润差异。',
}));
const props = {taskId: 'task', sessionId: 'session', onSource: vi.fn(), onSettings: vi.fn()};
const ok = <T,>(value: T) => ({ok: true, value});
const history = {taskId: 'task', sessionId: 'session', seat: 'analysis', running: false, pending: 0, shortcuts, events: [] as AgentEvent[]};

function connect(patch: Partial<History> & {draft?: string; draftReference?: {revision: number; draftId: string}} = {}) {
  let listener: ((id: string, event: AgentEvent) => void) | undefined;
  const api = {
    agentHistory: vi.fn(async () => ok({...history, ...patch})),
    agentAttach: vi.fn(async () => ok({})),
    agentSend: vi.fn(async () => ok({submitted: true})),
    agentControl: vi.fn(async () => ok({ok: true})),
    providersList: vi.fn(async () => ok({
      providers: [{id: 'local', label: '本地', models: [{modelId: 'a', label: '模型 A'}, {modelId: 'b', label: '模型 B'}]}],
      selected: {provider: 'local', model: 'b'},
    })),
    onAgentEvent: vi.fn((cb: typeof listener) => { listener = cb; return () => { listener = undefined; }; }),
    emit(...events: AgentEvent[]) { act(() => events.forEach(event => listener?.('session', event))); },
  };
  vi.stubGlobal('foundry', api);
  if (!crypto.subtle) vi.stubGlobal('crypto', webcrypto);
  return api;
}

beforeEach(() => {
  const storage = new Map<string, string>();
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, text: string) => storage.set(key, text),
    removeItem: (key: string) => storage.delete(key),
  });
});
afterEach(() => {cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks();});
const input = () => screen.findByRole('textbox', {name: '消息'}) as Promise<HTMLTextAreaElement>;
const change = (box: HTMLElement, value: string) => fireEvent.change(box, {target: {value}});
const button = (name: string | RegExp) => screen.getByRole('button', {name});

it('filters 22 shortcuts, inserts without sending, binds a revision and switches the model', async () => {
  const api = connect({draft: '请核对', draftReference: {revision: 3, draftId: 'd3'}});
  render(<StrictMode><ConversationPane {...props}/></StrictMode>);
  const box = await input();
  expect(api.agentHistory).toHaveBeenCalledTimes(1);
  expect(box.value).toBe('请核对');
  fireEvent.click(button('移除修订引用'));
  change(box, '请核对 §');
  expect(await screen.findByText('基于修订 3')).toBeTruthy();
  change(box, '请核对 /');
  const menu = await screen.findByRole('dialog', {name: '快捷指令'});
  expect(within(menu).getAllByRole('option')).toHaveLength(22);
  const filter = within(menu).getByRole('searchbox');
  change(filter, 'budGET');
  expect(within(menu).getAllByRole('option')).toHaveLength(1);
  fireEvent.keyDown(filter, {key: 'Enter'});
  expect(box.value).toBe('请核对 解释利润差异。');
  expect(api.agentSend).not.toHaveBeenCalled();
  const model = screen.getByRole('combobox', {name: '对话模型'});
  expect((model as HTMLSelectElement).selectedOptions[0].textContent).toContain('模型 B');
  change(model, screen.getByRole<HTMLOptionElement>('option', {name: /模型 A/}).value);
  fireEvent.keyDown(box, {key: 'Enter', isComposing: true});
  expect(api.agentSend).not.toHaveBeenCalled();
  fireEvent.keyDown(box, {key: 'Enter'});
  expect(api.agentSend).toHaveBeenCalledWith('session', {text: '基于修订 3（d3）\n请核对 解释利润差异。', provider: 'local', model: 'a'});
  await waitFor(() => expect(box.value).toBe(''));
});

it('answers one entry per pending call and resumes only when the agent accepts the answers', async () => {
  const api = connect({pending: 2, events: [
    {type: 'question', index: 0, args: {questions: [
      {question: '统计期间', options: [{label: '本月'}, {label: '本季'}]},
      {question: '统计范围', multiSelect: true, options: ['甲', '乙']},
    ]}},
    {type: 'question', index: 1, args: {question: '补充口径'}},
  ]});
  render(<ConversationPane {...props}/>);
  const box = await input();
  expect(box.disabled).toBe(true);
  expect((button('提交回答') as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole('radio', {name: '本月'}));
  fireEvent.click(screen.getByRole('checkbox', {name: '甲'}));
  fireEvent.click(screen.getByRole('checkbox', {name: '乙'}));
  change(screen.getByRole('textbox', {name: '补充口径'}), '只看已收');
  fireEvent.click(button('提交回答'));
  const answers = [['本月', ['甲', '乙']], '只看已收'];
  expect(api.agentSend).toHaveBeenCalledWith('session', expect.objectContaining({answers}));
  api.emit({type: 'start'}, {type: 'answer', answers}, {type: 'text', text: '已按口径统计'}, {type: 'end', pending: 0});
  await waitFor(() => expect(box.disabled).toBe(false));
  expect(screen.queryByRole('radio')).toBeNull();
  expect(screen.getByText('已按口径统计')).toBeTruthy();
});

it('attaches via the system chooser or drop and steers or stops a live turn', async () => {
  const api = connect();
  render(<ConversationPane {...props}/>);
  const box = await input();
  fireEvent.click(button('添加附件'));
  expect(api.agentAttach).toHaveBeenCalledWith('task', []);
  await waitFor(() => expect((button('添加附件') as HTMLButtonElement).disabled).toBe(false));
  fireEvent.drop(box, {dataTransfer: {files: [new File([], '错误.exe')]}});
  expect(api.agentAttach).toHaveBeenCalledTimes(1);
  const files = ['xlsx', 'pdf', 'docx', 'csv'].map(ext => new File([], '收款.' + ext));
  fireEvent.drop(box, {dataTransfer: {files}});
  expect(api.agentAttach).toHaveBeenLastCalledWith('task', files);
  await screen.findByText(/已归档/);
  api.emit({type: 'start'}, {type: 'user', text: '核对'}, {type: 'thinking'});
  expect(await screen.findByLabelText('正在思考')).toBeTruthy();
  change(box, '加上本季');
  fireEvent.click(button('补充'));
  expect(api.agentControl).toHaveBeenCalledWith('session', 'steer', '加上本季');
  await waitFor(() => expect(box.value).toBe(''));
  fireEvent.click(button('停止'));
  expect(api.agentControl).toHaveBeenCalledWith('session', 'stop');
  api.emit({type: 'stopped'}, {type: 'end', pending: 0});
  expect(await screen.findByText('已停止')).toBeTruthy();
});

it('groups tool states, keeps child events separate and opens a filed workbook', async () => {
  const filed = [{seq: 5, sha256: 'a'.repeat(64), ext: 'xlsx'}];
  const result = {type: 'result' as const, index: 0, state: 'success', filed};
  const api = connect({events: [
    {type: 'tool', index: 0, name: 'spawn'}, result,
    {type: 'tool', index: 1, name: 'fork'}, {type: 'result', index: 1, state: 'failed'},
    {type: 'child', sessionId: 'a', event: {type: 'text', text: '子任务甲'}},
    {type: 'child', sessionId: 'b', event: {type: 'text', text: '子任务乙'}},
  ]});
  const preview = {task: 'task', sha256: filed[0].sha256, page: {}};
  const previewOpen = vi.fn(async () => ok(preview));
  Object.assign(api, {previewOpen});
  const onPreview = vi.fn();
  render(<ConversationPane {...props} onPreview={onPreview}/>);
  await input();
  press(button(/2 项工具/));
  expect(await screen.findByText('fork')).toBeTruthy();
  expect(screen.getAllByRole('tab')).toHaveLength(2);
  press(screen.getAllByRole('tab')[1]);
  api.emit({type: 'end', pending: 0}, {type: 'start'}, {type: 'user', text: '新问题'},
    {type: 'child', sessionId: 'b', event: {type: 'text', text: '更新'}});
  expect(await screen.findByText('子任务乙更新')).toBeTruthy();
  fireEvent.click(button(/归档.*5/));
  expect(previewOpen).toHaveBeenCalledWith('task', filed[0].sha256, '.xlsx');
  await waitFor(() => expect(onPreview).toHaveBeenCalledWith(preview));
});

it('replays persisted child events beneath the parent turn that spawned them', () => {
  const turns = turnsOf([
    {type: 'user', text: '第一轮问题'},
    {type: 'tool', index: 0, name: 'analysis-delegate'},
    {type: 'result', index: 0, state: 'success'},
    {type: 'text', text: '第一轮答复'},
    {type: 'user', text: '第二轮问题'},
    {type: 'text', text: '第二轮答复'},
    {type: 'child', sessionId: 'child-1', turn: 0, event: {type: 'start'}},
    {type: 'child', sessionId: 'child-1', turn: 0, event: {type: 'text', text: '第一轮子任务结果'}},
  ]);
  expect(turns).toHaveLength(2);
  expect([...turns[0].children.keys()]).toEqual(['child-1']);
  expect(turns[0].children.get('child-1')).toHaveLength(2);
  expect(turns[1].children.size).toBe(0);
});

const finalText = '已保存财务解释。\n' + '这是有明确来源与限制的最终答复。'.repeat(30);
const proof = {
  schema_version: 1, status: 'verified', channel: 'tool/result', final_response: finalText,
  final_response_sha256: createHash('sha256').update(finalText).digest('hex'),
  bindings: {session_id: 'session', request_key: 'request', call_id: 'call', task_id: 'task', draft_id: 'draft',
    draft_content_hash: 'a'.repeat(64), receipt_id: 'receipt', requirements_id: 'requirements', completion_status: 'complete'},
};
describe('terminal delivery', () => {
  it.each(['complete', 'awaiting_input', 'needs_review', 'awaiting_manager', 'needs_requirements'])(
    'keeps the exact %s answer visible once outside the collapsed tool group', async status => {
      const api = connect({events: [
        {type: 'user', text: '核对利润'}, {type: 'tool', name: 'save_explanation_draft', index: 0},
        {type: 'result', index: 0, state: 'success'}, {type: 'text', text: finalText},
        {type: 'delivery', proof: {...proof, bindings: {...proof.bindings, completion_status: status}}},
        {type: 'text', text: finalText},
      ]});
      const {container} = render(<ConversationPane {...props}/>);
      const answer = await screen.findByLabelText('已保存的最终答复');
      expect(answer.textContent).toBe(finalText);
      expect(answer.closest('[hidden],[aria-hidden="true"],details')).toBeNull();
      expect(button(/1 项工具/).getAttribute('aria-expanded')).toBe('false');
      expect(container.textContent?.split(finalText)).toHaveLength(2);
      expect(api.agentSend).not.toHaveBeenCalled();
    });
  it.each([
    {schema_version: 2}, {status: 'unverified'}, {channel: 'assistant/message'}, {final_response: 'tampered'},
    {final_response_sha256: undefined}, {bindings: {...proof.bindings, receipt_id: ''}},
    {bindings: {...proof.bindings, completion_status: 'repair_available'}},
    {bindings: {...proof.bindings, task_id: 'other'}}, {bindings: {...proof.bindings, session_id: 'other'}},
  ])('rejects malformed, changed or unrelated proof %#', async patch => {
    connect({events: [{type: 'delivery', proof: {...proof, ...patch}}]});
    const {container} = render(<ConversationPane {...props}/>);
    await screen.findByText(/最终答复未通过核验/);
    expect(screen.queryByLabelText('已保存的最终答复')).toBeNull();
    expect(container.textContent).not.toContain(finalText);
    expect(container.textContent).not.toContain('tampered');
  });
});

it('reuses the chart and figure inspectors, opens cell locators, and ignores raw tool fields', async () => {
  const locator = {run_id: 'r1', row: 4, column: 'actual'};
  const points = [{label: '7 月', value: 45, text: '45'}, {label: '8 月', value: 52, text: '52'}];
  const cards = [
    {kind: 'bridge', title: '利润桥', unit: '万元', locator, steps: [
      {label: '预算', kind: 'total', value: 45, text: '45'},
      {label: '收入', kind: 'delta', value: 7, text: '7'},
      {label: '实际', kind: 'total', value: 52, text: '52'},
    ]},
    {kind: 'rank', title: '月度排名', items: points},
    {kind: 'trend', title: '月度趋势', points},
    {kind: 'small_multiples', title: '项目趋势', series: [{label: '物业', points}]},
    {kind: 'figure', title: '费用', value: {text: '37.50'}, locator},
    {kind: 'figure', title: '收入', part: '实际', value: {text: '1,234.56'},
      source: {run_id: 'run', lines: [['取数', '04·合并利润表!C5']], files: [{name: '8月套表', digest: 'a'}]}},
  ];
  const result = {type: 'result' as const, index: 0, state: 'success', cards, output: '未经核验的工具输出'};
  const thinking = {type: 'thinking' as const, text: '不能展示的推理内容'};
  const api = connect({events: [thinking, {type: 'tool', name: 'answer_cards', index: 0}, result]});
  const asked = vi.fn();
  window.addEventListener('fnd:ask', asked);
  try {
    const {container} = render(<ConversationPane {...props}/>);
    await input();
    expect(container.textContent).not.toMatch(/未经核验的工具输出|不能展示的推理内容/);
    expect(container.querySelectorAll('.fnd-waterfall,.fnd-rank-bars,.fnd-sparkline')).toHaveLength(4);
    fireEvent.click(button(/利润桥，打开来源单元格/));
    fireEvent.click(button(/37.50，打开来源单元格/));
    expect(props.onSource.mock.calls).toEqual([[locator], [locator]]);
    fireEvent.click(button(/收入实际 .*查看来源/));
    const panel = await screen.findByLabelText('收入实际的来源');
    expect(within(panel).getByText('04·合并利润表!C5')).toBeTruthy();
    fireEvent.click(within(panel).getByRole('button', {name: '问助手解释'}));
    expect(asked).toHaveBeenCalledTimes(1);
    expect(api.agentSend).not.toHaveBeenCalled();
  } finally {
    window.removeEventListener('fnd:ask', asked);
  }
});

it('buffers live events during history replay without losing or repeating text, then fences the next session', async () => {
  const api = connect();
  const start = {type: 'start'} as const;
  const text = {type: 'text', text: '核对'} as const;
  api.agentHistory.mockResolvedValueOnce(ok({...history, events: [start, text], running: true}));
  const {rerender} = render(<ConversationPane {...props}/>);
  api.emit(start, text, text, {type: 'end', pending: 0});
  expect(await screen.findByText('核对核对')).toBeTruthy();
  const box = await input();
  change(box, '不能串到别的任务');
  api.agentHistory.mockResolvedValueOnce(ok({...history, sessionId: 'other', taskId: 'another'}));
  rerender(<ConversationPane {...props} taskId="another" sessionId="other"/>);
  expect((await input()).value).toBe('');
  api.emit({type: 'user', text: '旧会话'});
  expect(screen.queryByText('旧会话')).toBeNull();
  expect(screen.queryByText('核对核对')).toBeNull();
});

it('rejects unrelated history and keeps a refused message editable after retry', async () => {
  const api = connect();
  api.agentHistory.mockResolvedValueOnce(ok({...history, taskId: 'another', draft: '别人的草稿'}));
  render(<ConversationPane {...props}/>);
  await screen.findByText('会话与当前任务不匹配。');
  expect(screen.queryByRole('textbox')).toBeNull();
  fireEvent.click(button('重试'));
  const box = await input();
  change(box, '核对利润');
  api.agentSend.mockRejectedValueOnce(new Error('private'));
  fireEvent.click(button('发送'));
  await screen.findByText('对话服务暂时不可用，请重试。');
  expect(box.value).toBe('核对利润');
  fireEvent.click(button('模型设置'));
  expect(props.onSettings).toHaveBeenCalledOnce();
});

it('binds § to the current task’s latest revision when opened without a reference', async () => {
  const api = connect();
  Object.assign(api, {analysisState: vi.fn(async () => ok({task_id: 'task', drafts: [{id: 'one'}, {id: 'two'}]}))});
  render(<ConversationPane {...props}/>);
  const box = await input();
  change(box, '§');
  expect(await screen.findByText('基于修订 2')).toBeTruthy();
  change(box, '改写');
  fireEvent.click(button('发送'));
  expect(api.agentSend).toHaveBeenCalledWith('session', expect.objectContaining({text: '基于修订 2（two）\n改写'}));
  await waitFor(() => expect(box.value).toBe(''));
});

describe('unsent drafts', () => {
  it('restores text and the revision across session changes and remounts, and clears both after admission', async () => {
    const api = connect();
    api.agentHistory.mockResolvedValueOnce(ok({...history, draftReference: {draftId: 'd3', revision: 3}}));
    const view = render(<ConversationPane {...props}/>);
    change(await input(), '  保留第 1 行\n核对利润');
    api.agentHistory.mockResolvedValueOnce(ok({...history, sessionId: 'second'}));
    view.rerender(<ConversationPane {...props} sessionId="second"/>);
    const second = await input();
    expect(second.value).toBe('');
    expect(screen.queryByText('基于修订 3')).toBeNull();
    change(second, '第二个会话');
    view.rerender(<ConversationPane {...props}/>);
    expect((await input()).value).toBe('  保留第 1 行\n核对利润');
    expect(screen.getByText('基于修订 3')).toBeTruthy();
    view.unmount();
    api.agentHistory.mockResolvedValueOnce(ok({...history, draft: '来自数字卡的问题'}));
    const restart = render(<ConversationPane {...props}/>);
    const restored = await input();
    expect(restored.value).toBe('  保留第 1 行\n核对利润\n来自数字卡的问题');
    expect(screen.getByText('基于修订 3')).toBeTruthy();
    expect(api.agentSend).not.toHaveBeenCalled();
    fireEvent.click(button('发送'));
    await waitFor(() => expect(restored.value).toBe(''));
    restart.unmount();
    render(<ConversationPane {...props}/>);
    expect((await input()).value).toBe('');
    expect(screen.queryByText('基于修订 3')).toBeNull();
  });

  it('retains refused text, honors manual deletion and fences the task even for identical session ids', async () => {
    const api = connect();
    api.agentSend.mockRejectedValueOnce(new Error());
    const view = render(<ConversationPane {...props}/>);
    change(await input(), '未送达');
    fireEvent.click(button('发送'));
    await screen.findByText('对话服务暂时不可用，请重试。');
    api.agentHistory.mockResolvedValueOnce(ok({...history, taskId: 'another'}));
    view.rerender(<ConversationPane {...props} taskId="another"/>);
    expect((await input()).value).toBe('');
    view.rerender(<ConversationPane {...props}/>);
    const restored = await input();
    expect(restored.value).toBe('未送达');
    change(restored, '');
    view.unmount();
    render(<ConversationPane {...props}/>);
    expect((await input()).value).toBe('');
  });
});

it('reopens the exact analysis run for interactive scenario, goal and sensitivity cards', async () => {
  const match = {entity: '集团', scenario: '本期'};
  const cards = ['goal', 'sensitivity', 'scenario'].map(kind => ({
    kind, title: kind, source: {run_id: health.id}, subject: '集团', pin: {select: {match, goal: 'collection'}},
  }));
  const result = {type: 'result' as const, index: 0, state: 'success', cards};
  const api = connect({events: [{type: 'tool', index: 0, name: 'answer_cards'}, result]});
  Object.assign(api, {analysisState: vi.fn(async () => ok({
    task_id: 'task', runs: [{...health, task_id: 'task'}], analyses: [], datasets: [],
  }))});
  const {container} = render(<ConversationPane {...props}/>);
  await screen.findByRole('slider', {name: '假设收缴率，拖动选择'});
  expect(container.querySelector('.dashboard-goal')).toBeTruthy();
  expect(container.querySelector('.dashboard-sensitivity__grid')).toBeTruthy();
});

it('does not show financial cards on a rejected result or render a bridge that fails to close', async () => {
  const rejected = {type: 'result' as const, index: 0, state: 'denied', cards: [{kind: 'figure', title: '拒绝的金额', value: '230'}]};
  const incomplete = {type: 'result' as const, index: 1, state: 'success', cards: [{kind: 'bridge', title: '利润桥', steps: [
    {kind: 'total', label: '7 月', value: 20, text: '20'}, {kind: 'total', label: '8 月', value: 30, text: '30'},
  ]}]};
  connect({events: [{type: 'tool', name: 'answer_cards', index: 0}, rejected,
    {type: 'tool', name: 'answer_cards', index: 1}, incomplete]});
  const {container} = render(<ConversationPane {...props}/>);
  await screen.findByText('利润桥 · 图表数据不完整');
  expect(container.textContent).not.toContain('拒绝的金额');
  expect(container.querySelector('.fnd-waterfall')).toBeNull();
});

it('recovers a pending question and preserves its selection after a refused answer', async () => {
  const api = connect();
  render(<ConversationPane {...props}/>);
  await input();
  api.emit({type: 'start'}, {type: 'question', index: 0, args: {question: '范围', options: ['集团', '区域']}},
    {type: 'end', pending: 1});
  const radio = await screen.findByRole('radio', {name: '集团'});
  fireEvent.click(radio);
  api.agentSend.mockRejectedValueOnce(new Error('private'));
  fireEvent.click(button('提交回答'));
  await screen.findByText('对话服务暂时不可用，请重试。');
  expect((radio as HTMLInputElement).checked).toBe(true);
  fireEvent.click(button('提交回答'));
  expect(api.agentSend).toHaveBeenLastCalledWith('session', expect.objectContaining({answers: ['集团']}));
  api.emit({type: 'start'}, {type: 'answer', answers: ['集团']}, {type: 'end', pending: 0});
  await waitFor(() => expect(screen.queryByRole('radio')).toBeNull());
});

describe('recorded workbook sources', () => {
  const sha256 = 'b'.repeat(64);
  const sheet = '04·合并利润表';
  const book = {id: 'pack', task_id: 'task', source_hash: sha256, source_name: '套表.xlsx', name: '8 月套表', metadata: {sheet}};
  const preview = {task: 'task', sha256, excel_range: sheet + '!C5', page: {sheet}};
  function openCard({ambiguous = false, evidence = false, ready = Promise.resolve()} = {}) {
    const source = {kind: 'analysis', run_id: 'r', lines: [['取数', sheet + '!C5']], files: [{name: book.name}]};
    const pin = {run_id: 'r', select: {match: {entity: '集团'}, column: 'expense'}};
    const card = {kind: 'figure', title: '集团', part: '费用', value: {text: '37.50'}, source, pin};
    const result = {type: 'result' as const, index: 0, state: 'success', cards: [card]};
    const api = connect({events: [{type: 'tool', index: 0, name: 'answer_cards'}, result]});
    const previewOpen = vi.fn(async () => ok(preview));
    const onPreview = vi.fn();
    const row = {entity: '集团', evidence: evidence ? {expense: [{source_locator: {
      dataset_id: book.id, source_hash: sha256, sheet, excel_range: sheet + '!D18',
    }}]} : undefined};
    const datasets = ambiguous ? [book, {...book, id: 'second', source_hash: 'e'.repeat(64)}] : [book];
    const run = {task_id: 'task', id: 'r', created_at: '2026-08-31T00:00:00Z', engine: 'finance', result: {rows: [row]},
      bindings: Object.fromEntries(datasets.map(d => [d.name + d.id, d.id]))};
    Object.assign(api, {previewOpen, analysisState: vi.fn(async () => { await ready; return ok({task_id: 'task', datasets, runs: [run], analyses: []}); })});
    render(<ConversationPane {...props} onPreview={onPreview}/>);
    return {previewOpen, onPreview};
  }
  it('keeps the amount readable until the workbook binding is available', async () => {
    let release!: () => void;
    openCard({ready: new Promise<void>(resolve => { release = resolve; })});
    await screen.findByLabelText('正在核对原表');
    expect(screen.queryByRole('button', {name: /集团费用 .*查看来源/})).toBeNull();
    release();
    fireEvent.click(await screen.findByRole('button', {name: /集团费用 .*查看来源/}));
    expect(await screen.findByLabelText('原表定位')).toBeTruthy();
  });
  it.each([false, true])('uses the run binding and prioritizes column evidence when available (%s)', async evidence => {
    const {previewOpen, onPreview} = openCard({evidence});
    const address = evidence ? 'D18' : 'C5';
    fireEvent.click(await screen.findByRole('button', {name: /集团费用 .*查看来源/}));
    const links = await screen.findByLabelText('原表定位');
    if (evidence) expect(within(links).queryByText(sheet + '!C5')).toBeNull();
    fireEvent.click(within(links).getByRole('button', {name: sheet + '!' + address}));
    await waitFor(() => expect(onPreview).toHaveBeenCalledWith(preview));
    expect(previewOpen).toHaveBeenCalledWith('task', sha256, '.xlsx', {run_id: 'r', sheet, focus_range: address});
  });

  it('jumps directly to the uniquely bound cell without needing the popover', async () => {
    const {previewOpen, onPreview} = openCard({evidence: true});
    fireEvent.click(await screen.findByRole('button', {name: /37.50，打开来源单元格/}));
    await waitFor(() => expect(onPreview).toHaveBeenCalledWith(preview));
    expect(previewOpen).toHaveBeenCalledWith('task', sha256, '.xlsx', {run_id: 'r', sheet, focus_range: 'D18'});
  });

  it('leaves only the source description when two bound workbooks carry the same sheet', async () => {
    const {previewOpen} = openCard({ambiguous: true});
    fireEvent.click(await screen.findByRole('button', {name: /集团费用 .*查看来源/}));
    await screen.findByText(/财务引擎/);
    expect(screen.queryByLabelText('原表定位')).toBeNull();
    expect(previewOpen).not.toHaveBeenCalled();
  });
});

it('queues another member’s question without sending it as steering or allowing stop', async () => {
  const api=connect({shared:true, running:true, memberId:'b', turnAuthor:'a', canManage:false});
  render(<ConversationPane {...props}/>);
  const box=await input();
  expect(screen.queryByRole('button',{name:'停止'})).toBeNull();
  expect(screen.queryByRole('button',{name:'补充'})).toBeNull();
  change(box,'下一轮核对预算');
  fireEvent.click(button('排队发送'));
  await waitFor(()=>expect(api.agentSend).toHaveBeenCalledWith('session',expect.objectContaining({text:'下一轮核对预算'})));
  expect(api.agentControl).not.toHaveBeenCalled();
  expect(await screen.findByText('已提交下一轮问题')).toBeTruthy();
  api.emit({type:'start'},{type:'user',text:'下一轮核对预算',author:'b'});
  expect(button('停止')).toBeTruthy();
  change(box,'限定当月');
  fireEvent.click(button('补充'));
  expect(api.agentControl).toHaveBeenCalledWith('session','steer','限定当月');
});

it('limits viewer starters to published queries and does not attach a draft reference', async () => {
  const api = connect({seat:'viewer', draftReference:{draftId:'d1',revision:1}});
  render(<ConversationPane {...props} viewer expanded/>);
  const field = await input();
  fireEvent.click(button('已认可的看板'));
  expect(field.value).toBe('看板');
  expect(api.agentSend).not.toHaveBeenCalled();
  expect(api.providersList).not.toHaveBeenCalled();
  for (const name of ['新建对话','添加附件','引用文稿修订','模型设置','快捷指令','移除修订引用']) {
    expect(screen.queryByRole('button',{name})).toBeNull();
  }
  fireEvent.click(button('已发布的文稿'));
  expect(field.value).toBe('文稿');
  fireEvent.click(button('发送'));
  await waitFor(()=>expect(api.agentSend).toHaveBeenCalledWith('session',{text:'文稿'}));
});

it('does not remount the active turn when the conversation list opens', async () => {
  const api = connect({draft:'保留范围'});
  const threads = [
    {taskId:'task',sessionId:'session',title:'应收分析',shared:false},
    {taskId:'other',sessionId:'another',title:'其他任务内容',shared:true},
  ];
  Object.assign(api, {agentThreads:async()=>ok(threads), agentThreadCreate:vi.fn()});
  const {rerender}=render(<ConversationPane {...props}/>);
  const field = await input();
  rerender(<ConversationPane {...props} expanded/>);
  const list = await screen.findByRole('navigation',{name:'当前任务的对话'});
  expect(list.textContent).not.toContain('其他任务内容');
  expect(within(list).getByRole('button',{name:/应收分析/}).getAttribute('aria-current')).toBe('true');
  expect(await input()).toBe(field);
  expect(field.value).toBe('保留范围');
  expect(api.agentHistory).toHaveBeenCalledTimes(1);
});

it('allows drafting while the model catalogue is empty and avoids a failed send', async () => {
  const api = connect();
  Object.assign(api, {providersList:async () => ok({providers:[]})});
  render(<ConversationPane {...props}/>);
  const field = await input();
  await screen.findByText(/暂无可用模型/);
  change(field,'请检查本期预算');
  fireEvent.keyDown(field, {key:'Enter'});
  expect((button('发送') as HTMLButtonElement).disabled).toBe(true);
  expect(api.agentSend).not.toHaveBeenCalled();
  expect(field.value).toBe('请检查本期预算');
});

it('keeps automatic draft routing distinct from explicitly pinning a model', async () => {
  const api = connect();
  const current = await api.providersList();
  api.providersList.mockResolvedValue(ok({...current.value, routes: {draft:{provider:'local',model:'a'}}}));
  render(<ConversationPane {...props} purpose="draft"/>);
  const box = await input();
  const picker = await screen.findByRole('combobox', {name:'对话模型'}) as HTMLSelectElement;
  expect(picker.selectedOptions[0].textContent).toContain('文稿生成 · 本地 · 模型 A');
  change(box, '改写');
  fireEvent.keyDown(box, {key:'Enter'});
  expect(api.agentSend).toHaveBeenCalledWith('session', {text:'改写', purpose:'draft'});
  await waitFor(() => expect(box.value).toBe(''));
  api.emit({type:'end',pending:0});
  change(picker, '1');
  change(box, '复核');
  fireEvent.keyDown(box, {key:'Enter'});
  expect(api.agentSend).toHaveBeenLastCalledWith('session',
    {text:'复核',purpose:'draft',provider:'local',model:'b'});
  await waitFor(() => expect(box.value).toBe(''));
});

it('requires an explicit choice when there is no active default or purpose assignment', async () => {
  const api = connect();
  Object.assign(api, {providersList:async()=>ok({providers:[{id:'p',label:'服务',
    models:[{modelId:'a',label:'示例'}]}],routes:{},selected:null})});
  render(<ConversationPane {...props} purpose="analysis"/>);
  const box = await input();
  await screen.findByText('请选择对话模型');
  change(box, '核对');
  fireEvent.keyDown(box, {key:'Enter'});
  await screen.findByText('请先选择对话模型。');
  expect(api.agentSend).not.toHaveBeenCalled();
  expect(box.value).toBe('核对');
});
