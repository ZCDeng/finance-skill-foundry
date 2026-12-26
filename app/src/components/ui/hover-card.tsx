import {
  cloneElement,
  createContext,
  isValidElement,
  useContext,
  useEffect,
  useRef,
  useState,
  type ComponentProps,
  type ReactElement,
  type ReactNode,
  type Ref,
  type RefObject,
} from 'react';
import { Popover as AriaPopover, type PopoverProps as AriaPopoverProps } from 'react-aria-components';
import { cx } from '@/utils/cx.js';

function toPlacement(side: 'top' | 'bottom' | 'left' | 'right', align: 'start' | 'center' | 'end'): AriaPopoverProps['placement'] {
  if (align === 'center') return side;
  if (side === 'left' || side === 'right') return `${side} ${align === 'start' ? 'top' : 'bottom'}`;
  return `${side} ${align}`;
}

interface HoverCtx {
  open: boolean;
  schedule(next: boolean): void;
  triggerRef: RefObject<HTMLElement | null>;
}

const Ctx = createContext<HoverCtx | null>(null);

function assignRef<T>(ref: Ref<T> | undefined, value: T | null) {
  if (!ref) return;
  if (typeof ref === 'function') ref(value);
  else (ref as { current: T | null }).current = value;
}

export interface HoverCardProps {
  open?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  openDelay?: number;
  closeDelay?: number;
  children?: ReactNode;
}

/** BoardUI pointer-preview HoverCard (150ms soft blur-in) without Radix dependency. */
function HoverCard({
  open: controlled,
  defaultOpen = false,
  onOpenChange,
  openDelay = 120,
  closeDelay = 140,
  children,
}: HoverCardProps) {
  const [uncontrolled, setUncontrolled] = useState(defaultOpen);
  const triggerRef = useRef<HTMLElement | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const open = controlled ?? uncontrolled;

  const setOpen = (next: boolean) => {
    if (controlled === undefined) setUncontrolled(next);
    onOpenChange?.(next);
  };

  const schedule = (next: boolean) => {
    if (timer.current) clearTimeout(timer.current);
    const delay = next ? openDelay : closeDelay;
    if (delay <= 0) setOpen(next);
    else timer.current = setTimeout(() => setOpen(next), delay);
  };

  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  return <Ctx.Provider value={{ open, schedule, triggerRef }}>{children}</Ctx.Provider>;
}

function HoverCardTrigger({ asChild = false, children, ...props }: ComponentProps<'span'> & { asChild?: boolean }) {
  const ctx = useContext(Ctx);
  const enter = () => ctx?.schedule(true);
  const leave = () => ctx?.schedule(false);

  if (asChild && isValidElement(children)) {
    const child = children as ReactElement<Record<string, unknown>>;
    const existingRef = child.props.ref as Ref<HTMLElement> | undefined;
    return cloneElement(child, {
      'data-slot': 'hover-card-trigger',
      ref: (node: HTMLElement | null) => {
        if (ctx) ctx.triggerRef.current = node;
        assignRef(existingRef, node);
      },
      onPointerEnter: (e: React.PointerEvent<HTMLElement>) => {
        (child.props.onPointerEnter as ((ev: React.PointerEvent<HTMLElement>) => void) | undefined)?.(e);
        if (e.pointerType !== 'touch') enter();
      },
      onPointerLeave: (e: React.PointerEvent<HTMLElement>) => {
        (child.props.onPointerLeave as ((ev: React.PointerEvent<HTMLElement>) => void) | undefined)?.(e);
        if (e.pointerType !== 'touch') leave();
      },
      onMouseEnter: (e: React.MouseEvent<HTMLElement>) => {
        (child.props.onMouseEnter as ((ev: React.MouseEvent<HTMLElement>) => void) | undefined)?.(e);
        enter();
      },
      onMouseLeave: (e: React.MouseEvent<HTMLElement>) => {
        (child.props.onMouseLeave as ((ev: React.MouseEvent<HTMLElement>) => void) | undefined)?.(e);
        leave();
      },
      onFocus: (e: React.FocusEvent<HTMLElement>) => {
        (child.props.onFocus as ((ev: React.FocusEvent<HTMLElement>) => void) | undefined)?.(e);
        enter();
      },
      onBlur: (e: React.FocusEvent<HTMLElement>) => {
        (child.props.onBlur as ((ev: React.FocusEvent<HTMLElement>) => void) | undefined)?.(e);
        leave();
      },
    });
  }
  return (
    <span
      data-slot="hover-card-trigger"
      ref={(node) => { if (ctx) ctx.triggerRef.current = node; }}
      onPointerEnter={(e) => { if (e.pointerType !== 'touch') enter(); }}
      onPointerLeave={(e) => { if (e.pointerType !== 'touch') leave(); }}
      onMouseEnter={enter}
      onMouseLeave={leave}
      onFocus={enter}
      onBlur={leave}
      {...props}
    >
      {children}
    </span>
  );
}

export interface HoverCardContentProps extends ComponentProps<'div'> {
  side?: 'top' | 'bottom' | 'left' | 'right';
  align?: 'start' | 'center' | 'end';
  sideOffset?: number;
  collisionPadding?: number;
}

function HoverCardContent({
  className,
  side = 'bottom',
  align = 'start',
  sideOffset = 6,
  collisionPadding = 12,
  children,
  ...props
}: HoverCardContentProps) {
  const ctx = useContext(Ctx);
  if (!ctx || !ctx.open) return null;
  const placement = toPlacement(side, align);

  return (
    <AriaPopover
      isOpen={ctx.open}
      isNonModal
      triggerRef={ctx.triggerRef}
      placement={placement}
      offset={sideOffset}
      containerPadding={collisionPadding}
      data-slot="hover-card-content"
      className={cx(
        'z-50 flex overflow-hidden rounded-2xl border border-border-button-default bg-background-primary-default text-text-primary shadow-dropdown outline-none',
        'transition duration-150 ease-out',
        'data-[entering]:opacity-0 data-[exiting]:opacity-0',
        'motion-safe:data-[entering]:scale-95 motion-safe:data-[entering]:blur-[2px]',
        className,
      )}
    >
      <div
        onPointerEnter={(e) => { if (e.pointerType !== 'touch') ctx.schedule(true); }}
        onPointerLeave={(e) => { if (e.pointerType !== 'touch') ctx.schedule(false); }}
        onMouseEnter={() => ctx.schedule(true)}
        onMouseLeave={() => ctx.schedule(false)}
        className="flex min-w-0 flex-1"
        {...props}
      >
        {children}
      </div>
    </AriaPopover>
  );
}

export { HoverCard, HoverCardTrigger, HoverCardContent };
