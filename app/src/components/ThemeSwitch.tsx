import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type MouseEvent } from 'react';
import { RiComputerLine, RiMoonLine, RiSunLine } from '@remixicon/react';
import { bridge, type Appearance } from '../bridge.js';
import { applyAppearanceWithTransition } from './boardui/theme/theme-bridge.js';

/**
 * 跟随系统 / 浅色 / 深色: BoardUI segmented pill appearance switcher with
 * circular View Transition reveal from the clicked button coordinates.
 *
 * A radio group: one tab stop, arrows move and choose. A build without the
 * channel shows nothing rather than a switch that does nothing.
 * 设置 and sidebar stay in sync via APPEARANCE_EVENT.
 */
const APPEARANCE_EVENT = 'foundry:appearance-picked';
const OPTIONS: { value: Appearance; label: string; Icon: typeof RiComputerLine }[] = [
  { value: 'system', label: '跟随系统外观', Icon: RiComputerLine },
  { value: 'light', label: '浅色', Icon: RiSunLine },
  { value: 'dark', label: '深色', Icon: RiMoonLine },
];

export function ThemeSwitch() {
  const api = bridge();
  const available = Boolean(api?.appearanceGet && api.appearanceSet);
  const [value, setValue] = useState<Appearance | null>(null);
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const picked = useRef(false);

  useEffect(() => {
    if (!available) return;
    let live = true;
    void api!.appearanceGet!().then((answer) => {
      if (live && answer.ok && !picked.current) setValue(answer.value.appearance);
    }).catch(() => {});
    return () => { live = false; };
  }, [api, available]);

  useEffect(() => {
    const follow = (event: Event) => {
      picked.current = true;
      setValue((event as CustomEvent<Appearance>).detail);
    };
    window.addEventListener(APPEARANCE_EVENT, follow);
    return () => window.removeEventListener(APPEARANCE_EVENT, follow);
  }, []);

  if (!available) return null;
  const shown = value ?? 'system';
  const index = OPTIONS.findIndex((option) => option.value === shown);

  const pick = (next: Appearance, event?: MouseEvent<HTMLButtonElement>) => {
    if (next === shown) return;
    picked.current = true;
    const before = value;
    const origin = event && (event.clientX || event.clientY)
      ? { x: event.clientX, y: event.clientY }
      : null;
    const commit = () => {
      setValue(next);
      window.dispatchEvent(new CustomEvent(APPEARANCE_EVENT, { detail: next }));
    };
    const undo = () => window.dispatchEvent(new CustomEvent(APPEARANCE_EVENT, { detail: before ?? 'system' }));
    void applyAppearanceWithTransition(next, commit, {
      origin,
      element: event?.currentTarget ?? null,
    });
    void api!.appearanceSet!(next).then((answer) => {
      if (!answer.ok) undo();
    }).catch(undo);
  };

  const move = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const next = (index + step + OPTIONS.length) % OPTIONS.length;
    pick(OPTIONS[next].value);
    buttons.current[next]?.focus();
  };

  return (
    <div
      className="fnd-theme"
      role="radiogroup"
      aria-label="外观"
      onKeyDown={move}
      style={{ '--fnd-theme-index': index } as CSSProperties}
    >
      <span className="fnd-theme__ring" aria-hidden />
      {OPTIONS.map(({ value: option, label, Icon }, at) => (
        <button
          key={option}
          type="button"
          role="radio"
          ref={(node) => { buttons.current[at] = node; }}
          className="fnd-theme__option"
          aria-checked={option === shown}
          aria-label={label}
          title={label}
          tabIndex={option === shown ? 0 : -1}
          onClick={(event) => pick(option, event)}
        >
          <Icon size={14} aria-hidden />
        </button>
      ))}
    </div>
  );
}
