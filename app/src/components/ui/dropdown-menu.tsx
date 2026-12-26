import {
  cloneElement,
  createContext,
  isValidElement,
  useContext,
  useEffect,
  useRef,
  useState,
  type ComponentProps,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactElement,
  type ReactNode,
  type Ref,
  type RefObject,
} from 'react';
import { RiArrowRightSLine, RiCheckLine, RiCheckboxBlankCircleFill } from '@remixicon/react';
import { Dialog as AriaDialog, Popover as AriaPopover } from 'react-aria-components';

import { useDirection } from '@/components/boardui/foundations/direction.js';
import { useNativeCover } from '@/components/boardui/foundations/native-cover.js';
import { cx } from '@/utils/cx.js';
import { useDismissOnOutsidePress } from '@/utils/use-dismiss-on-outside-press.js';

interface MenuCtx {
  open: boolean;
  setOpen(next: boolean): void;
  triggerRef: RefObject<HTMLElement | null>;
  popoverRef: RefObject<HTMLElement | null>;
}

const Ctx = createContext<MenuCtx | null>(null);
const RadioCtx = createContext<{ value?: string; onValueChange?: (value: string) => void } | null>(null);

function assignRef<T>(ref: Ref<T> | undefined, value: T | null) {
  if (!ref) return;
  if (typeof ref === 'function') ref(value);
  else (ref as { current: T | null }).current = value;
}

export interface DropdownMenuProps {
  open?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  coversNative?: boolean;
  children?: ReactNode;
}

/**
 * BoardUI DropdownMenu powered by React Aria Popover (150ms soft blur-in,
 * rounded-2xl surface, shadow-dropdown, automatic Electron WebContentsView cover lock).
 */
function DropdownMenu({ open: controlled, defaultOpen = false, onOpenChange, coversNative = true, children }: DropdownMenuProps) {
  const [uncontrolled, setUncontrolled] = useState(defaultOpen);
  const triggerRef = useRef<HTMLElement | null>(null);
  const popoverRef = useRef<HTMLElement | null>(null);
  const open = controlled ?? uncontrolled;
  const setOpen = (next: boolean) => {
    if (controlled === undefined) setUncontrolled(next);
    onOpenChange?.(next);
  };
  useNativeCover(coversNative && open);
  useDismissOnOutsidePress(open, () => setOpen(false), [triggerRef, popoverRef]);
  return <Ctx.Provider value={{ open, setOpen, triggerRef, popoverRef }}>{children}</Ctx.Provider>;
}

function DropdownMenuPortal({ children }: { children?: ReactNode }) {
  return <>{children}</>;
}

function DropdownMenuTrigger({ asChild = false, children, onClick, ...props }: ComponentProps<'button'> & { asChild?: boolean }) {
  const ctx = useContext(Ctx);
  const toggle = () => ctx?.setOpen(!ctx.open);
  if (asChild && isValidElement(children)) {
    const child = children as ReactElement<Record<string, unknown>>;
    const existingRef = child.props.ref as Ref<HTMLElement> | undefined;
    const childClick = child.props.onClick as ((e: React.MouseEvent<HTMLElement>) => void) | undefined;
    return cloneElement(child, {
      'data-slot': 'dropdown-menu-trigger',
      'data-state': ctx?.open ? 'open' : 'closed',
      'aria-haspopup': 'menu',
      'aria-expanded': ctx?.open ?? false,
      ref: (node: HTMLElement | null) => {
        if (ctx) ctx.triggerRef.current = node;
        assignRef(existingRef, node);
      },
      onClick: (event: React.MouseEvent<HTMLElement>) => {
        childClick?.(event);
        onClick?.(event as unknown as React.MouseEvent<HTMLButtonElement>);
        if (!event.defaultPrevented) toggle();
      },
    });
  }
  return (
    <button
      type="button"
      data-slot="dropdown-menu-trigger"
      data-state={ctx?.open ? 'open' : 'closed'}
      aria-haspopup="menu"
      aria-expanded={ctx?.open ?? false}
      ref={(node) => { if (ctx) ctx.triggerRef.current = node; }}
      onClick={(event) => {
        onClick?.(event);
        if (!event.defaultPrevented) toggle();
      }}
      {...props}
    >
      {children}
    </button>
  );
}

export interface DropdownMenuContentProps extends ComponentProps<'div'> {
  align?: 'start' | 'center' | 'end';
  sideOffset?: number;
  collisionPadding?: number;
}

