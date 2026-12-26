import type { HTMLAttributes, ReactNode } from 'react';
import { I18nProvider, useLocale } from 'react-aria-components';
import { cx } from '@/utils/cx.js';

export type Direction = 'ltr' | 'rtl';

export interface DirectionProviderProps extends Omit<HTMLAttributes<HTMLDivElement>, 'dir' | 'lang' | 'children'> {
  /** BCP 47 language tag. Defaults to zh-CN for FA Foundry. */
  locale?: string;
  children: ReactNode;
}

/** Keeps CSS direction, React Aria keyboard navigation and portalled overlays in sync. */
export function DirectionProvider({ locale = 'zh-CN', ...props }: DirectionProviderProps) {
  return (
    <I18nProvider locale={locale}>
      <DirectionBoundary {...props} />
    </I18nProvider>
  );
}

function DirectionBoundary({ children, className, ...props }: Omit<DirectionProviderProps, 'locale'>) {
  const { locale, direction } = useLocale();
  return (
    <div {...props} lang={locale} dir={direction} className={cx('contents', className)}>
      {children}
    </div>
  );
}

export function useDirection(): Direction {
  return useLocale().direction;
}
