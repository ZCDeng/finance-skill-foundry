// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AnalysisRun, Bridge } from '../src/bridge.js';
import { PreferencesProvider } from '../src/components/Preferences.js';
import { DashboardView, useDashboard } from '../src/views/analysis/Dashboard.js';
import { cardSignature, DashboardPinContext, figureDraft, matchingRows, splitDisplay, type CardDraft, type Dashboard, type DashboardCard } from '../src/views/analysis/dashboardModel.js';
import { newerRun, TEMPLATES } from '../src/views/analysis/dashboardTemplates.js';
import { scenarioAt, scenarioBase } from '../src/views/analysis/dashboardScenario.js';
import { ASK_EVENT, ASK_PROMPTS } from '../src/views/guide/ask.js';
import { BusinessResultView } from '../src/views/analysis/BusinessResultView.js';
import type { FigureSourceContext } from '../src/views/analysis/figureSourceInfo.js';
import fixture from './fixtures/collection-health-run.json';

// A collection_health run on a property group's dashboard and ten city companies of its 11·城市公司明细表.
const health = fixture as unknown as AnalysisRun;

const template = (id: string) => TEMPLATES.find((row) => row.id === id)!;

const varianceRow = (metric: string, actual: string, baseline: string, contribution: string) => ({
  organization: '华东', period: '2026-08', unit: '万元', metric, actual, baseline, amount_change: contribution, profit_impact: contribution,
  contribution, ratio: '0', comparison_status: 'complete',
});
const variance: AnalysisRun = {
  id: 'e'.repeat(32), task_id: 't'.repeat(32), schema_version: 1, created_at: '2026-10-08T00:00:00Z', analysis_id: 'b'.repeat(32),
  execution_status: 'succeeded', reproducibility_status: 'reproducible', review_status: 'unreviewed', publication_status: 'draft', input_hashes: {}, engine: 'finance',
  result: {
    method: 'revenue_minus_cost_minus_expense', comparison: { actual_scenario: 'actual', baseline_scenario: 'budget' },
    columns: Object.keys(varianceRow('revenue', '1', '1', '1')).map((name) => ({ name, type: 'VARCHAR' })),
    rows: [varianceRow('revenue', '120', '100', '20'), varianceRow('cost', '70', '60', '-10'), varianceRow('expense', '20', '15', '-5'), varianceRow('profit', '30', '25', '5')],
    row_count: 4, truncated: false,
  } as AnalysisRun['result'],
};

function mount(handler: (command: string, spec: Record<string, unknown>) => unknown) {
  const financeCall = vi.fn(async (_task: string, command: string, spec?: Record<string, unknown>) => {
    try {
      return { ok: true, value: handler(command, spec ?? {}) };
    } catch (failure) {
      return { ok: false, message: (failure as Error).message };
    }
  });
  (globalThis as { foundry?: Partial<Bridge> }).foundry = { financeCall: financeCall as unknown as Bridge['financeCall'] };
  return financeCall;
}

/** A backend stand-in that keeps the board as the real one does: ids for new cards, a version per save. */
function boardBackend(initial: DashboardCard[] = []) {
  let version = 0;
  let board: Dashboard | null = initial.length ? { id: 'v0', parent_id: null, created_at: '2026-10-10T00:00:00Z', cards: initial } : null;
  const financeCall = mount((command, spec) => {
    if (command === 'dashboard-read') return { dashboard: board };
    if (command === 'dashboard-save') {
      if ((spec.parent_id ?? null) !== (board?.id ?? null)) throw new Error('the dashboard changed since it was read; read it again');
      version += 1;
      const cards = (spec.cards as (Omit<DashboardCard, 'id' | 'template' | 'note' | 'proposed_by' | 'accepted'> & Partial<DashboardCard>)[]).map((card, index) => ({
        template: null, note: null, proposed_by: 'manager' as const, ...card, id: card.id ?? `card-${version}-${index}`,
        accepted: card.state === 'accepted'
          ? card.accepted ?? { run_id: card.run_id, at: '2026-10-10T09:00:00Z', ...(card.accepted_by ? { by: card.accepted_by } : {}) } : null,
      }));
      board = { id: `v${version}`, parent_id: board?.id ?? null, created_at: '2026-10-10T00:00:00Z', cards };
      return board;
    }
    throw new Error(`unexpected ${command}`);
  });
  return { financeCall, board: () => board };
}

const card = (overrides: Partial<DashboardCard>): DashboardCard => ({
  id: 'c1', kind: 'figure', title: '距生死线（本年账单收缴率）', state: 'pinned', run_id: health.id, template: 'collection', note: null, proposed_by: 'manager', accepted: null,
  select: { match: { entity: '集团', metric_key: 'collection_gap', scenario: '本期' }, column: 'value' },
  ...overrides,
});

afterEach(() => { cleanup(); delete (globalThis as { foundry?: unknown }).foundry; });

describe('the ready boards', () => {
  it('lays 回款健康 over the group\'s figures and ranks the detail table worst first', () => {
    const cards = template('collection').cards([health]);
    expect(cards.filter((row) => row.kind === 'figure').map((row) => row.title)).toEqual(['距生死线（本年账单收缴率）', '距生死线（综合收缴率，含清欠）', '生死线收缴率']);
    const rank = cards.find((row) => row.kind === 'rank')!;
    expect(rank.select).toMatchObject({ match: { metric_key: 'collection_gap', scenario: '本期', entity_origin: 'table' }, order: 'asc', reference: { value: '0', label: '生死线' } });
  });

  it('ranks 城市公司 only on measures at least two units carry, and shares the 距生死线 ranking with 回款健康', () => {
    const city = template('city').cards([health]);
    expect(city.map((row) => row.title)).toEqual(['风险雷达得分（从高到低）', '各主体距生死线（从低到高）', '减值占毛利（从高到低）']);
    const shared = template('collection').cards([health]).find((row) => row.kind === 'rank')!;
    expect(city.map(cardSignature)).toContain(cardSignature(shared));
  });

  it('draws 月度经营\'s profit bridge from a variance result and waits for a calculation when there is none', () => {
    const operating = template('operating').cards([variance]);
    expect(operating).toEqual([expect.objectContaining({ kind: 'bridge', run_id: variance.id, select: { match: {} } })]);
    expect(template('operating').cards([])).toEqual([]);
  });
});

