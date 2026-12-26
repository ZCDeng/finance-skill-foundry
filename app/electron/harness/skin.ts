/**
 * Native harness theme bridge (BoardUI neutral + accent parity with `src/styles/tokens.css`).
 *
 * The embedded DSH page owns its behavior and layout. This file maps the pinned
 * runtime's theme tokens and inspected chrome edges to FA Foundry's BoardUI
 * semantic palette, preserving offline fonts and financial warning/negative guardrails.
 */

export const LIGHT_THEME = {
  bg: '#ffffff',
  surface: '#ffffff',
  surfaceStrong: '#f7f7f7',
  ink: '#0a0a0a',
  muted: '#595959',
  line: '#e5e5e5',
  lineHover: '#cccccc',
  focus: '#2563eb',
  selected: '#1454e0',
  onSelected: '#ffffff',
  selectionSurface: '#ebebeb',
  warning: '#b91c1c',
  warningFill: '#dc26261a',
  // The figures on a card the assistant draws in its answer: a negative, and the four lights of a screening.
  negative: '#94463d',
  warningLine: '#dc2626',
  levelWatch: '#9a5310',
  levelOk: '#2f6b3a',
  markAbsent: '#595959',
} as const;

export const DARK_THEME = {
  bg: '#121212',
  surface: '#1e1e1e',
  surfaceStrong: '#171717',
  ink: '#fafafa',
  muted: '#a3a3a3',
  line: '#2e2e2e',
  lineHover: '#4a4a4a',
  focus: '#60a5fa',
  selected: '#60a5fa',
  onSelected: '#121212',
  selectionSurface: '#262626',
  warning: '#f87171',
  warningFill: '#f871711f',
  negative: '#d9a097',
  warningLine: '#f87171',
  levelWatch: '#fdba74',
  levelOk: '#86efac',
  markAbsent: '#a3a3a3',
} as const;

/** The body attribute written by the pinned DSH ThemePresenter for dark mode. */
export const DSH_DARK_ATTRIBUTE = 'data-ds-dark-theme';

export const COMPOSER_CARD_ATTRIBUTE = 'data-composer-card';
export const SEND_PRIMARY_CLASS = 'uV2eYG_primary';
export const SEND_TRAILING_CLASS = 'uV2eYG_trailing';
export const SETTINGS_CLOSE_CLASS = 'VOzbGW_close';

/**
 * The card the assistant's point-and-pick question (`ask_user_question`) is drawn in, by the pinned
 * `dsh-client-ui-user-questions` bundle. Its module classes carry this prefix; the skin test holds it to the bundle.
 */
export const QUESTION_CLASS_PREFIX = 'Mbwy4a_';
const question = (name: string) => `.${QUESTION_CLASS_PREFIX}${name}`;

/** The dark-theme focus accent, matching the host's `--fnd-focus`. */
export const EDGE = DARK_THEME.focus;

/** The light-theme focus accent, matching the host's `--fnd-focus`. */
export const EDGE_LIGHT = LIGHT_THEME.focus;

/** The dark neutral edge used before hover or focus. */
export const LINE = DARK_THEME.line;

/** The light neutral edge used before hover or focus. */
export const LINE_LIGHT = LIGHT_THEME.line;

/** The dark neutral edge used for hover affordance. */
export const LINE_HOVER = DARK_THEME.lineHover;

/** The light neutral edge used for hover affordance. */
export const LINE_HOVER_LIGHT = LIGHT_THEME.lineHover;

/** What the hero says once its whale has been replaced by this product's mark. */
export const HERO_HEADLINE = 'FA Foundry harness';

/** Dynamic accent override CSS for the embedded DSH pane (e.g. when user picks `fa-gold` or a custom hex). */
export function harnessAccentSkin(accent: string): string {
  const presets: Record<string, { lightSelected: string; lightFocus: string; darkSelected: string; darkFocus: string }> = {
    'fa-gold': { lightSelected: '#74541f', lightFocus: '#8a6729', darkSelected: '#e2c180', darkFocus: '#cca253' },
    indigo: { lightSelected: '#4f39f6', lightFocus: '#615fff', darkSelected: '#a3b3ff', darkFocus: '#7c86ff' },
    emerald: { lightSelected: '#007a55', lightFocus: '#009966', darkSelected: '#5ee9b5', darkFocus: '#00d492' },
    teal: { lightSelected: '#00786f', lightFocus: '#009689', darkSelected: '#46ecd5', darkFocus: '#00d5be' },
    violet: { lightSelected: '#7008e7', lightFocus: '#7f22fe', darkSelected: '#c4b4ff', darkFocus: '#a684ff' },
    rose: { lightSelected: '#c70036', lightFocus: '#ec003f', darkSelected: '#ffa1ad', darkFocus: '#ff637e' },
    amber: { lightSelected: '#973c00', lightFocus: '#bb4d00', darkSelected: '#ffd230', darkFocus: '#ffb900' },
  };
  if (!accent || accent === 'blue') return '';
  const preset = presets[accent];
  if (preset) {
    return `
body { --foundry-native-selected:${preset.lightSelected}; --foundry-native-focus:${preset.lightFocus}; }
body[${DSH_DARK_ATTRIBUTE}] { --foundry-native-selected:${preset.darkSelected}; --foundry-native-focus:${preset.darkFocus}; }
`;
  }
  if (/^#[0-9a-f]{6}$/i.test(accent)) {
    return `
body { --foundry-native-selected:${accent}; --foundry-native-focus:${accent}; }
body[${DSH_DARK_ATTRIBUTE}] { --foundry-native-selected:${accent}; --foundry-native-focus:${accent}; }
`;
  }
  return '';
}

