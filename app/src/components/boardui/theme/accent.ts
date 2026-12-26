/**
 * BoardUI Accent Engine adapted for FA Foundry.
 *
 * Overrides --color-accent-50..950 on <html> using literal OKLCH / hex values so
 * Tailwind CSS v4 tree-shaking never drops dynamic ramps. Includes the curated
 * `fa-gold` brand preset alongside BoardUI's Tailwind presets and custom hex.
 */

export const ACCENT_CHANGE_EVENT = 'boardui:accent-change';

export const ACCENT_SHADES = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950] as const;
export type AccentShade = (typeof ACCENT_SHADES)[number];
export type AccentRamp = Record<AccentShade, string>;

export const FA_GOLD_RAMP: AccentRamp = {
  50: '#fbf7ee',
  100: '#f4ead4',
  200: '#e7d2a4',
  300: '#e2c180',
  400: '#cca253',
  500: '#8a6729',
  600: '#74541f',
  700: '#5f4419',
  800: '#4b3514',
  900: '#392810',
  950: '#241808',
};

export const TAILWIND_RAMPS = {
  blue: {
    50: 'oklch(97% 0.014 254.604)',
    100: 'oklch(93.2% 0.032 255.585)',
    200: 'oklch(88.2% 0.059 254.128)',
    300: 'oklch(80.9% 0.105 251.813)',
    400: 'oklch(70.7% 0.165 254.624)',
    500: 'oklch(62.3% 0.214 259.815)',
    600: 'oklch(54.6% 0.245 262.881)',
    700: 'oklch(48.8% 0.243 264.376)',
    800: 'oklch(42.4% 0.199 265.638)',
    900: 'oklch(37.9% 0.146 265.522)',
    950: 'oklch(28.2% 0.091 267.935)',
  },
  'fa-gold': FA_GOLD_RAMP,
  indigo: {
    50: 'oklch(96.2% 0.018 272.314)',
    100: 'oklch(93% 0.034 272.788)',
    200: 'oklch(87% 0.065 274.039)',
    300: 'oklch(78.5% 0.115 274.713)',
    400: 'oklch(67.3% 0.182 276.935)',
    500: 'oklch(58.5% 0.233 277.117)',
    600: 'oklch(51.1% 0.262 276.966)',
    700: 'oklch(45.7% 0.24 277.023)',
    800: 'oklch(39.8% 0.195 277.366)',
    900: 'oklch(35.9% 0.144 278.697)',
    950: 'oklch(25.7% 0.09 281.288)',
  },
  emerald: {
    50: 'oklch(97.9% 0.021 166.113)',
    100: 'oklch(95% 0.052 163.051)',
    200: 'oklch(90.5% 0.093 164.15)',
    300: 'oklch(84.5% 0.143 164.978)',
    400: 'oklch(76.5% 0.177 163.223)',
    500: 'oklch(69.6% 0.17 162.48)',
    600: 'oklch(59.6% 0.145 163.225)',
    700: 'oklch(50.8% 0.118 165.612)',
    800: 'oklch(43.2% 0.095 166.913)',
    900: 'oklch(37.8% 0.077 168.94)',
    950: 'oklch(26.2% 0.051 172.552)',
  },
  teal: {
    50: 'oklch(98.4% 0.014 180.72)',
    100: 'oklch(95.3% 0.051 180.801)',
    200: 'oklch(91% 0.096 180.426)',
    300: 'oklch(85.5% 0.138 181.071)',
    400: 'oklch(77.7% 0.152 181.912)',
    500: 'oklch(70.4% 0.14 182.503)',
    600: 'oklch(60% 0.118 184.704)',
    700: 'oklch(51.1% 0.096 186.391)',
    800: 'oklch(43.7% 0.078 188.216)',
    900: 'oklch(38.6% 0.063 188.416)',
    950: 'oklch(27.7% 0.046 192.524)',
  },
  violet: {
    50: 'oklch(96.9% 0.016 293.756)',
    100: 'oklch(94.3% 0.029 294.588)',
    200: 'oklch(89.4% 0.057 293.283)',
    300: 'oklch(81.1% 0.111 293.571)',
    400: 'oklch(70.2% 0.183 293.541)',
    500: 'oklch(60.6% 0.25 292.717)',
    600: 'oklch(54.1% 0.281 293.009)',
    700: 'oklch(49.1% 0.27 292.581)',
    800: 'oklch(43.2% 0.232 292.759)',
    900: 'oklch(38% 0.189 293.745)',
    950: 'oklch(28.3% 0.141 291.089)',
  },
  rose: {
    50: 'oklch(96.9% 0.015 12.422)',
    100: 'oklch(94.1% 0.03 12.58)',
    200: 'oklch(89.2% 0.058 10.001)',
    300: 'oklch(81% 0.117 11.638)',
    400: 'oklch(71.2% 0.194 13.428)',
    500: 'oklch(64.5% 0.246 16.439)',
    600: 'oklch(58.6% 0.253 17.585)',
    700: 'oklch(51.4% 0.222 16.935)',
    800: 'oklch(45.5% 0.188 13.697)',
    900: 'oklch(41% 0.159 10.272)',
    950: 'oklch(27.1% 0.105 12.094)',
  },
  amber: {
    50: 'oklch(98.7% 0.022 95.277)',
    100: 'oklch(96.2% 0.059 95.617)',
    200: 'oklch(92.4% 0.12 95.746)',
    300: 'oklch(87.9% 0.169 91.605)',
    400: 'oklch(82.8% 0.189 84.429)',
    500: 'oklch(76.9% 0.188 70.08)',
    600: 'oklch(66.6% 0.179 58.318)',
    700: 'oklch(55.5% 0.163 48.998)',
    800: 'oklch(47.3% 0.137 46.201)',
    900: 'oklch(41.4% 0.112 45.904)',
    950: 'oklch(27.9% 0.077 45.635)',
  },
  orange: {
    50: 'oklch(98% 0.016 73.684)',
    100: 'oklch(95.4% 0.038 75.164)',
    200: 'oklch(90.1% 0.076 70.697)',
    300: 'oklch(83.7% 0.128 66.29)',
    400: 'oklch(75% 0.183 55.934)',
    500: 'oklch(70.5% 0.213 47.604)',
    600: 'oklch(64.6% 0.222 41.116)',
    700: 'oklch(55.3% 0.195 38.402)',
    800: 'oklch(47% 0.157 37.304)',
    900: 'oklch(40.8% 0.123 38.172)',
    950: 'oklch(26.6% 0.079 36.259)',
  },
  sky: {
    50: 'oklch(97.7% 0.013 236.62)',
    100: 'oklch(95.1% 0.026 236.824)',
    200: 'oklch(90.1% 0.058 230.902)',
    300: 'oklch(82.8% 0.111 230.318)',
    400: 'oklch(74.6% 0.16 232.661)',
    500: 'oklch(68.5% 0.169 237.323)',
    600: 'oklch(58.8% 0.158 241.966)',
    700: 'oklch(50% 0.134 242.749)',
    800: 'oklch(44.3% 0.11 240.79)',
    900: 'oklch(39.1% 0.09 240.876)',
    950: 'oklch(29.3% 0.066 243.157)',
  },
  cyan: {
    50: 'oklch(98.4% 0.019 200.873)',
    100: 'oklch(95.6% 0.045 203.388)',
    200: 'oklch(91.7% 0.08 205.041)',
    300: 'oklch(86.5% 0.127 207.078)',
    400: 'oklch(78.9% 0.154 211.53)',
    500: 'oklch(71.5% 0.143 215.221)',
    600: 'oklch(60.9% 0.126 221.723)',
    700: 'oklch(52% 0.105 223.128)',
    800: 'oklch(45% 0.085 224.283)',
    900: 'oklch(39.8% 0.07 227.392)',
    950: 'oklch(30.2% 0.056 229.695)',
  },
  purple: {
    50: 'oklch(97.7% 0.014 308.299)',
    100: 'oklch(94.6% 0.033 307.174)',
    200: 'oklch(90.2% 0.063 306.703)',
    300: 'oklch(82.7% 0.119 306.383)',
    400: 'oklch(71.4% 0.203 305.504)',
    500: 'oklch(62.7% 0.265 303.9)',
    600: 'oklch(55.8% 0.288 302.321)',
    700: 'oklch(49.6% 0.265 301.924)',
    800: 'oklch(43.8% 0.218 303.724)',
    900: 'oklch(38.1% 0.176 304.987)',
    950: 'oklch(29.1% 0.149 302.717)',
  },
  pink: {
    50: 'oklch(97.1% 0.014 343.198)',
    100: 'oklch(94.8% 0.028 342.258)',
    200: 'oklch(89.9% 0.061 343.231)',
    300: 'oklch(82.3% 0.12 346.018)',
    400: 'oklch(71.8% 0.202 349.761)',
    500: 'oklch(65.6% 0.241 354.308)',
    600: 'oklch(59.2% 0.249 0.584)',
    700: 'oklch(52.5% 0.223 3.958)',
    800: 'oklch(45.9% 0.187 3.815)',
    900: 'oklch(40.8% 0.153 2.432)',
    950: 'oklch(28.4% 0.109 3.907)',
  },
} as const;