describe('a figure pinned from a result', () => {
  const rows = [
    { metric_key: 'revenue', period: '2026-08', organization: '华东', actual: '120', budget: '100' },
    { metric_key: 'revenue', period: '2026-08', organization: '华南', actual: '80', budget: '90' },
  ];
  const run = { ...variance, id: 'r'.repeat(32), engine: 'sql', result: { columns: [], rows, row_count: 2, truncated: false } } as AnalysisRun;

  it('names its row by what the row measures, for whom and when', () => {
    const draft = figureDraft(run, rows[1], 'actual', '收入 · 华南')!;
    expect(draft.select).toEqual({ match: { metric_key: 'revenue', organization: '华南', period: '2026-08' }, column: 'actual' });
    expect(matchingRows(rows, draft.select.match)).toEqual([rows[1]]);
  });

  it('is refused when nothing tells its row from the others', () => {
    const twins = { ...run, result: { ...run.result!, rows: [rows[0], { ...rows[0] }] } } as AnalysisRun;
    expect(figureDraft(twins, rows[0], 'actual', '收入')).toBeNull();
  });

  it('splits a figure from the unit its run wrote beside it', () => {
    expect(splitDisplay('-3.22 个百分点')).toEqual({ figure: '-3.22', unit: '个百分点' });
    expect(splitDisplay('+1,234.50 万元')).toEqual({ figure: '1,234.50', unit: '万元' });
  });

  it('offers 钉到看板 from a KPI card\'s source and pins the KPI there', async () => {
    const pin = vi.fn(async (_draft: CardDraft) => '已钉到看板，等你在「看板」页认可。');
    const source: FigureSourceContext = { run, datasets: [], superseded: new Set() };
    render(<DashboardPinContext.Provider value={{ pin }}><BusinessResultView run={run} source={source} /></DashboardPinContext.Provider>);
    const cards = screen.getByLabelText('关键指标');
    fireEvent.click(within(cards).getAllByRole('button', { name: /实际 .*查看来源/ })[0]);
    fireEvent.click(await screen.findByRole('button', { name: /钉到看板/ }));
    await waitFor(() => expect(pin).toHaveBeenCalledTimes(1));
    expect(pin.mock.calls[0][0]).toMatchObject({ kind: 'figure', state: 'pinned', run_id: run.id, select: { column: 'actual' } });
    expect(await screen.findByText('已钉到看板，等你在「看板」页认可。')).toBeTruthy();
  });
});

describe('the board', () => {
  function Board(extra: Partial<Parameters<typeof DashboardView>[0]>) {
    const state = useDashboard('t');
    return <DashboardView state={state} runs={[health, variance]} analyses={[]} datasets={[]} readOnly={false} {...extra} />;
  }
  const view = async (extra: Partial<Parameters<typeof DashboardView>[0]> = {}) => {
    render(<Board {...extra} />);
    await waitFor(() => expect(screen.queryByText('正在读取看板…')).toBeNull());
  };

  it('hands off the selected original cell and reports a rejected assistant queue', async () => {
    const onAsk = vi.fn().mockRejectedValue(new Error('队列已满'));
    boardBackend([card({})]);
    await view({ onAsk });
    fireEvent.click(screen.getByRole('button', { name: '核对这张卡' }));
    const row = health.result!.rows!.findIndex(item => item.entity === '集团' && item.metric_key === 'collection_gap' && item.scenario === '本期');
    expect(row).toBeGreaterThanOrEqual(0);
    expect(onAsk).toHaveBeenCalledWith(expect.any(String), { kind: 'run', runId: health.id, row, column: 'value' });
    expect(await screen.findByText('队列已满')).toBeTruthy();
  });

  it('does not offer assistant references to a read-only board', async () => {
    boardBackend([card({ state: 'accepted' })]);
    await view({ readOnly: true, onAsk: vi.fn() });
    expect(screen.queryByRole('button', { name: '核对这张卡' })).toBeNull();
  });

  it('starts from a template and saves its cards as waiting for the manager', async () => {
    const backend = boardBackend();
    await view();
    expect(screen.getByRole('heading', { name: '还没有看板' })).toBeTruthy();
    const row = screen.getByText('回款健康').closest('li')!;
    fireEvent.click(within(row).getByRole('button', { name: /添加 7 张卡/ }));
    await waitFor(() => expect(backend.board()?.cards).toHaveLength(7));
    expect(backend.board()!.cards.every((row) => row.state === 'pinned')).toBe(true);
    // 回款情景, 倒推 and the sensitivity grid are what-ifs: on the board, never waiting to be accepted.
    expect(await screen.findByText('共 7 张 · 已认可 0 张 · 待认可 4 张 · 情景 3 张')).toBeTruthy();
    expect(backend.board()!.cards.slice(-2).map((row) => [row.kind, row.select])).toEqual([
      ['goal', { match: { entity: '集团', scenario: '本期' }, goal: 'collection' }], ['sensitivity', { match: { entity: '集团', scenario: '本期' } }]]);
    // A figure card opens its source like the result page does.
    const gap = screen.getByRole('article', { name: '距生死线（本年账单收缴率）' });
    expect(within(gap).getByRole('button', { name: /查看来源/ })).toBeTruthy();
    expect(within(gap).getByText('红')).toBeTruthy();
    expect(screen.getByRole('img', { name: /^各主体距生死线（从低到高）：兰州城市公司 -6.94/ })).toBeTruthy();
  });

  it('lets the manager accept one card, and all of them after a confirmation', async () => {
    const backend = boardBackend([card({}), card({ id: 'c2', kind: 'rank', title: '风险雷达得分（从高到低）', template: 'city',
      select: { match: { metric_key: 'risk_score', scenario: '本期', entity_origin: 'table' }, label: 'entity', column: 'value', order: 'desc', limit: 10 } }),
      card({ id: 's1', kind: 'scenario', title: '回款情景', select: { match: { entity: '集团', scenario: '本期' } } })]);
    await view();
    fireEvent.click(within(screen.getByRole('article', { name: '距生死线（本年账单收缴率）' })).getByRole('button', { name: '认可' }));
    await waitFor(() => expect(backend.board()?.cards[0].state).toBe('accepted'));
    fireEvent.click(await screen.findByRole('button', { name: '全部认可（1 张）' }));
    fireEvent.click(await screen.findByRole('button', { name: '全部认可' }));
    // The what-if stays as it was: the backend refuses to accept it, and would refuse the whole save with it.
    await waitFor(() => expect(backend.board()?.cards.map((row) => row.state)).toEqual(['accepted', 'accepted', 'pinned']));
  });

  it('accepts under the current person\'s 署名 and says who accepted on the card', async () => {
    const backend = boardBackend([card({})]);
    const people = [{ id: 'p1', name: '张三', role: 'manager' as const, signature: '财务部 张三' }];
    Object.assign((globalThis as { foundry?: Partial<Bridge> }).foundry!, {
      preferencesGet: vi.fn(async () => ({ ok: true, value: { technical: false, brief_open: true, start: 'overview', samples_read: [], skipped_steps: {}, people, current_person: 'p1', tried: [], tips_open: true } })),
      preferencesSet: vi.fn(),
    });
    render(<PreferencesProvider><Board /></PreferencesProvider>);
    const gap = await screen.findByRole('article', { name: '距生死线（本年账单收缴率）' });
    await waitFor(() => expect((globalThis as { foundry?: Partial<Bridge> }).foundry!.preferencesGet).toHaveBeenCalled());
    await act(async () => {});
    fireEvent.click(within(gap).getByRole('button', { name: '认可' }));
    await waitFor(() => expect(backend.board()?.cards[0].accepted).toMatchObject({ by: '财务部 张三' }));
    const save = backend.financeCall.mock.calls.find(([, command]) => command === 'dashboard-save')!;
    expect((save[2]!.cards as DashboardCard[])[0].accepted_by).toBe('财务部 张三');
    expect(await within(screen.getByRole('article', { name: '距生死线（本年账单收缴率）' })).findByText(/财务部 张三 认可$/)).toBeTruthy();
  });

  it('shows the assistant\'s proposals apart until the manager pins them', async () => {
    const backend = boardBackend([card({ state: 'explore', proposed_by: 'assistant', note: '集团已经低于生死线' })]);
    await view();
    const proposals = screen.getByRole('region', { name: '助手提议' });
    expect(within(proposals).getByText('集团已经低于生死线')).toBeTruthy();
    fireEvent.click(within(proposals).getByRole('button', { name: /钉住/ }));
    await waitFor(() => expect(backend.board()?.cards[0].state).toBe('pinned'));
  });

  it('marks a card read from a replaced file and offers no change on an archived task', async () => {
    boardBackend([card({ state: 'accepted', accepted: { run_id: health.id, at: '2026-10-10T09:00:00Z' } })]);
    const read = { ...health, bindings: { kpi: 'd'.repeat(32) } } as AnalysisRun;
    await view({ runs: [read], superseded: ['d'.repeat(32)], readOnly: true });
    const gap = screen.getByRole('article', { name: '距生死线（本年账单收缴率）' });
    expect(within(gap).getByText('资料已更新，待重算')).toBeTruthy();
    expect(within(gap).queryByRole('button', { name: /认可|移除/ })).toBeNull();
  });

  it('moves a template card to a newer result of the same calculation and asks for acceptance again', async () => {
    const backend = boardBackend([card({ state: 'accepted', accepted: { run_id: health.id, at: '2026-10-10T09:00:00Z' } })]);
    const newer = { ...health, id: 'n'.repeat(32), created_at: '2026-10-10T08:00:00Z' } as AnalysisRun;
    expect(newerRun(card({}), [health, newer])?.id).toBe(newer.id);
    expect(newerRun(card({ template: null }), [health, newer])).toBeUndefined();
    await view({ runs: [health, newer] });
    fireEvent.click(screen.getByRole('button', { name: '换成新结果（1 张）' }));
    await waitFor(() => expect(backend.board()?.cards[0]).toMatchObject({ run_id: newer.id, state: 'pinned' }));
  });

  it('reads the board again and makes the change once more when it changed since it was read', async () => {
    const backend = boardBackend([card({})]);
    const { result } = renderHook(() => useDashboard('t'));
    await waitFor(() => expect(result.current.loaded).toBe(true));
    // The assistant proposed a card in between: the board on disk moved on.
    const { financeCall } = backend;
    await financeCall('t', 'dashboard-save', { parent_id: 'v0', cards: [card({}), card({ id: undefined, kind: 'rank', title: '风险雷达', template: 'city',
      select: { match: { metric_key: 'risk_score', scenario: '本期', entity_origin: 'table' }, label: 'entity', column: 'value', order: 'desc', limit: 10 } })] });
    await act(async () => { expect(await result.current.pin({ kind: 'bridge', title: '利润桥', state: 'pinned', run_id: variance.id, select: { match: {} } })).toMatch(/已钉到看板/); });
    expect(backend.board()?.cards.map((row) => row.kind)).toEqual(['figure', 'rank', 'bridge']);
  });
});

