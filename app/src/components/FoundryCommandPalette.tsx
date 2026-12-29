import {
  RiAddLine,
  RiBarChartBoxLine,
  RiBook2Line,
  RiBookOpenLine,
  RiBriefcase4Line,
  RiCheckboxCircleLine,
  RiCompass3Line,
  RiDashboardHorizontalLine,
  RiFileExcel2Line,
  RiFileTextLine,
  RiFolderOpenLine,
  RiHistoryLine,
  RiPaletteLine,
  RiSettings4Line,
  RiSparklingLine,
  RiTable2,
} from '@remixicon/react';
import {
  CommandPalette,
  CommandPaletteItem,
  CommandPaletteSection,
} from '@/components/boardui/base/command-palette/command-palette.js';
import type { AccentPreference, TaskRow } from '@/bridge.js';
import { formatPeriod } from '@/lib/period.js';
import type { Step } from '@/views/analysis/steps.js';
import type { Screen } from './Shell.js';

export interface FoundryCommandPaletteProps {
  isOpen: boolean;
  onOpenChange(open: boolean): void;
  tasks: TaskRow[];
  currentTask: TaskRow | null;
  canOverview: boolean;
  canSettings: boolean;
  canSample: boolean;
  showLegacyTools?: boolean;
  onScreen(screen: Screen): void;
  onPickTask(id: string): void;
  onNewTask(): void;
  onOpenStep?(step: Step): void;
  onGuide?(): void;
  onSample?(): void;
  onAccent?(accent: AccentPreference): void;
}

const STEPS: { id: Step; label: string; description: string; icon: typeof RiFolderOpenLine }[] = [
  { id: 'materials', label: '第 1 步 · 资料与表结构', description: '导入账表、识别结构并检查公式健康', icon: RiFolderOpenLine },
  { id: 'scope', label: '第 2 步 · 核算范围', description: '确认账套、期间、单位与科目映射', icon: RiCompass3Line },
  { id: 'close', label: '第 3 步 · 月结控制', description: '勾稽检查、差异处置与要求核对', icon: RiCheckboxCircleLine },
  { id: 'results', label: '第 4 步 · 财务分析', description: '管理口径损益、比率与利润桥', icon: RiBarChartBoxLine },
  { id: 'operations', label: '第 5 步 · 经营分析', description: '回款健康、收费明细与合同履约闭环', icon: RiFileExcel2Line },
  { id: 'report', label: '第 6 步 · 看板与汇报', description: '固定看板卡片、起草文稿并导出交付件', icon: RiFileTextLine },
];

/**
 * Global ⌘K / Ctrl+K command palette powered by BoardUI's CommandPalette
 * (gliding active highlight, smooth height transitions, automatic native-view cover).
 */
