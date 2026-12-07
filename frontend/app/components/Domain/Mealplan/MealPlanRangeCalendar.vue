<template>
  <div class="range-calendar pa-3">
    <div class="d-flex align-center ga-1 mb-2">
      <span class="text-subtitle-1 font-weight-medium ps-1">{{ monthTitle }}</span>
      <v-spacer />
      <v-btn size="small" variant="text" @click="month = startOfMonth(new Date())">
        {{ $t("meal-plan.today") }}
      </v-btn>
      <v-btn
        :icon="$globals.icons.chevronLeft"
        :aria-label="$t('meal-plan.previous-month')"
        variant="text"
        density="comfortable"
        @click="month = addMonths(month, -1)"
      />
      <v-btn
        :icon="$globals.icons.chevronRight"
        :aria-label="$t('meal-plan.next-month')"
        variant="text"
        density="comfortable"
        @click="month = addMonths(month, 1)"
      />
    </div>

    <div
      ref="grid"
      class="range-grid"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
      @pointercancel="drag = null"
      @lostpointercapture="drag = null"
    >
      <div class="weekday" aria-hidden="true" />
      <div v-for="(name, i) in weekdayNames" :key="i" class="weekday text-caption" aria-hidden="true">
        {{ name }}
      </div>

      <template v-for="week in weeks" :key="week.start.getTime()">
        <button
          type="button"
          class="week-number text-caption"
          :class="{ 'week-number--selected': isWeekSelected(week) }"
          :aria-label="$t('meal-plan.select-week', { week: week.number })"
          :data-date="key(week.start)"
          :data-week="key(week.start)"
          data-kind="week"
          @click="onClick($event, 'week', week.start)"
        >
          {{ week.number }}
        </button>
        <button
          v-for="(day, i) in week.days"
          :key="i"
          type="button"
          class="day text-body-small"
          :class="dayClasses(day, i)"
          :aria-label="$d(day, 'medium')"
          :aria-pressed="isInRange(day, shownRange)"
          :aria-current="isToday(day) ? 'date' : undefined"
          :data-date="key(day)"
          :data-week="key(week.start)"
          data-kind="day"
          @click="onClick($event, 'day', day)"
        >
          <span class="day-number">{{ day.getDate() }}</span>
          <span v-if="hasMeals(day)" class="meal-dot" aria-hidden="true" />
        </button>
      </template>
    </div>

    <p class="text-caption text-medium-emphasis mt-2 mb-0 px-1">
      {{ $t("meal-plan.range-calendar-hint") }}
    </p>
  </div>
</template>

<script setup lang="ts">
import {
  addDays,
  addMonths,
  format,
  isSameDay,
  isSameMonth,
  isToday,
  parseISO,
  startOfMonth,
} from "date-fns";
import type { DateRange } from "~/composables/use-group-mealplan";
import {
  type CalendarWeek,
  type PlannerMode,
  type PlannerSelection,
  getMonthWeeks,
  isInRange,
  orderedRange,
  selectDay,
  selectDays,
  selectWeeks,
} from "~/composables/use-mealplan-range-calendar";

const props = defineProps<{
  range: DateRange;
  mode: PlannerMode;
  firstDayOfWeek: number;
}>();

const emit = defineEmits<{
  select: [selection: PlannerSelection];
}>();

const i18n = useI18n();

const month = ref(startOfMonth(props.range.start));
watch(() => props.range.start, (start) => {
  month.value = startOfMonth(start);
});

const weeks = computed(() => getMonthWeeks(month.value, props.firstDayOfWeek));

const monthTitle = computed(() =>
  new Intl.DateTimeFormat(i18n.locale.value, { month: "long", year: "numeric" }).format(month.value),
);

const weekdayNames = computed(() => {
  const formatter = new Intl.DateTimeFormat(i18n.locale.value, { weekday: "narrow" });
  return weeks.value[0]?.days.map(day => formatter.format(day)) ?? [];
});

const mealRange = computed(() => ({
  start: weeks.value[0]!.start,
  end: addDays(weeks.value.at(-1)!.start, 6),
}));
const { mealplans } = useMealplans(mealRange);
const daysWithMeals = computed(() => new Set(
  (mealplans.value ?? []).filter(meal => !meal.endDate).map(meal => meal.date),
));

function key(date: Date) {
  return format(date, "yyyy-MM-dd");
}

function hasMeals(day: Date) {
  return daysWithMeals.value.has(key(day));
}

// ======================================================================
// Selection

type Kind = "day" | "week";
const grid = ref<HTMLElement | null>(null);
const drag = ref<{ kind: Kind; anchor: Date; current: Date; pointerId: number } | null>(null);

