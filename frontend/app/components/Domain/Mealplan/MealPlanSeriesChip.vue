<template>
  <v-chip
    size="small"
    color="secondary"
    label
    :prepend-icon="$globals.icons.repeat"
  >
    {{ formatSeriesRule(series, t) }}
  </v-chip>
</template>

<script setup lang="ts">
import { formatSeriesRule } from "~/composables/use-meal-plan-series";
import type { PlanSeriesSummary } from "~/lib/api/types/meal-plan";

defineProps<{ series: PlanSeriesSummary }>();
const { t } = useI18n();
</script>
