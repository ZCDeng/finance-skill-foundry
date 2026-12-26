import {
  cloneElement,
  createContext,
  isValidElement,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ComponentProps,
  type ReactElement,
  type ReactNode,
  type Ref,
  type RefObject,
} from 'react';
import { Popover as AriaPopover, type PopoverProps as AriaPopoverProps } from 'react-aria-components';

import { useDirection } from '@/components/boardui/foundations/direction.js';
import { useNativeCover } from '@/components/boardui/foundations/native-cover.js';
import { cx } from '@/utils/cx.js';
import { useDismissOnOutsidePress } from '@/utils/use-dismiss-on-outside-press.js';

interface PopoverCtx {
  open: boolean;
  setOpen(next: boolean): void;
  contentId: string;
  triggerRef: RefObject<HTMLElement | null>;
  anchorRef: RefObject<HTMLElement | null>;
  popoverRef: RefObject<HTMLElement | null>;
  onOutsideRef: RefObject<(() => void) | undefined>;
}

const Ctx = createContext<PopoverCtx | null>(null);

function assignRef<T>(ref: Ref<T> | undefined, value: T | null) {
  if (!ref) return;
  if (typeof ref === 'function') ref(value);
  else (ref as { current: T | null }).current = value;
}

function toPlacement(side: 'top' | 'bottom' | 'left' | 'right', align: 'start' | 'center' | 'end'): AriaPopoverProps['placement'] {
  if (align === 'center') return side;
  if (side === 'left' || side === 'right') return `${side} ${align === 'start' ? 'top' : 'bottom'}`;
  return `${side} ${align}`;
}

export interface PopoverProps {
  open?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  coversNative?: boolean;
  children?: ReactNode;
}

/** BoardUI Soft Blur-In Popover powered by React Aria Popover (150ms scale-95 blur-[2px]). */
function Popover({ open: controlled, defaultOpen = false, onOpenChange, coversNative = false, children }: PopoverProps) {
  const [uncontrolled, setUncontrolled] = useState(defaultOpen);
  const contentId = useId();
  const triggerRef = useRef<HTMLElement | null>(null);
  const anchorRef = useRef<HTMLElement | null>(null);
  const popoverRef = useRef<HTMLElement | null>(null);
  const onOutsideRef = useRef<(() => void) | undefined>(undefined);
  const open = controlled ?? uncontrolled;
  const setOpen = (next: boolean) => {
    if (controlled === undefined) setUncontrolled(next);
    onOpenChange?.(next);
  };
  useNativeCover(coversNative && open);
  useDismissOnOutsidePress(
    open,
    () => {
      onOutsideRef.current?.();
      setOpen(false);
    },
    [triggerRef, anchorRef, popoverRef],
  );

  return (
    <Ctx.Provider value={{ open, setOpen, contentId, triggerRef, anchorRef, popoverRef, onOutsideRef }}>
      {children}
    </Ctx.Provider>
  );
}

function PopoverAnchor({ asChild = false, children, ...props }: ComponentProps<'div'> & { asChild?: boolean }) {
  const ctx = useContext(Ctx);
  if (asChild && isValidElement(children)) {
    const child = children as ReactElement<Record<string, unknown>>;
    const existingRef = child.props.ref as Ref<HTMLElement> | undefined;
    return cloneElement(child, {
      ...props,
      'data-slot': 'popover-anchor',
      ref: (node: HTMLElement | null) => {
        if (ctx) ctx.anchorRef.current = node;
        assignRef(existingRef, node);
      },
    });
  }
  return (
    <div
      data-slot="popover-anchor"
      ref={(node) => { if (ctx) ctx.anchorRef.current = node; }}
      {...props}
    >
      {children}
    </div>
  );
}

function PopoverTrigger({ asChild = false, children, onClick, ...props }: ComponentProps<'button'> & { asChild?: boolean }) {
  const ctx = useContext(Ctx);
  const handleToggle = () => {
    if (!ctx) return;
    ctx.setOpen(!ctx.open);
  };
  if (asChild && isValidElement(children)) {
    const child = children as ReactElement<Record<string, unknown>>;
    const existingRef = child.props.ref as Ref<HTMLElement> | undefined;
    const childClick = child.props.onClick as ((e: React.MouseEvent<HTMLElement>) => void) | undefined;
    return cloneElement(child, {
      'data-slot': 'popover-trigger',
      'data-state': ctx?.open ? 'open' : 'closed',
      'aria-expanded': ctx?.open ?? false,
      'aria-controls': ctx?.open ? ctx.contentId : undefined,
      ref: (node: HTMLElement | null) => {
        if (ctx) ctx.triggerRef.current = node;
        assignRef(existingRef, node);
      },
      onClick: (event: React.MouseEvent<HTMLElement>) => {
        childClick?.(event);
        onClick?.(event as unknown as React.MouseEvent<HTMLButtonElement>);
        if (!event.defaultPrevented) handleToggle();
      },
    });
  }
  return (
    <button
      type="button"
      data-slot="popover-trigger"
      data-state={ctx?.open ? 'open' : 'closed'}
      aria-expanded={ctx?.open ?? false}
      aria-controls={ctx?.open ? ctx.contentId : undefined}
      ref={(node) => { if (ctx) ctx.triggerRef.current = node; }}
      onClick={(event) => {
        onClick?.(event);
        if (!event.defaultPrevented) handleToggle();
      }}
      {...props}
    >
      {children}
    </button>
  );
}

