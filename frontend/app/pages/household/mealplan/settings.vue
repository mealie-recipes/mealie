<template>
  <v-container class="lg-container">
    <BasePageTitle divider>
      <template #header>
        <v-img
          width="100%"
          max-height="100"
          max-width="100"
          src="/svgs/manage-cookbooks.svg"
        />
      </template>
      <template #title>
        {{ $t('meal-plan.meal-plan-rules') }}
      </template>
      {{ $t('meal-plan.meal-plan-rules-description') }}
    </BasePageTitle>

    <v-card>
      <v-card-title class="headline">
        {{ $t('meal-plan.new-rule') }}
      </v-card-title>
      <v-divider class="mx-2" />
      <v-card-text>
        {{ $t('meal-plan.new-rule-description') }}

        <GroupMealPlanRuleForm
          :key="createDataFormKey"
          v-model:day="createData.day"
          v-model:entry-type="createData.entryType"
          v-model:query-filter-string="createData.queryFilterString"
          class="mt-2"
        />
      </v-card-text>
      <v-card-actions class="justify-end">
        <BaseButton
          create
          :disabled="!createData.queryFilterString"
          @click="createRule"
        />
      </v-card-actions>
    </v-card>

    <section>
      <BaseCardSectionTitle
        class="mt-10"
        :title="$t('meal-plan.recipe-rules')"
      />
      <div>
        <div
          v-for="(rule, idx) in allRules"
          :key="rule.id"
        >
          <v-card class="my-2 left-border">
            <v-card-title class="headline pb-1">
              {{ rule.day === "unset" ? $t('meal-plan.applies-to-all-days') : $t('meal-plan.applies-on-days', [rule.day]) }}
              {{ rule.entryType === "unset" ? $t('meal-plan.for-all-meal-types') : $t('meal-plan.for-type-meal-types', [rule.entryType]) }}
              <span class="ml-auto">
                <BaseButtonGroup
                  :buttons="[
                    {
                      icon: $globals.icons.edit,
                      text: $t('general.edit'),
                      event: 'edit',
                    },
                    {
                      icon: $globals.icons.delete,
                      text: $t('general.delete'),
                      event: 'delete',
                    },
                  ]"
                  @delete="deleteRule(rule.id)"
                  @edit="toggleEditState(rule.id)"
                />
              </span>
            </v-card-title>
            <v-card-text>
              <GroupMealPlanRuleForm
                v-if="!editState[rule.id]"
                :query-filter="rule.queryFilter"
                readonly
              />
              <template v-else>
                <GroupMealPlanRuleForm
                  v-model:day="allRules[idx].day"
                  v-model:entry-type="allRules[idx].entryType"
                  v-model:query-filter-string="allRules[idx].queryFilterString"
                  :query-filter="allRules[idx].queryFilter"
                />
                <div class="d-flex justify-end">
                  <BaseButton
                    update
                    :disabled="!allRules[idx].queryFilterString"
                    @click="updateRule(rule)"
                  />
                </div>
              </template>
            </v-card-text>
          </v-card>
        </div>
      </div>
    </section>

    <section>
      <BaseCardSectionTitle class="mt-10" :title="$t('meal-plan.recurring-meals')" />
      <v-progress-linear v-if="seriesStatus === 'pending'" indeterminate />
      <v-alert
        v-else-if="seriesStatus === 'error'"
        type="error"
        variant="tonal"
        :text="$t('events.something-went-wrong')"
      />
      <p v-else-if="!series?.length" class="text-medium-emphasis">
        {{ $t('meal-plan.no-recurring-meals') }}
      </p>
      <v-card v-for="rule in series" :key="rule.id" class="my-2 left-border">
        <v-card-text class="d-flex align-center flex-wrap justify-space-between ga-2">
          <div>
            <div class="text-subtitle-1 font-weight-medium">
              {{ seriesName(rule) }}
            </div>
            <div class="text-body-2 text-medium-emphasis">
              {{ $t(`meal-plan.${rule.entryType}`) }} ·
              {{ formatSeriesRule(rule, i18n.t, { date: rule.startDate, locale: $i18n.locale, isWeekEntry: rule.isWeekEntry }) }} ·
              {{ $t('meal-plan.repeat-since', { date: $d(parseISO(rule.startDate), 'short') }) }} ·
              {{ rule.until ? $t('meal-plan.repeat-until', { date: $d(parseISO(rule.until), 'short') }) : $t('meal-plan.repeat-no-end') }}
            </div>
          </div>
          <v-btn variant="text" color="error" @click="pendingStop = rule">
            {{ $t('meal-plan.stop-repeating') }}
          </v-btn>
        </v-card-text>
      </v-card>
    </section>

    <BaseDialog
      v-model="stopOpen"
      :title="$t('meal-plan.stop-repeating-title', { name: pendingStop ? seriesName(pendingStop) : '' })"
      :submit-text="$t('meal-plan.stop-repeating')"
      :loading="stopping"
      color="error"
      can-submit
      keep-open
      disable-submit-on-enter
      @submit="stopRepeating"
    >
      <v-card-text>{{ $t('meal-plan.stop-repeating-warning') }}</v-card-text>
    </BaseDialog>
  </v-container>
