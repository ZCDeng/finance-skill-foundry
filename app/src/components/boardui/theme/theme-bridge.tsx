import { useEffect } from 'react';
import { flushSync } from 'react-dom';
import type { Appearance } from '@/bridge.js';

const THEME_TRANSITION_DURATION = 820;
const THEME_TRANSITION_EASING = 'cubic-bezier(0.16, 1, 0.3, 1)';
const THEME_TRANSITION_STYLE_ID = 'boardui-theme-transition-style';

export type ThemeTransitionOrigin = { x: number; y: number };

type ViewTransition = {
  ready: Promise<void>;
  finished: Promise<void>;
};

type ViewTransitionDocument = Document & {
  startViewTransition?: (update: () => void) => ViewTransition;
};

let themeTransitionRunning = false;

/** Resolve whether the document should currently paint dark mode. */
export function resolveIsDark(): boolean {
  if (typeof document === 'undefined') return false;
  const stamped = document.documentElement.dataset.theme;
  if (stamped === 'dark') return true;
  if (stamped === 'light') return false;
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    return window.matchMedia('(prefers-color-scheme: dark)').matches;
  }
  return false;
}

export function syncDarkClass(force?: boolean): void {
  if (typeof document === 'undefined') return;
  const isDark = force ?? resolveIsDark();
  document.documentElement.classList.toggle('dark', isDark);
}

/**
 * Keeps BoardUI's `.dark` class on `<html>` synchronized with Electron's
 * `nativeTheme.themeSource` (`prefers-color-scheme: dark`) and `/design-system.html`'s
 * `data-theme` attribute.
 */
export function ThemeBridge() {
  useEffect(() => {
    syncDarkClass();
    const media = typeof window.matchMedia === 'function'
      ? window.matchMedia('(prefers-color-scheme: dark)')
      : null;
    const onMedia = () => syncDarkClass();
    media?.addEventListener?.('change', onMedia);
    const observer = new MutationObserver(() => syncDarkClass());
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => {
      media?.removeEventListener?.('change', onMedia);
      observer.disconnect();
    };
  }, []);
  return null;
}

function createBlurCircleMask(): string {
  const svg = [
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">',
    '<defs><filter id="blur" x="-50%" y="-50%" width="200%" height="200%">',
    '<feGaussianBlur stdDeviation="2" /></filter></defs>',
    '<circle cx="50" cy="50" r="42" fill="white" filter="url(#blur)" />',
    '</svg>',
  ].join('');
  return `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;
}

function installThemeTransitionStyle({ x, y }: ThemeTransitionOrigin, radius: number, duration: number) {
  document.getElementById(THEME_TRANSITION_STYLE_ID)?.remove();
  const mask = createBlurCircleMask();
  const finalMaskSize = radius * 2.5;
  const finalMaskX = x - finalMaskSize / 2;
  const finalMaskY = y - finalMaskSize / 2;
  const style = document.createElement('style');
  style.id = THEME_TRANSITION_STYLE_ID;
  style.textContent = `
    ::view-transition-new(root) {
      -webkit-mask-image: ${mask};
      mask-image: ${mask};
      -webkit-mask-repeat: no-repeat;
      mask-repeat: no-repeat;
      animation: boardui-theme-mask-reveal ${duration}ms ${THEME_TRANSITION_EASING} both;
      transform-origin: ${x}px ${y}px;
      will-change: -webkit-mask-size, -webkit-mask-position, mask-size, mask-position;
    }
    @keyframes boardui-theme-mask-reveal {
      from {
        -webkit-mask-position: ${x}px ${y}px;
        mask-position: ${x}px ${y}px;
        -webkit-mask-size: 0px 0px;
        mask-size: 0px 0px;
      }
      to {
        -webkit-mask-position: ${finalMaskX}px ${finalMaskY}px;
        mask-position: ${finalMaskX}px ${finalMaskY}px;
        -webkit-mask-size: ${finalMaskSize}px ${finalMaskSize}px;
        mask-size: ${finalMaskSize}px ${finalMaskSize}px;
      }
    }
  `;
  document.head.appendChild(style);
  return style;
}

/**
 * Runs BoardUI's click-origin circular View Transition when switching light/dark,
 * falling back cleanly to instant toggle under reduced motion or unsupported engines.
 */
export async function applyAppearanceWithTransition(
  next: Appearance,
  commit: () => void,
  options: { origin?: ThemeTransitionOrigin | null; element?: HTMLElement | null; duration?: number } = {},
): Promise<void> {
  if (typeof document === 'undefined' || typeof window === 'undefined') {
    commit();
    return;
  }
  const systemDark = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-color-scheme: dark)').matches;
  const targetDark = next === 'dark' ? true : next === 'light' ? false : systemDark;
  const currentDark = document.documentElement.classList.contains('dark');
  const reduceMotion = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const transitionDocument = document as ViewTransitionDocument;

  if (!transitionDocument.startViewTransition || reduceMotion || targetDark === currentDark || themeTransitionRunning) {
    commit();
    syncDarkClass(targetDark);
    return;
  }

  const rect = options.element?.getBoundingClientRect();
  const rawX = options.origin?.x ?? (rect ? rect.left + rect.width / 2 : window.innerWidth / 2);
  const rawY = options.origin?.y ?? (rect ? rect.top + rect.height / 2 : window.innerHeight / 2);
  const x = Math.min(Math.max(rawX, 0), window.innerWidth);
  const y = Math.min(Math.max(rawY, 0), window.innerHeight);
  const radius = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));

  themeTransitionRunning = true;
  document.documentElement.classList.add('theme-transitioning');
  const style = installThemeTransitionStyle({ x, y }, radius, options.duration ?? THEME_TRANSITION_DURATION);
  try {
    const transition = transitionDocument.startViewTransition(() => {
      flushSync(() => {
        commit();
        syncDarkClass(targetDark);
      });
    });
    await transition.ready;
    await transition.finished;
  } catch {
    commit();
    syncDarkClass(targetDark);
  } finally {
    style.remove();
    document.documentElement.classList.remove('theme-transitioning');
    themeTransitionRunning = false;
  }
}
