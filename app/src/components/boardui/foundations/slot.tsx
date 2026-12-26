import { cloneElement, isValidElement, type HTMLAttributes, type ReactElement, type ReactNode } from 'react';
import { cx } from '@/utils/cx.js';

type AnyProps = Record<string, unknown>;

function mergeProps(slotProps: AnyProps, childProps: AnyProps): AnyProps {
  const merged: AnyProps = { ...slotProps, ...childProps };
  for (const key of Object.keys(slotProps)) {
    const a = slotProps[key];
    const b = childProps[key];
    if (key === 'className') {
      merged.className = cx(typeof a === 'string' ? a : undefined, typeof b === 'string' ? b : undefined);
    } else if (key === 'style' && a && b && typeof a === 'object' && typeof b === 'object') {
      merged.style = { ...(a as object), ...(b as object) };
    } else if (/^on[A-Z]/.test(key) && typeof a === 'function' && typeof b === 'function') {
      merged[key] = (...args: unknown[]) => {
        (b as (...a: unknown[]) => void)(...args);
        (a as (...a: unknown[]) => void)(...args);
      };
    }
  }
  return merged;
}

/** Lightweight asChild slot that forwards className, style, data-*, aria-*, and handlers onto a single child element. */
export function Slot({ children, ...slotProps }: HTMLAttributes<HTMLElement> & { children?: ReactNode; [key: string]: unknown }) {
  if (!isValidElement(children)) return null;
  const child = children as ReactElement<AnyProps>;
  return cloneElement(child, mergeProps(slotProps, child.props));
}
