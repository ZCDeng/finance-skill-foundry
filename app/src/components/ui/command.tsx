import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ComponentProps,
  type KeyboardEvent,
  type ReactNode,
  type Ref,
} from 'react';
import { RiSearchLine } from '@remixicon/react';
import { cx } from '@/utils/cx.js';

interface CommandCtx {
  activeValue: string;
  setActiveValue(value: string): void;
  activeId: string | undefined;
  setActiveId(id: string | undefined): void;
  resetToFirst(): void;
  rootRef: React.RefObject<HTMLDivElement | null>;
}

const Ctx = createContext<CommandCtx | null>(null);

function assignRef<T>(ref: Ref<T> | undefined, value: T | null) {
  if (!ref) return;
  if (typeof ref === 'function') ref(value);
  else (ref as { current: T | null }).current = value;
}

export interface CommandProps extends ComponentProps<'div'> {
  label?: string;
  shouldFilter?: boolean;
  loop?: boolean;
  value?: string;
  onValueChange?: (value: string) => void;
}

/**
 * BoardUI searchable option list with full keyboard navigation, IME composition guard,
 * pointer-movement activation (ignoring stale hover), and automatic aria-activedescendant sync.
 */
function Command({
  className,
  label,
  shouldFilter: _shouldFilter,
  loop: _loop,
  value: controlled,
  onValueChange,
  children,
  onKeyDown,
  ref,
  ...props
}: CommandProps) {
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [uncontrolled, setUncontrolled] = useState('');
  const [activeId, setActiveId] = useState<string | undefined>(undefined);
  const [resetTick, setResetTick] = useState(0);
  const lastResetTick = useRef(0);
  const activeValue = controlled ?? uncontrolled;

  const setActiveValue = useCallback(
    (next: string) => {
      if (controlled === undefined) setUncontrolled(next);
      onValueChange?.(next);
    },
    [controlled, onValueChange],
  );

  const resetToFirst = useCallback(() => {
    setResetTick((tick) => tick + 1);
  }, []);

  // Keep the first enabled item active on initial open, list updates, or query changes.
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const sync = (preferFirst: boolean) => {
      const items = [...root.querySelectorAll<HTMLElement>('[data-slot="command-item"]:not([aria-disabled="true"])')];
      if (!items.length) {
        setActiveId(undefined);
        return;
      }
      const existing = preferFirst ? undefined : items.find((item) => item.dataset.value === activeValue);
      const target = existing ?? items[0];
      if (target.dataset.value !== undefined && target.dataset.value !== activeValue) {
        setActiveValue(target.dataset.value);
      }
      setActiveId(target.id || undefined);
    };
    const shouldReset = resetTick !== lastResetTick.current;
    lastResetTick.current = resetTick;
    sync(shouldReset);
    const observer = new MutationObserver(() => sync(false));
    observer.observe(root, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [activeValue, resetTick, setActiveValue]);

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    onKeyDown?.(event);
    if (event.defaultPrevented || event.nativeEvent.isComposing) return;
    const root = rootRef.current;
    if (!root) return;
    const items = [...root.querySelectorAll<HTMLElement>('[data-slot="command-item"]:not([aria-disabled="true"])')];
    if (!items.length) return;

    const currentIndex = items.findIndex((item) => item.dataset.value === activeValue);
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp' || event.key === 'Home' || event.key === 'End') {
      event.preventDefault();
      const nextIndex = event.key === 'Home' ? 0
        : event.key === 'End' ? items.length - 1
        : currentIndex < 0 ? 0
        : (currentIndex + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
      const target = items[nextIndex];
      if (target?.dataset.value !== undefined) {
        setActiveValue(target.dataset.value);
        setActiveId(target.id || undefined);
        target.scrollIntoView?.({ block: 'nearest' });
      }
    } else if (event.key === 'Enter') {
      const target = currentIndex >= 0 ? items[currentIndex] : items[0];
      if (target) {
        event.preventDefault();
        target.click();
      }
    }
  };

  return (
    <Ctx.Provider value={{ activeValue, setActiveValue, activeId, setActiveId, resetToFirst, rootRef }}>
      <div
        ref={(node) => {
          rootRef.current = node;
          assignRef(ref, node);
        }}
        data-slot="command"
        onKeyDown={handleKeyDown}
        className={cx('flex flex-col text-text-primary', className)}
        {...props}
      >
        {children}
      </div>
    </Ctx.Provider>
  );
}

export interface CommandInputProps extends Omit<ComponentProps<'input'>, 'onChange'> {
  onValueChange?: (value: string) => void;
  onChange?: ComponentProps<'input'>['onChange'];
}

function CommandInput({ className, onValueChange, onChange, ...props }: CommandInputProps) {
  const ctx = useContext(Ctx);
  return (
    <div data-slot="command-input-wrapper" className="fnd-combobox__search">
      <RiSearchLine className="size-4 shrink-0 text-foreground-icon-secondary" aria-hidden />
      <input
        role="combobox"
        aria-expanded="true"
        aria-autocomplete="list"
        aria-activedescendant={ctx?.activeId}
        data-slot="command-input"
        cmdk-input=""
        onChange={(event) => {
          onChange?.(event);
          onValueChange?.(event.target.value);
          ctx?.resetToFirst();
        }}
        className={cx('w-full border-0 bg-transparent text-body-regular text-text-primary outline-none placeholder:text-text-placeholder', className)}
        {...props}
      />
    </div>
  );
}

export interface CommandListProps extends ComponentProps<'div'> {
  label?: string;
}

function CommandList({ className, label, ...props }: CommandListProps) {
  return (
    <div
      role="listbox"
      aria-label={label}
      data-slot="command-list"
      className={cx('fnd-combobox__list fnd-scroll-fade', className)}
      {...props}
    />
  );
}

export interface CommandItemProps extends Omit<ComponentProps<'div'>, 'onSelect'> {
  value?: string;
  disabled?: boolean;
  onSelect?: (value: string) => void;
  children?: ReactNode;
}

function CommandItem({ className, value = '', disabled = false, onSelect, onClick, onPointerMove, id, children, ...props }: CommandItemProps) {
  const ctx = useContext(Ctx);
  const autoId = useId();
  const itemId = id ?? autoId;
  const isActive = ctx?.activeValue === value && !disabled;

  return (
    <div
      id={itemId}
      role="option"
      data-slot="command-item"
      cmdk-item=""
      data-value={value}
      data-selected={isActive ? 'true' : undefined}
      aria-selected={isActive}
      aria-disabled={disabled || undefined}
      onPointerMove={(event) => {
        onPointerMove?.(event);
        if (!disabled && ctx?.activeValue !== value) {
          ctx?.setActiveValue(value);
          ctx?.setActiveId(itemId);
        }
      }}
      onClick={(event) => {
        onClick?.(event);
        if (!disabled) onSelect?.(value);
      }}
      className={cx(
        'fnd-combobox__option rounded-lg transition-colors duration-100 ease',
        isActive && 'bg-dropdown-item-hover-background text-text-primary',
        disabled && 'pointer-events-none opacity-45',
        className,
      )}
      {...props}
    >
      {children}
    </div>
  );
}

export { Command, CommandInput, CommandList, CommandItem };
