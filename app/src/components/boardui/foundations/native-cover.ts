import { useEffect } from 'react';

/** Only Formulator still uses a native view above the renderer. */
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