export const HARNESS_SKIN = `
:root {
  --ds-font-family-base:'Noto Sans SC',sans-serif;
  --ds-font-family-sans:'Noto Sans SC',sans-serif;
  /* Figures on the assistant's cards: this window's own figure face, injected beside the text face (host.ts). */
  --foundry-native-figure:'IBM Plex Mono','Noto Sans SC',ui-monospace,monospace;
}

body {
  --foundry-native-bg:${LIGHT_THEME.bg};
  --foundry-native-surface:${LIGHT_THEME.surface};
  --foundry-native-surface-strong:${LIGHT_THEME.surfaceStrong};
  --foundry-native-ink:${LIGHT_THEME.ink};
  --foundry-native-muted:${LIGHT_THEME.muted};
  --foundry-native-line:${LIGHT_THEME.line};
  --foundry-native-line-hover:${LIGHT_THEME.lineHover};
  --foundry-native-focus:${LIGHT_THEME.focus};
  --foundry-native-selected:${LIGHT_THEME.selected};
  --foundry-native-on-selected:${LIGHT_THEME.onSelected};
  --foundry-native-selection-surface:${LIGHT_THEME.selectionSurface};
  --foundry-native-warning:${LIGHT_THEME.warning};
  --foundry-native-warning-fill:${LIGHT_THEME.warningFill};
  --foundry-native-negative:${LIGHT_THEME.negative};
  --foundry-native-warning-line:${LIGHT_THEME.warningLine};
  --foundry-native-level-watch:${LIGHT_THEME.levelWatch};
  --foundry-native-level-ok:${LIGHT_THEME.levelOk};
  --foundry-native-mark-absent:${LIGHT_THEME.markAbsent};
}

body[${DSH_DARK_ATTRIBUTE}] {
  --foundry-native-bg:${DARK_THEME.bg};
  --foundry-native-surface:${DARK_THEME.surface};
  --foundry-native-surface-strong:${DARK_THEME.surfaceStrong};
  --foundry-native-ink:${DARK_THEME.ink};
  --foundry-native-muted:${DARK_THEME.muted};
  --foundry-native-line:${DARK_THEME.line};
  --foundry-native-line-hover:${DARK_THEME.lineHover};
  --foundry-native-focus:${DARK_THEME.focus};
  --foundry-native-selected:${DARK_THEME.selected};
  --foundry-native-on-selected:${DARK_THEME.onSelected};
  --foundry-native-selection-surface:${DARK_THEME.selectionSurface};
  --foundry-native-warning:${DARK_THEME.warning};
  --foundry-native-warning-fill:${DARK_THEME.warningFill};
  --foundry-native-negative:${DARK_THEME.negative};
  --foundry-native-warning-line:${DARK_THEME.warningLine};
  --foundry-native-level-watch:${DARK_THEME.levelWatch};
  --foundry-native-level-ok:${DARK_THEME.levelOk};
  --foundry-native-mark-absent:${DARK_THEME.markAbsent};
}

body {
  --dsw-alias-bg-base:var(--foundry-native-bg) !important;
  --dsw-alias-bg-layer-2:var(--foundry-native-surface) !important;
  --dsw-specific-sidebar-fill:var(--foundry-native-surface-strong) !important;
  --dsw-specific-input-major:var(--foundry-native-surface) !important;
  --dsw-specific-selector:var(--foundry-native-surface-strong) !important;
  --dsw-specific-menu:var(--foundry-native-surface) !important;
  --dsw-specific-tip:var(--foundry-native-surface) !important;
  --dsw-specific-bubble:var(--foundry-native-selection-surface) !important;
  --dsw-alias-label-primary:var(--foundry-native-ink) !important;
  --dsw-alias-label-secondary:var(--foundry-native-muted) !important;
  --dsw-alias-label-tertiary:var(--foundry-native-muted) !important;
  --dsw-alias-label-caption:var(--foundry-native-muted) !important;
  --dsw-alias-label-primary-dimmed:var(--foundry-native-muted) !important;
  --dsw-alias-label-primary-bluish:var(--foundry-native-selected) !important;
  --dsw-alias-border-l1:var(--foundry-native-line) !important;
  --dsw-alias-border-l2:var(--foundry-native-line) !important;
  --dsw-alias-border-l2-darkmode-thin:var(--foundry-native-line) !important;
  --dsw-alias-border-l3:var(--foundry-native-line-hover) !important;
  --dsw-alias-border-l4:var(--foundry-native-line-hover) !important;
  --dsw-alias-separator-primary:var(--foundry-native-line) !important;
  --dsw-alias-interactive-bg-hover:color-mix(in srgb, var(--foundry-native-ink) 8%, transparent) !important;
  --dsw-alias-interactive-bg-hover-solid:color-mix(in srgb, var(--foundry-native-ink) 8%, var(--foundry-native-bg)) !important;
  --dsw-alias-button-elevated-fill:var(--foundry-native-surface) !important;
  --dsw-alias-button-floating-fill:var(--foundry-native-surface) !important;
  --dsw-alias-button-floating-hover:var(--foundry-native-surface-strong) !important;
  --dsw-alias-state-business-primary:var(--foundry-native-selected) !important;
  --dsw-alias-state-business-secondary:var(--foundry-native-focus) !important;
  --dsw-alias-state-business-tertiary:var(--foundry-native-selection-surface) !important;
  --dsw-static-blue-450:var(--foundry-native-selected) !important;
  --dsw-alias-button-info-fill:var(--foundry-native-selected) !important;
  --dsw-alias-button-info-hover:var(--foundry-native-focus) !important;
  --dsw-alias-state-error-primary:var(--foundry-native-warning) !important;
  --dsw-alias-label-error:var(--foundry-native-warning) !important;
  --dsw-alias-interactive-bg-hover-danger:var(--foundry-native-warning-fill) !important;
}

body, button, input, textarea, select {
  font-family:'Noto Sans SC',sans-serif !important;
}

body, button, input, select {
  font-size:14px;
  line-height:22px;
}

[class*="_cardWorkspaceTrigger"]::after {
  background: transparent !important;
}

[data-foundry-frame] [${COMPOSER_CARD_ATTRIBUTE}] {
  border-color: var(--foundry-native-line) !important;
  box-shadow: none !important;
  transition: border-color 150ms ease !important;
}

[data-foundry-frame] [${COMPOSER_CARD_ATTRIBUTE}]:hover {
  border-color: var(--foundry-native-line-hover) !important;
}

[data-foundry-frame] [${COMPOSER_CARD_ATTRIBUTE}]:focus-within {
  border-color: var(--foundry-native-focus) !important;
}

[data-foundry-frame] [${COMPOSER_CARD_ATTRIBUTE}]:focus-within {
  outline: none !important;
}

.${SEND_TRAILING_CLASS} > button.${SEND_PRIMARY_CLASS} {
  color: var(--foundry-native-on-selected) !important;
}

[data-foundry-frame] summary:focus-visible {
  outline: 1px solid var(--foundry-native-focus) !important;
  outline-offset: -1px;
  box-shadow: none !important;
}

.${SETTINGS_CLOSE_CLASS}:focus-visible {
  outline: 1px solid var(--foundry-native-focus) !important;
  outline-offset: -1px;
  box-shadow: none !important;
}

/*
 * The assistant's point-and-pick question: harmonized with BoardUI surface geometry and accent.
 */
${question('card')} {
  border-radius: 12px !important;
  box-shadow: none !important;
}

${question('option')}, ${question('customRow')}, ${question('customBlock')} {
  border-radius: 8px !important;
}

${question('optionSelected')} {
  border-color: var(--foundry-native-selected) !important;
  background: var(--foundry-native-selection-surface) !important;
}

${question('option')}:focus-visible {
  outline: 1px solid var(--foundry-native-focus) !important;
  outline-offset: -1px;
}

${question('badge')} {
  background: color-mix(in srgb, var(--foundry-native-selected) 14%, transparent) !important;
  color: var(--foundry-native-selected) !important;
  font-size: 12px !important;
  font-weight: 500 !important;
}

${question('eyebrow')}, ${question('feedback')} {
  font-size: 12px !important;
}

${question('customBlock')}:focus-within {
  border-color: var(--foundry-native-focus) !important;
}

[class*="_headlineText"] {
  font-size: 0 !important;
}

[class*="_headlineText"]::after {
  content: '${HERO_HEADLINE}';
  font-size: 28px;
  letter-spacing: 0.01em;
}
`;
