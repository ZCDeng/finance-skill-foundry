import { useEffect, useState, type ComponentType, type ReactNode } from 'react';
import {
  RiBook2Line,
  RiBookOpenLine,
  RiBriefcase4Line,
  RiDashboardHorizontalLine,
  RiSearchLine,
  RiSettings4Line,
  RiSideBarFill,
  RiSideBarLine,
} from '@remixicon/react';
import { Kbd } from '@/components/boardui/base/kbd/kbd.js';
import { StatusDot } from '@/components/boardui/base/badges/status-dot.js';
import { cx } from '@/utils/cx.js';
import { ThemeSwitch } from './ThemeSwitch.js';
import type { Screen } from './Shell.js';

export const APP_NAME = 'FA Foundry';

type IconComponent = ComponentType<{
  className?: string;
  size?: number | string;
  'aria-hidden'?: boolean | 'true' | 'false';
}>;

const mediaMatches = (query: string) =>
  typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia(query).matches;

function CollapsibleSlot({
  collapsed,
  children,
  className,
}: {
  collapsed: boolean;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={cx(
        'flex min-w-0 items-center overflow-hidden transition-[max-width,opacity,filter] duration-300 ease-in-out motion-reduce:transition-none',
        collapsed ? 'max-w-0 opacity-0 blur-[3px] pointer-events-none' : 'max-w-full opacity-100 blur-0',
        className,
      )}
    >
      {children}
    </span>
  );
}

function SidebarNavButton({
  icon: Icon,
  label,
  badge,
  collapsedDot,
  isSelected = false,
  collapsed = false,
  onClick,
  className,
  title,
  'aria-keyshortcuts': keyShortcuts,
}: {
  icon: IconComponent;
  label: string;
  badge?: ReactNode;
  collapsedDot?: ReactNode;
  isSelected?: boolean;
  collapsed?: boolean;
  onClick: () => void;
  className?: string;
  title?: string;
  'aria-keyshortcuts'?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={isSelected ? 'page' : undefined}
      aria-label={collapsed ? label : undefined}
      aria-keyshortcuts={keyShortcuts}
      title={title ?? (collapsed ? label : undefined)}
      className={cx(
        'fnd-sidebar__item group relative flex h-9 cursor-pointer items-center justify-between overflow-hidden rounded-2lg border-0 p-2 text-left',
        'transition-[width,background-color,color,box-shadow] duration-200 ease-out motion-reduce:transition-none',
        'outline-none focus-visible:ring-2 focus-visible:ring-border-focus-ring',
        collapsed ? 'w-9 justify-center px-0' : 'w-full',
        isSelected
          ? 'bg-linear-to-b from-accent-500 to-accent-600 text-text-white shadow-nav-selected'
          : 'bg-transparent text-text-secondary hover:bg-background-secondary-hover hover:text-text-primary',
        className,
      )}
    >
      <span className={cx('flex min-w-0 items-center', collapsed ? 'justify-center' : 'gap-2.5')}>
        <Icon
          size={18}
          className={cx(
            'shrink-0 transition-colors duration-150',
            isSelected ? 'text-text-white' : 'text-foreground-icon-secondary group-hover:text-foreground-icon-primary',
          )}
          aria-hidden="true"
        />
        <CollapsibleSlot collapsed={collapsed}>
          <span
            className={cx(
              'whitespace-nowrap text-body-medium',
              isSelected ? 'text-text-white' : 'text-inherit',
            )}
          >
            {label}
          </span>
        </CollapsibleSlot>
      </span>
      {badge && !collapsed ? <span className="shrink-0">{badge}</span> : null}
      {collapsedDot && collapsed ? <span className="pointer-events-none absolute top-1.5 right-1.5">{collapsedDot}</span> : null}
    </button>
  );
}

export interface FoundrySidebarProps {
  screen: Screen;
  onScreen(screen: Screen): void;
  onGuide?(): void;
  onSettings?(): void;
  onOpenPalette?(): void;
  overview?: boolean;
  todoCount?: number;
}

/**
 * BoardUI floating collapsible left sidebar (`248px ↔ 60px` smooth morph, `rounded-3xl`,
 * `shadow-sidebar`, concentric `rounded-2lg` navigation items, Quick Search `⌘K`, footer tools).
 *
 * Automatically collapses to the 60px icon rail on workspace screens below 1440px so the
 * dual-pane DSH chat + 6-step results canvas keeps generous horizontal breathing room, while
 * remaining manually toggleable at any viewport width.
 */
