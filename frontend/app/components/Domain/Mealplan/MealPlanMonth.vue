<template>
  <div>
    <div class="month-grid" :class="{ compact }" role="grid">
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
        :class="{
          'other-month': !isSameMonth(day.date, month),
          'is-today': isToday(day.date),
          'is-selected': compact && selectedDay && isSameDay(day.date, selectedDay.date),
        }"
        role="gridcell"
      >
        <!-- on a narrow screen the whole cell selects the day, and its meals show as dots -->
        <button
          v-if="compact"
          type="button"
          class="month-cell-select"
          :aria-label="dayLabel(day)"
          :aria-pressed="!!selectedDay && isSameDay(day.date, selectedDay.date)"
          @click="selectedDate = day.date"
        >
          <span class="month-day-number">{{ day.date.getDate() }}</span>
          <span class="month-dots">
            <span v-for="meal in day.meals.slice(0, MAX_DOTS)" :key="meal.id" class="month-dot" />
            <span v-if="day.meals.length > MAX_DOTS" class="month-dots-more">+</span>
          </span>
        </button>
        <template v-else>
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
        </template>
      </div>
    </div>

    <section v-if="compact && selectedDay" class="month-day-detail mt-3" aria-live="polite">
      <div class="d-flex align-center">
        <h3 class="text-subtitle-1 font-weight-medium">
          {{ $d(selectedDay.date, { weekday: "long", month: "long", day: "numeric" }) }}
        </h3>
        <v-btn
          class="ms-auto"
          variant="text"
          size="small"
          color="primary"
          @click="emit('open-week', selectedDay.date)"
        >
          {{ $t("meal-plan.open-week") }}
        </v-btn>
      </div>
      <div
        v-for="meal in sortMeals(selectedDay.meals)"
        :key="meal.id"
        class="month-detail-meal"
      >
        <div class="text-caption text-medium-emphasis">
          {{ typeText(meal) }}
        </div>
        <NuxtLink
          v-if="meal.recipe"
          :to="recipeRoute(meal)"
          class="month-meal-link"
        >
          {{ meal.recipe.name }}
        </NuxtLink>
        <span v-else class="month-meal-note">{{ meal.title || meal.text }}</span>
      </div>
      <p v-if="!selectedDay.meals.length" class="text-body-2 text-medium-emphasis">
        {{ $t("meal-plan.no-meals-planned") }}
      </p>
    </section>
  </div>
</template>

<script setup lang="ts">
import { useMediaQuery } from "@vueuse/core";
import { addDays, isSameDay, isSameMonth, isToday, startOfMonth } from "date-fns";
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

/** A compact cell shows one dot for each meal, up to this number */
const MAX_DOTS = 3;

const i18n = useI18n();
const auth = useMealieAuth();
const route = useRoute();
const groupSlug = computed(() => route.params.groupSlug || auth.user.value?.groupSlug || "");
const planTypeOptions = usePlanTypeOptions();
const typeOrder = planTypeOptions.map(({ value }) => value);

// seven columns of meal names don't fit on a phone
const compact = useMediaQuery("(max-width: 600px)");

// the grid starts on the household's first day of the week, so the headers follow the first row
const weekdayNames = computed(() => {
  const first = props.mealsByDate[0]?.date ?? new Date();
  return Array.from({ length: 7 }, (_, i) => i18n.d(addDays(first, i), { weekday: compact.value ? "narrow" : "short" }));
});

const selectedDate = ref<Date | null>(null);
watch(() => props.month, () => {
  selectedDate.value = null;
});

/** The day shown below the compact grid: the selected day, else today in this month, else the first of the month */
const selectedDay = computed(() => {
  const fallback = isSameMonth(new Date(), props.month) ? new Date() : startOfMonth(props.month);
  const date = selectedDate.value ?? fallback;
  return props.mealsByDate.find(day => isSameDay(day.date, date));
});

function sortMeals(meals: PlanEntryOut[]) {
  return [...meals].sort((a, b) => typeOrder.indexOf(a.entryType) - typeOrder.indexOf(b.entryType));
}

function typeText(meal: PlanEntryOut) {
  return planTypeOptions.find(({ value }) => value === meal.entryType)?.text ?? "";
}

function mealTitle(meal: PlanEntryOut) {
  const name = meal.recipe ? meal.recipe.name : (meal.title || meal.text || "");
  return `${typeText(meal)}: ${name}`;
}

function dayLabel(day: MealsByDate) {
  return `${i18n.d(day.date, { weekday: "long", month: "long", day: "numeric" })}, ${day.meals.length}`;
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
  line-height: 1.75em;
  text-align: center;
  cursor: pointer;
}

button.month-day-number:hover {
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

/* compact grid for narrow screens */
.month-grid.compact .month-weekday {
  padding: 2px 0;
}

.month-grid.compact .month-cell {
  min-height: 0;
  padding: 0;
}

.month-cell-select {
  width: 100%;
  min-height: 52px;
  padding: 4px 0;
  border: none;
  background: transparent;
  color: inherit;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  cursor: pointer;
}

.month-cell-select .month-day-number {
  align-self: center;
  cursor: inherit;
}

.month-cell.is-selected {
  box-shadow: inset 0 0 0 2px rgb(var(--v-theme-primary));
}

.month-dots {
  display: flex;
  align-items: center;
  gap: 3px;
  min-height: 6px;
}

.month-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background-color: rgb(var(--v-theme-primary));
}

.month-dots-more {
  font-size: 0.65rem;
  line-height: 6px;
  font-weight: 700;
  color: rgb(var(--v-theme-primary));
}

.month-detail-meal {
  padding: 6px 0;
  border-bottom: thin solid rgba(var(--v-border-color), var(--v-border-opacity));
}
</style>
