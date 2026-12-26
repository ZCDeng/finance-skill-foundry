import { useEffect, useMemo, useRef, useState, type ComponentProps, type KeyboardEvent } from 'react';
import { CalendarDate, today as intlToday, getLocalTimeZone } from '@internationalized/date';
import { RiArrowDownSLine, RiArrowLeftSLine, RiArrowRightSLine } from '@remixicon/react';
import { cx } from '@/utils/cx.js';

const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日'];
const YEARS_AROUND = 10;

function daysInMonth(year: number, month: number): number {
  const first = new CalendarDate(year, month, 1);
  return first.calendar.getDaysInMonth(first);
}

function toCalendarDate(d: Date): CalendarDate {
  return new CalendarDate(d.getFullYear(), d.getMonth() + 1, d.getDate());
}

function toJsDate(d: CalendarDate): Date {
  return new Date(d.year, d.month - 1, d.day);
}

function sameDay(a: CalendarDate | undefined, b: CalendarDate | undefined): boolean {
  return Boolean(a && b && a.year === b.year && a.month === b.month && a.day === b.day);
}

export interface CalendarProps {
  mode?: 'single';
  required?: boolean;
  selected?: Date;
  defaultMonth?: Date;
  month?: Date;
  onMonthChange?: (month: Date) => void;
  onSelect?: (date: Date) => void;
  autoFocus?: boolean;
  startMonth?: Date;
  endMonth?: Date;
  className?: string;
}

/**
 * BoardUI Chinese financial Calendar powered by @internationalized/date & Remix Icons:
 * Monday-first grid, year/month quick dropdowns, tabular numerals, full arrow / PageUp / PageDown keyboard nav.
 */
