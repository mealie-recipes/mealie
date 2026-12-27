<template>
  <div>
    <GroupMealPlanEntryDialog
      v-model="dialog.open"
      :entry="dialog.entry"
      :date="dialog.date"
      @create="actions.createOne($event)"
      @update="actions.updateOne($event)"
    />
    <MealPlanSeriesScopeDialog v-model="deleteScopeOpen" mode="delete" @submit="confirmDelete" />
    <MealPlanLayout :mealplans="mealplans">
      <template #default="{ plan, index, day }">
        <MealPlanDay :day="day.date" :end-date="day.endDate" :recipes="day.recipes" :actions="actions" inline-actions>
          <VueDraggable
            v-model="mealplansByDate[planKey(plan)]!"
            tag="div"
            handle=".handle"
            :delay="250"
            :delay-on-touch-only="true"
            group="meals"
            :data-index="index"
            :data-box="plan.date"
            :class="{ 'week-meals': plan.endDate }"
            :style="{ minHeight: plan.endDate ? '48px' : '150px' }"
            @end="onMoveCallback"
          >
            <SpinTransition>
              <v-card
                v-for="mealplan in mealplansByDate[planKey(plan)]"
                :key="mealplan.id"
                class="my-2 ml-4 mr-1"
                :class="{ handle: $vuetify.display.smAndUp }"
              >
                <RecipeCardLineItem
                  v-if="mealplan.recipe"
                  class="py-2"
                  :recipe="mealplan.recipe"
                  disable-link
                  @click="editMeal(mealplan)"
                />
                <v-list-item
                  v-else
                  class="py-2"
                  @click="editMeal(mealplan)"
                >
                  <template #prepend>
                    <v-avatar>
                      <v-icon>
                        {{ $globals.icons.primary }}
                      </v-icon>
                    </v-avatar>
                  </template>
                  <v-list-item-title>
                    {{ mealplan.title }}
                  </v-list-item-title>
                  <v-list-item-subtitle v-if="mealplan.text">
                    {{ mealplan.text }}
                  </v-list-item-subtitle>
                </v-list-item>
                <v-divider class="mx-2" />
                <div class="py-2 px-2 d-flex flex-wrap align-center ga-1">
                  <v-btn size="small" icon variant="text" :class="{ handle: !$vuetify.display.smAndUp }">
                    <v-icon>
                      {{ $globals.icons.arrowUpDown }}
                    </v-icon>
                  </v-btn>
                  <v-menu offset-y>
                    <template #activator="{ props: menuProps }">
                      <v-chip
                        v-bind="menuProps"
                        label
                        variant="elevated"
                        size="small"
                        color="accent"
                        @click.prevent
                      >
                        <v-icon start>
                          {{ $globals.icons.tags }}
                        </v-icon>
                        {{ getEntryTypeText(mealplan.entryType!) }}
                      </v-chip>
                    </template>
                    <v-list>
                      <v-list-item
                        v-for="mealType in planTypeOptions"
                        :key="mealType.value"
                        @click="actions.setType(mealplan, mealType.value)"
                      >
                        <v-list-item-title> {{ mealType.text }} </v-list-item-title>
                      </v-list-item>
                    </v-list>
                  </v-menu>
                  <MealPlanSeriesChip v-if="mealplan.series" :series="mealplan.series" />
                  <v-chip
                    v-if="mealplan.recipe && (mealplan.recipeScale ?? 1) !== 1"
                    class="ml-2"
                    label
                    size="small"
                    color="secondary"
                  >
                    {{ $n(mealplan.recipeScale ?? 1, { maximumFractionDigits: 2 }) }}x
                  </v-chip>
                  <v-btn
                    v-if="mealplan.recipe && mealplan.entryType"
                    class="ml-auto"
                    size="small"
                    variant="text"
                    icon
                    :title="$t('meal-plan.randomize-recipe')"
                    @click="randomizeMeal(mealplan)"
                  >
                    <v-icon>{{ $globals.icons.diceMultiple }}</v-icon>
                  </v-btn>
                  <v-btn
                    :class="{ 'ml-auto': !mealplan.recipe || !mealplan.entryType }"
                    size="small"
                    variant="text"
                    icon
                    :aria-label="$t('meal-plan.remove-from-plan')"
                    @click="deleteMeal(mealplan)"
                  >
                    <v-icon>{{ $globals.icons.delete }}</v-icon>
                  </v-btn>
                </div>
              </v-card>
            </SpinTransition>
          </VueDraggable>
        </MealPlanDay>
      </template>
    </MealPlanLayout>
  </div>
