import { format } from "date-fns";
import type { SortableEvent } from "sortablejs";
import type { MealsByDate, useMealplans } from "~/composables/use-group-mealplan";
import type { PlanEntryOut, PlanEntryReorderUpdate } from "~/lib/api/types/meal-plan";

/** A week and the day it starts on share a date, so weeks get their own keys. */
export function planKey(plan: MealsByDate) {
  return `${plan.endDate ? "week-" : ""}${plan.date.toString()}`;
}

function toDay(plan: MealsByDate, entryIds: number[]): PlanEntryReorderUpdate {
  return {
    date: format(plan.date, "yyyy-MM-dd"),
    endDate: plan.endDate ? format(plan.endDate, "yyyy-MM-dd") : null,
    entryIds,
  };
}

/**
 * The days (and weeks) that the moved meal left and joined, with the order of their meals after the move.
 * `lists` holds the meals of each plan after the move, by `planKey`.
 */
export function getReorderedDays(
  plans: MealsByDate[],
  lists: Record<string, PlanEntryOut[]>,
  fromIndex: number,
  toIndex: number,
): PlanEntryReorderUpdate[] {
  const from = plans[fromIndex];
  const to = plans[toIndex];
  if (!from || !to) return [];
  const affected = fromIndex === toIndex ? [to] : [from, to];
  return affected.map(plan => toDay(plan, (lists[planKey(plan)] ?? []).map(meal => meal.id)));
}

/**
 * Drag-and-drop state for the planner. Each plan (a day or a week) has one list of meals, which
 * `VueDraggable` changes in place; `onEnd` saves the new day and order of the moved meal.
 * Each dragged element needs a `data-meal-id`, and each list a `data-index` (its position in `plans`).
 */
export function useMealPlanDrag(
  plans: () => MealsByDate[],
  actions: ReturnType<typeof useMealplans>["actions"],
) {
  const lists = reactive<Record<string, PlanEntryOut[]>>({});
  const dragging = ref(false);

  watch(
    plans,
    (current) => {
      for (const plan of current) {
        lists[planKey(plan)] = plan.meals ? [...plan.meals] : [];
      }
      for (const key of Object.keys(lists)) {
        if (!current.some(plan => planKey(plan) === key)) {
          lists[key] = [];
        }
      }
    },
    { immediate: true, deep: true },
  );

  function onStart() {
    dragging.value = true;
  }

  async function onEnd(evt: SortableEvent) {
    dragging.value = false;
    const fromIndex = parseInt(evt.from.dataset.index ?? "");
    const toIndex = parseInt(evt.to.dataset.index ?? "");
    const mealId = parseInt(evt.item.dataset.mealId ?? "");
    if ([fromIndex, toIndex, mealId].some(Number.isNaN)) return;
    if (fromIndex === toIndex && evt.oldIndex === evt.newIndex) return;

    const target = plans()[toIndex];
    const moved = target && lists[planKey(target)]?.find(meal => meal.id === mealId);
    if (!target || !moved) return;

    // Keep the local entry on its new day until the saved plan comes back
    moved.date = format(target.date, "yyyy-MM-dd");
    moved.endDate = target.endDate ? format(target.endDate, "yyyy-MM-dd") : null;

    await actions.reorder(getReorderedDays(plans(), lists, fromIndex, toIndex));
  }

  return { lists, dragging, onStart, onEnd };
}