function Calendar({
  selected,
  defaultMonth,
  month: controlledMonth,
  onMonthChange,
  onSelect,
  autoFocus = false,
  startMonth,
  endMonth,
  className,
}: CalendarProps) {
  const now = useMemo(() => intlToday(getLocalTimeZone()), []);
  const selectedCal = useMemo(() => (selected ? toCalendarDate(selected) : undefined), [selected]);
  const initialDate = useMemo(
    () => (controlledMonth ? toCalendarDate(controlledMonth) : defaultMonth ? toCalendarDate(defaultMonth) : selectedCal ?? now),
    [controlledMonth, defaultMonth, selectedCal, now],
  );
  const [view, setView] = useState<{ year: number; month: number }>({ year: initialDate.year, month: initialDate.month });
  const [focused, setFocused] = useState<CalendarDate>(selectedCal ?? now);
  const gridRef = useRef<HTMLTableElement>(null);
  const shouldMoveFocus = useRef(autoFocus);

  useEffect(() => {
    if (controlledMonth) {
      const cal = toCalendarDate(controlledMonth);
      setView({ year: cal.year, month: cal.month });
    }
  }, [controlledMonth]);

  const setMonth = (year: number, month: number) => {
    setView({ year, month });
    onMonthChange?.(new Date(year, month - 1, 1));
  };

  const thisYear = now.year;
  const minYear = startMonth ? startMonth.getFullYear() : Math.min(thisYear - YEARS_AROUND, view.year, selectedCal?.year ?? thisYear);
  const maxYear = endMonth ? endMonth.getFullYear() : Math.max(thisYear + YEARS_AROUND, view.year, selectedCal?.year ?? thisYear);
  const years = useMemo(() => Array.from({ length: maxYear - minYear + 1 }, (_, i) => minYear + i), [minYear, maxYear]);

  const weeks = useMemo(() => {
    const first = new CalendarDate(view.year, view.month, 1);
    const jsDay = toJsDate(first).getDay(); // 0=Sun..6=Sat
    const leadingBlanks = (jsDay + 6) % 7; // Monday = 0
    const daysCount = daysInMonth(view.year, view.month);
    const cells: (CalendarDate | null)[] = [
      ...Array.from({ length: leadingBlanks }, () => null),
      ...Array.from({ length: daysCount }, (_, i) => new CalendarDate(view.year, view.month, i + 1)),
    ];
    while (cells.length % 7 !== 0) cells.push(null);
    const rows: (CalendarDate | null)[][] = [];
    for (let i = 0; i < cells.length; i += 7) rows.push(cells.slice(i, i + 7));
    return rows;
  }, [view.year, view.month]);

  useEffect(() => {
    if (!shouldMoveFocus.current) return;
    shouldMoveFocus.current = false;
    const key = `${focused.year}-${focused.month}-${focused.day}`;
    gridRef.current?.querySelector<HTMLButtonElement>(`button[data-day="${key}"]`)?.focus();
  }, [focused, view]);

  const moveFocusTo = (next: CalendarDate) => {
    shouldMoveFocus.current = true;
    setFocused(next);
    if (next.year !== view.year || next.month !== view.month) setMonth(next.year, next.month);
  };

  const stepMonth = (delta: number) => {
    const base = new CalendarDate(view.year, view.month, 1).add({ months: delta });
    setMonth(base.year, base.month);
  };

  const onDayKeyDown = (day: CalendarDate, event: KeyboardEvent<HTMLButtonElement>) => {
    const deltas: Record<string, () => CalendarDate> = {
      ArrowLeft: () => day.subtract({ days: 1 }),
      ArrowRight: () => day.add({ days: 1 }),
      ArrowUp: () => day.subtract({ weeks: 1 }),
      ArrowDown: () => day.add({ weeks: 1 }),
      PageUp: () => (event.shiftKey ? day.subtract({ years: 1 }) : day.subtract({ months: 1 })),
      PageDown: () => (event.shiftKey ? day.add({ years: 1 }) : day.add({ months: 1 })),
      Home: () => new CalendarDate(day.year, day.month, 1),
      End: () => new CalendarDate(day.year, day.month, daysInMonth(day.year, day.month)),
    };
    const compute = deltas[event.key];
    if (!compute) return;
    event.preventDefault();
    moveFocusTo(compute());
  };

  return (
    <div data-slot="calendar" className={cx('fnd-calendar p-2', className)}>
      <div className="fnd-calendar__root">
        <div className="fnd-calendar__month">
          <div className="mb-2 flex items-center justify-between gap-1">
            <button
              type="button"
              aria-label="上一月"
              onClick={() => stepMonth(-1)}
              className="fnd-calendar__nav-button inline-flex size-8 cursor-pointer items-center justify-center rounded-lg border-0 bg-transparent text-foreground-icon-secondary transition-colors duration-150 hover:bg-background-secondary-hover hover:text-foreground-icon-primary"
            >
              <RiArrowLeftSLine className="size-4" aria-hidden />
            </button>
            <div className="fnd-calendar__dropdowns flex items-center gap-1.5">
              <span className="fnd-calendar__dropdown-root relative inline-flex items-center rounded-lg px-2 py-1 text-body-2-medium text-text-primary hover:bg-background-secondary-hover">
                <select
                  aria-label="选择年份"
                  value={view.year}
                  onChange={(event) => setMonth(Number(event.target.value), view.month)}
                  className="fnd-calendar__dropdown absolute inset-0 cursor-pointer opacity-0"
                >
                  {years.map((y) => <option key={y} value={y}>{`${y} 年`}</option>)}
                </select>
                <span className="inline-flex items-center gap-0.5 pointer-events-none">
                  {`${view.year} 年`}<RiArrowDownSLine className="size-3.5 text-foreground-icon-secondary" aria-hidden />
                </span>
              </span>
              <span className="fnd-calendar__dropdown-root relative inline-flex items-center rounded-lg px-2 py-1 text-body-2-medium text-text-primary hover:bg-background-secondary-hover">
                <select
                  aria-label="选择月份"
                  value={view.month - 1}
                  onChange={(event) => setMonth(view.year, Number(event.target.value) + 1)}
                  className="fnd-calendar__dropdown absolute inset-0 cursor-pointer opacity-0"
                >
                  {Array.from({ length: 12 }, (_, i) => i).map((m) => <option key={m} value={m}>{`${m + 1} 月`}</option>)}
                </select>
                <span className="inline-flex items-center gap-0.5 pointer-events-none">
                  {`${view.month} 月`}<RiArrowDownSLine className="size-3.5 text-foreground-icon-secondary" aria-hidden />
                </span>
              </span>
            </div>
            <button
              type="button"
              aria-label="下一月"
              onClick={() => stepMonth(1)}
              className="fnd-calendar__nav-button inline-flex size-8 cursor-pointer items-center justify-center rounded-lg border-0 bg-transparent text-foreground-icon-secondary transition-colors duration-150 hover:bg-background-secondary-hover hover:text-foreground-icon-primary"
            >
              <RiArrowRightSLine className="size-4" aria-hidden />
            </button>
          </div>

          <table ref={gridRef} role="grid" aria-label={`${view.year} 年 ${view.month} 月`} className="fnd-calendar__grid w-full border-collapse">
            <thead>
              <tr className="fnd-calendar__weekdays">
                {WEEKDAYS.map((wd) => (
                  <th key={wd} scope="col" className="fnd-calendar__weekday pb-1 text-center text-caption-1-medium text-text-tertiary">
                    {wd}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {weeks.map((week, rowIdx) => (
                <tr key={rowIdx} className="fnd-calendar__week">
                  {week.map((day, colIdx) => {
                    if (!day) return <td key={colIdx} className="fnd-calendar__day p-0.5" />;
                    const isSelected = sameDay(day, selectedCal);
                    const isToday = sameDay(day, now);
                    const isFocused = sameDay(day, focused);
                    return (
                      <td key={colIdx} className="fnd-calendar__day p-0.5 text-center">
                        <CalendarDayButton
                          data-day={`${day.year}-${day.month}-${day.day}`}
                          aria-label={`${day.year}年${day.month}月${day.day}日${isToday ? '，今天' : ''}${isSelected ? '，已选' : ''}`}
                          aria-pressed={isSelected}
                          data-selected={isSelected ? 'true' : undefined}
                          data-today={isToday ? 'true' : undefined}
                          tabIndex={isFocused ? 0 : -1}
                          onKeyDown={(event) => onDayKeyDown(day, event)}
                          onClick={() => onSelect?.(toJsDate(day))}
                        >
                          {day.day}
                        </CalendarDayButton>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function CalendarDayButton({ className, ...props }: ComponentProps<'button'>) {
  return (
    <button
      type="button"
      data-slot="calendar-day"
      className={cx(
        'fnd-calendar__day-button inline-flex size-8 cursor-pointer items-center justify-center rounded-lg border border-transparent bg-transparent text-body-2-medium tabular-nums text-text-primary transition-colors duration-150',
        'hover:bg-background-secondary-hover',
        'data-[today=true]:border-border-button-hover data-[today=true]:font-semibold',
        'data-[selected=true]:bg-button-primary data-[selected=true]:text-text-white data-[selected=true]:shadow-xs',
        className,
      )}
      {...props}
    />
  );
}

export { Calendar, CalendarDayButton };
