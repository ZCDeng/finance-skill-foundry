import type { ComponentProps } from 'react';
import { cx } from '@/utils/cx.js';

function Field({ className, ...props }: ComponentProps<'div'>) {
  return <div data-slot="field" className={cx('fnd-control', className)} {...props} />;
}

function FieldLabel({ className, ...props }: ComponentProps<'label'>) {
  return <label data-slot="field-label" className={cx('fnd-control__label text-body-2-medium text-text-primary', className)} {...props} />;
}

function FieldTitle({ className, ...props }: ComponentProps<'span'>) {
  return <span data-slot="field-label" className={cx('fnd-control__label text-body-2-medium text-text-primary', className)} {...props} />;
}

function FieldDescription({ className, ...props }: ComponentProps<'span'>) {
  return <span data-slot="field-description" className={cx('fnd-control__help text-caption-1-regular text-text-secondary', className)} {...props} />;
}

function FieldError({ className, ...props }: ComponentProps<'span'>) {
  return <span data-slot="field-error" className={cx('fnd-control__error text-caption-1-medium text-[var(--fnd-warning)]', className)} {...props} />;
}

export { Field, FieldLabel, FieldTitle, FieldDescription, FieldError };