function selectionFor(kind: Kind, from: Date, to: Date, extend: boolean): PlannerSelection {
  if (kind === "week") {
    return selectWeeks(extend ? props.range.start : from, to, props.mode, props.firstDayOfWeek);
  }
  if (extend) {
    return selectDays(props.range.start, to, props.mode, props.firstDayOfWeek);
  }
  return isSameDay(from, to)
    ? selectDay(to, props.range, props.mode, props.firstDayOfWeek)
    : selectDays(from, to, props.mode, props.firstDayOfWeek);
}

const shownRange = computed<DateRange>(() => {
  const active = drag.value;
  if (!active) return props.range;
  if (active.kind === "week") return selectionFor("week", active.anchor, active.current, false).range;
  return orderedRange(active.anchor, active.current);
});

function targetOf(event: PointerEvent, kind: Kind): Date | null {
  // Touch pointers stay captured by the element where they started, so find the element under the pointer
  const element = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>("[data-date]");
  if (!element || !grid.value?.contains(element)) return null;
  const value = kind === "week" ? element.dataset.week : element.dataset.date;
  return value ? parseISO(value) : null;
}

function onPointerDown(event: PointerEvent) {
  if (event.button !== 0) return;
  const element = (event.target as HTMLElement).closest<HTMLElement>("[data-date]");
  const kind = element?.dataset.kind as Kind | undefined;
  if (!element || !kind) return;
  const anchor = parseISO(element.dataset.date!);
  drag.value = { kind, anchor, current: anchor, pointerId: event.pointerId };
  // Keep the pointer events after the pointer leaves the grid, so a release outside still ends the drag
  grid.value?.setPointerCapture(event.pointerId);
}

function onPointerMove(event: PointerEvent) {
  const active = drag.value;
  if (!active || active.pointerId !== event.pointerId) return;
  const target = targetOf(event, active.kind);
  if (target && !isSameDay(target, active.current)) {
    active.current = target;
  }
}

function onPointerUp(event: PointerEvent) {
  const active = drag.value;
  if (!active || active.pointerId !== event.pointerId) return;
  drag.value = null;
  emit("select", selectionFor(active.kind, active.anchor, active.current, event.shiftKey));
}

/** Keyboard activation (a click with no pointer presses); pointer selections are handled on pointerup. */
function onClick(event: MouseEvent, kind: Kind, date: Date) {
  if (event.detail !== 0) return;
  emit("select", selectionFor(kind, date, date, event.shiftKey));
}

// ======================================================================
// Styles

function isWeekSelected(week: CalendarWeek) {
  return week.days.every(day => isInRange(day, shownRange.value));
}

function dayClasses(day: Date, column: number) {
  const selected = isInRange(day, shownRange.value);
  return {
    "day--outside": !isSameMonth(day, month.value),
    "day--today": isToday(day),
    "day--selected": selected,
    "day--start": selected && (column === 0 || isSameDay(day, shownRange.value.start)),
    "day--end": selected && (column === 6 || isSameDay(day, shownRange.value.end)),
  };
}
</script>

<style scoped>
.range-calendar {
  width: 320px;
  max-width: 100%;
}

.range-grid {
  display: grid;
  grid-template-columns: 2.25rem repeat(7, 1fr);
  row-gap: 2px;
  /* a drag across the days selects them instead of scrolling the page */
  touch-action: none;
  user-select: none;
}

.weekday {
  text-align: center;
  padding-block: 0.25rem;
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity));
}

.week-number,
.day {
  height: 2.5rem;
  border: 0;
  background: none;
  color: inherit;
  cursor: pointer;
  font: inherit;
}

.week-number {
  border-radius: 999px;
  margin-inline-end: 0.25rem;
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity));
  background-color: rgba(var(--v-theme-on-surface), 0.05);
}

.week-number:hover,
.week-number--selected {
  background-color: rgba(var(--v-theme-primary), 0.2);
  color: rgb(var(--v-theme-on-surface));
}

.day {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
}

.day:hover:not(.day--selected) .day-number {
  background-color: rgba(var(--v-theme-on-surface), 0.08);
}

.day-number {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 2rem;
  height: 2rem;
  border-radius: 999px;
}

.day--outside {
  color: rgba(var(--v-theme-on-surface), var(--v-disabled-opacity));
}

.day--selected {
  background-color: rgba(var(--v-theme-primary), 0.2);
}

.day--start {
  border-start-start-radius: 999px;
  border-end-start-radius: 999px;
}

.day--end {
  border-start-end-radius: 999px;
  border-end-end-radius: 999px;
}

.day--today .day-number {
  background-color: rgb(var(--v-theme-primary));
  color: rgb(var(--v-theme-on-primary));
  font-weight: 600;
}

.meal-dot {
  position: absolute;
  bottom: 2px;
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background-color: rgb(var(--v-theme-primary));
}

.week-number:focus-visible,
.day:focus-visible {
  outline: 2px solid rgb(var(--v-theme-primary));
  outline-offset: -2px;
}
</style>
