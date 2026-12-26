import type { ReactNode } from 'react';
import './components.css';
import { APP_NAME, FoundrySidebar } from './FoundrySidebar.js';

export type Screen = 'overview' | 'analysis' | 'workbench' | 'formulator' | 'tasks' | 'deliverables' | 'settings';

export interface ShellProps {
  screen: Screen;
  onScreen(screen: Screen): void;
  strip?: ReactNode;
  onGuide?(): void;
  /** 设置 opens from the sidebar footer; a build without settings hides the entry. */
  onSettings?(): void;
  /** Opens the global ⌘K command palette when wired in App. */
  onOpenPalette?(): void;
  /** Pending manager to-dos badge count shown beside 总览. */
  todoCount?: number;
  covered?: boolean;
  /** False in a build whose bridge cannot read 总览: the tab is left out rather than opening an empty page. */
  overview?: boolean;
  children: ReactNode;
}

export { APP_NAME };

export function Shell({
  screen,
  onScreen,
  strip,
  onGuide,
  onSettings,
  onOpenPalette,
  todoCount,
  covered,
  overview = true,
  children,
}: ShellProps) {
  const workspace = screen === 'analysis' || screen === 'workbench';
  const embedded = covered === true || workspace || screen === 'formulator';
  return (
    <div className="fnd-shell" data-screen={screen} data-embedded={embedded ? 'yes' : 'no'}>
      <div className="fnd-sidebar-rail">
        <FoundrySidebar
          screen={screen}
          onScreen={onScreen}
          onGuide={onGuide}
          onSettings={onSettings}
          onOpenPalette={onOpenPalette}
          overview={overview}
          todoCount={todoCount}
        />
      </div>
      <div className="fnd-shell__body">
        {strip}
        <main className="fnd-column">{children}</main>
      </div>
    </div>
  );
}