</template>

<script setup lang="ts">
import { format } from "date-fns";
import type { SortableEvent } from "sortablejs";
import { VueDraggable } from "vue-draggable-plus";
import GroupMealPlanEntryDialog from "~/components/Domain/Household/GroupMealPlanEntryDialog.vue";
import MealPlanSeriesChip from "~/components/Domain/Mealplan/MealPlanSeriesChip.vue";
import MealPlanSeriesScopeDialog from "~/components/Domain/Mealplan/MealPlanSeriesScopeDialog.vue";
import RecipeCardLineItem from "~/components/Domain/Recipe/RecipeCardLineItem.vue";
import { useUserApi } from "~/composables/api";
import type { MealsByDate, useMealplans } from "~/composables/use-group-mealplan";
import { getEntryTypeText, usePlanTypeOptions } from "~/composables/use-group-mealplan";
import { useDeleteMealPlanEntry } from "~/composables/use-meal-plan-series";
import type { PlanEntryOut } from "~/lib/api/types/meal-plan";

const props = defineProps<{
  mealplans: MealsByDate[];
  actions: ReturnType<typeof useMealplans>["actions"];
}>();

const { deleteScopeOpen, deleteMeal, confirmDelete } = useDeleteMealPlanEntry((id, scope) => props.actions.deleteOne(id, scope));
const api = useUserApi();
const planTypeOptions = usePlanTypeOptions();

// a week and the day it starts on share a date, so weeks get their own keys
function planKey(plan: MealsByDate) {
  return `${plan.endDate ? "week-" : ""}${plan.date.toString()}`;
}

// Local mutable meals object
const mealplansByDate = reactive<{ [key: string]: PlanEntryOut[] }>({});
watch(
  () => props.mealplans,
  (plans) => {
    for (const plan of plans) {
      mealplansByDate[planKey(plan)] = plan.meals ? [...plan.meals] : [];
    }
    // Remove any dates that no longer exist
    Object.keys(mealplansByDate).forEach((key) => {
      if (!plans.find(p => planKey(p) === key)) {
        mealplansByDate[key] = [];
      }
    });
  },
  { immediate: true, deep: true },
);

async function onMoveCallback(evt: SortableEvent) {
  // VueDraggable has already updated the source and destination arrays.
  const fromMealsByIndex = parseInt(evt.from.getAttribute("data-index") ?? "");
  const toMealsByIndex = parseInt(evt.to.getAttribute("data-index") ?? "");

  if (Number.isNaN(fromMealsByIndex) || Number.isNaN(toMealsByIndex)) return;

  const fromDay = props.mealplans[fromMealsByIndex];
  const toDay = props.mealplans[toMealsByIndex];
  if (!fromDay || !toDay) return;

  const affectedDays = fromMealsByIndex === toMealsByIndex ? [toDay] : [fromDay, toDay];
  const movedMeal = evt.newIndex === undefined ? undefined : mealplansByDate[planKey(toDay)]?.[evt.newIndex];
  if (!movedMeal) return;

  // keep the local entry in sync with the destination before saving both lists
  movedMeal.date = format(toDay.date, "yyyy-MM-dd");
  movedMeal.endDate = toDay.endDate ? format(toDay.endDate, "yyyy-MM-dd") : null;

  const orderedDays = affectedDays.map(day => ({
    date: format(day.date, "yyyy-MM-dd"),
    endDate: day.endDate ? format(day.endDate, "yyyy-MM-dd") : null,
    entryIds: (mealplansByDate[planKey(day)] ?? []).map(meal => meal.id),
  }));

  await props.actions.reorder(orderedDays);
}

// =====================================================
// Meal Entry Dialog

const dialog = reactive({
  open: false,
  entry: null as PlanEntryOut | null,
  date: null as Date | null,
});

function editMeal(mealplan: PlanEntryOut) {
  if (!mealplan.entryType) return;

  dialog.entry = mealplan;
  dialog.date = null;
  dialog.open = true;
}

async function randomizeMeal(mealplan: PlanEntryOut) {
  if (!mealplan.entryType) {
    return;
  }

  const { data: updated } = await api.mealplans.setRandom({
    date: mealplan.date,
    endDate: mealplan.endDate,
    entryType: mealplan.entryType,
  }, mealplan.id);

  if (updated) {
    await props.actions.refreshAll();
  }
}
</script>
