import { useState, type ComponentProps } from 'react';
import { SwitchTrack } from '@/components/boardui/base/switch/switch.js';
import { cx } from '@/utils/cx.js';

export interface SwitchProps extends Omit<ComponentProps<'button'>, 'onChange'> {
  checked?: boolean;
  defaultChecked?: boolean;
  onCheckedChange?: (checked: boolean) => void;
}

/**
 * BoardUI `SwitchTrack` (accent gradient pill track + smooth 200ms sliding thumb)
 * on a button[role="switch"] so `<label htmlFor={id}>` associates cleanly.
 */
function Switch({
  className,
  checked,
  defaultChecked = false,
  onCheckedChange,
  disabled,
  onClick,
  ...props
}: SwitchProps) {
  const [uncontrolled, setUncontrolled] = useState(defaultChecked);
  const isSelected = checked ?? uncontrolled;

  return (
    <button
      type="button"
      role="switch"
      data-slot="switch"
      data-state={isSelected ? 'checked' : 'unchecked'}
      aria-checked={isSelected}
      disabled={disabled}
      onClick={(event) => {
        onClick?.(event);
        if (event.defaultPrevented || disabled) return;
        const next = !isSelected;
        if (checked === undefined) setUncontrolled(next);
        onCheckedChange?.(next);
      }}
      className={cx(
        'peer inline-flex shrink-0 cursor-pointer items-center rounded-full border-0 bg-transparent p-0',
        'outline-none focus-visible:ring-2 focus-visible:ring-offset-1 focus-visible:ring-border-focus-ring',
        'disabled:cursor-not-allowed disabled:opacity-50',
        className,
      )}
      {...props}
    >
      <SwitchTrack
        size="sm"
        shape="pill"
        state={{
          isSelected,
          isDisabled: Boolean(disabled),
          isFocusVisible: false,
        }}
      />
    </button>
  );
}

export { Switch };
