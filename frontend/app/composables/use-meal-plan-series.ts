import { parseISO } from "date-fns";
import { useUserApi } from "~/composables/api";
import { alert } from "~/composables/use-toast";
import type { PlanEntryOut, PlanSeriesCreate, PlanSeriesScope } from "~/lib/api/types/meal-plan";

export const MEAL_PLAN_SERIES_KEY = "meal-plan-series";
export const MAX_REPEAT_INTERVAL = 2_147_483_647;

export function sameRepeatRule(a: PlanSeriesCreate | null | undefined, b: PlanSeriesCreate | null | undefined) {
  return a?.frequency === b?.frequency && a?.interval === b?.interval && (a?.until ?? null) === (b?.until ?? null);
}

export function isPastMeal(entry: Pick<PlanEntryOut, "date" | "endDate">, today: string) {
  return (entry.endDate ?? entry.date) < today;
}

export function shouldPromptForSeriesScope(
  entry: Pick<PlanEntryOut, "date" | "endDate" | "seriesId"> | null,
  today: string,
  repeatChanged = false,
) {
  return !!entry?.seriesId && !isPastMeal(entry, today) && !repeatChanged;
}

export function useMealPlanServerDate() {
  const api = useUserApi();
  const { t } = useI18n();
  return async () => {
    const { data } = await api.mealplans.getServerDate();
    if (!data) alert.error(t("meal-plan.server-date-unavailable"));
    return data;
  };
}

export function useDeleteMealPlanEntry(remove: (id: number, scope: PlanSeriesScope) => Promise<void>) {
  const getServerDate = useMealPlanServerDate();
  const pending = ref<number | null>(null);
  const deleteScopeOpen = computed({
    get: () => pending.value !== null,
    set: (open) => {
      if (!open) pending.value = null;
    },
  });

  async function deleteMeal(entry: Pick<PlanEntryOut, "date" | "endDate" | "id" | "seriesId">) {
    if (!entry.seriesId) {
      await remove(entry.id, "this");
      return;
    }
    const today = await getServerDate();
    if (!today) return;
    if (shouldPromptForSeriesScope(entry, today)) {
      pending.value = entry.id;
    }
    else {
      void remove(entry.id, "this");
    }
  }

  function confirmDelete(scope: PlanSeriesScope) {
    if (pending.value !== null) void remove(pending.value, scope);
    pending.value = null;
  }

  return { deleteScopeOpen, deleteMeal, confirmDelete };
}

export function useMealPlanSeries() {
  const api = useUserApi();
  return useAsyncData(MEAL_PLAN_SERIES_KEY, async () => {
    const { data } = await api.mealplans.getSeries();
    if (!data) throw new Error("Could not load meal series.");
    return data;
  }, { default: () => [] });
}

type Translate = (key: string, values: Record<string, string | number>) => string;

export function formatSeriesRule(
  series: PlanSeriesCreate,
  t: Translate,
  schedule?: { date: string; locale: string; isWeekEntry?: boolean },
): string {
  const count = series.interval;
  if (series.frequency === "daily") {
    return t("meal-plan.repeat-every-days", { count });
  }
  if (!schedule) {
    return t("meal-plan.repeat-every-weeks", { count });
  }
  const weekday = new Intl.DateTimeFormat(schedule.locale, { weekday: "long" }).format(parseISO(schedule.date));
  const key = schedule.isWeekEntry ? "meal-plan.repeat-week-starts-on" : "meal-plan.repeat-on-weekday";
  return t(key, { count, weekday });
}
