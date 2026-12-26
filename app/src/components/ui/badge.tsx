import type { ComponentProps } from 'react';
import { cva, type VariantProps } from 'class-variance-authority';

import { cx } from '@/utils/cx.js';
import { Slot } from '@/components/boardui/foundations/slot.js';

const badgeVariants = cva(
  [
    'inline-flex w-fit shrink-0 items-center justify-center gap-1 overflow-hidden whitespace-nowrap',
    'rounded-full border px-2.5 py-0.5 text-caption-1-medium leading-none',
  ].join(' '),
  {
    variants: {
      variant: {
        default: 'border-transparent bg-badge-new-background text-badge-new-text',
        secondary: 'border-transparent bg-badge-neutral-background text-text-primary',
        outline: 'border-border-button-default bg-background-primary-default text-text-primary',
        destructive:
          'border-[var(--fnd-warning-line)] bg-[var(--fnd-warning-fill)] text-[var(--fnd-warning)]',
      },
    },
    defaultVariants: {
      variant: 'outline',
    },
  },
);

function Badge({
  className,
  variant = 'outline',
  asChild = false,
  ...props
}: ComponentProps<'span'> & VariantProps<typeof badgeVariants> & { asChild?: boolean }) {
  const classes = cx(badgeVariants({ variant }), className);
  if (asChild) {
    return <Slot data-slot="badge" data-variant={variant} className={classes} {...props} />;
  }
  return (
    <span data-slot="badge" data-variant={variant} className={classes} {...props} />
  );
}

export { Badge, badgeVariants };