</template>

<script setup lang="ts">
import { parseISO } from "date-fns";
import { formatSeriesRule, useMealPlanSeries } from "~/composables/use-meal-plan-series";
import { alert } from "~/composables/use-toast";
import { useUserApi } from "~/composables/api";
import type { PlanRulesCreate, PlanRulesOut, PlanSeriesOut } from "~/lib/api/types/meal-plan";
import GroupMealPlanRuleForm from "~/components/Domain/Household/GroupMealPlanRuleForm.vue";
import { useAsyncKey } from "~/composables/use-utils";

definePageMeta({
  middleware: ["auth"],
});

const api = useUserApi();
const i18n = useI18n();

useSeoMeta({
  title: i18n.t("meal-plan.meal-plan-settings"),
});

const { data: series, status: seriesStatus, refresh: refreshSeries } = useMealPlanSeries();
const pendingStop = ref<PlanSeriesOut | null>(null);
const stopping = ref(false);
const stopOpen = computed({
  get: () => pendingStop.value !== null,
  set: (open) => {
    if (!open) pendingStop.value = null;
  },
});

function seriesName(rule: PlanSeriesOut) {
  return rule.recipe?.name ?? rule.title;
}

async function stopRepeating() {
  if (!pendingStop.value || stopping.value) return;
  stopping.value = true;
  try {
    const { error } = await api.mealplans.stopSeries(pendingStop.value.id);
    if (error) {
      alert.error(i18n.t("events.something-went-wrong"));
      return;
    }
    pendingStop.value = null;
    await refreshSeries();
  }
  finally {
    stopping.value = false;
  }
}

// ======================================================
// Manage All
const editState = ref<{ [key: string]: boolean }>({});
const allRules = ref<PlanRulesOut[]>([]);

function toggleEditState(id: string) {
  editState.value[id] = !editState.value[id];
  editState.value = { ...editState.value };
}

async function refreshAll() {
  const { data } = await api.mealplanRules.getAll();

  if (data) {
    allRules.value = data.items ?? [];
  }
}

useAsyncData(useAsyncKey(), async () => {
  await refreshAll();
});

// ======================================================
// Creating Rules

const createDataFormKey = ref(0);
const createData = ref<PlanRulesCreate>({
  entryType: "unset",
  day: "unset",
  queryFilterString: "",
});

async function createRule() {
  const { data } = await api.mealplanRules.createOne(createData.value);
  if (data) {
    refreshAll();
    createData.value = {
      entryType: "unset",
      day: "unset",
      queryFilterString: "",
    };
    createDataFormKey.value++;
  }
}

async function deleteRule(ruleId: string) {
  const { data } = await api.mealplanRules.deleteOne(ruleId);
  if (data) {
    refreshAll();
  }
}

async function updateRule(rule: PlanRulesOut) {
  const { data } = await api.mealplanRules.updateOne(rule.id, rule);
  if (data) {
    refreshAll();
    toggleEditState(rule.id);
  }
}
</script>
