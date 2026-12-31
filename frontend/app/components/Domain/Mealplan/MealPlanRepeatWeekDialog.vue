<template>
  <BaseDialog
    v-model="open"
    :title="$t('meal-plan.repeat-week-title')"
    :submit-text="$t('meal-plan.repeat-week-submit', eligible.length)"
    :submit-disabled="!canRepeat"
    :loading="loading || submitting"
    :icon="$globals.icons.repeat"
    can-submit
    keep-open
    disable-submit-on-enter
    @submit="submit"
  >
    <v-card-text>
      <div class="mb-4">
        {{ formatRange(startDate, endDate) }} · {{ $t('meal-plan.repeat-week-meal-count', meals.length) }}
      </div>
      <v-number-input
        v-model="interval"
        :min="1"
        :max="MAX_REPEAT_INTERVAL"
        :label="$t('meal-plan.repeat-interval')"
        :suffix="$t('meal-plan.weeks')"
        hide-details
      />
      <p v-if="preview.length" class="my-3 text-body-2">
        {{ $t('meal-plan.repeat-week-next', { weeks: preview.join(', ') }) }}
      </p>
      <MealPlanRepeatEndFields v-model:ends="ends" v-model:until="until" :min-date="minUntil" />
      <v-alert
        v-if="skipped"
        type="info"
        variant="tonal"
        class="mt-4"
        :text="$t('meal-plan.repeat-week-skipped', skipped)"
      />
      <v-alert v-if="failed" type="error" variant="tonal" class="mt-4" :text="$t('events.something-went-wrong')" />
    </v-card-text>
  </BaseDialog>
</template>

<script setup lang="ts">
import { addWeeks, format, isValid } from "date-fns";
import MealPlanRepeatEndFields from "./MealPlanRepeatEndFields.vue";
import { useUserApi } from "~/composables/api";
import type { useMealplans } from "~/composables/use-group-mealplan";
import { MAX_REPEAT_INTERVAL } from "~/composables/use-meal-plan-series";
import type { PlanEntryOut } from "~/lib/api/types/meal-plan";

const props = defineProps<{
  startDate: Date;
  endDate: Date;
  repeatWeek: ReturnType<typeof useMealplans>["actions"]["repeatWeek"];
}>();
const open = defineModel<boolean>({ required: true });
const api = useUserApi();
const { d } = useI18n();
const interval = ref<number | null>(4);
const ends = ref(false);
const until = ref("");
const meals = ref<PlanEntryOut[]>([]);
const loading = ref(true);
const submitting = ref(false);
const failed = ref(false);
const start = computed(() => format(props.startDate, "yyyy-MM-dd"));
const eligible = computed(() => meals.value.filter(meal => !meal.seriesId));
const skipped = computed(() => meals.value.length - eligible.value.length);
const minUntil = computed(() => eligible.value.reduce((latest, meal) => meal.date > latest ? meal.date : latest, start.value));
const validInterval = computed(() => interval.value !== null && Number.isInteger(interval.value)
  && interval.value >= 1 && interval.value <= MAX_REPEAT_INTERVAL);
const canRepeat = computed(() => !loading.value && !submitting.value && eligible.value.length > 0
  && validInterval.value && (!ends.value || until.value >= minUntil.value));

function formatRange(first: Date, last: Date) {
  return `${d(first, "short")} - ${d(last, "short")}`;
}

const preview = computed(() => {
  const weeks = interval.value;
  if (!validInterval.value || weeks === null) return [];
  return [1, 2, 3].flatMap((i) => {
    const first = addWeeks(props.startDate, i * weeks);
    const last = addWeeks(props.endDate, i * weeks);
    if (!isValid(last) || last.getFullYear() > 9999 || (ends.value && until.value && format(first, "yyyy-MM-dd") > until.value)) {
      return [];
    }
    return [formatRange(first, last)];
  });
});

onMounted(async () => {
  const { data } = await api.mealplans.getAll(1, -1, {
    start_date: start.value,
    end_date: format(props.endDate, "yyyy-MM-dd"),
    include_week_entries: true,
  });
  meals.value = data?.items.filter(meal => meal.date >= start.value) ?? [];
  failed.value = !data;
  loading.value = false;
});

async function submit() {
  if (!canRepeat.value || interval.value === null) return;
  submitting.value = true;
  failed.value = false;
  try {
    const { data } = await props.repeatWeek({
      startDate: start.value,
      intervalWeeks: interval.value,
      until: ends.value ? until.value : null,
    });
    if (data) open.value = false;
    else failed.value = true;
  }
  finally {
    submitting.value = false;
  }
}
</script>
