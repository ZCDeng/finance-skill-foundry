import type { ComponentProps } from 'react';
import { RiArrowDownSLine } from '@remixicon/react';

import { cx } from '@/utils/cx.js';
import '../components.css';

/*
 * Native <select> whose platform menu paints above Electron WebContentsView panes,
 * styled with BoardUI field tokens and Remix Icon chevron.
 */
function NativeSelect({
  className,
  wrapperClassName,
  ...props
}: ComponentProps<'select'> & { wrapperClassName?: string }) {
  return (
    <span data-slot="native-select-wrapper" className={cx('group/native-select fnd-native-select', wrapperClassName)}>
      <select
        data-slot="native-select"
        className={cx(
          'fnd-field appearance-none rounded-2lg border border-border-button-default bg-background-primary-default pr-8 text-body-regular text-text-primary shadow-xs',
          'transition-[border-color,box-shadow,background-color] duration-150 ease hover:border-border-button-hover',
          className,
        )}
        {...props}
      />
      <RiArrowDownSLine
        aria-hidden
        className="pointer-events-none absolute top-1/2 right-2.5 size-4 -translate-y-1/2 text-foreground-icon-secondary group-has-[select:disabled]/native-select:opacity-55"
      />
    </span>
  );
}

function NativeSelectOption(props: ComponentProps<'option'>) {
  return <option data-slot="native-select-option" {...props} />;
}

export { NativeSelect, NativeSelectOption };