describe('the board on newer files and from last month', () => {
  const newer = { ...health, id: 'n'.repeat(32), created_at: '2026-10-10T08:00:00Z' } as AnalysisRun;
  const recomputed = (changed: boolean) => ({
    at: '2026-10-10T09:00:00Z', from_run_id: health.id, was_accepted: true, months: ['2026-08', '2026-09'] as [string, string],
    before: { value: '-3.22', display: '-3.22 个百分点', level: 'red', unit: '百分点' }, after: { value: '-2.94', display: '-2.94 个百分点', level: 'red', unit: '百分点' },
    changed, change: changed ? '级别 黄 → 红' : '+0.28 个百分点', adjusted: ['已过月数 8 → 9'], manual: [], carried_from: null,
  });
  function Board({ canRecompute = true, onRecomputed }: { canRecompute?: boolean; onRecomputed?(): void }) {
    const state = useDashboard('t', { canRecompute, onRecomputed });
    return <DashboardView state={state} runs={[health, newer]} analyses={[]} datasets={[]} readOnly={false} />;
  }

  it('recomputes the cards whose files are newer as soon as the board is read, and says what moved', async () => {
    let board: Dashboard = { id: 'v0', parent_id: null, created_at: '2026-10-10T00:00:00Z',
      cards: [card({ state: 'accepted', accepted: { run_id: health.id, at: '2026-10-09T09:00:00Z' } })] };
    const financeCall = mount((command, spec) => {
      if (command === 'dashboard-read') return { dashboard: board, recompute: { ready: board.cards[0].run_id === health.id ? 1 : 0 } };
      if (command === 'dashboard-recompute') {
        expect(spec).toEqual({ parent_id: 'v0' });
        board = { ...board, id: 'v1', parent_id: 'v0', cards: [card({ run_id: newer.id, recomputed: recomputed(true) })] };
        return { dashboard: board, recomputed: ['c1'], failed: [] };
      }
      throw new Error(`unexpected ${command}`);
    });
    const onRecomputed = vi.fn();
    render(<Board onRecomputed={onRecomputed} />);
    expect(await screen.findByText('资料有更新，已按新资料重算 1 张卡，其中 1 张有明显变化，等你重新认可。')).toBeTruthy();
    const gap = screen.getByRole('article', { name: '距生死线（本年账单收缴率）' });
    expect(within(gap).getByText('按 2026 年 9 月的资料重算')).toBeTruthy();
    expect(within(gap).getByText('有变化')).toBeTruthy();
    expect(within(gap).getByText('上次 -3.22 个百分点 · 级别 黄 → 红')).toBeTruthy();
    expect(within(gap).getByText('已过月数 8 → 9')).toBeTruthy();
    expect(onRecomputed).toHaveBeenCalledTimes(1);
    expect(financeCall.mock.calls.filter(([, command]) => command === 'dashboard-recompute')).toHaveLength(1);
  });

  it('leaves an archived task\'s board as it was read', async () => {
    const financeCall = mount((command) => {
      if (command === 'dashboard-read') return { dashboard: { id: 'v0', parent_id: null, created_at: '2026-10-10T00:00:00Z', cards: [card({})] }, recompute: { ready: 1 } };
      throw new Error(`unexpected ${command}`);
    });
    render(<Board canRecompute={false} />);
    expect(await screen.findByRole('article', { name: '距生死线（本年账单收缴率）' })).toBeTruthy();
    expect(financeCall.mock.calls.map(([, command]) => command)).not.toContain('dashboard-recompute');
  });

  it('says why a card could not be recomputed', async () => {
    mount((command) => {
      if (command === 'dashboard-read') {
        return { dashboard: { id: 'v0', parent_id: null, created_at: '2026-10-10T00:00:00Z',
          cards: [card({ recompute_failed: { at: '2026-10-10T09:00:00Z', reason: '计算里写着 2026-08，换到 2026-09 会算错，要你重新计算' } })] }, recompute: { ready: 0 } };
      }
      throw new Error(`unexpected ${command}`);
    });
    render(<Board />);
    expect(await screen.findByText('没能按新资料重算：计算里写着 2026-08，换到 2026-09 会算错，要你重新计算')).toBeTruthy();
  });

  it('carries last month\'s board onto an empty one and lists what is still missing elsewhere', async () => {
    let board: Dashboard | null = null;
    const financeCall = mount((command, spec) => {
      if (command === 'dashboard-read') return { dashboard: board, recompute: { ready: 0 } };
      if (command === 'dashboard-carry' && !spec.from_task_id) {
        return { offers: [
          { task_id: 'aug', title: '华宸 8 月月结', period: '2026-08', cards: 3, ready: 3, missing: [] },
          { task_id: 'jul', title: '华宸 7 月月结', period: '2026-07', cards: 2, ready: 0, missing: ['01·核心指标看板'] },
        ] };
      }
      if (command === 'dashboard-carry') {
        expect(spec).toEqual({ from_task_id: 'aug' });
        board = { id: 'v1', parent_id: null, created_at: '2026-10-10T00:00:00Z',
          cards: [card({ run_id: newer.id, recomputed: { ...recomputed(false), carried_from: { task_id: 'aug', title: '华宸 8 月月结' } } })] };
        return { dashboard: board, carried: ['c1'], failed: [{ card_id: 'c2', title: '利润桥', reason: '这个任务里还没有：预算' }] };
      }
      throw new Error(`unexpected ${command}`);
    });
    render(<Board />);
    const offers = await screen.findByRole('region', { name: '从别的任务带过来' });
    const july = within(offers).getByText('华宸 7 月月结 · 2026 年 7 月').closest('li')!;
    expect(within(july).getByText('还缺：01·核心指标看板。先加入资料并确认表结构。')).toBeTruthy();
    expect((within(july).getByRole('button', { name: /带过来/ }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(within(offers).getByRole('button', { name: /带过来并重算（3 张）/ }));
    expect(await screen.findByText('已从「华宸 8 月月结」带过来 1 张卡，按这个任务的资料重算好了，没有明显变化，等你认可。')).toBeTruthy();
    expect(screen.getByText('「利润桥」：这个任务里还没有：预算')).toBeTruthy();
    const gap = screen.getByRole('article', { name: '距生死线（本年账单收缴率）' });
    expect(within(gap).getByText('按 2026 年 9 月的资料重算')).toBeTruthy();
    expect(financeCall.mock.calls.filter(([, command]) => command === 'dashboard-carry')).toHaveLength(2);
  });

  const failedNine = Array.from({ length: 9 }, (_, index) => ({ run_id: health.id, card_id: `aug-${index}`, title: `8 月卡 ${index + 1}`,
    code: 'period_literal', reason: '计算把期间固定为 2026-08，需要绑定本期期间。' }));
  const attemptNine = { from_task_id: 'aug', from_title: '华宸 8 月月结', target_period: '2026-09', failed: failedNine };

  it('keeps missing files apart from calculations needing repair in the carry preflight', async () => {
    mount((command) => {
      if (command === 'dashboard-read') return { dashboard: null };
      if (command === 'dashboard-carry') return { offers: [{ task_id: 'aug', title: '华宸 8 月月结', period: '2026-08', cards: 9, ready: 0,
        missing: ['ledger'], blocked: [{ run_id: health.id, card_ids: failedNine.map((item) => item.card_id), titles: failedNine.map((item) => item.title),
          code: 'missing_files', reason: '这个任务里还没有：ledger' }] }] };
      throw new Error(`unexpected ${command}`);
    });
    render(<Board />);
    const offers = await screen.findByRole('region', { name: '从别的任务带过来' });
    expect(within(offers).getByText('9 张卡 · 可直接重算 0 张 · 缺资料 9 张')).toBeTruthy();
    expect(within(offers).queryByText(/计算需修复/)).toBeNull();
    expect(within(offers).queryByRole('button', { name: '让助手修复计算' })).toBeNull();
    expect(within(offers).getByRole('button', { name: '重新检查' })).toBeTruthy();
  });

  it('keeps missing-file failures recoverable without offering algorithm repair', async () => {
    mount((command) => {
      if (command === 'dashboard-read') return { dashboard: null, carry_attempt: { ...attemptNine,
        failed: failedNine.map((item) => ({ ...item, code: 'missing_files', reason: '这个任务里还没有：ledger' })) } };
      throw new Error(`unexpected ${command}`);
    });
    render(<Board />);
    const recovery = await screen.findByRole('region', { name: '继续带入看板' });
    expect(within(recovery).queryByRole('button', { name: '让助手修复计算' })).toBeNull();
    expect(within(recovery).getByText('先补齐同名资料并确认表结构，再继续带入。')).toBeTruthy();
    expect(within(recovery).getByRole('button', { name: '继续带入剩余卡（9 张）' })).toBeTruthy();
  });

  it('shows a carry preflight failure and lets the manager check again', async () => {
    let checks = 0;
    mount((command) => {
      if (command === 'dashboard-read') return { dashboard: null };
      if (command === 'dashboard-carry') {
        checks += 1;
        if (checks === 1) throw new Error('无法读取原看板');
        return { offers: [{ task_id: 'aug', title: '华宸 8 月月结', period: '2026-08', cards: 9, ready: 9, missing: [] }] };
      }
      throw new Error(`unexpected ${command}`);
    });
    render(<Board />);
    expect(await screen.findByRole('alert')).toHaveProperty('textContent', '无法读取原看板');
    fireEvent.click(screen.getByRole('button', { name: '重新检查' }));
    expect(await screen.findByRole('button', { name: '带过来并重算（9 张）' })).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(checks).toBe(2);
  });

  it('shows all nine successfully carried cards as waiting for the manager', async () => {
    let board: Dashboard | null = null;
    mount((command, spec) => {
      if (command === 'dashboard-read') return { dashboard: board };
      if (command === 'dashboard-carry' && !spec.from_task_id) return { offers: [{ task_id: 'aug', title: '华宸 8 月月结', period: '2026-08', cards: 9, ready: 9, missing: [], blocked: [] }] };
      if (command === 'dashboard-carry') {
        board = { id: 'sep', parent_id: null, created_at: '2026-10-10T00:00:00Z', cards: failedNine.map((item) => card({
          id: `sep-${item.card_id}`, title: item.title, run_id: newer.id,
          recomputed: { ...recomputed(false), carried_from: { task_id: 'aug', title: '华宸 8 月月结' } },
        })) };
        return { dashboard: board, carried: board.cards.map((item) => item.id), failed: [], carry_attempt: { ...attemptNine, failed: [] } };
      }
      throw new Error(`unexpected ${command}`);
    });
    render(<Board />);
    fireEvent.click(await screen.findByRole('button', { name: '带过来并重算（9 张）' }));
    expect(await screen.findByText('共 9 张 · 已认可 0 张 · 待认可 9 张')).toBeTruthy();
    expect(screen.getAllByRole('article')).toHaveLength(9);
    expect(screen.getAllByText('按 2026 年 9 月的资料重算')).toHaveLength(9);
    expect(screen.queryByRole('region', { name: '继续带入看板' })).toBeNull();
  });

  it('preflights nine cards sharing one calculation as blocked even when their files are present', async () => {
    const financeCall = mount((command) => {
      if (command === 'dashboard-read') return { dashboard: null };
      if (command === 'dashboard-carry') return { offers: [{ task_id: 'aug', title: '华宸 8 月月结', period: '2026-08',
        target_period: '2026-09', cards: 9, ready: 0, missing: [], blocked: [{ run_id: health.id, card_ids: failedNine.map((item) => item.card_id),
          titles: failedNine.map((item) => item.title), code: 'period_literal', reason: failedNine[0].reason }] }] };
      throw new Error(`unexpected ${command}`);
    });
    render(<Board />);
    const offers = await screen.findByRole('region', { name: '从别的任务带过来' });
    expect(within(offers).getByText('9 张卡 · 可直接重算 0 张 · 计算需修复 9 张')).toBeTruthy();
    expect(within(offers).getByText('1 项计算影响 9 张卡。')).toBeTruthy();
    expect(within(offers).getByText(failedNine[0].reason)).toBeTruthy();
    expect((within(offers).getByRole('button', { name: '带过来' }) as HTMLButtonElement).disabled).toBe(true);
    expect(financeCall.mock.calls.filter(([, command, spec]) => command === 'dashboard-carry' && spec?.from_task_id)).toHaveLength(0);
  });

  it('uses the recorded repair path without claiming a previous task run as local evidence', async () => {
    const onAsk = vi.fn().mockRejectedValueOnce(new Error('暂未接收修复请求'));
    mount(command => {
      if (command === 'dashboard-read') return { dashboard: null, carry_attempt: attemptNine };
      throw new Error('不应改变带入状态');
    });
    function Recovery() {
      const state = useDashboard('t');
      return <DashboardView state={state} runs={[]} analyses={[]} datasets={[]} readOnly={false} onAsk={onAsk} />;
    }
    render(<Recovery />);
    fireEvent.click(await screen.findByRole('button', { name: '让助手修复计算' }));
    expect(await screen.findByText('暂未接收修复请求')).toBeTruthy();
    expect(onAsk).toHaveBeenCalledWith(expect.stringMatching(/dashboard_repair_read.*dashboard_repair_propose/), undefined);
    expect(screen.getByRole('region', { name: '继续带入看板' })).toBeTruthy();
  });

  it('persists a blocked offer before asking the assistant to repair its authorized calculation', async () => {
    let attempted = false;
    const financeCall = mount((command, spec) => {
      if (command === 'dashboard-read') return { dashboard: null };
      if (command === 'dashboard-carry' && !spec.from_task_id) return { offers: [{ task_id: 'aug', title: '华宸 8 月月结', period: '2026-08',
        target_period: '2026-09', cards: 9, ready: 0, missing: [], blocked: [{ run_id: health.id, card_ids: failedNine.map((item) => item.card_id),
          titles: failedNine.map((item) => item.title), code: 'period_literal', reason: failedNine[0].reason }] }] };
      if (command === 'dashboard-carry') { attempted = true; return { dashboard: null, carried: [], failed: failedNine, carry_attempt: attemptNine }; }
      throw new Error(`unexpected ${command}`);
    });
    const requestedAfterAttempt: boolean[] = [];
    const question = () => { requestedAfterAttempt.push(attempted); };
    window.addEventListener(ASK_EVENT, question);
    try {
      render(<Board />);
      fireEvent.click(await screen.findByRole('button', { name: '让助手修复计算' }));
      await waitFor(() => expect(requestedAfterAttempt).toEqual([true]));
      expect(financeCall.mock.calls.filter(([, command, spec]) => command === 'dashboard-carry' && spec?.from_task_id)).toHaveLength(1);
      expect(screen.getByRole('region', { name: '继续带入看板' })).toBeTruthy();
    } finally { window.removeEventListener(ASK_EVENT, question); }
  });

  it('does not ask for cross-task algorithm repair if the carry attempt could not be saved', async () => {
    mount((command, spec) => {
      if (command === 'dashboard-read') return { dashboard: null };
      if (command === 'dashboard-carry' && !spec.from_task_id) return { offers: [{ task_id: 'aug', title: '华宸 8 月月结', period: '2026-08',
        cards: 9, ready: 0, missing: [], blocked: [{ run_id: health.id, card_ids: failedNine.map((item) => item.card_id),
          titles: failedNine.map((item) => item.title), code: 'period_literal', reason: failedNine[0].reason }] }] };
      if (command === 'dashboard-carry') throw new Error('无法保存带入记录');
      throw new Error(`unexpected ${command}`);
    });
    const question = vi.fn();
    window.addEventListener(ASK_EVENT, question);
    try {
      render(<Board />);
      fireEvent.click(await screen.findByRole('button', { name: '让助手修复计算' }));
      expect(await screen.findByRole('alert')).toHaveProperty('textContent', '无法保存带入记录');
      expect(question).not.toHaveBeenCalled();
    } finally { window.removeEventListener(ASK_EVENT, question); }
  });

  it('keeps an all-blocked carry recoverable after dismissal and a fresh read, and asks once for its shared run', async () => {
    let attempted = false;
    mount((command, spec) => {
      if (command === 'dashboard-read') return { dashboard: null, carry_attempt: attempted ? attemptNine : null };
      if (command === 'dashboard-carry' && !spec.from_task_id) return { offers: [{ task_id: 'aug', title: '华宸 8 月月结', period: '2026-08', cards: 9, ready: 9, missing: [] }] };
      if (command === 'dashboard-carry') { attempted = true; return { dashboard: null, carried: [], failed: failedNine, carry_attempt: attemptNine }; }
      throw new Error(`unexpected ${command}`);
    });
    const mounted = render(<Board />);
    fireEvent.click(await screen.findByRole('button', { name: '带过来并重算（9 张）' }));
    expect(await screen.findByRole('region', { name: '继续带入看板' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '知道了' }));
    expect(screen.getByRole('region', { name: '继续带入看板' })).toBeTruthy();
    mounted.unmount();
    render(<Board />);
    const recovery = await screen.findByRole('region', { name: '继续带入看板' });
    expect(within(recovery).getByText('1 项计算影响 9 张卡。')).toBeTruthy();
    const question = vi.fn();
    window.addEventListener(ASK_EVENT, question);
    try {
      fireEvent.click(within(recovery).getByRole('button', { name: '让助手修复计算' }));
      const text = (question.mock.calls[0][0] as CustomEvent<string>).detail;
      expect(text).toContain('来源任务 aug');
      expect(text).toContain('2026-09');
      expect(text.split(health.id)).toHaveLength(2);
      expect(text).toContain('保留历史记录');
      expect(text).toContain('待经理重新认可');
      expect(text).toContain('dashboard_repair_read');
      expect(text).toContain('dashboard_repair_propose');
      expect(text).toContain('period_binding');
      expect(text).toContain('由经理点「继续带入剩余卡」完成');
    } finally { window.removeEventListener(ASK_EVENT, question); }
  });

  it('continues a partially carried board without removing successful cards or accepting the new results', async () => {
    const first = card({ id: 'done-1', title: '已带入的卡', run_id: newer.id, recomputed: recomputed(false) });
    let board: Dashboard = { id: 'v1', parent_id: null, created_at: '2026-10-10T00:00:00Z', cards: [first] };
    let failed = failedNine.slice(0, 2);
    const financeCall = mount((command, spec) => {
      if (command === 'dashboard-read') return { dashboard: board, carry_attempt: { ...attemptNine, failed } };
      if (command === 'dashboard-carry') {
        expect(spec).toEqual({ from_task_id: 'aug' });
        board = { ...board, id: 'v2', parent_id: 'v1', cards: [first,
          card({ id: 'new-1', title: failed[0].title, run_id: newer.id }), card({ id: 'new-2', title: failed[1].title, run_id: newer.id })] };
        failed = [];
        return { dashboard: board, carried: ['new-1', 'new-2'], failed: [], carry_attempt: { ...attemptNine, failed: [] } };
      }
      throw new Error(`unexpected ${command}`);
    });
    render(<Board />);
    const recovery = await screen.findByRole('region', { name: '继续带入看板' });
    fireEvent.click(within(recovery).getByRole('button', { name: '继续带入剩余卡（2 张）' }));
    expect(await screen.findByText('共 3 张 · 已认可 0 张 · 待认可 3 张')).toBeTruthy();
    expect(screen.queryByRole('region', { name: '继续带入看板' })).toBeNull();
    expect(board.cards[0]).toEqual(first);
    expect(board.cards.every((item) => item.state === 'pinned' && item.accepted === null)).toBe(true);
    expect(financeCall.mock.calls.filter(([, command]) => command === 'dashboard-save')).toHaveLength(0);
  });
});

describe('the 回款情景 card and asking the assistant for cards', () => {
  // The group's lines with the last twelve months' revenue the cash lines are counted over.
  const rows = [...(health.result!.rows as Record<string, unknown>[]), {
    entity: '集团', entity_origin: 'declared', metric_key: 'ttm_revenue', metric_label: '近12个月营业收入', scenario: '本期', value: '10000',
    unit: '万元', display_value: '10,000.00 万元', level: null, level_label: null, estimate: false, formula: '近12个月营业收入', note: '',
  }];
  const run = { ...health, id: 's'.repeat(32), result: { ...health.result!, rows, params: { vat_factor: '1.06', gap_yellow_below: '0.03' } } } as AnalysisRun;
  const match = { entity: '集团', scenario: '本期' };

  it('works out the gap, a year\'s cash operating profit and collections from the run\'s own lines', () => {
    const base = scenarioBase(run, match)!;
    // The rate the run's gap was taken at: 生死线 91.14% less 3.22 points.
    expect(base.current).toBeCloseTo(87.9185, 4);
    const at = scenarioAt(base, 92);
    expect(at.gap).toBeCloseTo(0.8574, 4);
    expect(at.level).toBe('yellow');
    expect(at.profit).toBeCloseTo(85.74, 2);
    expect(at.collected).toBeCloseTo(((92 - base.current) / 100) * 10000 * 1.06, 6);
    expect(scenarioAt(base, base.current).collected).toBeCloseTo(0, 9);
    // One entity's lines or none: the whole table, or a run of another kind, carries no scenario.
    expect(scenarioBase(run, { scenario: '本期' })).toBeNull();
    expect(scenarioBase(variance, {})).toBeNull();
  });

  it('moves the rate by hand, flags itself as a what-if and is never offered for acceptance', async () => {
    const scenario = template('collection').cards([run]).find((row) => row.kind === 'scenario')!;
    expect(scenario.select).toEqual({ match });
    boardBackend([card({ id: 's1', kind: 'scenario', title: scenario.title, run_id: run.id, select: scenario.select })]);
    function Board() {
      const state = useDashboard('t');
      return <DashboardView state={state} runs={[run]} analyses={[]} datasets={[]} readOnly={false} />;
    }
    render(<Board />);
    const article = await screen.findByRole('article', { name: '回款情景：收缴率变了会怎样' });
    expect(within(article).getByText('情景，不是实际数')).toBeTruthy();
    expect(within(article).getByText('情景')).toBeTruthy();
    expect(within(article).queryByRole('button', { name: '认可' })).toBeNull();
    expect(screen.queryByRole('button', { name: /全部认可/ })).toBeNull();
    expect(screen.getByText('共 1 张 · 已认可 0 张 · 待认可 0 张 · 情景 1 张')).toBeTruthy();
    // At the run's own rate the card reads as the run does.
    const rate = within(article).getByRole('textbox', { name: '假设收缴率' }) as HTMLInputElement;
    expect(rate.value).toBe('87.92');
    expect(within(article).getByText('低于生死线')).toBeTruthy();
    fireEvent.focus(rate);
    fireEvent.change(rate, { target: { value: '92' } });
    expect(within(article).getByText('+0.86 个百分点')).toBeTruthy();
    expect(within(article).getByText('贴近生死线')).toBeTruthy();
    expect(within(article).getByText('86 万元')).toBeTruthy();
    expect(within(article).getByText('+433 万元')).toBeTruthy();
    // The run's own lines still open to their source; back at the run's rate, nothing is moved.
    expect(within(article).getAllByRole('button', { name: /查看来源/ }).length).toBeGreaterThanOrEqual(3);
    fireEvent.click(within(article).getByRole('button', { name: '回到这次计算的收缴率' }));
    expect(within(article).getByText('低于生死线')).toBeTruthy();
  });

  it('works the collection rate back to a target and draws the grid around where the group stands, both as what-ifs', async () => {
    boardBackend([
      card({ id: 'g1', kind: 'goal', title: '倒推：收缴率到 92%', run_id: run.id, select: { match, goal: 'collection', target: '92%' } }),
      card({ id: 'g2', kind: 'sensitivity', title: '敏感性：毛利率和收缴率一起变', run_id: run.id, select: { match } }),
    ]);
    function Board() {
      const state = useDashboard('t');
      return <DashboardView state={state} runs={[run]} analyses={[]} datasets={[]} readOnly={false} />;
    }
    render(<Board />);
    const goal = await screen.findByRole('article', { name: '倒推：收缴率到 92%' });
    expect(within(goal).getByText('情景，不是实际数')).toBeTruthy();
    expect(within(goal).getByText('集团 · 收缴率到 92.00%')).toBeTruthy();
    expect(within(goal).getByText('一年还要多收')).toBeTruthy();
    // 4.08 points of 10,000 万元 a year, with VAT: the same 433 万元 the 回款情景 card shows at 92%.
    expect(within(goal).getByText('433 万元')).toBeTruthy();
    expect(within(goal).getByText('87.92%')).toBeTruthy();
    expect(within(goal).getByText('+0.86 个百分点')).toBeTruthy();
    expect(within(goal).queryByRole('button', { name: '认可' })).toBeNull();
    expect(within(goal).getAllByRole('button', { name: /查看来源/ })).toHaveLength(3);

    const grid = screen.getByRole('article', { name: '敏感性：毛利率和收缴率一起变' });
    expect(within(grid).getByText('集团 · 期间费用率 9.20%')).toBeTruthy();
    const table = within(grid).getByRole('table');
    expect(within(table).getAllByRole('columnheader').map((cell) => cell.textContent)).toEqual(['毛利率 \\ 收缴率', '82.5%', '85.0%', '87.5%', '90.0%', '92.5%']);
    expect(within(table).getAllByRole('rowheader').map((cell) => cell.textContent)).toEqual(['14%', '16%', '18%', '20%', '22%']);
    // 18% margin and 87.5% collected, less 82% of costs and 9.2% of expenses: 3.7 lost of every 100 collected.
    const here = table.querySelector('[aria-current="true"]')!;
    expect(here.textContent).toMatch(/3\.7/);
    expect(here.className).toContain('analysis-health-cell--loss');
    expect(within(grid).getByText(/框出的格最接近现在的位置。完整的表在结果页。/)).toBeTruthy();
    expect(within(grid).queryByRole('button', { name: '认可' })).toBeNull();
    expect(screen.getByText('共 2 张 · 已认可 0 张 · 待认可 0 张 · 情景 2 张')).toBeTruthy();
  });

  it('presents the accepted cards and the what-ifs one at a time, full screen, with every figure still opening to its source', async () => {
    boardBackend([
      card({ id: 'c1', run_id: run.id, state: 'accepted', accepted: { run_id: run.id, at: '2026-10-10T09:00:00Z' } }),
      card({ id: 'c2', kind: 'rank', title: '风险雷达得分（从高到低）', run_id: run.id, template: 'city',
        select: { match: { metric_key: 'risk_score', scenario: '本期', entity_origin: 'table' }, label: 'entity', column: 'value', order: 'desc', limit: 10 } }),
      card({ id: 's1', kind: 'scenario', title: '回款情景：收缴率变了会怎样', run_id: run.id, select: { match } }),
    ]);
    let full = false;
    const windowFullScreen = vi.fn(async (on: boolean) => { const was = full; full = on; return { ok: true as const, value: { was } }; });
    Object.assign((globalThis as { foundry?: Partial<Bridge> }).foundry!, { windowFullScreen });
    function Board({ readOnly = false }: { readOnly?: boolean }) {
      const state = useDashboard('t');
      return <DashboardView task={{ id: 't', title: '华宸物业 9 月月结', period: '2026 年 9 月' }} state={state} runs={[run]} analyses={[]} datasets={[]} readOnly={readOnly} />;
    }
    const { unmount } = render(<Board />);
    fireEvent.click(await screen.findByRole('button', { name: '汇报模式' }));
    const deck = await screen.findByRole('dialog', { name: '华宸物业 9 月月结 · 2026 年 9 月' });
    expect(windowFullScreen).toHaveBeenCalledWith(true);
    // The card still waiting stays off, as it does on the one-page export, and the deck says so.
    expect(within(deck).getByText('已认可 1 张 · 情景 1 张（不是实际数）；另有 1 张待认可，没放进来。')).toBeTruthy();
    expect(within(deck).getByText('1 / 2')).toBeTruthy();
    const gap = within(deck).getByRole('article', { name: '距生死线（本年账单收缴率）' });
    expect(within(gap).queryByRole('button', { name: /认可|移除/ })).toBeNull();
    // A figure opens to its source on the slide; keys pressed there are the source's, and Esc closes only it.
    fireEvent.click(within(gap).getByRole('button', { name: /查看来源/ }));
    const source = await screen.findByRole('dialog', { name: '距生死线（本年账单收缴率）本期的来源' });
    fireEvent.keyDown(source, { key: 'ArrowRight' });
    expect(within(deck).getByText('1 / 2')).toBeTruthy();
    fireEvent.keyDown(source, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog', { name: /的来源$/ })).toBeNull());
    expect(screen.getByRole('dialog', { name: '华宸物业 9 月月结 · 2026 年 9 月' })).toBeTruthy();

    fireEvent.keyDown(within(deck).getByRole('button', { name: '退出汇报' }), { key: 'ArrowRight' });
    expect(within(deck).getByText('2 / 2')).toBeTruthy();
    const scenario = within(deck).getByRole('article', { name: '回款情景：收缴率变了会怎样' });
    expect(within(scenario).getByText('情景，不是实际数')).toBeTruthy();
    // The scenario still moves, and its own field keeps the arrow keys.
    const rate = within(scenario).getByRole('textbox', { name: '假设收缴率' });
    fireEvent.change(rate, { target: { value: '92' } });
    expect(within(scenario).getByText('+433 万元')).toBeTruthy();
    fireEvent.keyDown(rate, { key: 'ArrowLeft' });
    expect(within(deck).getByText('2 / 2')).toBeTruthy();
    fireEvent.click(within(deck).getByRole('button', { name: '第 1 张：距生死线（本年账单收缴率）' }));
    expect(within(deck).getByText('1 / 2')).toBeTruthy();
    expect((within(deck).getByRole('button', { name: '上一张' }) as HTMLButtonElement).disabled).toBe(true);

    // Esc with no source open ends the presentation: the window leaves full screen and the conversation comes back.
    fireEvent.keyDown(deck, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(windowFullScreen.mock.calls).toEqual([[true], [false]]);
    expect(full).toBe(false);
    // A window already full screen stays so after 退出汇报: the presentation gives back only what it took.
    full = true;
    fireEvent.click(screen.getByRole('button', { name: '汇报模式' }));
    fireEvent.click(await screen.findByRole('button', { name: '退出汇报' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(windowFullScreen.mock.calls).toEqual([[true], [false], [true]]);
    expect(full).toBe(true);
    unmount();

    // An archived task presents as it stands; a board with nothing accepted has nothing to present.
    render(<Board readOnly />);
    expect(await screen.findByRole('button', { name: '汇报模式' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /全部认可|导出一页纸/ })).toBeNull();
    cleanup();
    boardBackend([card({ id: 'c2', run_id: run.id })]);
    render(<Board />);
    const present = await screen.findByRole('button', { name: '汇报模式' }) as HTMLButtonElement;
    expect(present.disabled).toBe(true);
    expect(present.title).toBe('先认可要汇报的卡');
  });

  it('presents every accepted card before the what-ifs, whatever order the board keeps them in', async () => {
    boardBackend([
      card({ id: 's1', kind: 'scenario', title: '回款情景：收缴率变了会怎样', run_id: run.id, select: { match } }),
      card({ id: 'c2', kind: 'rank', title: '风险雷达得分（从高到低）', run_id: run.id, template: 'city', state: 'accepted',
        accepted: { run_id: run.id, at: '2026-10-10T09:00:00Z' },
        select: { match: { metric_key: 'risk_score', scenario: '本期', entity_origin: 'table' }, label: 'entity', column: 'value', order: 'desc', limit: 10 } }),
    ]);
    function Board() {
      const state = useDashboard('t');
      return <DashboardView task={{ id: 't', title: '华宸物业 9 月月结', period: '2026 年 9 月' }} state={state} runs={[run]} analyses={[]} datasets={[]} readOnly={false} />;
    }
    render(<Board />);
    fireEvent.click(await screen.findByRole('button', { name: '汇报模式' }));
    const deck = await screen.findByRole('dialog', { name: '华宸物业 9 月月结 · 2026 年 9 月' });
    expect(within(deck).getAllByRole('button', { name: /^第 \d 张：/ }).map((dot) => dot.getAttribute('aria-label')))
      .toEqual(['第 1 张：风险雷达得分（从高到低）', '第 2 张：回款情景：收缴率变了会怎样']);
  });

  it('keeps 汇报模式 and a figure\'s source as tried, once, for 总览\'s 还没试过', async () => {
    boardBackend([card({ id: 'c1', run_id: run.id, state: 'accepted', accepted: { run_id: run.id, at: '2026-10-10T09:00:00Z' } })]);
    let saved = { technical: false, brief_open: true, start: 'overview' as const, samples_read: [], skipped_steps: {}, people: [], current_person: '', tried: [] as string[], tips_open: true };
    const preferencesSet = vi.fn(async (patch: Partial<typeof saved>) => ({ ok: true as const, value: saved = { ...saved, ...patch } }));
    Object.assign((globalThis as { foundry?: Partial<Bridge> }).foundry!, { preferencesGet: vi.fn(async () => ({ ok: true, value: saved })), preferencesSet });
    function Board() {
      const state = useDashboard('t');
      return <DashboardView task={{ id: 't', title: '华宸物业 9 月月结', period: '2026 年 9 月' }} state={state} runs={[run]} analyses={[]} datasets={[]} readOnly={false} />;
    }
    render(<PreferencesProvider><Board /></PreferencesProvider>);
    const gap = await screen.findByRole('article', { name: '距生死线（本年账单收缴率）' });
    await act(async () => {});
    fireEvent.click(within(gap).getByRole('button', { name: /查看来源/ }));
    await waitFor(() => expect(preferencesSet).toHaveBeenLastCalledWith({ tried: ['source'] }));
    fireEvent.keyDown(await screen.findByRole('dialog', { name: /的来源$/ }), { key: 'Escape' });
    await act(async () => {});
    fireEvent.click(screen.getByRole('button', { name: '汇报模式' }));
    await waitFor(() => expect(preferencesSet).toHaveBeenLastCalledWith({ tried: ['source', 'present'] }));
    fireEvent.click(await screen.findByRole('button', { name: '退出汇报' }));
    await act(async () => {});
    fireEvent.click(screen.getByRole('button', { name: '汇报模式' }));
    fireEvent.click(await screen.findByRole('button', { name: '退出汇报' }));
    expect(preferencesSet).toHaveBeenCalledTimes(2);
  });

  it('walks 60 秒看看它能做什么 over the board: a figure\'s source, the 回款情景 card, then the one-page export', async () => {
    boardBackend([
      card({ id: 's1', kind: 'scenario', title: '回款情景：收缴率变了会怎样', run_id: run.id, select: { match } }),
      card({ id: 'c1', run_id: run.id, state: 'accepted', accepted: { run_id: run.id, at: '2026-10-10T09:00:00Z' } }),
    ]);
    Object.assign((globalThis as unknown as { foundry: Partial<Bridge> }).foundry, { dashboardExport: vi.fn() });
    const onEnd = vi.fn();
    function Board() {
      const state = useDashboard('t');
      return <DashboardView task={{ id: 't', title: '华宸物业 8 月月结', period: '2026 年 8 月' }} state={state} runs={[run]} analyses={[]} datasets={[]}
        readOnly={false} tour={{ onEnd }} />;
    }
    render(<Board />);
    const hint = await screen.findByRole('complementary', { name: '60 秒看看它能做什么' });
    const lit = () => Array.from(document.querySelectorAll('[data-spotlight]')).map((node) => node.getAttribute('aria-label') ?? node.textContent);
    expect(within(hint).getByText('1 / 3')).toBeTruthy();
    expect(within(hint).getByRole('heading', { name: '点一个数看来源' })).toBeTruthy();
    expect(lit()).toEqual(['距生死线（本年账单收缴率）']);
    fireEvent.click(within(hint).getByRole('button', { name: '下一步' }));
    expect(within(hint).getByRole('heading', { name: '拖一下收缴率' })).toBeTruthy();
    expect(lit()).toEqual(['回款情景：收缴率变了会怎样']);
    fireEvent.click(within(hint).getByRole('button', { name: '下一步' }));
    expect(within(hint).getByRole('heading', { name: '导出一页纸' })).toBeTruthy();
    expect(lit()).toEqual(['导出一页纸']);
    fireEvent.click(within(hint).getByRole('button', { name: '上一步' }));
    expect(lit()).toEqual(['回款情景：收缴率变了会怎样']);
    fireEvent.click(within(hint).getByRole('button', { name: '下一步' }));
    fireEvent.click(within(hint).getByRole('button', { name: '看完了' }));
    expect(onEnd).toHaveBeenCalledTimes(1);
    fireEvent.click(within(hint).getByRole('button', { name: '关掉，不再提示' }));
    expect(onEnd).toHaveBeenCalledTimes(2);
  });

  it('puts a question for the assistant into the conversation, unsent', async () => {
    boardBackend([card({})]);
    const heard = vi.fn();
    const listen = (event: Event) => heard((event as CustomEvent).detail);
    window.addEventListener(ASK_EVENT, listen);
    function Board() {
      const state = useDashboard('t');
      return <DashboardView state={state} runs={[health]} analyses={[]} datasets={[]} readOnly={false} />;
    }
    render(<Board />);
    fireEvent.click(await screen.findByRole('button', { name: '加一张回款情景卡' }));
    expect(heard).toHaveBeenCalledWith(ASK_PROMPTS['collection-scenario']);
    expect(screen.getByRole('button', { name: '提议几张卡' })).toBeTruthy();
    window.removeEventListener(ASK_EVENT, listen);
  });

  it('toggles a rank card between chart and exact table view', async () => {
    const rankDraft = template('collection').cards([run]).find((row) => row.kind === 'rank');
    if (!rankDraft) return;
    boardBackend([card({ id: 'r1', kind: 'rank', title: rankDraft.title, run_id: run.id, select: rankDraft.select })]);
    function Board() {
      const state = useDashboard('t');
      return <DashboardView state={state} runs={[run]} analyses={[]} datasets={[]} readOnly={false} />;
    }
    render(<Board />);
    const article = await screen.findByRole('article', { name: rankDraft.title });
    expect(within(article).getByRole('img')).toBeTruthy();
    fireEvent.click(within(article).getByRole('button', { name: '切换为数据表' }));
    expect(within(article).getByRole('table')).toBeTruthy();
    fireEvent.click(within(article).getByRole('button', { name: '切换为图表' }));
    expect(within(article).getByRole('img')).toBeTruthy();
  });
});

it('applies the newer shared board and ignores a late response from an earlier revision', async () => {
  const initial: Dashboard = { id:'v1', seq:1, parent_id:null, created_at:'2026-08-31', cards:[card({})] };
  const newer: Dashboard = { ...initial, id:'v2', seq:2, parent_id:'v1', cards:[card({state:'accepted'})] };
  mount(() => ({dashboard: initial}));
  const {result, rerender} = renderHook((remoteBoard: Dashboard) => useDashboard('t', {remoteBoard}), {initialProps: initial});
  await waitFor(() => expect(result.current.loaded).toBe(true));
  rerender(newer);
  expect(result.current.dashboard?.cards[0].state).toBe('accepted');
  await act(async () => { await result.current.load(); });
  expect(result.current.dashboard?.id).toBe('v2');
});
