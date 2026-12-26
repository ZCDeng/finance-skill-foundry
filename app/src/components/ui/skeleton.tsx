import type { ComponentProps } from 'react';
import { cx } from '@/utils/cx.js';

/** BoardUI synchronized 600px light-band sheen skeleton placeholder. */
function Skeleton({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="skeleton"
      aria-hidden
      className={cx(
        'fnd-skeleton bui-skeleton relative block rounded-lg bg-background-secondary-default',
        className,
      )}
      {...props}
    />
  );
}

export { Skeleton };