export function FoundrySidebar({
  screen,
  onScreen,
  onGuide,
  onSettings,
  onOpenPalette,
  overview = true,
  todoCount = 0,
}: FoundrySidebarProps) {
  const workspace = screen === 'analysis' || screen === 'workbench';
  const [userPref, setUserPref] = useState<boolean | null>(null);
  const [narrowWindow, setNarrowWindow] = useState(() => mediaMatches('(max-width: 1599px)'));
  const [compactWindow, setCompactWindow] = useState(() => mediaMatches('(max-width: 1023px)'));

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const mid = window.matchMedia('(max-width: 1599px)');
    const sm = window.matchMedia('(max-width: 1023px)');
    const sync = () => {
      setNarrowWindow(mid.matches);
      setCompactWindow(sm.matches);
    };
    mid.addEventListener('change', sync);
    sm.addEventListener('change', sync);
    return () => {
      mid.removeEventListener('change', sync);
      sm.removeEventListener('change', sync);
    };
  }, []);

  const collapsed = userPref !== null ? userPref : workspace ? narrowWindow : compactWindow;

  const toggle = () => setUserPref(!collapsed);

  return (
    <aside
      aria-label="应用导航"
      data-collapsed={collapsed ? 'yes' : 'no'}
      className={cx(
        'fnd-sidebar flex h-full shrink-0 flex-col justify-between rounded-3xl border border-border-sidebar bg-background-secondary-default p-2 shadow-sidebar',
        'transition-[width] duration-300 ease-in-out motion-reduce:transition-none',
        collapsed ? 'w-[60px] items-center' : 'w-[244px]',
      )}
    >
      {/* Top section: Brand + Collapse + Quick Search + Primary Navigation */}
      <div className={cx('flex w-full flex-col gap-3', collapsed && 'items-center')}>
        <div
          className={cx(
            'flex w-full items-center gap-2 px-1 pt-1',
            collapsed ? 'flex-col justify-center gap-2 px-0' : 'justify-between',
          )}
        >
          <span className={cx('fnd-head__brand flex min-w-0 items-center', collapsed ? 'justify-center' : 'gap-2')}>
            <span className="fnd-head__logo fnd-sidebar__logo" aria-hidden="true" />
            <CollapsibleSlot collapsed={collapsed}>
              <span className="fnd-head__mark fnd-sidebar__brand">{APP_NAME}</span>
            </CollapsibleSlot>
          </span>
          <button
            type="button"
            onClick={toggle}
            aria-label={collapsed ? '展开导航栏' : '收起导航栏'}
            aria-expanded={!collapsed}
            title={collapsed ? '展开导航栏' : '收起导航栏'}
            className="inline-flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-lg border-0 bg-transparent text-foreground-icon-secondary transition-colors duration-150 hover:bg-background-secondary-hover hover:text-foreground-icon-primary outline-none focus-visible:ring-2 focus-visible:ring-border-focus-ring"
          >
            {collapsed ? <RiSideBarLine size={17} aria-hidden="true" /> : <RiSideBarFill size={17} aria-hidden="true" />}
          </button>
        </div>

        {/* Quick Search ⌘K trigger */}
        {onOpenPalette ? (
          <button
            type="button"
            onClick={onOpenPalette}
            aria-label="快速搜索或跳转"
            aria-keyshortcuts="Meta+K Control+K"
            title="快速搜索或跳转（⌘K）"
            className={cx(
              'fnd-sidebar__search flex h-9 cursor-pointer items-center rounded-2lg border border-border-button-default bg-background-primary-default text-text-secondary shadow-2xs',
              'transition-[width,background-color,border-color,color] duration-200 ease-out hover:border-border-button-hover hover:text-text-primary outline-none focus-visible:ring-2 focus-visible:ring-border-focus-ring',
              collapsed ? 'w-9 justify-center p-0' : 'w-full justify-between px-2.5',
            )}
          >
            <span className="flex min-w-0 items-center gap-2">
              <RiSearchLine size={16} className="shrink-0 text-foreground-icon-secondary" aria-hidden="true" />
              <CollapsibleSlot collapsed={collapsed}>
                <span className="whitespace-nowrap text-body-2-regular text-text-tertiary">快速跳转…</span>
              </CollapsibleSlot>
            </span>
            {!collapsed ? <Kbd>⌘K</Kbd> : null}
          </button>
        ) : null}

        {/* Primary navigation */}
        <nav
          className={cx('fnd-sidebar__nav flex w-full flex-col gap-1', collapsed && 'items-center')}
          aria-label="主导航"
        >
          {overview ? (
            <SidebarNavButton
              icon={RiDashboardHorizontalLine}
              label="总览"
              badge={todoCount > 0 ? <StatusDot color="yellow" halo={screen !== 'overview'} /> : undefined}
              collapsedDot={todoCount > 0 ? <StatusDot color="yellow" halo={false} /> : undefined}
              isSelected={screen === 'overview'}
              collapsed={collapsed}
              onClick={() => onScreen('overview')}
            />
          ) : null}
          <SidebarNavButton
            icon={RiBriefcase4Line}
            label="工作区"
            isSelected={workspace}
            collapsed={collapsed}
            onClick={() => onScreen('analysis')}
          />
          <SidebarNavButton
            icon={RiBook2Line}
            label="成果库"
            isSelected={screen === 'deliverables'}
            collapsed={collapsed}
            onClick={() => onScreen('deliverables')}
          />
        </nav>
      </div>

      {/* Bottom utility section */}
      <div className={cx('flex w-full flex-col gap-1 border-t border-border-divider pt-2.5', collapsed && 'items-center')}>
        {onGuide ? (
          <SidebarNavButton
            icon={RiBookOpenLine}
            label="使用指南"
            collapsed={collapsed}
            onClick={onGuide}
            className="fnd-head__help"
            title="使用指南（⌘/Ctrl + ?）"
            aria-keyshortcuts="Meta+? Control+?"
          />
        ) : null}
        {onSettings ? (
          <SidebarNavButton
            icon={RiSettings4Line}
            label="设置"
            isSelected={screen === 'settings'}
            collapsed={collapsed}
            onClick={onSettings}
            className="fnd-head__settings"
            title="设置（⌘/Ctrl + ,）"
            aria-keyshortcuts="Meta+, Control+,"
          />
        ) : null}
        {!collapsed ? (
          <div className="mt-1 flex items-center justify-between px-1 py-0.5">
            <span className="text-caption-1-medium text-text-tertiary">外观</span>
            <ThemeSwitch />
          </div>
        ) : null}
      </div>
    </aside>
  );
}
