/**
 * 设置: the few choices the manager makes for the app as a whole, beside the appearance in this app's own folder.
 *
 * technical: whether ids, digests, scripts, raw JSON and engine diagnostics show in the workspace. Off by default:
 * a manager never needs them to read a result, and the assistant reads them through its own tools either way.
 * brief_open: whether 本月三句话 opens expanded at the top of a task.
 * start: which screen the app opens on.
 * samples_read: example-task notes already read.
 * skipped_steps: the steps a task marks 本期不做, by task.
 * people, current_person: who uses this computer, and who is signing now (使用者).
 * tried, tips_open: the features used that no task records (总览's 还没试过), and whether that block is open.
 */
export type Preferences = {
  technical: boolean; brief_open: boolean; start: 'overview' | 'workspace';
  /** BoardUI accent preset (`'blue'`, `'fa-gold'`, Tailwind hue) or custom 6-digit hex (`'#rrggbb'`). */
  accent: AccentPreference;
  /** The kinds of example task whose note the manager has read (知道了); theirs fold to a 示例 tag. */
  samples_read: SampleKind[];
  /**
   * Per task, the steps this period does without (本期不做): a task with no month close, or no report. A task is
   * one period, so the mark is the period's. Only the steps after 范围 can be left out; a task without a mark has no entry.
   */
  skipped_steps: Record<string, SkippableStep[]>;
  /**
   * 使用者: the people who use the app on this computer, each with the name a record is signed with. Switching needs
   * no password: this is who signed, not who may. Disposing of a difference, reviewing it, accepting a board card
   * and exporting the one-page board fill in the current person's 署名, which can still be changed there.
   */
  people: Person[];
  /** The person signing now, by id; '' or an id no longer in the list is nobody, and every name is typed. */
  current_person: string;
  /**
   * The features used that leave no record on a task: 点一个数看来源 (source) and 汇报模式 (present). The rest a task's
   * records show (foundry/overview.py FEATURES); 还没试过 on 总览 reads both.
   */
  tried: Feature[];
  /** Whether 还没试过 on 总览 is open; folding it is the way to say no more of it. */
  tips_open: boolean;
  /** Whether legacy entries (任务记录与旧版流程) appear in the workspace footer and ⌘K. */
  legacy_tools: boolean;
};
/** What 还没试过 on 总览 points at (foundry/overview.py FEATURES). */
export type Feature = 'source' | 'scenario' | 'goal' | 'billing' | 'present' | 'snapshot' | 'recompute';
export type Person = { id: string; name: string; role: PersonRole; signature: string };
/** 经理, 财务分析, 复核人: what the person does, shown beside the name. It grants nothing. */
export type PersonRole = 'manager' | 'analyst' | 'reviewer';
export const ACCENT_PRESETS = ['blue', 'fa-gold', 'indigo', 'emerald', 'teal', 'violet', 'rose', 'amber', 'orange', 'sky', 'cyan', 'purple', 'pink'] as const;
export type AccentPreset = (typeof ACCENT_PRESETS)[number];
export type AccentPreference = AccentPreset | `#${string}`;
export type SampleKind = 'practice' | 'reference' | 'next_month' | 'legacy';
export type SkippableStep = 'close' | 'results' | 'operations' | 'report';

export const DEFAULT_PREFERENCES: Preferences = {
  technical: false, brief_open: true, start: 'overview', accent: 'blue', samples_read: [], skipped_steps: {}, people: [], current_person: '',
  tried: [], tips_open: true, legacy_tools: false,
};
