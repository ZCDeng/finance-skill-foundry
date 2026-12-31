import type { ComponentProps } from 'react';
import { cva, type VariantProps } from 'class-variance-authority';

import { cx } from '@/utils/cx.js';
import { Slot } from '@/components/boardui/foundations/slot.js';

const buttonVariants = cva(
  [
    'inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap overflow-hidden',
    'font-sans select-none cursor-pointer button-press-motion',
    'rounded-2lg text-body-medium leading-none',
    'outline-none focus-visible:ring-2 focus-visible:ring-offset-1 focus-visible:ring-border-focus-ring',
    'disabled:cursor-not-allowed disabled:pointer-events-none',
    'aria-busy:cursor-progress',
    '[&_svg]:pointer-events-none [&_svg]:shrink-0',
  ].join(' '),
  {
    variants: {
      variant: {
        default: [
          'border-0 bg-button-primary text-text-white shadow-xs',
          'disabled:text-button-primary-disabled-foreground disabled:shadow-none',
        ].join(' '),
        outline: [
          'border border-border-button-default bg-background-primary-default text-text-primary shadow-xs',
          'enabled:hover:bg-background-primary-hover enabled:hover:border-border-button-hover',
          'enabled:active:bg-background-primary-active enabled:active:border-border-button-active',
          'disabled:bg-background-primary-disabled disabled:border-border-button-default disabled:text-text-tertiary disabled:shadow-none',
        ].join(' '),
        destructive: [
          'border border-[var(--fnd-warning-line)] bg-background-primary-default text-[var(--fnd-warning)] shadow-xs',
          'enabled:hover:bg-[var(--fnd-warning-fill)]',
          'disabled:opacity-50 disabled:shadow-none',
        ].join(' '),
        danger: [
          'border-0 bg-button-danger text-text-white shadow-xs',
          'disabled:text-foreground-disabled-danger disabled:shadow-none',
        ].join(' '),
        ghost: [
          'border-0 bg-transparent text-text-secondary',
          'enabled:hover:bg-background-secondary-hover enabled:hover:text-text-primary',
          'enabled:active:bg-background-tertiary-default',
          'aria-pressed:bg-background-tertiary-default aria-pressed:text-text-primary',
          'data-[state=open]:bg-background-tertiary-default data-[state=open]:text-text-primary',
          'disabled:opacity-45',
        ].join(' '),
        link: [
          'h-auto self-start border-0 bg-transparent p-0 text-accent-text underline decoration-accent-500/40 underline-offset-4',
          'enabled:hover:decoration-accent-500',
          'disabled:opacity-55',
        ].join(' '),
        secondary: [
          'border border-transparent bg-background-secondary-default text-text-primary',
          'enabled:hover:bg-background-secondary-hover',
          'enabled:active:bg-background-tertiary-default',
          'disabled:opacity-55',
        ].join(' '),
      },
      size: {
        default: 'h-9 px-3',
        sm: 'h-8 rounded-lg px-2.5 text-body-2-medium',
        lg: 'h-10 px-4',
        icon: 'size-8 rounded-lg p-0',
        chip: 'h-7 rounded-[var(--fnd-radius-pill)] px-2.5 text-[length:var(--fnd-size-label)] font-medium focus-visible:outline-offset-1',
      },
    },
    compoundVariants: [
      {
        variant: 'outline',
        size: 'chip',
        className: [
          'shadow-none',
          'aria-pressed:border-[var(--fnd-ink)] aria-pressed:bg-[var(--fnd-selection-surface)] aria-pressed:text-[var(--fnd-ink)]',
          'aria-pressed:enabled:hover:border-[var(--fnd-ink)] aria-pressed:enabled:hover:bg-[var(--fnd-selection-surface)]',
          'aria-selected:border-[var(--fnd-ink)] aria-selected:bg-[var(--fnd-selection-surface)] aria-selected:text-[var(--fnd-ink)]',
          'aria-selected:enabled:hover:border-[var(--fnd-ink)] aria-selected:enabled:hover:bg-[var(--fnd-selection-surface)]',
        ].join(' '),
      },
    ],
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  },
);

function Button({
  className,
  variant = 'default',
  size = 'default',
  asChild = false,
  ...props
}: ComponentProps<'button'> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean;
  }) {
  const classes = cx(buttonVariants({ variant, size }), variant === 'link' && 'h-auto whitespace-normal text-start leading-normal p-0', className);
  if (asChild) {
    return (
      <Slot data-slot="button" data-variant={variant} data-size={size} className={classes} {...props} />
    );
  }
  return (
    <button
      data-slot="button"
      data-variant={variant}
      data-size={size}
      className={classes}
      {...props}
    />
  );
}

export { Button, buttonVariants };
