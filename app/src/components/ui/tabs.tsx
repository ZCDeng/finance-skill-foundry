import {
  createContext,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentProps,
  type KeyboardEvent,
} from 'react';
import { cva, type VariantProps } from 'class-variance-authority';
import { cx } from '@/utils/cx.js';

const useIsomorphicLayoutEffect = typeof window !== 'undefined' ? useLayoutEffect : useEffect;

interface TabsCtx {
  value: string;
  setValue(next: string): void;
  activationMode: 'automatic' | 'manual';
  orientation: 'horizontal' | 'vertical';
  baseId: string;
}

const Ctx = createContext<TabsCtx>({
  value: '',
  setValue: () => {},
  activationMode: 'automatic',
  orientation: 'horizontal',
  baseId: '',
});

export interface TabsProps extends ComponentProps<'div'> {
  value?: string;
  defaultValue?: string;
  onValueChange?: (value: string) => void;
  activationMode?: 'automatic' | 'manual';
  orientation?: 'horizontal' | 'vertical';
}

function Tabs({
  className,
  value: controlled,
  defaultValue = '',
  onValueChange,
  activationMode = 'automatic',
  orientation = 'horizontal',
  children,
  ...props
}: TabsProps) {
  const [uncontrolled, setUncontrolled] = useState(defaultValue);
  const baseId = useId();
  const value = controlled ?? uncontrolled;
  const setValue = (next: string) => {
    if (next === value) return;
    if (controlled === undefined) setUncontrolled(next);
    onValueChange?.(next);
  };
  return (
    <Ctx.Provider value={{ value, setValue, activationMode, orientation, baseId }}>
      <div
        data-slot="tabs"
        data-orientation={orientation}
        className={cx('group/tabs flex data-[orientation=horizontal]:flex-col', className)}
        {...props}
      >
        {children}
      </div>
    </Ctx.Provider>
  );
}

const tabsListVariants = cva(
  'group/tabs-list relative inline-flex w-fit items-center text-text-secondary',
  {
    variants: {
      variant: {
        default: 'h-9 gap-1 rounded-2lg bg-segmented-control-background p-1',
        line: 'h-auto gap-5 rounded-none bg-transparent p-0',
      },
    },
    defaultVariants: {
      variant: 'line',
    },
  },
);

type Underline = { left: number; width: number };

function TabsList({
  className,
  variant = 'line',
  children,
  ...props
}: ComponentProps<'div'> & VariantProps<typeof tabsListVariants>) {
  const { orientation, value } = useContext(Ctx);
  const listRef = useRef<HTMLDivElement>(null);
  const [underline, setUnderline] = useState<Underline | null>(null);

  useIsomorphicLayoutEffect(() => {
    if (variant !== 'line') return;
    const el = listRef.current;
    if (!el) return;
    const measure = () => {
      const selected = el.querySelector<HTMLElement>('[role="tab"][data-state="active"]');
      if (selected && selected.offsetWidth > 0) {
        setUnderline({ left: selected.offsetLeft, width: selected.offsetWidth });
      } else {
        setUnderline(null);
      }
    };
    measure();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    const observeTabs = () => el.querySelectorAll('[role="tab"]').forEach((tab) => ro?.observe(tab));
    observeTabs();
    const mo = new MutationObserver(() => { observeTabs(); measure(); });
    mo.observe(el, { attributes: true, childList: true, characterData: true, subtree: true, attributeFilter: ['data-state'] });
    return () => {
      mo.disconnect();
      ro?.disconnect();
    };
  }, [variant, value]);

  return (
    <div
      ref={listRef}
      role="tablist"
      aria-orientation={orientation}
      data-slot="tabs-list"
      data-variant={variant}
      className={cx(tabsListVariants({ variant }), className)}
      {...props}
    >
      {children}
      {variant === 'line' ? (
        <span
          data-slot="tabs-indicator"
          aria-hidden
          className="pointer-events-none absolute bottom-0 left-0 h-0.5 rounded-full bg-accent-600 transition-[transform,width] duration-200 ease-out dark:bg-accent-400"
          style={underline ? { transform: `translateX(${underline.left}px)`, width: underline.width, display: 'block' } : { display: 'none' }}
        />
      ) : null}
    </div>
  );
}

