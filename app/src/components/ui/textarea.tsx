import type { ComponentProps } from 'react';

import { cx } from '@/utils/cx.js';
import '../components.css';

function Textarea({ className, ...props }: ComponentProps<'textarea'>) {
  return (
    <textarea
      data-slot="textarea"
      className={cx(
        'fnd-field rounded-2lg border border-border-button-default bg-background-primary-default text-body-regular text-text-primary shadow-xs',
        'transition-[border-color,box-shadow,background-color] duration-150 ease',
        'hover:border-border-button-hover focus-visible:border-border-focus-ring focus-visible:ring-2 focus-visible:ring-border-focus-ring/20',
        'disabled:bg-input-disabled-background disabled:text-input-disabled-text',
        className,
      )}
      {...props}
    />
  );
}

export { Textarea };
