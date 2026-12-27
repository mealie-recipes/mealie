import { describe, expect, it } from "vitest";
import { createI18n } from "vue-i18n";
import { formatSeriesRule, sameRepeatRule, shouldPromptForSeriesScope } from "../use-meal-plan-series";
import enUS from "~/lang/messages/en-US.json";

const i18n = createI18n({ legacy: false, locale: "en-US", messages: { "en-US": enUS } });
const t = i18n.global.t;

describe("shouldPromptForSeriesScope", () => {
  const today = "2026-03-06";
  const entry = { date: today, endDate: null, seriesId: "series-id" };

  it("prompts for a series meal on or after today", () => {
    expect(shouldPromptForSeriesScope(entry, today)).toBe(true);
    expect(shouldPromptForSeriesScope({ ...entry, date: "2026-03-07" }, today)).toBe(true);
  });

  it("prompts through the last day of a whole-week meal", () => {
    const week = { ...entry, date: "2026-03-02", endDate: "2026-03-08" };
    expect(shouldPromptForSeriesScope(week, today)).toBe(true);
    expect(shouldPromptForSeriesScope(week, week.endDate)).toBe(true);
    expect(shouldPromptForSeriesScope(week, "2026-03-09")).toBe(false);
  });

  it("skips the prompt for past meals, single meals, and changes to the repeat rule", () => {
    expect(shouldPromptForSeriesScope({ ...entry, date: "2026-03-05" }, today)).toBe(false);
    expect(shouldPromptForSeriesScope({ ...entry, seriesId: null }, today)).toBe(false);
    expect(shouldPromptForSeriesScope(null, today)).toBe(false);
    expect(shouldPromptForSeriesScope(entry, today, true)).toBe(false);
  });
});

describe("sameRepeatRule", () => {
  it("matches missing and empty rules", () => {
    expect(sameRepeatRule(undefined, null)).toBe(true);
    const rule = { frequency: "weekly", interval: 2 } as const;
    expect(sameRepeatRule(rule, { ...rule, until: null })).toBe(true);
    expect(sameRepeatRule(rule, { ...rule, interval: 3 })).toBe(false);
    expect(sameRepeatRule(rule, { ...rule, until: "2026-05-04" })).toBe(false);
  });
});

describe("formatSeriesRule", () => {
  it("formats a daily rule without a weekday", () => {
    expect(formatSeriesRule({ frequency: "daily", interval: 3 }, t)).toBe("Every 3 days");
  });

  it("formats a weekly rule with or without a weekday", () => {
    const rule = { frequency: "weekly", interval: 1 } as const;
    expect(formatSeriesRule(rule, t)).toBe("Every week");
    expect(formatSeriesRule(rule, t, { date: "2026-03-06", locale: "en-US" })).toBe("Every week on Friday");
  });

  it("describes the start of a whole week", () => {
    const date = { date: "2026-03-02", locale: "en-US", isWeekEntry: true };
    expect(formatSeriesRule({ frequency: "weekly", interval: 4 }, t, date))
      .toBe("Every 4 weeks, for the week that starts on Monday");
  });
});
