import type { ComponentType } from 'react';
import {
  RiArrowRightLine,
  RiBarChartGroupedLine,
  RiBillLine,
  RiCrosshair2Line,
  RiDownload2Line,
  RiRefreshLine,
  RiSearchEyeLine,
  RiSlideshow3Line,
} from '@remixicon/react';
import type { Feature, OverviewTask } from '../../bridge.js';
import { DisclosureSummary } from '../../components/Disclosure.js';
import { usePreferences } from '../../components/Preferences.js';
import { Button } from '../../components/ui/button.js';

type IconComponent = ComponentType<{ className?: string; size?: number | string; 'aria-hidden'?: boolean | 'true' | 'false' }>;

export type TryTarget = 'results' | 'operations' | 'billing' | 'dashboard' | 'rollforward';
const SEGMENT: Record<TryTarget, string> = { results: 'finance', operations: 'operations', billing: 'operations', dashboard: 'report', rollforward: 'report' };

export const TRIES: { feature: Feature; title: string; text: string; target: TryTarget; icon: IconComponent }[] = [
  { feature: 'source', title: '点一个数看来源', text: '结果里任何一个数都能点开，看它来自哪份表的哪个单元格。', target: 'results', icon: RiSearchEyeLine },
  { feature: 'scenario', title: '回款情景', text: '拖一下收缴率，看利润和距生死线跟着怎么变。', target: 'operations', icon: RiBarChartGroupedLine },
  { feature: 'goal', title: '倒推到目标', text: '给一个目标收缴率或全年收入预算，倒推还差多少。', target: 'operations', icon: RiCrosshair2Line },
  { feature: 'billing', title: '收缴率下钻到账单', text: '加一份收费明细，收缴率能一路点到每一张账单。', target: 'billing', icon: RiBillLine },
  { feature: 'present', title: '汇报模式', text: '认可的卡一张一屏，直接拿去开会。', target: 'dashboard', icon: RiSlideshow3Line },
  { feature: 'snapshot', title: '导出一页纸', text: '把认可的卡导出成一页 PDF 或 PPTX，成果库里也留一份。', target: 'dashboard', icon: RiDownload2Line },
  { feature: 'recompute', title: '下月自动重算', text: '下个月用上月套表起草，看板上的卡换上新资料按原来的算法重算。', target: 'rollforward', icon: RiRefreshLine },
];
export const TRY_COUNT = 3;

export function untried(rows: OverviewTask[], kept: readonly Feature[]): typeof TRIES {
  const used = new Set<Feature>([...kept, ...rows.filter((row) => !row.task.sample).flatMap((row) => row.tried ?? [])]);
  return TRIES.filter((item) => !used.has(item.feature)).slice(0, TRY_COUNT);
}

export function TryCards({ rows, taskTitle, onTry }: { rows: OverviewTask[]; taskTitle: string; onTry(target: TryTarget): void }) {
  const { preferences, available, set } = usePreferences();
  const offers = untried(rows, preferences.tried);
  if (!offers.length) return null;
  return <details className="analysis-details fnd-cockpit__tries fnd-fold-inset" open={preferences.tips_open}
    onToggle={(event) => {
      const open = (event.currentTarget as HTMLDetailsElement).open;
      if (available && open !== preferences.tips_open) void set({ tips_open: open }).catch(() => undefined);
    }}>
    <DisclosureSummary>还没试过</DisclosureSummary>
    <p className="fnd-muted fnd-overview__note">{`挑了 ${offers.length} 个还没用过的功能，在「${taskTitle}」上试一下；用过的不再出现。`}</p>
    <ul className="fnd-cockpit__try-list">
      {offers.map(({ feature, title, text, target, icon: Icon }) => <li key={feature} className="fnd-cockpit__try" data-segment={SEGMENT[target]}>
        <span className="fnd-cockpit__try-icon" aria-hidden="true"><Icon size={16} aria-hidden="true" /></span>
        <div className="fnd-cockpit__try-text">
          <p className="fnd-cockpit__try-title">{title}</p>
          <p className="fnd-muted">{text}</p>
        </div>
        <Button type="button" size="sm" variant="outline" onClick={() => onTry(target)}>
          试一下<RiArrowRightLine size={13} aria-hidden="true" /><span className="sr-only">：{title}</span>
        </Button>
      </li>)}
    </ul>
  </details>;
}