function DropdownMenuContent({
  className,
  align = 'start',
  sideOffset = 6,
  collisionPadding = 12,
  children,
  'aria-label': ariaLabel,
  ...props
}: DropdownMenuContentProps) {
  const ctx = useContext(Ctx);
  const direction = useDirection();
  const prevOpen = useRef(false);

  useEffect(() => {
    const isOpen = Boolean(ctx?.open);
    if (isOpen && !prevOpen.current) {
      const first = ctx?.popoverRef.current?.querySelector<HTMLElement>('[role^="menuitem"]:not([aria-disabled="true"])');
      first?.focus();
    } else if (!isOpen && prevOpen.current) {
      ctx?.triggerRef.current?.focus();
    }
    prevOpen.current = isOpen;
  }, [ctx?.open]);

  useEffect(() => {
    if (!ctx?.open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        ctx.setOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [ctx?.open]);

  if (!ctx || !ctx.open) return null;

  const placement = align === 'end' ? 'bottom end' : align === 'center' ? 'bottom' : 'bottom start';

  const onMenuKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
    const items = [...(ctx.popoverRef.current?.querySelectorAll<HTMLElement>('[role^="menuitem"]:not([aria-disabled="true"])') ?? [])];
    if (!items.length) return;
    event.preventDefault();
    const current = items.indexOf(document.activeElement as HTMLElement);
    const next = event.key === 'Home' ? 0
      : event.key === 'End' ? items.length - 1
      : (current + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
    items[next]?.focus();
  };

  return (
    <AriaPopover
      isOpen={ctx.open}
      onOpenChange={(next) => ctx.setOpen(next)}
      triggerRef={ctx.triggerRef}
      isNonModal
      placement={placement}
      offset={sideOffset}
      containerPadding={collisionPadding}
      dir={direction}
      ref={ctx.popoverRef}
      data-slot="dropdown-menu-content"
      className={cx(
        'z-50 min-w-[11rem] overflow-x-hidden overflow-y-auto rounded-2xl border border-border-button-default bg-background-primary-default p-1.5 text-text-primary shadow-dropdown outline-none',
        'transition duration-150 ease-out',
        'data-[entering]:opacity-0 data-[exiting]:opacity-0',
        'motion-safe:data-[entering]:scale-95 motion-safe:data-[entering]:blur-[2px]',
        'motion-safe:data-[exiting]:scale-95 motion-safe:data-[exiting]:blur-[2px]',
        className,
      )}
    >
      <AriaDialog aria-label={ariaLabel ?? '操作菜单'} className="outline-none">
        <div role="menu" aria-label={ariaLabel} onKeyDown={onMenuKeyDown} className="flex flex-col gap-0.5" {...props}>
          {children}
        </div>
      </AriaDialog>
    </AriaPopover>
  );
}

function DropdownMenuGroup({ className, ...props }: ComponentProps<'div'>) {
  return <div role="group" data-slot="dropdown-menu-group" className={cx('flex flex-col gap-0.5', className)} {...props} />;
}

export interface DropdownMenuItemProps extends Omit<ComponentProps<'button'>, 'onSelect'> {
  inset?: boolean;
  variant?: 'default' | 'destructive';
  onSelect?: (event: { preventDefault(): void }) => void;
}

function DropdownMenuItem({
  className,
  inset,
  variant = 'default',
  disabled,
  onSelect,
  onClick,
  children,
  ...props
}: DropdownMenuItemProps) {
  const ctx = useContext(Ctx);
  return (
    <button
      type="button"
      role="menuitem"
      data-slot="dropdown-menu-item"
      data-inset={inset || undefined}
      data-variant={variant}
      data-disabled={disabled ? '' : undefined}
      aria-disabled={disabled || undefined}
      disabled={disabled}
      onClick={(event) => {
        onClick?.(event);
        if (disabled || event.defaultPrevented) return;
        let prevented = false;
        onSelect?.({ preventDefault: () => { prevented = true; } });
        if (!prevented) ctx?.setOpen(false);
      }}
      className={cx(
        'relative flex w-full cursor-pointer items-center gap-2 rounded-lg border-0 bg-transparent px-2.5 py-2 text-start text-body-2-medium text-text-primary outline-none select-none',
        'transition-colors duration-150 ease hover:bg-dropdown-item-hover-background focus:bg-dropdown-item-hover-background',
        'disabled:pointer-events-none disabled:opacity-50',
        'data-[inset]:pl-8',
        'data-[variant=destructive]:text-[var(--fnd-warning)] data-[variant=destructive]:hover:bg-[var(--fnd-warning-fill)] data-[variant=destructive]:focus:bg-[var(--fnd-warning-fill)]',
        '[&_svg]:pointer-events-none [&_svg]:shrink-0',
        className,
      )}
      {...props}
    >
      {children}
    </button>
  );
}

function DropdownMenuCheckboxItem({
  className,
  children,
  checked,
  disabled,
  onCheckedChange,
  onSelect,
  ...props
}: Omit<ComponentProps<'button'>, 'onSelect'> & {
  checked?: boolean;
  onCheckedChange?: (checked: boolean) => void;
  onSelect?: (event: { preventDefault(): void }) => void;
}) {
  const ctx = useContext(Ctx);
  return (
    <button
      type="button"
      role="menuitemcheckbox"
      aria-checked={Boolean(checked)}
      data-slot="dropdown-menu-checkbox-item"
      disabled={disabled}
      onClick={() => {
        if (disabled) return;
        onCheckedChange?.(!checked);
        let prevented = false;
        onSelect?.({ preventDefault: () => { prevented = true; } });
        if (!prevented) ctx?.setOpen(false);
      }}
      className={cx(
        'relative flex w-full cursor-pointer items-center gap-2 rounded-lg border-0 bg-transparent py-2 pr-2.5 pl-8 text-start text-body-2-medium text-text-primary outline-none select-none',
        'transition-colors duration-150 ease hover:bg-dropdown-item-hover-background focus:bg-dropdown-item-hover-background',
        'disabled:pointer-events-none disabled:opacity-50',
        className,
      )}
      {...props}
    >
      <span className="pointer-events-none absolute left-2.5 flex size-4 items-center justify-center text-accent-text">
        {checked ? <RiCheckLine className="size-4" aria-hidden /> : null}
      </span>
      {children}
    </button>
  );
}

function DropdownMenuRadioGroup({
  value,
  onValueChange,
  children,
  ...props
}: ComponentProps<'div'> & { value?: string; onValueChange?: (value: string) => void }) {
  return (
    <RadioCtx.Provider value={{ value, onValueChange }}>
      <div role="group" data-slot="dropdown-menu-radio-group" className="flex flex-col gap-0.5" {...props}>
        {children}
      </div>
    </RadioCtx.Provider>
  );
}

function DropdownMenuRadioItem({
  className,
  children,
  value,
  disabled,
  onSelect,
  ...props
}: Omit<ComponentProps<'button'>, 'onSelect'> & { value: string; onSelect?: (event: { preventDefault(): void }) => void }) {
  const ctx = useContext(Ctx);
  const radio = useContext(RadioCtx);
  const checked = radio?.value === value;
  return (
    <button
      type="button"
      role="menuitemradio"
      aria-checked={checked}
      data-slot="dropdown-menu-radio-item"
      disabled={disabled}
      onClick={() => {
        if (disabled) return;
        radio?.onValueChange?.(value);
        let prevented = false;
        onSelect?.({ preventDefault: () => { prevented = true; } });
        if (!prevented) ctx?.setOpen(false);
      }}
      className={cx(
        'relative flex w-full cursor-pointer items-center gap-2 rounded-lg border-0 bg-transparent py-2 pr-2.5 pl-8 text-start text-body-2-medium text-text-primary outline-none select-none',
        'transition-colors duration-150 ease hover:bg-dropdown-item-hover-background focus:bg-dropdown-item-hover-background',
        'disabled:pointer-events-none disabled:opacity-50',
        className,
      )}
      {...props}
    >
      <span className="pointer-events-none absolute left-2.5 flex size-3.5 items-center justify-center text-accent-text">
        {checked ? <RiCheckboxBlankCircleFill className="size-2" aria-hidden /> : null}
      </span>
      {children}
    </button>
  );
}

function DropdownMenuLabel({ className, inset, ...props }: ComponentProps<'div'> & { inset?: boolean }) {
  return (
    <div
      data-slot="dropdown-menu-label"
      data-inset={inset || undefined}
      className={cx('px-2.5 py-1.5 text-caption-1-medium text-text-secondary data-[inset]:pl-8', className)}
      {...props}
    />
  );
}

function DropdownMenuSeparator({ className, ...props }: ComponentProps<'div'>) {
  return <div role="separator" data-slot="dropdown-menu-separator" className={cx('-mx-1.5 my-1 h-px bg-separator-border', className)} {...props} />;
}

function DropdownMenuShortcut({ className, ...props }: ComponentProps<'span'>) {
  return (
    <span
      data-slot="dropdown-menu-shortcut"
      className={cx('ml-auto text-caption-1-regular text-text-tertiary', className)}
      {...props}
    />
  );
}

function DropdownMenuSub({ children }: { children?: ReactNode }) {
  return <>{children}</>;
}

function DropdownMenuSubTrigger({ className, inset, children, ...props }: ComponentProps<'button'> & { inset?: boolean }) {
  return (
    <button
      type="button"
      data-slot="dropdown-menu-sub-trigger"
      data-inset={inset || undefined}
      className={cx(
        'flex w-full cursor-pointer items-center gap-2 rounded-lg border-0 bg-transparent px-2.5 py-2 text-body-2-medium text-text-primary outline-none select-none',
        'hover:bg-dropdown-item-hover-background',
        className,
      )}
      {...props}
    >
      {children}
      <RiArrowRightSLine className="ml-auto size-4 text-foreground-icon-secondary" aria-hidden />
    </button>
  );
}

function DropdownMenuSubContent({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="dropdown-menu-sub-content"
      className={cx(
        'z-50 min-w-[10rem] overflow-hidden rounded-2xl border border-border-button-default bg-background-primary-default p-1.5 text-text-primary shadow-dropdown',
        className,
      )}
      {...props}
    />
  );
}

export {
  DropdownMenu,
  DropdownMenuPortal,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuLabel,
  DropdownMenuItem,
  DropdownMenuCheckboxItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuSub,
  DropdownMenuSubTrigger,
  DropdownMenuSubContent,
};
