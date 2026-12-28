import { mkdirSync, realpathSync } from 'node:fs';
import { join } from 'node:path';

export const ROLE_BY_INTENT = {analysis: 'analysis', author: 'author', period: 'period', followup: 'followup'} as const;
export const PRESET_BY_INTENT = {analysis: 'analysis', author: 'author', period: 'period', followup: 'f3'} as const;
export type Intent = keyof typeof ROLE_BY_INTENT;

export function taskWorkspace(userData: string, taskId: string) {
  if (!/^[a-f0-9]{32}$/.test(taskId)) throw new Error('任务编号无效。');
  return join(userData, 'workspace', taskId);
}

export function ensureTaskWorkspace(userData: string, taskId: string) {
  const dir = taskWorkspace(userData, taskId);
  mkdirSync(dir, {recursive: true, mode: 0o700});
  if (realpathSync(dir) !== taskWorkspace(realpathSync(userData), taskId))
    throw new Error('工作目录不在当前任务内。');
  return dir;
}
export function followupDraft(opts: { windowId: string; briefSha?: string | null }): string {
  const lines = [
    `这一问是针对窗口 ${opts.windowId} 那一稿的。`,
    opts.briefSha ? `领导手上是 ${opts.briefSha} 那一版。` : '',
    '用 query-locked 重算, 把 --brief-window 指到这个窗口。下面贴领导的原话:',
    '',
  ];
  return lines.filter((line, index) => line !== '' || index === lines.length - 1).join('\n');
}
