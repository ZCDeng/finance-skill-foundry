import { createContext, useContext, useId, useState, type ComponentProps, type ReactNode } from 'react';
import {
  Dialog as AriaDialog,
  Heading as AriaHeading,
  Modal as AriaModal,
  ModalOverlay as AriaModalOverlay,
} from 'react-aria-components';

import { useDirection } from '@/components/boardui/foundations/direction.js';
import { useNativeCover } from '@/components/boardui/foundations/native-cover.js';
import { cx } from '@/utils/cx.js';
import { buttonVariants } from './button.js';

interface AlertCtx {
  open: boolean;
  setOpen(next: boolean): void;
  descriptionId: string;
}

const Ctx = createContext<AlertCtx>({ open: false, setOpen: () => {}, descriptionId: '' });

export interface AlertDialogProps {
  open?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  children?: ReactNode;
}

/**
 * BoardUI AlertDialog on React Aria ModalOverlay (300ms iOS sheet scale/blur entrance,
 * automatic Electron WebContentsView cover lock, non-dismissable backdrop).
 */
function AlertDialog({ open: controlled, defaultOpen = false, onOpenChange, children }: AlertDialogProps) {
  const [uncontrolled, setUncontrolled] = useState(defaultOpen);
  const descriptionId = useId();
  const open = controlled ?? uncontrolled;
  const setOpen = (next: boolean) => {
    if (controlled === undefined) setUncontrolled(next);
    onOpenChange?.(next);
  };
  useNativeCover(open);
  return (
    <Ctx.Provider value={{ open, setOpen, descriptionId }}>
      {children}
    </Ctx.Provider>
  );
}

function AlertDialogContent({ className, children, ...props }: ComponentProps<'div'>) {
  const { open, setOpen, descriptionId } = useContext(Ctx);
  const direction = useDirection();

  return (
    <AriaModalOverlay
      isOpen={open}
      onOpenChange={setOpen}
      isDismissable={false}
      dir={direction}
      data-slot="alert-dialog-overlay"
      className={cx(
        'group/modal fixed inset-0 z-100 flex items-center justify-center p-4',
      )}
    >
      <div
        aria-hidden
        className={cx(
          'absolute inset-0 bg-black/65 transition-opacity duration-300 ease-out',
          'group-data-[entering]/modal:opacity-0 group-data-[exiting]/modal:opacity-0',
        )}
      />
      <AriaModal
        className={cx(
          'relative flex max-h-full w-full max-w-[440px] flex-col outline-none',
          'transform-gpu transition-[opacity,scale,filter] duration-300 ease-[cubic-bezier(0.32,0.72,0,1)]',
          'data-[entering]:opacity-0 data-[exiting]:opacity-0',
          'motion-safe:data-[entering]:scale-[0.88] motion-safe:data-[entering]:blur-[4px]',
          'motion-safe:data-[exiting]:scale-[0.88] motion-safe:data-[exiting]:blur-[4px]',
        )}
      >
        <AriaDialog
          role="alertdialog"
          aria-describedby={descriptionId}
          data-slot="alert-dialog-content"
          className={cx(
            'grid gap-4 overflow-clip rounded-3xl border border-separator-border bg-background-full p-6 text-text-primary shadow-xl outline-none',
            className,
          )}
          {...(props as Record<string, unknown>)}
        >
          {children}
        </AriaDialog>
      </AriaModal>
    </AriaModalOverlay>
  );
}

function AlertDialogHeader({ className, ...props }: ComponentProps<'div'>) {
  return <div data-slot="alert-dialog-header" className={cx('grid gap-2', className)} {...props} />;
}

function AlertDialogFooter({ className, ...props }: ComponentProps<'div'>) {
  return <div data-slot="alert-dialog-footer" className={cx('flex flex-wrap justify-end gap-2 pt-1', className)} {...props} />;
}

function AlertDialogTitle({ className, children, ...props }: ComponentProps<'h2'>) {
  return (
    <AriaHeading
      slot="title"
      data-slot="alert-dialog-title"
      className={cx('m-0 text-headline-semibold text-text-primary', className)}
      {...(props as Record<string, unknown>)}
    >
      {children}
    </AriaHeading>
  );
}

function AlertDialogDescription({ className, ...props }: ComponentProps<'p'>) {
  const { descriptionId } = useContext(Ctx);
  return (
    <p
      id={descriptionId}
      data-slot="alert-dialog-description"
      className={cx('m-0 text-body-regular text-text-secondary', className)}
      {...props}
    />
  );
}

function AlertDialogAction({
  className,
  variant = 'destructive',
  onClick,
  ...props
}: ComponentProps<'button'> & { variant?: 'destructive' | 'outline' | 'default' }) {
  const { setOpen } = useContext(Ctx);
  return (
    <button
      type="button"
      data-slot="alert-dialog-action"
      className={cx(buttonVariants({ variant }), className)}
      onClick={(event) => {
        onClick?.(event);
        if (!event.defaultPrevented) setOpen(false);
      }}
      {...props}
    />
  );
}

function AlertDialogCancel({ className, onClick, ...props }: ComponentProps<'button'>) {
  const { setOpen } = useContext(Ctx);
  return (
    <button
      type="button"
      data-slot="alert-dialog-cancel"
      className={cx(buttonVariants({ variant: 'outline' }), className)}
      onClick={(event) => {
        onClick?.(event);
        if (!event.defaultPrevented) setOpen(false);
      }}
      {...props}
    />
  );
}

export {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
};
