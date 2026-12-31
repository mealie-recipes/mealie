import { format, parseISO } from "date-fns";
import { useUserApi } from "~/composables/api";
import type { PlanEntryOut } from "~/lib/api/types/meal-plan";

/**
 * Looks up the upcoming meal plan dates of the recipes on a shopping list.
 *
 * The meal plan is queried by recipe id, so the dates show for every recipe on the list,
 * whatever page the user added the recipe from. The result is fetched once for all recipes
 * and kept in memory, so the recipe references of an item show their dates instantly.
 * The query runs again only when the set of recipes on the list changes.
 */
export function useShoppingListMealPlanDates(recipeIds: Ref<string[]>) {
  const api = useUserApi();
  const i18n = useI18n();

  const entries = ref<PlanEntryOut[]>([]);

  async function fetchMealPlanEntries(ids: string[]) {
    if (!ids.length) {
      entries.value = [];
      return;
    }

    // only today and later: a meal in the past does not help when shopping
    const { data } = await api.mealplans.getAll(1, -1, {
      start_date: format(new Date(), "yyyy-MM-dd"),
      include_week_entries: true,
      queryFilter: `recipe_id IN [${ids.map(id => `"${id}"`).join(", ")}]`,
    });

    // on error (e.g. offline) keep the last known dates
    if (data?.items) {
      entries.value = data.items;
    }
  }

  // a sorted key, so the periodic list refresh and a new item order do not query again
  watch(
    () => [...recipeIds.value].sort().join(","),
    () => fetchMealPlanEntries(recipeIds.value),
    { immediate: true },
  );

  // day and month only, in the order of the UI language (e.g. "16/12" in French, "12/16" in US English)
  const dateFormatter = computed(() => new Intl.DateTimeFormat(i18n.locale.value, { day: "2-digit", month: "2-digit" }));

  function formatEntry(entry: PlanEntryOut) {
    const start = dateFormatter.value.format(parseISO(entry.date));
    return entry.endDate ? `${start} – ${dateFormatter.value.format(parseISO(entry.endDate))}` : start;
  }

  /** Formatted dates by recipe id, e.g. "16/12, 23/12". A recipe that is not on the meal plan has no entry. */
  const mealPlanDates = computed(() => {
    const datesByRecipe = new Map<string, string[]>();
    for (const entry of entries.value) {
      if (!entry.recipeId) continue;

      const label = formatEntry(entry);
      const dates = datesByRecipe.get(entry.recipeId) ?? [];
      // two meals of the same recipe on one day show the date once
      if (!dates.includes(label)) {
        dates.push(label);
      }
      datesByRecipe.set(entry.recipeId, dates);
    }

    return new Map(Array.from(datesByRecipe, ([recipeId, dates]) => [recipeId, dates.join(", ")]));
  });

  return { mealPlanDates };
}
