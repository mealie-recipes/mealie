<template>
  <div class="month-grid" role="grid">
    <div
      v-for="(name, i) in weekdayNames"
      :key="'h' + i"
      class="month-weekday text-caption text-medium-emphasis"
      role="columnheader"
    >
      {{ name }}
    </div>
    <div
      v-for="day in mealsByDate"
      :key="day.date.toISOString()"
      class="month-cell"
      :class="{ 'other-month': !isSameMonth(day.date, month), 'is-today': isToday(day.date) }"
      role="gridcell"
    >
      <button
        type="button"
        class="month-day-number"
        :title="$t('meal-plan.open-week')"
        @click="emit('open-week', day.date)"
      >
        {{ day.date.getDate() }}
      </button>
      <div
        v-for="meal in sortMeals(day.meals)"
        :key="meal.id"
        class="month-meal"
      >
        <NuxtLink
          v-if="meal.recipe"
          :to="recipeRoute(meal)"
          class="month-meal-link"
          :title="mealTitle(meal)"
        >
          {{ meal.recipe.name }}
        </NuxtLink>
        <span v-else class="month-meal-note" :title="mealTitle(meal)">{{ meal.title || meal.text }}</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { addDays, isSameMonth, isToday } from "date-fns";
import type { MealsByDate } from "~/composables/use-group-mealplan";
import { usePlanTypeOptions } from "~/composables/use-group-mealplan";
import type { PlanEntryOut } from "~/lib/api/types/meal-plan";

const props = defineProps<{
  /** Every day shown, whole weeks from the week the month starts in to the week it ends in */
  mealsByDate: MealsByDate[];
  /** Any day in the month being shown */
  month: Date;
}>();

const emit = defineEmits<{
  "open-week": [date: Date];
}>();

const i18n = useI18n();
const auth = useMealieAuth();
const route = useRoute();
const groupSlug = computed(() => route.params.groupSlug || auth.user.value?.groupSlug || "");
const planTypeOptions = usePlanTypeOptions();
const typeOrder = planTypeOptions.map(({ value }) => value);

// the grid starts on the household's first day of the week, so the headers follow the first row
const weekdayNames = computed(() => {
  const first = props.mealsByDate[0]?.date ?? new Date();
  return Array.from({ length: 7 }, (_, i) => i18n.d(addDays(first, i), { weekday: "short" }));
});

function sortMeals(meals: PlanEntryOut[]) {
  return [...meals].sort((a, b) => typeOrder.indexOf(a.entryType) - typeOrder.indexOf(b.entryType));
}

function mealTitle(meal: PlanEntryOut) {
  const type = planTypeOptions.find(({ value }) => value === meal.entryType)?.text ?? "";
  const name = meal.recipe ? meal.recipe.name : (meal.title || meal.text || "");
  return `${type}: ${name}`;
}

function recipeRoute(meal: PlanEntryOut) {
  const path = `/g/${groupSlug.value}/r/${meal.recipe!.slug}`;
  const scale = meal.recipeScale ?? 1;
  return scale === 1 ? path : `${path}?scale=${scale}`;
}
</script>

<style scoped>
.month-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  border-top: thin solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-left: thin solid rgba(var(--v-border-color), var(--v-border-opacity));
}

.month-weekday,
.month-cell {
  border-right: thin solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-bottom: thin solid rgba(var(--v-border-color), var(--v-border-opacity));
  min-width: 0;
}

.month-weekday {
  padding: 4px 6px;
  text-align: center;
}

.month-cell {
  min-height: 110px;
  padding: 4px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.month-cell.other-month {
  background-color: rgba(var(--v-theme-on-surface), 0.04);
}

.month-cell.other-month .month-day-number {
  opacity: 0.5;
}

.month-day-number {
  align-self: flex-start;
  min-width: 1.75em;
  height: 1.75em;
  padding: 0 4px;
  border: none;
  background: transparent;
  color: inherit;
  border-radius: 999px;
  font-size: 0.85rem;
  font-weight: 500;
  cursor: pointer;
}

.month-day-number:hover {
  background-color: rgba(var(--v-theme-primary), 0.12);
}

.month-cell.is-today .month-day-number {
  background-color: rgb(var(--v-theme-primary));
  color: rgb(var(--v-theme-on-primary));
}

.month-meal {
  font-size: 0.8rem;
  line-height: 1.25;
  padding: 2px 4px;
  border-radius: 4px;
  background-color: rgba(var(--v-theme-primary), 0.1);
  overflow: hidden;
  text-overflow: ellipsis;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow-wrap: anywhere;
}

.month-meal-link {
  color: inherit;
  text-decoration: none;
}

.month-meal-link:hover {
  text-decoration: underline;
}

.month-meal-note {
  font-style: italic;
}

/* on a phone the seven columns are narrow, so the cells get shorter and the text smaller */
@media (max-width: 600px) {
  .month-cell {
    min-height: 72px;
    padding: 2px;
  }

  .month-meal {
    font-size: 0.68rem;
    padding: 1px 2px;
  }
}
</style>
