import { useEffect } from 'react';

/**
 * Reference-counted cover lock for Electron native WebContentsView panes.
 *
 * The embedded DSH conversation pane renders as an OS-level view above DOM
 * content inside its rect. Any overlay (Modal, AlertDialog, Drawer, CommandPalette,
 * Dropdown, Popover) that can cross the pane calls `useNativeCover(isOpen)` so
 * Workspace hides the native view while at least one cover is active and restores
 * it only when the last cover closes.
 */
let activeCoverCount = 0;

function notifyCover() {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(
    new CustomEvent<{ open: boolean }>('foundry:workspace-native-cover', {
      detail: { open: activeCoverCount > 0 },
    }),
  );
}

export function acquireNativeCover(): () => void {
  activeCoverCount += 1;
  if (activeCoverCount === 1) notifyCover();
  let released = false;
  return () => {
    if (released) return;
    released = true;
    activeCoverCount = Math.max(0, activeCoverCount - 1);
    if (activeCoverCount === 0) notifyCover();
  };
}

export function useNativeCover(open: boolean): void {
  useEffect(() => {
    if (!open) return;
    return acquireNativeCover();
  }, [open]);
}
