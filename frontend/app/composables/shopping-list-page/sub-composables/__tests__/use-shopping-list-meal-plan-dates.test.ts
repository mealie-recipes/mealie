import { beforeEach, describe, expect, test, vi } from "vitest";
import { flushPromises } from "@vue/test-utils";
import type { PlanEntryOut } from "~/lib/api/types/meal-plan";
import { useShoppingListMealPlanDates } from "../use-shopping-list-meal-plan-dates";

const getAll = vi.fn();
vi.mock("~/composables/api", () => ({
  useUserApi: () => ({ mealplans: { getAll } }),
}));

const locale = ref("fr-FR");
vi.mock("vue-i18n", async importOriginal => ({
  ...await importOriginal<typeof import("vue-i18n")>(),
  useI18n: () => ({ locale }),
}));

function entry(recipeId: string | null, date: string, endDate: string | null = null): PlanEntryOut {
  return { recipeId, date, endDate } as PlanEntryOut;
}

function mockEntries(entries: PlanEntryOut[]) {
  getAll.mockResolvedValue({ data: { items: entries } });
}

describe("use-shopping-list-meal-plan-dates", () => {
  beforeEach(() => {
    getAll.mockReset();
    locale.value = "fr-FR";
  });

  test("queries the meal plan from today for the recipes on the list", async () => {
    mockEntries([]);
    useShoppingListMealPlanDates(ref(["recipe-1", "recipe-2"]));
    await flushPromises();

    expect(getAll).toHaveBeenCalledWith(1, -1, expect.objectContaining({
      start_date: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
      include_week_entries: true,
      queryFilter: "recipe_id IN [\"recipe-1\", \"recipe-2\"]",
    }));
  });

  test("does not query when the list has no recipes", async () => {
    const { mealPlanDates } = useShoppingListMealPlanDates(ref([]));
    await flushPromises();

    expect(getAll).not.toHaveBeenCalled();
    expect(mealPlanDates.value.size).toBe(0);
  });

  test("groups the dates of a recipe planned more than once", async () => {
    mockEntries([
      entry("recipe-1", "2026-12-16"),
      entry("recipe-2", "2026-12-18"),
      entry("recipe-1", "2026-12-23"),
      entry("recipe-1", "2026-12-23"),
      entry(null, "2026-12-20"),
    ]);
    const { mealPlanDates } = useShoppingListMealPlanDates(ref(["recipe-1", "recipe-2"]));
    await flushPromises();

    expect(mealPlanDates.value.get("recipe-1")).toBe("16/12, 23/12");
    expect(mealPlanDates.value.get("recipe-2")).toBe("18/12");
    expect(mealPlanDates.value.size).toBe(2);
  });

  test("shows a week entry as a date range", async () => {
    mockEntries([entry("recipe-1", "2026-12-14", "2026-12-20")]);
    const { mealPlanDates } = useShoppingListMealPlanDates(ref(["recipe-1"]));
    await flushPromises();

    expect(mealPlanDates.value.get("recipe-1")).toBe("14/12 – 20/12");
  });

  test("follows the date order of the UI language", async () => {
    mockEntries([entry("recipe-1", "2026-12-16")]);
    const { mealPlanDates } = useShoppingListMealPlanDates(ref(["recipe-1"]));
    await flushPromises();

    expect(mealPlanDates.value.get("recipe-1")).toBe("16/12");
    locale.value = "en-US";
    expect(mealPlanDates.value.get("recipe-1")).toBe("12/16");
  });

  test("queries again only when the set of recipes changes", async () => {
    mockEntries([]);
    const recipeIds = ref(["recipe-1", "recipe-2"]);
    useShoppingListMealPlanDates(recipeIds);
    await flushPromises();

    recipeIds.value = ["recipe-2", "recipe-1"];
    await flushPromises();
    expect(getAll).toHaveBeenCalledTimes(1);

    recipeIds.value = ["recipe-1", "recipe-2", "recipe-3"];
    await flushPromises();
    expect(getAll).toHaveBeenCalledTimes(2);
  });

  test("keeps the last known dates when the request fails", async () => {
    mockEntries([entry("recipe-1", "2026-12-16")]);
    const recipeIds = ref(["recipe-1"]);
    const { mealPlanDates } = useShoppingListMealPlanDates(recipeIds);
    await flushPromises();

    getAll.mockResolvedValue({ data: null });
    recipeIds.value = ["recipe-1", "recipe-2"];
    await flushPromises();

    expect(mealPlanDates.value.get("recipe-1")).toBe("16/12");
  });
});
