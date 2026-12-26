import { useState, type ComponentProps } from 'react';
import { CheckboxGlyph } from '@/components/boardui/base/checkbox/checkbox-glyph.js';
import { cx } from '@/utils/cx.js';

export type CheckedState = boolean | 'indeterminate';

export interface CheckboxProps extends Omit<ComponentProps<'button'>, 'onChange' | 'defaultChecked'> {
  checked?: CheckedState;
  defaultChecked?: CheckedState;
  onCheckedChange?: (checked: boolean) => void;
}

/**
 * BoardUI animated checkbox (`CheckboxGlyph` + `check-draw` stroke + accent gradient)
 * exposed as a native button[role="checkbox"] so wrapping `<label><Checkbox />text</label>`
 * works identically in browsers and jsdom.
 */
function Checkbox({
  className,
  checked,
  defaultChecked = false,
  onCheckedChange,
  disabled,
  onClick,
  ...props
}: CheckboxProps) {
  const [uncontrolled, setUncontrolled] = useState<CheckedState>(defaultChecked);
  const current = checked ?? uncontrolled;
  const isSelected = current === true;
  const isIndeterminate = current === 'indeterminate';
  const [hovered, setHovered] = useState(false);

  return (
    <button
      type="button"
      role="checkbox"
      data-slot="checkbox"
      data-state={isIndeterminate ? 'indeterminate' : isSelected ? 'checked' : 'unchecked'}
      aria-checked={isIndeterminate ? 'mixed' : isSelected}
      disabled={disabled}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onClick={(event) => {
        onClick?.(event);
        if (event.defaultPrevented || disabled) return;
        const next = !isSelected;
        if (checked === undefined) setUncontrolled(next);
        onCheckedChange?.(next);
      }}
      className={cx(
        'peer inline-flex size-4 shrink-0 cursor-pointer items-center justify-center rounded-[5px] border-0 bg-transparent p-0',
        'outline-none focus-visible:ring-2 focus-visible:ring-offset-1 focus-visible:ring-border-focus-ring',
        'disabled:cursor-not-allowed disabled:opacity-50',
        className,
      )}
      {...props}
    >
      <CheckboxGlyph
        size="sm"
        state={{
          isSelected,
          isIndeterminate,
          isDisabled: Boolean(disabled),
          isHovered: hovered,
          isFocusVisible: false,
        }}
      />
    </button>
  );
}

export { Checkbox };
