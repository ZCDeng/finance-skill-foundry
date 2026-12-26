// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import {
  ACCENT_CHANGE_EVENT,
  ACCENT_SHADES,
  DEFAULT_ACCENT_HUE,
  FA_GOLD_RAMP,
  FEATURED_ACCENTS,
  applyAccentPreference,
  buildCustomRamp,
  hexToOklch,
  normalizeHex,
  rampForAccent,
} from '../src/components/boardui/theme/accent.js';
import { DSH_DARK_ATTRIBUTE, harnessAccentSkin } from '../electron/harness/skin.js';

afterEach(() => {
  applyAccentPreference(DEFAULT_ACCENT_HUE);
});

describe('BoardUI accent engine', () => {
  it('provides curated presets including default blue and FA gold', () => {
    const ids = FEATURED_ACCENTS.map((item) => item.id);
    expect(ids[0]).toBe('blue');
    expect(ids).toContain('fa-gold');
    expect(rampForAccent('fa-gold')).toEqual(FA_GOLD_RAMP);
    expect(rampForAccent('blue')?.[600]).toMatch(/^oklch\(/);
  });

  it('normalizes custom hex and generates an 11-shade OKLCH ramp preserving the 500 anchor', () => {
    expect(normalizeHex('1454E0')).toBe('#1454e0');
    expect(normalizeHex('#AABBCC')).toBe('#aabbcc');
    expect(normalizeHex('not-a-color')).toBeNull();
    expect(hexToOklch('#1454e0')).not.toBeNull();

    const ramp = buildCustomRamp('#0f766e');
    expect(ramp).not.toBeNull();
    expect(ramp![500]).toBe('#0f766e');
    for (const shade of ACCENT_SHADES) {
      expect(ramp![shade]).toBeTruthy();
      if (shade !== 500) expect(ramp![shade]).toMatch(/^oklch\(/);
    }
  });

  it('writes CSS variables and data-accent attributes on html, emits events, and clears cleanly back to blue', () => {
    const events: string[] = [];
    const listener = (event: Event) => events.push((event as CustomEvent<string>).detail);
    window.addEventListener(ACCENT_CHANGE_EVENT, listener);
    try {
      applyAccentPreference('fa-gold');
      const root = document.documentElement;
      expect(root.hasAttribute('data-accent')).toBe(true);
      expect(root.getAttribute('data-accent-name')).toBe('fa-gold');
      expect(root.style.getPropertyValue('--color-accent-500')).toBe(FA_GOLD_RAMP[500]);
      expect(root.style.getPropertyValue('--color-accent-600')).toBe(FA_GOLD_RAMP[600]);

      applyAccentPreference('#7c3aed');
      expect(root.getAttribute('data-accent-name')).toBe('#7c3aed');
      expect(root.style.getPropertyValue('--color-accent-500')).toBe('#7c3aed');

      applyAccentPreference('blue');
      expect(root.hasAttribute('data-accent')).toBe(false);
      expect(root.getAttribute('data-accent-name')).toBeNull();
      expect(root.style.getPropertyValue('--color-accent-500')).toBe('');
      expect(events).toEqual(['fa-gold', '#7c3aed', 'blue']);
    } finally {
      window.removeEventListener(ACCENT_CHANGE_EVENT, listener);
    }
  });

  it('builds dynamic DSH embedded harness accent overrides for presets and custom hex only', () => {
    expect(harnessAccentSkin('blue')).toBe('');
    expect(harnessAccentSkin('')).toBe('');
    expect(harnessAccentSkin('invalid')).toBe('');

    const goldCss = harnessAccentSkin('fa-gold');
    expect(goldCss).toContain('--foundry-native-selected:#74541f');
    expect(goldCss).toContain(`body[${DSH_DARK_ATTRIBUTE}]`);
    expect(goldCss).toContain('--foundry-native-selected:#e2c180');

    const customCss = harnessAccentSkin('#112233');
    expect(customCss).toContain('--foundry-native-selected:#112233');
    expect(customCss).toContain('--foundry-native-focus:#112233');
  });
});
