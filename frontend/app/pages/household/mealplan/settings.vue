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
        {{ $t('meal-plan.meal-plan-settings') }}
      </template>
    </BasePageTitle>

    <v-card v-if="managedHouseholdId" class="mb-6">
      <v-card-text>
        <v-switch
          :model-value="pendingAutoTimeline ?? preferences?.mealplanAutoTimelineEvents ?? null"
          :label="$t('meal-plan.auto-timeline-events')"
          :disabled="loadingPreferences || !preferences || pendingAutoTimeline !== null"
          :loading="loadingPreferences || pendingAutoTimeline !== null"
          color="primary"
          role="switch"
          @update:model-value="setAutoTimeline"
        >
          <template #details>
            <p class="text-body-2 w-100">
              {{ $t('meal-plan.auto-timeline-events-hint') }}
            </p>
          </template>
        </v-switch>
        <div v-if="!loadingPreferences && !preferences" class="d-flex flex-wrap align-center mt-2 ga-2">
          <span role="status">{{ $t('meal-plan.preferences-load-failed') }}</span>
          <v-btn variant="text" @click="refreshPreferences">
            {{ $t('data-pages.retry') }}
          </v-btn>
        </div>
      </v-card-text>
    </v-card>

    <BaseCardSectionTitle :title="$t('meal-plan.meal-plan-rules')">
      {{ $t('meal-plan.meal-plan-rules-description') }}
    </BaseCardSectionTitle>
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
  </v-container>
</template>

<script setup lang="ts">
import { useUserApi } from "~/composables/api";
import type { PlanRulesCreate, PlanRulesOut } from "~/lib/api/types/meal-plan";
import GroupMealPlanRuleForm from "~/components/Domain/Household/GroupMealPlanRuleForm.vue";
import { useHouseholdSelf } from "~/composables/use-households";
import { alert } from "~/composables/use-toast";
import { useAsyncKey } from "~/composables/use-utils";

definePageMeta({
  middleware: ["auth"],
});

const api = useUserApi();
const i18n = useI18n();
const { user } = useMealieAuth();
const { household, actions: householdActions } = useHouseholdSelf({ autoFetch: false });

const managedHouseholdId = computed(() => user.value?.canManageHousehold ? user.value.householdId : null);
const preferences = computed(() => household.value?.id === managedHouseholdId.value ? household.value?.preferences : null);
const loadingPreferences = ref(false);
const pendingAutoTimeline = ref<boolean | null>(null);

async function refreshPreferences() {
  const householdId = managedHouseholdId.value;
  loadingPreferences.value = !!householdId;
  if (householdId) {
    await householdActions.refresh();
    if (managedHouseholdId.value === householdId) {
      loadingPreferences.value = false;
    }
  }
}

async function setAutoTimeline(enabled: boolean | null) {
  const householdId = managedHouseholdId.value;
  const currentPreferences = preferences.value;
  if (typeof enabled !== "boolean" || !householdId || !currentPreferences || loadingPreferences.value
    || pendingAutoTimeline.value !== null || currentPreferences.mealplanAutoTimelineEvents === enabled) {
    return;
  }

  pendingAutoTimeline.value = enabled;
  try {
    const { data } = await api.households.setPreferences({ ...currentPreferences, mealplanAutoTimelineEvents: enabled });
    if (managedHouseholdId.value !== householdId || household.value?.id !== householdId) {
      return;
    }
    if (data) {
      household.value.preferences = data;
      alert.success(i18n.t("settings.settings-updated"));
    }
    else {
      alert.error(i18n.t("settings.settings-update-failed"));
    }
  }
  finally {
    pendingAutoTimeline.value = null;
  }
}

watch(managedHouseholdId, refreshPreferences, { immediate: true });

useSeoMeta({
  title: i18n.t("meal-plan.meal-plan-settings"),
});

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
