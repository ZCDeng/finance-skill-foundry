// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { FollowPractice } from '../src/views/guide/FollowPractice.js';
import type { Workspace } from '../src/web/api.js';

afterEach(cleanup);

it('keeps all twelve lessons on the example even if a real period is selected', async () => {
  const go = vi.fn();
  const workspace = {
    api: {}, go, session: { workspaceId: 'test', user: { role: 'manager' } },
    periods: { windows: [{ sample: true, period: '2026-08', version: 0, task_id: 'sample' }] },
    task: { id: 'real' },
  } as unknown as Workspace;
  render(<FollowPractice w={workspace}/>);
  expect(screen.getAllByRole('option')).toHaveLength(12);
  const select = screen.getByRole('combobox', { name: '练习课程' });
  for (const [index, target] of [
    'home', 'close/health', 'data/structure', 'fin/scope', 'close/controls', 'ops/health',
    'ops/collection', 'ops/caliber', 'fin/variance', 'reports/drafts', 'reports', 'close/roll',
  ].entries()) {
    fireEvent.change(select, { target: { value: String(index) } });
    if (index === 4) expect(screen.getByText(/83 条控制，79 条相符，4 处差异/)).toBeTruthy();
    if (index === 11) expect(screen.getByText(/02·GL科目余额表!E7/)).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /打开示例/ })); });
    expect(go).toHaveBeenLastCalledWith(target, { period: '2026-08', version: '0' });
  }
  expect(go).toHaveBeenCalledTimes(12);
});
