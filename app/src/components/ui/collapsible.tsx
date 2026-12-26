import { createContext, useContext, useId, useState, type ComponentProps } from 'react';
import { cx } from '@/utils/cx.js';
import { Slot } from '@/components/boardui/foundations/slot.js';

interface CollapsibleCtx {
  open: boolean;
  setOpen(next: boolean): void;
  contentId: string;
}

const Ctx = createContext<CollapsibleCtx>({ open: false, setOpen: () => {}, contentId: '' });

export interface CollapsibleProps extends ComponentProps<'div'> {
  open?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
}

function Collapsible({ open: controlled, defaultOpen = false, onOpenChange, className, children, ...props }: CollapsibleProps) {
  const [uncontrolled, setUncontrolled] = useState(defaultOpen);
  const contentId = useId();
  const open = controlled ?? uncontrolled;
  const setOpen = (next: boolean) => {
    if (controlled === undefined) setUncontrolled(next);
    onOpenChange?.(next);
  };
  return (
    <Ctx.Provider value={{ open, setOpen, contentId }}>
      <div data-slot="collapsible" data-state={open ? 'open' : 'closed'} className={className} {...props}>
        {children}
      </div>
    </Ctx.Provider>
  );
}

function CollapsibleTrigger({ asChild = false, onClick, ...props }: ComponentProps<'button'> & { asChild?: boolean }) {
  const { open, setOpen, contentId } = useContext(Ctx);
  const handleClick: ComponentProps<'button'>['onClick'] = (event) => {
    onClick?.(event);
    if (!event.defaultPrevented) setOpen(!open);
  };
  const shared = {
    'data-slot': 'collapsible-trigger',
    'data-state': open ? 'open' : 'closed',
    'aria-expanded': open,
    'aria-controls': contentId,
    onClick: handleClick,
  };
  if (asChild) return <Slot {...shared} {...props} />;
  return <button type="button" {...shared} {...props} />;
}

function CollapsibleContent({ className, children, ...props }: ComponentProps<'div'>) {
  const { open, contentId } = useContext(Ctx);
  if (!open) return null;
  return (
    <div id={contentId} data-slot="collapsible-content" data-state="open" className={cx('animate-row-fade-in', className)} {...props}>
      {children}
    </div>
  );
}

export { Collapsible, CollapsibleTrigger, CollapsibleContent };
