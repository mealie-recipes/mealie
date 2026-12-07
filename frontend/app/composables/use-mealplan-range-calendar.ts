import {
  addDays,
  addWeeks,
  differenceInCalendarDays,
  differenceInCalendarWeeks,
  endOfMonth,
  getWeek,
  isAfter,
  isSameDay,
  startOfDay,
  startOfMonth,
  startOfWeek,
  type Day,
} from "date-fns";
import type { DateRange } from "~/composables/use-group-mealplan";

export type PlannerMode = "weeks" | "days";

export interface CalendarWeek {
  start: Date;
  number: number;
  days: Date[];
}

/** The weeks shown for `month`: every week that has a day in the month, six rows at most. */
export function getMonthWeeks(month: Date, firstDayOfWeek: number): CalendarWeek[] {
  const weekStartsOn = firstDayOfWeek as Day;
  // Weeks that start on Monday follow ISO 8601 numbering; other weeks count from the week of 1 January
  const firstWeekContainsDate = weekStartsOn === 1 ? 4 : 1;
  const last = endOfMonth(month);
  const weeks: CalendarWeek[] = [];
  for (let start = startOfWeek(startOfMonth(month), { weekStartsOn }); !isAfter(start, last); start = addWeeks(start, 1)) {
    weeks.push({
      start,
      number: getWeek(start, { weekStartsOn, firstWeekContainsDate }),
      days: Array.from({ length: 7 }, (_, i) => addDays(start, i)),
    });
  }
  return weeks;
}

/** The two dates in order, as a range of whole days. */
export function orderedRange(a: Date, b: Date): DateRange {
  const [start, end] = a.getTime() <= b.getTime() ? [a, b] : [b, a];
  return { start: startOfDay(start), end: startOfDay(end) };
}

export function isWholeWeeks(range: DateRange, firstDayOfWeek: number): boolean {
  const weekStartsOn = firstDayOfWeek as Day;
  return isSameDay(range.start, startOfWeek(range.start, { weekStartsOn }))
    && isSameDay(addDays(range.end, 1), startOfWeek(addDays(range.end, 1), { weekStartsOn }));
}

export function isInRange(date: Date, range: DateRange): boolean {
  const day = startOfDay(date).getTime();
  return day >= startOfDay(range.start).getTime() && day <= startOfDay(range.end).getTime();
}

export interface PlannerSelection {
  range: DateRange;
  mode: PlannerMode;
}

/**
 * The planner range after a click on one day. The planner keeps its mode and the length of the
 * visible range: in weeks mode it shows the same number of weeks from the week of the day, and in
 * days mode the same number of days from the day.
 */
export function selectDay(day: Date, current: DateRange, mode: PlannerMode, firstDayOfWeek: number): PlannerSelection {
  const weekStartsOn = firstDayOfWeek as Day;
  if (mode === "weeks") {
    const weeks = differenceInCalendarWeeks(current.end, current.start, { weekStartsOn }) + 1;
    const start = startOfWeek(day, { weekStartsOn });
    return { mode, range: { start, end: addDays(addWeeks(start, weeks - 1), 6) } };
  }
  const length = differenceInCalendarDays(current.end, current.start);
  const start = startOfDay(day);
  return { mode, range: { start, end: addDays(start, length) } };
}

/**
 * The planner range after a selection of several days (a drag or a shift-click). Weeks mode can
 * only show whole weeks, so a selection that is not whole weeks changes the planner to days mode.
 */
export function selectDays(from: Date, to: Date, mode: PlannerMode, firstDayOfWeek: number): PlannerSelection {
  const range = orderedRange(from, to);
  if (mode === "weeks" && !isWholeWeeks(range, firstDayOfWeek)) {
    return { mode: "days", range };
  }
  return { mode, range };
}

/** The planner range after a selection of whole weeks (a click or a drag on the week numbers). */
export function selectWeeks(from: Date, to: Date, mode: PlannerMode, firstDayOfWeek: number): PlannerSelection {
  const weekStartsOn = firstDayOfWeek as Day;
  const { start, end } = orderedRange(from, to);
  return {
    mode,
    range: { start: startOfWeek(start, { weekStartsOn }), end: addDays(startOfWeek(end, { weekStartsOn }), 6) },
  };
}