export interface PopoverContentProps extends Omit<ComponentProps<'div'>, 'onFocus'> {
  align?: 'start' | 'center' | 'end';
  side?: 'top' | 'bottom' | 'left' | 'right';
  sideOffset?: number;
  collisionPadding?: number;
  onOpenAutoFocus?: (event: { preventDefault(): void }) => void;
  onCloseAutoFocus?: (event: { preventDefault(): void }) => void;
  onInteractOutside?: () => void;
  onEscapeKeyDown?: (event: KeyboardEvent) => void;
}

function PopoverContent({
  className,
  align = 'start',
  side = 'bottom',
  sideOffset = 6,
  collisionPadding = 12,
  onOpenAutoFocus,
  onCloseAutoFocus,
  onInteractOutside,
  onEscapeKeyDown,
  children,
  ref,
  id,
  'aria-label': ariaLabel,
  ...props
}: PopoverContentProps) {
  const ctx = useContext(Ctx);
  const direction = useDirection();
  const prevOpen = useRef(false);

  useEffect(() => {
    if (ctx) ctx.onOutsideRef.current = onInteractOutside;
  }, [ctx, onInteractOutside]);

  useEffect(() => {
    const isOpen = Boolean(ctx?.open);
    if (isOpen && ctx?.popoverRef.current) {
      ctx.popoverRef.current.id = id ?? ctx.contentId;
    }
    if (isOpen && !prevOpen.current) {
      let prevented = false;
      onOpenAutoFocus?.({ preventDefault: () => { prevented = true; } });
      if (!prevented) {
        const panel = ctx?.popoverRef.current;
        const focusable = panel?.querySelector<HTMLElement>('input:not(:disabled), button:not(:disabled), [tabindex="0"]');
        focusable?.focus();
      }
    } else if (!isOpen && prevOpen.current) {
      let prevented = false;
      onCloseAutoFocus?.({ preventDefault: () => { prevented = true; } });
      if (!prevented) ctx?.triggerRef.current?.focus();
    }
    prevOpen.current = isOpen;
  }, [ctx?.open]);

  useEffect(() => {
    if (!ctx?.open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      onEscapeKeyDown?.(event);
      if (!event.defaultPrevented) ctx.setOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [ctx?.open, onEscapeKeyDown]);

  if (!ctx || !ctx.open) return null;

  const anchor = ctx.anchorRef.current ? ctx.anchorRef : ctx.triggerRef;
  const placement = toPlacement(side, align);

  return (
    <AriaPopover
      isOpen={ctx.open}
      onOpenChange={(next) => ctx.setOpen(next)}
      triggerRef={anchor}
      isNonModal
      placement={placement}
      offset={sideOffset}
      containerPadding={collisionPadding}
      dir={direction}
      ref={ctx.popoverRef}
      {...({ id: id ?? ctx.contentId } as Record<string, unknown>)}
      data-slot="popover-content"
      data-side={side}
      className={cx(
        'z-50 overflow-y-auto rounded-2xl border border-border-button-default bg-background-primary-default text-text-primary shadow-dropdown outline-none',
        'transition duration-150 ease-out',
        'data-[entering]:opacity-0 data-[exiting]:opacity-0',
        'motion-safe:data-[entering]:scale-95 motion-safe:data-[entering]:blur-[2px]',
        'motion-safe:data-[exiting]:scale-95 motion-safe:data-[exiting]:blur-[2px]',
        'data-[placement=bottom]:origin-top data-[placement=top]:origin-bottom',
        className,
      )}
    >
      <div
        ref={ref}
        role="dialog"
        aria-label={ariaLabel ?? '弹层内容'}
        className="outline-none"
        {...props}
      >
        {children}
      </div>
    </AriaPopover>
  );
}

export { Popover, PopoverTrigger, PopoverAnchor, PopoverContent };
