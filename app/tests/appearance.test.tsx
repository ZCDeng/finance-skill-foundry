// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ThemeSwitch } from '../src/components/ThemeSwitch.js';

afterEach(() => { cleanup(); delete (globalThis as { foundry?: unknown }).foundry; });

describe('ThemeSwitch', () => {
  const install = (saved: string) => {
    const api = {
      appearanceGet: vi.fn().mockResolvedValue({ ok: true, value: { appearance: saved } }),
      appearanceSet: vi.fn().mockImplementation(async (appearance: string) => ({ ok: true, value: { appearance } })),
    };
    (globalThis as { foundry?: unknown }).foundry = api;
    return api;
  };

  it('is absent when the build has no appearance channel', () => {
    (globalThis as { foundry?: unknown }).foundry = {};
    const { container } = render(<ThemeSwitch />);
    expect(container.innerHTML).toBe('');
  });

  it('shows the saved choice as the one checked radio with the only tab stop', async () => {
    install('dark');
    render(<ThemeSwitch />);
    await act(async () => {});
    const group = screen.getByRole('radiogroup', { name: '外观' });
    const radios = screen.getAllByRole('radio');
    expect(radios.map((radio) => radio.getAttribute('aria-label'))).toEqual(['跟随系统外观', '浅色', '深色']);
    expect(screen.getByRole('radio', { name: '深色' }).getAttribute('aria-checked')).toBe('true');
    expect(radios.map((radio) => radio.tabIndex)).toEqual([-1, -1, 0]);
    expect(group.style.getPropertyValue('--fnd-theme-index')).toBe('2');
  });

  it('keeps a pick made before the saved choice arrives', async () => {
    let answer!: (value: unknown) => void;
    const api = install('dark');
    api.appearanceGet.mockReturnValueOnce(new Promise((resolve) => { answer = resolve; }));
    render(<ThemeSwitch />);
    await act(async () => { fireEvent.click(screen.getByRole('radio', { name: '浅色' })); });
    await act(async () => { answer({ ok: true, value: { appearance: 'dark' } }); });
    expect(screen.getByRole('radio', { name: '浅色' }).getAttribute('aria-checked')).toBe('true');
  });

  it('applies a click at once, moves with the arrows, and goes back if main refuses', async () => {
    const api = install('system');
    render(<ThemeSwitch />);
    await act(async () => {});
    await act(async () => { fireEvent.click(screen.getByRole('radio', { name: '浅色' })); });
    expect(api.appearanceSet).toHaveBeenLastCalledWith('light');
    expect(screen.getByRole('radio', { name: '浅色' }).getAttribute('aria-checked')).toBe('true');

    await act(async () => { fireEvent.keyDown(screen.getByRole('radio', { name: '浅色' }), { key: 'ArrowRight' }); });
    expect(api.appearanceSet).toHaveBeenLastCalledWith('dark');
    expect(document.activeElement).toBe(screen.getByRole('radio', { name: '深色' }));

    api.appearanceSet.mockResolvedValueOnce({ ok: false, refused: false, message: 'disk full' });
    await act(async () => { fireEvent.keyDown(screen.getByRole('radio', { name: '深色' }), { key: 'ArrowRight' }); });
    expect(api.appearanceSet).toHaveBeenLastCalledWith('system');
    expect(screen.getByRole('radio', { name: '深色' }).getAttribute('aria-checked')).toBe('true');
  });
});
