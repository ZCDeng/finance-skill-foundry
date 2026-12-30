import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { RiArrowLeftSLine, RiArrowRightSLine, RiCloseLine } from '@remixicon/react';
import { bridge, isWebBridge } from '../../bridge.js';
import { Button } from '../../components/ui/button.js';
import type { DashboardCard } from './dashboardModel.js';

const NEXT = new Set(['ArrowRight', 'ArrowDown', 'PageDown']);
const BACK = new Set(['ArrowLeft', 'ArrowUp', 'PageUp']);

/**
 * 汇报模式: full-screen BoardUI presentation stage (one card at a time, zero Radix dependency).
 * ← → (or PageUp/PageDown) turn the cards; Esc closes an open FigureSource popover first, then exits.
 */
export function BoardPresentation({ title, cards, said, slide, onClose }: {
  title: string;
  cards: DashboardCard[];
  said: string;
  slide(card: DashboardCard): ReactNode;
  onClose(): void;
}) {
  const titleId = useId();
  const [at, setAt] = useState(0);
  const stage = useRef<HTMLDivElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const index = Math.min(at, cards.length - 1);
  const card = cards[index];

  const close = useRef(onClose);
  close.current = onClose;

  useEffect(() => {
    const api = bridge();
    let open = true;
    let took = false;
    const giveBack = () => void api?.windowFullScreen?.(false).catch(() => undefined);
    const enter = () => {
      if (!open) return;
      void api?.windowFullScreen?.(true).then((answer) => {
        if (!answer.ok || answer.value.was) return;
        if (open) took = true; else giveBack();
      }).catch(() => undefined);
    };
    // Native Esc exits browser fullscreen without necessarily delivering a keydown.
    const changed = () => {
      if (took && !document.fullscreenElement) {
        took = false;
        close.current();
      }
    };
    if (isWebBridge()) {
      document.addEventListener('fullscreenchange', changed);
      // Ignore StrictMode's discarded mount without consuming the click twice.
      queueMicrotask(enter);
    } else enter();
    return () => {
      open = false;
      document.removeEventListener('fullscreenchange', changed);
      if (took) giveBack();
    };
  }, []);

  useEffect(() => {
    dialogRef.current?.focus();
  }, []);

  useEffect(() => {
    stage.current?.scrollTo?.({ top: 0 });
  }, [index]);

  const turn = (by: number) => setAt(Math.max(0, Math.min(cards.length - 1, index + by)));

  const keys = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape') {
      // If a FigureSource popover is open in a portal, let its Escape listener close only the popover.
      if (document.querySelector('[data-slot="popover-content"]')) return;
      event.preventDefault();
      onClose();
      return;
    }
    const target = event.target as HTMLElement;
    if (!event.currentTarget.contains(target) || target.closest('input, textarea, select, [role="slider"]')) return;
    if (NEXT.has(event.key)) { event.preventDefault(); turn(1); }
    else if (BACK.has(event.key)) { event.preventDefault(); turn(-1); }
    else if (event.key === 'Home') { event.preventDefault(); setAt(0); }
    else if (event.key === 'End') { event.preventDefault(); setAt(cards.length - 1); }
  };

  if (!card || typeof document === 'undefined') return null;

  return createPortal(
    <div
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      aria-describedby="dashboard-present-said"
      tabIndex={-1}
      className="dashboard-present"
      onKeyDown={keys}
    >
      <header className="dashboard-present__bar">
        <div className="dashboard-present__heading">
          <h2 id={titleId} className="dashboard-present__title">{title}</h2>
          <p id="dashboard-present-said" className="dashboard-present__said">{said}</p>
        </div>
        <p className="dashboard-present__count" aria-live="polite">{`${index + 1} / ${cards.length}`}</p>
        <Button type="button" variant="outline" onClick={onClose}>
          <RiCloseLine size={14} aria-hidden="true" />退出汇报
        </Button>
      </header>
      <div ref={stage} className="dashboard-present__stage">{slide(card)}</div>
      <footer className="dashboard-present__foot">
        <Button type="button" variant="ghost" disabled={index === 0} onClick={() => turn(-1)}>
          <RiArrowLeftSLine size={16} aria-hidden="true" />上一张
        </Button>
        <ol className="dashboard-present__dots" aria-label="翻到">
          {cards.map((row, n) => (
            <li key={row.id}>
              <button
                type="button"
                className="dashboard-present__dot"
                aria-label={`第 ${n + 1} 张：${row.title}`}
                aria-current={n === index ? 'step' : undefined}
                onClick={() => setAt(n)}
              />
            </li>
          ))}
        </ol>
        <Button type="button" variant="ghost" disabled={index === cards.length - 1} onClick={() => turn(1)}>
          下一张<RiArrowRightSLine size={16} aria-hidden="true" />
        </Button>
        <p className="dashboard-present__hint">← → 翻页，点数字看来源，Esc 退出</p>
      </footer>
    </div>,
    document.body,
  );
}
