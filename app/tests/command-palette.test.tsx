// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { FoundryCommandPalette } from '../src/components/FoundryCommandPalette.js';
import type { TaskRow } from '../src/bridge.js';

const TASKS: TaskRow[] = [
  { id: 'task-1', title: '华宸物业 2026 年 8 月月结', period: '2026-08', lifecycle_status: 'active', skill_id: null, created_at: '2026-08-31T00:00:00Z', windows: 1 },
  { id: 'task-2', title: '华东区域回款健康专项', period: '2026-01:2026-08', lifecycle_status: 'active', skill_id: null, created_at: '2026-08-31T00:00:00Z', windows: 1 },
];

afterEach(() => {
  cleanup();
});

describe('FoundryCommandPalette', () => {
  it('renders screens, current task steps, recent tasks, and accent quick actions when open', () => {
    const onScreen = vi.fn();
    const onPickTask = vi.fn();
    const onOpenStep = vi.fn();
    const onAccent = vi.fn();
    const onOpenChange = vi.fn();

    render(
      <FoundryCommandPalette
        isOpen
        onOpenChange={onOpenChange}
        tasks={TASKS}
        currentTask={TASKS[0]}
        canOverview
        canSettings
        canSample
        onScreen={onScreen}
        onPickTask={onPickTask}
        onNewTask={vi.fn()}
        onOpenStep={onOpenStep}
        onGuide={vi.fn()}
        onSample={vi.fn()}
        onAccent={onAccent}
      />,
    );

    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByPlaceholderText('搜索页面、财务任务、分析步骤或快捷动作…')).toBeTruthy();
    expect(within(dialog).getByText('第 5 步 · 经营分析')).toBeTruthy();
    expect(within(dialog).getByText('华东区域回款健康专项')).toBeTruthy();
    expect(within(dialog).getByText('切换强调色：FA 琥珀金')).toBeTruthy();

    fireEvent.click(within(dialog).getByText('切换强调色：FA 琥珀金'));
    expect(onAccent).toHaveBeenCalledWith('fa-gold');
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('filters commands by Chinese text and notifies Electron native-cover while open', () => {
    const coverEvents: boolean[] = [];
    const listener = (event: Event) => {
      coverEvents.push(Boolean((event as CustomEvent<{ open: boolean }>).detail?.open));
    };
    window.addEventListener('foundry:workspace-native-cover', listener);

    const onOpenStep = vi.fn();
    const { rerender } = render(
      <FoundryCommandPalette
        isOpen
        onOpenChange={vi.fn()}
        tasks={TASKS}
        currentTask={TASKS[0]}
        canOverview
        canSettings
        canSample={false}
        onScreen={vi.fn()}
        onPickTask={vi.fn()}
        onNewTask={vi.fn()}
        onOpenStep={onOpenStep}
      />,
    );

    expect(coverEvents).toEqual([true]);

    const input = screen.getByPlaceholderText('搜索页面、财务任务、分析步骤或快捷动作…');
    fireEvent.change(input, { target: { value: '经营分析' } });
    expect(screen.getByText('第 5 步 · 经营分析')).toBeTruthy();
    expect(screen.queryByText('总览')).toBeNull();

    fireEvent.click(screen.getByText('第 5 步 · 经营分析'));
    expect(onOpenStep).toHaveBeenCalledWith('operations');

    rerender(
      <FoundryCommandPalette
        isOpen={false}
        onOpenChange={vi.fn()}
        tasks={TASKS}
        currentTask={TASKS[0]}
        canOverview
        canSettings
        canSample={false}
        onScreen={vi.fn()}
        onPickTask={vi.fn()}
        onNewTask={vi.fn()}
        onOpenStep={onOpenStep}
      />,
    );
    expect(coverEvents).toEqual([true, false]);
    window.removeEventListener('foundry:workspace-native-cover', listener);
  });
});
