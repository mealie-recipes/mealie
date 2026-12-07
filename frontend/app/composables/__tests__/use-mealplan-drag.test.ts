import { describe, expect, test } from "vitest";
import { getReorderedDays, planKey } from "../use-mealplan-drag";
import type { MealsByDate } from "~/composables/use-group-mealplan";
import type { PlanEntryOut } from "~/lib/api/types/meal-plan";

const meal = (id: number) => ({ id }) as PlanEntryOut;
const week: MealsByDate = { date: new Date(2026, 11, 7), endDate: new Date(2026, 11, 13), meals: [] };
const monday: MealsByDate = { date: new Date(2026, 11, 7), meals: [] };
const tuesday: MealsByDate = { date: new Date(2026, 11, 8), meals: [] };
const plans = [week, monday, tuesday];

describe("planKey", () => {
  test("keeps a week apart from the day it starts on", () => {
    expect(planKey(week)).not.toBe(planKey(monday));
  });
});

describe("getReorderedDays", () => {
  test("saves both days when a meal moves to another day", () => {
    const lists = {
      [planKey(monday)]: [meal(1)],
      [planKey(tuesday)]: [meal(3), meal(2)],
    };
    expect(getReorderedDays(plans, lists, 1, 2)).toEqual([
      { date: "2026-12-07", endDate: null, entryIds: [1] },
      { date: "2026-12-08", endDate: null, entryIds: [3, 2] },
    ]);
  });

  test("saves one day when meals change order on the same day", () => {
    const lists = { [planKey(monday)]: [meal(2), meal(1)] };
    expect(getReorderedDays(plans, lists, 1, 1)).toEqual([
      { date: "2026-12-07", endDate: null, entryIds: [2, 1] },
    ]);
  });

  test("gives a week its end date and an emptied day no meals", () => {
    const lists = { [planKey(week)]: [meal(1)], [planKey(monday)]: [] };
    expect(getReorderedDays(plans, lists, 1, 0)).toEqual([
      { date: "2026-12-07", endDate: null, entryIds: [] },
      { date: "2026-12-07", endDate: "2026-12-13", entryIds: [1] },
    ]);
  });
});