export interface TabsTriggerProps extends ComponentProps<'button'> {
  value: string;
}

function TabsTrigger({ className, value: triggerValue, onClick, onMouseDown, onKeyDown, disabled, id, ...props }: TabsTriggerProps) {
  const { value, setValue, activationMode, orientation } = useContext(Ctx);
  const active = value === triggerValue;

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    onKeyDown?.(event);
    if (event.defaultPrevented) return;
    const prevKey = orientation === 'vertical' ? 'ArrowUp' : 'ArrowLeft';
    const nextKey = orientation === 'vertical' ? 'ArrowDown' : 'ArrowRight';
    if (![prevKey, nextKey, 'Home', 'End'].includes(event.key)) return;
    const list = event.currentTarget.closest('[role="tablist"]');
    if (!list) return;
    const tabs = [...list.querySelectorAll<HTMLButtonElement>('[role="tab"]:not(:disabled)')];
    const index = tabs.indexOf(event.currentTarget);
    if (index < 0 || !tabs.length) return;
    event.preventDefault();
    const target = event.key === 'Home' ? tabs[0]
      : event.key === 'End' ? tabs[tabs.length - 1]
      : tabs[(index + (event.key === nextKey ? 1 : -1) + tabs.length) % tabs.length];
    target.focus();
    const nextVal = target.dataset.tabValue;
    if (activationMode === 'automatic' && nextVal !== undefined) setValue(nextVal);
  };

  return (
    <button
      type="button"
      role="tab"
      id={id}
      data-slot="tabs-trigger"
      data-tab-value={triggerValue}
      data-state={active ? 'active' : 'inactive'}
      aria-selected={active}
      tabIndex={active || !value ? 0 : -1}
      disabled={disabled}
      onMouseDown={(event) => {
        onMouseDown?.(event);
        if (!event.defaultPrevented && !disabled && event.button === 0 && !event.ctrlKey) {
          setValue(triggerValue);
        }
      }}
      onClick={(event) => {
        onClick?.(event);
        if (!event.defaultPrevented && !disabled) setValue(triggerValue);
      }}
      onKeyDown={handleKeyDown}
      className={cx(
        'relative inline-flex items-center justify-center gap-1.5 whitespace-nowrap',
        'border-0 bg-transparent text-body-medium',
        'cursor-pointer text-text-secondary transition-colors duration-150 ease',
        'enabled:hover:text-text-primary',
        'disabled:cursor-not-allowed disabled:opacity-50',
        'data-[state=active]:text-accent-text',
        'group-data-[variant=default]/tabs-list:rounded-lg group-data-[variant=default]/tabs-list:px-3 group-data-[variant=default]/tabs-list:py-1',
        'group-data-[variant=default]/tabs-list:data-[state=active]:bg-segmented-control-selected-background group-data-[variant=default]/tabs-list:data-[state=active]:text-text-primary group-data-[variant=default]/tabs-list:data-[state=active]:shadow-xs',
        '[&_span]:text-caption-1-medium [&_span]:text-text-secondary',
        className,
      )}
      {...props}
    />
  );
}

export interface TabsContentProps extends ComponentProps<'div'> {
  value: string;
}

function TabsContent({ className, value: panelValue, ...props }: TabsContentProps) {
  const { value } = useContext(Ctx);
  const active = value === panelValue;
  if (!active) return null;
  return (
    <div
      role="tabpanel"
      data-slot="tabs-content"
      data-state="active"
      className={cx('flex-1 outline-none', className)}
      {...props}
    />
  );
}

export { Tabs, TabsList, TabsTrigger, TabsContent, tabsListVariants };
