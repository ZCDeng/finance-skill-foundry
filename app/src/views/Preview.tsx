import { createContext } from 'react';
import { RiCloseLine, RiEyeLine } from '@remixicon/react';

import { type PreviewSpec, type TaskRow } from '../bridge.js';
import { Button } from '../components/ui/button.js';
import { TechnicalInfo } from './analysis/TechnicalInfo.js';

/** Figures can be nested inside reports, dashboards and popovers. The app owns the active preview. */
export const OpenWorkbookSource = createContext<((spec: PreviewSpec) => void) | null>(null);

export function PreviewBar({ preview, task, onClose }: {
  preview: Pick<PreviewSpec, 'task' | 'sha256'>;
  task: TaskRow | null;
  onClose(): void;
}) {
  return (
    <div className="fnd-taskbar workbook-bar">
      <RiEyeLine size={15} aria-hidden />
      <span className="fnd-title">表格预览</span>
      <span className="fnd-muted">只读</span>
      <span className="fnd-taskbar__sep">/</span>
      <span className="workbook-task">{task?.title ?? '当前任务'}</span>
      <code title={preview.sha256}>SHA-256 {preview.sha256.slice(0, 12)}…</code>
      <span className="fnd-taskbar__technical">
        <TechnicalInfo rows={[['任务编号', preview.task], ['资料摘要', preview.sha256]]} />
      </span>
      <span className="fnd-taskbar__spacer" />
      <Button type="button" size="sm" variant="outline" onClick={onClose}>
        <RiCloseLine size={13} aria-hidden />
        关闭预览
      </Button>
    </div>
  );
}