export type AccentHue = keyof typeof TAILWIND_RAMPS;
export const DEFAULT_ACCENT_HUE: AccentHue = 'blue';

export const FEATURED_ACCENTS: { id: AccentHue; label: string; swatch: string }[] = [
  { id: 'blue', label: 'BoardUI 蓝', swatch: '#2b7fff' },
  { id: 'fa-gold', label: 'FA 琥珀金', swatch: '#8a6729' },
  { id: 'indigo', label: '靛蓝', swatch: '#615fff' },
  { id: 'emerald', label: '祖母绿', swatch: '#00bc7d' },
  { id: 'teal', label: '青绿', swatch: '#00bba7' },
  { id: 'violet', label: '紫罗兰', swatch: '#8e51ff' },
  { id: 'rose', label: '玫瑰红', swatch: '#ff2056' },
  { id: 'amber', label: '琥珀橙', swatch: '#fe9a00' },
];

type Oklch = { l: number; c: number; h: number };

function parseOklch(str: string): Oklch {
  const m = str.match(/oklch\(([\d.]+)% ([\d.]+) ([\d.]+)\)/);
  if (!m) throw new Error(`unparseable oklch: ${str}`);
  return { l: Number(m[1]) / 100, c: Number(m[2]), h: Number(m[3]) };
}

