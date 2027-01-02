import { format } from "date-fns";
import { afterEach, describe, expect, test, vi } from "vitest";
import { getRangeDays, getScaledRecipes, getWeekMeals, getWeekRange } from "../use-group-mealplan";
import type { PlanEntryOut } from "~/lib/api/types/meal-plan";
import { makePlanEntry, makeRecipeSummary } from "~/tests/factories";

vi.mock("~/composables/api", () => ({
  useUserApi: () => ({}),
}));

function createMeal(id: number, overrides: Partial<PlanEntryOut> = {}): PlanEntryOut {
  return makePlanEntry({
    id,
    date: "2026-08-19",
    entryType: "dinner",
    groupId: "my-group-id",
    userId: "my-user-id",
    householdId: "my-household-id",
    ...overrides,
  });
}

describe("getScaledRecipes", () => {
  test("gives each recipe the scale of its entry", () => {
    const pancakes = makeRecipeSummary({ id: "pancakes", name: "Pancakes" });
    const waffles = makeRecipeSummary({ id: "waffles", name: "Waffles" });

    expect(getScaledRecipes([
      createMeal(1, { recipe: pancakes, recipeScale: 2 }),
      createMeal(2, { recipe: waffles, recipeScale: 0.5 }),
    ])).toEqual([
      { ...pancakes, scale: 2 },
      { ...waffles, scale: 0.5 },
    ]);
  });

  test("keeps a recipe that's planned twice as two entries with their own scales", () => {
    const pancakes = makeRecipeSummary({ id: "pancakes", name: "Pancakes" });

    const recipes = getScaledRecipes([
      createMeal(1, { recipe: pancakes, recipeScale: 2 }),
      createMeal(2, { recipe: pancakes, recipeScale: 3 }),
    ]);

    expect(recipes.map(({ scale }) => scale)).toEqual([2, 3]);
  });

  test("treats an entry without a scale as unscaled", () => {
    const recipes = getScaledRecipes([createMeal(1, { recipe: makeRecipeSummary({ id: "pancakes" }), recipeScale: undefined as unknown as number })]);
    expect(recipes.map(({ scale }) => scale)).toEqual([1]);
  });

  test("skips notes", () => {
    expect(getScaledRecipes([
      createMeal(1, { title: "Leftovers" }),
      createMeal(2, { title: "Eat out", recipe: null }),
    ])).toEqual([]);
  });
});

describe("getRangeDays", () => {
  const systemTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

  // removing TZ isn't enough, the last time zone would stay in use
  afterEach(() => {
    vi.stubEnv("TZ", systemTimeZone);
  });

  test.each([
    ["the week the clocks go forward", "America/New_York", [2027, 2, 14]],
    ["the week the clocks go forward", "Europe/London", [2027, 2, 28]],
    ["the week the clocks go back", "America/New_York", [2027, 10, 7]],
    ["a week without a clock change", "America/New_York", [2027, 5, 6]],
  ] as const)("has all seven days of %s in %s", (_, timeZone, [year, month, day]) => {
    vi.stubEnv("TZ", timeZone);

    const days = getRangeDays(getWeekRange(new Date(year, month, day), 0));

    expect(days.map(date => format(date, "EEE"))).toEqual(["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]);
    expect(days[0]!.getDate()).toBe(day);
  });

  test("has one day when the range starts and ends on the same day", () => {
    const day = new Date(2027, 2, 14);
    expect(getRangeDays({ start: day, end: day })).toEqual([day]);
  });
});

describe("getWeekRange", () => {
  // 2026-08-19 is a Wednesday
  const wednesday = new Date(2026, 7, 19);

  test.each([
    [0, new Date(2026, 7, 16), new Date(2026, 7, 22)],
    [1, new Date(2026, 7, 17), new Date(2026, 7, 23)],
    [4, new Date(2026, 7, 13), new Date(2026, 7, 19)],
  ])("starts the week on day %i", (firstDayOfWeek, start, end) => {
    expect(getWeekRange(wednesday, firstDayOfWeek)).toEqual({ start, end });
  });
});

describe("getWeekMeals", () => {
  // the planner's layout: a week (Monday 2026-08-17 to Sunday 2026-08-23) followed by its days, then the next week
  const weekEntry = createMeal(1, { date: "2026-08-17", endDate: "2026-08-23" });
  const monday = createMeal(2, { date: "2026-08-17" });
  const sunday = createMeal(3, { date: "2026-08-23" });
  const nextMonday = createMeal(4, { date: "2026-08-24" });

  const week = { date: new Date(2026, 7, 17), endDate: new Date(2026, 7, 23), meals: [weekEntry] };
  const plans = [
    week,
    { date: new Date(2026, 7, 17), meals: [monday] },
    { date: new Date(2026, 7, 20), meals: [] },
    { date: new Date(2026, 7, 23), meals: [sunday] },
    { date: new Date(2026, 7, 24), endDate: new Date(2026, 7, 30), meals: [] },
    { date: new Date(2026, 7, 24), meals: [nextMonday] },
  ];

  test("includes the week entries and the meals of every day in the week, first and last day included", () => {
    expect(getWeekMeals(week, plans)).toEqual([weekEntry, monday, sunday]);
  });

  test("gives a week without week entries the meals of its days", () => {
    const emptyWeek = { ...week, meals: [] };
    expect(getWeekMeals(emptyWeek, [emptyWeek, ...plans.slice(1)])).toEqual([monday, sunday]);
  });

  test("leaves out the entries of another week that overlaps it", () => {
    // planned before the household's first day of the week changed from Monday to Thursday
    const oldWeekEntry = createMeal(5, { date: "2026-08-20", endDate: "2026-08-26" });
    const oldWeek = { date: new Date(2026, 7, 20), endDate: new Date(2026, 7, 26), meals: [oldWeekEntry] };
    expect(getWeekMeals(week, [...plans, oldWeek])).toEqual([weekEntry, monday, sunday]);
  });
});
