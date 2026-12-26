import type { ComponentProps } from 'react';
import { cx } from '@/utils/cx.js';
import { Slot } from '@/components/boardui/foundations/slot.js';
import '../components.css';

function Empty({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      data-slot="empty"
      className={cx('fnd-empty rounded-2xl border border-dashed border-border-button-default bg-background-secondary-default/40 p-6', className)}
      {...props}
    />
  );
}

function EmptyHeader({ className, ...props }: ComponentProps<'div'>) {
  return <div data-slot="empty-header" className={cx('fnd-empty__header', className)} {...props} />;
}

function EmptyTitle({ className, asChild = false, ...props }: ComponentProps<'div'> & { asChild?: boolean }) {
  const classes = cx('fnd-empty__title text-headline-semibold text-text-primary', className);
  if (asChild) return <Slot data-slot="empty-title" className={classes} {...props} />;
  return <div data-slot="empty-title" className={classes} {...props} />;
}

function EmptyDescription({ className, ...props }: ComponentProps<'p'>) {
  return <p data-slot="empty-description" className={cx('fnd-empty__description text-body-regular text-text-secondary', className)} {...props} />;
}

function EmptyContent({ className, ...props }: ComponentProps<'div'>) {
  return <div data-slot="empty-content" className={cx('fnd-empty__content', className)} {...props} />;
}

export { Empty, EmptyHeader, EmptyTitle, EmptyDescription, EmptyContent };