const BLUE_SHAPE: Record<AccentShade, Oklch> = Object.fromEntries(
  ACCENT_SHADES.map((s) => [s, parseOklch(TAILWIND_RAMPS.blue[s])]),
) as Record<AccentShade, Oklch>;

function srgbToLinear(c: number) {
  return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

export function hexToOklch(hex: string): Oklch | null {
  const m = hex.trim().match(/^#?([0-9a-f]{6})$/i);
  if (!m) return null;
  const [r, g, b] = [0, 2, 4].map((i) => srgbToLinear(parseInt(m[1].slice(i, i + 2), 16) / 255));
  const l_ = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m_ = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s_ = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const L = 0.2104542553 * l_ + 0.793617785 * m_ - 0.0040720468 * s_;
  const a = 1.9779984951 * l_ - 2.428592205 * m_ + 0.4505937099 * s_;
  const bb = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.808675766 * s_;
  const c = Math.hypot(a, bb);
  const h = ((Math.atan2(bb, a) * 180) / Math.PI + 360) % 360;
  return { l: L, c, h };
}

export function normalizeHex(hex: string): string | null {
  const m = hex.trim().match(/^#?([0-9a-f]{6})$/i);
  return m ? `#${m[1].toLowerCase()}` : null;
}

export function buildCustomRamp(hex: string): AccentRamp | null {
  const picked = hexToOklch(hex);
  const exact = normalizeHex(hex);
  if (!picked || !exact) return null;
  const ref500 = BLUE_SHAPE[500];
  const lightest = Math.max(BLUE_SHAPE[50].l, picked.l);
  const darkest = Math.min(BLUE_SHAPE[950].l, picked.l);
  const chromaScale = Math.min(picked.c / ref500.c, 1.5);
  const entries = ACCENT_SHADES.map((s) => {
    if (s === 500) return [s, exact];
    const ref = BLUE_SHAPE[s];
    const lightness =
      ref.l > ref500.l
        ? picked.l + ((ref.l - ref500.l) / (BLUE_SHAPE[50].l - ref500.l)) * (lightest - picked.l)
        : picked.l - ((ref500.l - ref.l) / (ref500.l - BLUE_SHAPE[950].l)) * (picked.l - darkest);
    const l = +(lightness * 100).toFixed(1);
    const c = +(ref.c * chromaScale).toFixed(4);
    const h = +(((picked.h + (ref.h - ref500.h)) % 360 + 360) % 360).toFixed(3);
    return [s, `oklch(${l}% ${c} ${h})`];
  });
  return Object.fromEntries(entries) as AccentRamp;
}

export function rampForAccent(value: string): AccentRamp | null {
  if (value in TAILWIND_RAMPS) return { ...TAILWIND_RAMPS[value as AccentHue] };
  return buildCustomRamp(value);
}

/** Apply an accent preference (`'blue'`, `'fa-gold'`, Tailwind hue, or `#rrggbb`) to `<html>`. */
export function applyAccentPreference(value: string): void {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  if (!value || value === DEFAULT_ACCENT_HUE) {
    for (const s of ACCENT_SHADES) root.style.removeProperty(`--color-accent-${s}`);
    root.removeAttribute('data-accent');
    root.removeAttribute('data-accent-name');
    window.dispatchEvent(new CustomEvent(ACCENT_CHANGE_EVENT, { detail: DEFAULT_ACCENT_HUE }));
    return;
  }
  const ramp = rampForAccent(value);
  if (!ramp) return;
  for (const s of ACCENT_SHADES) root.style.setProperty(`--color-accent-${s}`, ramp[s]);
  root.setAttribute('data-accent', '');
  root.setAttribute('data-accent-name', value);
  window.dispatchEvent(new CustomEvent(ACCENT_CHANGE_EVENT, { detail: value }));
}
