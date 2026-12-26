import { extendTailwindMerge } from 'tailwind-merge';

/**
 * Text-style classes from styles/boardui-typography.css.
 * Every composite text-* utility must be registered here so tailwind-merge
 * treats it as font-size rather than text-color when paired with text-text-primary.
 */
const TEXT_FAMILIES = [
  'large-title',
  'display-1',
  'display-2',
  'display-3',
  'display-4',
  'title-1',
  'title-2',
  'title-3',
  'headline',
  'body',
  'body-2',
  'caption-1',
  'caption-2',
] as const;

const TEXT_WEIGHTS = ['regular', 'medium', 'semibold', 'bold'] as const;

const TEXT_STYLE_SUFFIXES = TEXT_FAMILIES.flatMap((family) =>
  TEXT_WEIGHTS.map((weight) => `${family}-${weight}`),
);

const twMerge = extendTailwindMerge({
  extend: {
    classGroups: {
      'font-size': [{ text: TEXT_STYLE_SUFFIXES }],
    },
  },
});

/** Merge Tailwind classes safely with BoardUI composite typography support. */
export const cx = twMerge;

/** Identity helper preserving nested style-map typing and IntelliSense sorting. */
export function sortCx<
  T extends Record<
    string,
    string | number | Record<string, string | number | Record<string, string | number>>
  >,
>(classes: T): T {
  return classes;
}