export function FoundryCommandPalette({
  isOpen,
  onOpenChange,
  tasks,
  currentTask,
  canOverview,
  canSettings,
  canSample,
  showLegacyTools = false,
  onScreen,
  onPickTask,
  onNewTask,
  onOpenStep,
  onGuide,
  onSample,
  onAccent,
}: FoundryCommandPaletteProps) {
  const recentTasks = [...tasks].reverse().slice(0, 12);

  return (
    <CommandPalette
      isOpen={isOpen}
      onOpenChange={onOpenChange}
      aria-label="快速命令与跳转"
      placeholder="搜索页面、财务任务、分析步骤或快捷动作…"
      emptyState="没有匹配的页面或任务"
      footer={
        <>
          <span>↑↓ 选择 · Enter 确认 · Esc 关闭</span>
          <span>FA Foundry 快捷指令</span>
        </>
      }
    >
      <CommandPaletteSection title="页面导航">
        {canOverview ? (
          <CommandPaletteItem
            id="nav:overview"
            icon={RiDashboardHorizontalLine}
            description="查看所有任务状态、待办与关键指标"
            onAction={() => onScreen('overview')}
          >
            总览
          </CommandPaletteItem>
        ) : null}
        <CommandPaletteItem
          id="nav:workspace"
          icon={RiBriefcase4Line}
          description="持续对话与六步财务分析成果工作台"
          onAction={() => onScreen('analysis')}
        >
          工作区
        </CommandPaletteItem>
        <CommandPaletteItem
          id="nav:deliverables"
          icon={RiBook2Line}
          description="浏览所有文稿版本、导出的 Word / PDF / Excel"
          onAction={() => onScreen('deliverables')}
        >
          成果库
        </CommandPaletteItem>
        {showLegacyTools ? <>
          <CommandPaletteItem
            id="nav:formulator"
            icon={RiTable2}
            description="打开 Data Formulator 可视化数据台"
            onAction={() => onScreen('formulator')}
          >
            数据台
          </CommandPaletteItem>
          <CommandPaletteItem
            id="nav:tasks"
            icon={RiHistoryLine}
            description="按历史记录与旧版流程查看所有任务"
            onAction={() => onScreen('tasks')}
          >
            任务记录
          </CommandPaletteItem>
        </> : null}
        {onGuide ? (
          <CommandPaletteItem
            id="nav:guide"
            icon={RiBookOpenLine}
            shortcut="⌘?"
            description="在工作区展开操作指南与数据清单"
            onAction={onGuide}
          >
            使用指南
          </CommandPaletteItem>
        ) : null}
        {canSettings ? (
          <CommandPaletteItem
            id="nav:settings"
            icon={RiSettings4Line}
            shortcut="⌘,"
            description="主题强调色、签字人信息与偏好设置"
            onAction={() => onScreen('settings')}
          >
            设置
          </CommandPaletteItem>
        ) : null}
      </CommandPaletteSection>

      {currentTask && onOpenStep ? (
        <CommandPaletteSection title={`当前任务步骤 · ${currentTask.title}`}>
          {STEPS.map((step) => (
            <CommandPaletteItem
              key={step.id}
              id={`step:${step.id}`}
              icon={step.icon}
              description={step.description}
              onAction={() => onOpenStep(step.id)}
            >
              {step.label}
            </CommandPaletteItem>
          ))}
        </CommandPaletteSection>
      ) : null}

      {recentTasks.length > 0 ? (
        <CommandPaletteSection title="切换财务任务">
          {recentTasks.map((row) => (
            <CommandPaletteItem
              key={row.id}
              id={`task:${row.id}`}
              icon={RiBriefcase4Line}
              textValue={`${row.title} ${row.period ?? ''} ${formatPeriod(row.period)}`}
              description={row.period ? formatPeriod(row.period) : undefined}
              onAction={() => onPickTask(row.id)}
            >
              {row.title}
            </CommandPaletteItem>
          ))}
        </CommandPaletteSection>
      ) : null}

      <CommandPaletteSection title="快捷动作">
        <CommandPaletteItem
          id="action:new-task"
          icon={RiAddLine}
          description="从一个新问题开始创建财务分析任务"
          onAction={onNewTask}
        >
          新建分析任务
        </CommandPaletteItem>
        {canSample && onSample ? (
          <CommandPaletteItem
            id="action:sample"
            icon={RiSparklingLine}
            description="载入华宸物业 2026 年 8 月完整示例包"
            onAction={onSample}
          >
            打开示例练习任务
          </CommandPaletteItem>
        ) : null}
        {onAccent ? (
          <>
            <CommandPaletteItem
              id="accent:blue"
              icon={RiPaletteLine}
              description="BoardUI 默认中性蓝色强调主题"
              onAction={() => onAccent('blue')}
            >
              切换强调色：BoardUI 蓝
            </CommandPaletteItem>
            <CommandPaletteItem
              id="accent:fa-gold"
              icon={RiPaletteLine}
              description="FA Foundry 经典琥珀金强调主题"
              onAction={() => onAccent('fa-gold')}
            >
              切换强调色：FA 琥珀金
            </CommandPaletteItem>
          </>
        ) : null}
      </CommandPaletteSection>
    </CommandPalette>
  );
}
