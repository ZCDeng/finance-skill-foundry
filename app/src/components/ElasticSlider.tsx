import { useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react';

/**
 * A bounded number picked by feel, next to the field that holds it exactly.
 *
 * BoardUI elastic slider without Radix dependency: the label sits inside the track at the left and
 * the value at the right, ticks and handle show on hover, and dragging past either end stretches the
 * track a few pixels before springing back. Full ARIA slider keyboard support (Arrows, PageUp/PageDown,
 * Home, End). Reduced motion drops the stretch and spring while keeping value movement crisp.
 */
const DEAD_ZONE = 32;
const MAX_REACH = 200;
const MAX_STRETCH = 8;

function stepPrecision(step: number): number {
  const s = String(step);
  const dot = s.indexOf('.');
  return dot < 0 ? 0 : s.length - dot - 1;
}

function snap(raw: number, min: number, max: number, step: number): number {
  const clamped = Math.min(max, Math.max(min, raw));
  const snapped = Math.round((clamped - min) / step) * step + min;
  const bounded = Math.min(max, Math.max(min, snapped));
  return Number(bounded.toFixed(stepPrecision(step)));
}

export function ElasticSlider({ label, ariaLabel, value, min, max, step, format, disabled, onChange }: {
  /** Shown inside the track. */
  label: string;
  /** The slider's accessible name; the text field beside it keeps the field's own. */
  ariaLabel: string;
  /** The field's number, or null when it is empty or not a number yet. */
  value: number | null;
  min: number; max: number; step: number;
  format(value: number): string;
  disabled?: boolean;
  onChange(value: number): void;
}) {
  const root = useRef<HTMLSpanElement>(null);
  const labelRef = useRef<HTMLSpanElement>(null);
  const valueRef = useRef<HTMLSpanElement>(null);
  const [stretch, setStretch] = useState(0);
  const [clear, setClear] = useState({ from: 0, to: 100 });
  const [dragging, setDragging] = useState(false);

  const shown = value == null || Number.isNaN(value) ? min : Math.min(max, Math.max(min, value));
  const text = format(shown);

  useLayoutEffect(() => {
    const track = root.current;
    if (!track) return;
    const measure = () => {
      const width = track.offsetWidth;
      if (!width) return;
      const from = ((12 + (labelRef.current?.offsetWidth ?? 0) + 8) / width) * 100;
      const to = ((width - 12 - (valueRef.current?.offsetWidth ?? 0) - 8) / width) * 100;
      setClear((held) => (held.from === from && held.to === to ? held : { from, to }));
    };
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(track);
    return () => observer.disconnect();
  }, [label, text]);

  const span = max - min || 1;
  const position = ((shown - min) / span) * 100;
  const stepCount = Math.round(span / step);
  const ticks = stepCount <= 10 ? stepCount - 1 : 9;
  const tickAt = (index: number) => (stepCount <= 10 ? (((index + 1) * step) / span) * 100 : (index + 1) * 10);

  const valueFromClientX = (clientX: number) => {
    const box = root.current?.getBoundingClientRect();
    if (!box || box.width <= 0) return shown;
    const ratio = (clientX - box.left) / box.width;
    return snap(min + ratio * span, min, max, step);
  };

  const onPointerDown = (event: PointerEvent<HTMLSpanElement>) => {
    if (disabled || event.button !== 0) return;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    setDragging(true);
    const next = valueFromClientX(event.clientX);
    if (next !== shown) onChange(next);
  };

  const onPointerMove = (event: PointerEvent<HTMLSpanElement>) => {
    if (!dragging || disabled || !root.current) return;
    const next = valueFromClientX(event.clientX);
    if (next !== shown) onChange(next);
    if (typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const box = root.current.getBoundingClientRect();
    const past = event.clientX < box.left ? box.left - event.clientX : event.clientX > box.right ? event.clientX - box.right : 0;
    const reach = Math.max(0, past - DEAD_ZONE);
    const amount = MAX_STRETCH * Math.sqrt(Math.min(reach / MAX_REACH, 1));
    setStretch(event.clientX < box.left ? -amount : amount);
  };

  const release = () => {
    setDragging(false);
    setStretch(0);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLSpanElement>) => {
    if (disabled) return;
    const bigStep = step * 10;
    const target: Record<string, number> = {
      ArrowRight: shown + step,
      ArrowUp: shown + step,
      ArrowLeft: shown - step,
      ArrowDown: shown - step,
      PageUp: shown + bigStep,
      PageDown: shown - bigStep,
      Home: min,
      End: max,
    };
    const raw = target[event.key];
    if (raw === undefined) return;
    event.preventDefault();
    const next = snap(raw, min, max, step);
    if (next !== shown) onChange(next);
  };

  return (
    <span
      ref={root}
      className="fnd-elastic"
      data-dragging={dragging ? 'true' : undefined}
      data-disabled={disabled ? '' : undefined}
      data-over-text={position < clear.from || position > clear.to ? 'true' : undefined}
      style={{
        '--fnd-elastic-grow': `${Math.abs(stretch)}px`,
        '--fnd-elastic-shift': `${Math.min(stretch, 0)}px`,
      } as CSSProperties}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={release}
      onPointerCancel={release}
      onLostPointerCapture={release}
    >
      <span className="fnd-elastic__track">
        <span className="fnd-elastic__ticks" aria-hidden="true">
          {Array.from({ length: Math.max(0, ticks) }, (_, index) => tickAt(index))
            .filter((at) => at > clear.from && at < clear.to)
            .map((at) => <span key={at} style={{ left: `${at}%` }} />)}
        </span>
        <span className="fnd-elastic__fill" style={{ left: 0, width: `${position}%` }} />
        <span ref={labelRef} className="fnd-elastic__label" aria-hidden="true">{label}</span>
        <span ref={valueRef} className="fnd-elastic__value" aria-hidden="true">{text}</span>
      </span>
      <span
        role="slider"
        tabIndex={disabled ? -1 : 0}
        className="fnd-elastic__thumb"
        style={{ position: 'absolute', left: `${position}%`, transform: 'translateX(-50%)' }}
        aria-label={ariaLabel}
        aria-valuemin={min}
        aria-valuemax={max}
        aria-valuenow={shown}
        aria-valuetext={text}
        aria-disabled={disabled || undefined}
        onKeyDown={onKeyDown}
      />
    </span>
  );
}
