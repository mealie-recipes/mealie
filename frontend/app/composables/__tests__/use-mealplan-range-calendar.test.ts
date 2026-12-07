import { format } from "date-fns";
import { describe, expect, test } from "vitest";
import {
  getMonthWeeks,
  isWholeWeeks,
  selectDay,
  selectDays,
  selectWeeks,
} from "../use-mealplan-range-calendar";

const d = (value: string) => new Date(`${value}T12:00:00`);
const ymd = (date: Date) => format(date, "yyyy-MM-dd");
const range = (start: string, end: string) => ({ start: d(start), end: d(end) });
const asText = ({ range, mode }: { range: { start: Date; end: Date }; mode: string }) =>
  `${ymd(range.start)}..${ymd(range.end)} ${mode}`;

describe("getMonthWeeks", () => {
  test("lays out November 2026 from Monday with ISO week numbers", () => {
    const weeks = getMonthWeeks(d("2026-11-15"), 1);
    expect(weeks.map(week => week.number)).toEqual([44, 45, 46, 47, 48, 49]);
    expect(ymd(weeks[0]!.days[0]!)).toBe("2026-10-26");
    expect(ymd(weeks.at(-1)!.days[6]!)).toBe("2026-12-06");
  });

  test("starts each row on Sunday when the household week starts on Sunday", () => {
    const weeks = getMonthWeeks(d("2026-02-10"), 0);
    expect(weeks.map(week => format(week.start, "EEE"))).toEqual(Array(weeks.length).fill("Sun"));
    expect(ymd(weeks[0]!.start)).toBe("2026-02-01");
    expect(weeks).toHaveLength(4);
  });
});

describe("selection", () => {
  test("a day click keeps weeks mode and the number of weeks", () => {
    expect(asText(selectDay(d("2026-11-26"), range("2026-12-07", "2026-12-20"), "weeks", 1)))
      .toBe("2026-11-23..2026-12-06 weeks");
  });

  test("a day click keeps days mode and the number of days", () => {
    expect(asText(selectDay(d("2026-11-26"), range("2026-12-07", "2026-12-09"), "days", 1)))
      .toBe("2026-11-26..2026-11-28 days");
  });

  test("a partial-week drag changes weeks mode to days mode", () => {
    expect(asText(selectDays(d("2026-11-27"), d("2026-11-24"), "weeks", 1)))
      .toBe("2026-11-24..2026-11-27 days");
  });

  test("a whole-week drag keeps weeks mode", () => {
    expect(asText(selectDays(d("2026-11-23"), d("2026-12-06"), "weeks", 1)))
      .toBe("2026-11-23..2026-12-06 weeks");
  });

  test("week numbers select whole weeks and keep the mode", () => {
    expect(asText(selectWeeks(d("2026-12-09"), d("2026-11-25"), "days", 0)))
      .toBe("2026-11-22..2026-12-12 days");
  });

  test("isWholeWeeks follows the first day of the week", () => {
    expect(isWholeWeeks(range("2026-11-23", "2026-11-29"), 1)).toBe(true);
    expect(isWholeWeeks(range("2026-11-23", "2026-11-29"), 0)).toBe(false);
  });
});
