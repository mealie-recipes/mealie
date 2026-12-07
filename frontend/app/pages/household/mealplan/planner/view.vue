<template>
  <v-container class="mx-0 pa-0">
    <GroupMealPlanEntryDialog
      v-model="dialog.open"
      :entry="dialog.entry"
      :date="dialog.date"
      @create="actions.createOne($event)"
      @update="actions.updateOne($event)"
    />
    <MealPlanLayout :mealplans="mealplans" :class="{ 'is-dragging': dragging }">
      <template #default="{ plan, index, day }">
        <MealPlanDay :day="day.date" :end-date="day.endDate" :actions="actions" :recipes="day.recipes">
          <VueDraggable
            v-model="lists[planKey(plan)]!"
            tag="div"
            group="meals"
            class="meal-drop-zone pl-4 pr-2"
            :class="{ 'week-meals': plan.endDate }"
            :data-index="index"
            :handle="coarsePointer ? '.meal-drag-handle' : undefined"
            filter=".v-btn:not(.meal-drag-handle), .v-chip, .v-rating, input"
            :prevent-on-filter="false"
            :delay="250"
            :delay-on-touch-only="true"
            ghost-class="meal-ghost"
            @start="onStart"
            @end="onEnd"
          >
            <div
              v-for="(mealplan, mealIndex) in lists[planKey(plan)]"
              :key="mealplan.id"
              :data-meal-id="mealplan.id"
              class="mb-2"
            >
              <p
                v-if="mealplan.entryType && mealplan.entryType !== lists[planKey(plan)]![mealIndex - 1]?.entryType"
                class="text-overline pt-2 my-0"
              >
                {{ getEntryTypeText(mealplan.entryType) }}
              </p>
              <RecipeCardMobile
                :recipe-id="mealplan.recipe ? mealplan.recipe.id : ''"
                :scale="mealplan.recipeScale ?? 1"
                :rating="mealplan.recipe ? mealplan.recipe.rating! : 0"
                :slug="mealplan.recipe ? mealplan.recipe.slug : mealplan.title!"
                :description="mealplan.recipe ? mealplan.recipe.description! : mealplan.text!"
                :name="mealplan.recipe ? mealplan.recipe.name : mealplan.title!"
                :image="mealplan.recipe ? mealplan.recipe.image! : undefined"
                :tags="mealplan.recipe ? mealplan.recipe.tags : []"
                :context-menu-leading-items="[
                  {
                    title: $t('meal-plan.remove-from-plan'),
                    icon: $globals.icons.calendarRemove,
                    color: undefined,
                    event: 'mealplanRemove',
                    isPublic: false,
                  },
                  {
                    title: $t('meal-plan.edit-meal-plan'),
                    icon: $globals.icons.calendarEdit,
                    color: undefined,
                    event: 'mealplanEdit',
                    isPublic: false,
                  },
                ]"
                @mealplan-remove="actions.deleteOne(mealplan.id)"
                @mealplan-edit="editMeal(mealplan)"
              >
                <template v-if="!mealplan.recipe" #context-menu>
                  <MealPlanNoteMenu
                    @mealplan-remove="actions.deleteOne(mealplan.id)"
                    @mealplan-edit="editMeal(mealplan)"
                  />
                </template>
              </RecipeCardMobile>
              <div class="d-flex flex-wrap align-center ga-2 pt-1">
                <v-btn
                  v-if="coarsePointer"
                  class="meal-drag-handle"
                  :icon="$globals.icons.arrowUpDown"
                  :aria-label="$t('meal-plan.move-meal')"
                  size="small"
                  variant="text"
                />
                <v-btn
                  v-if="mealplan.endDate"
                  color="primary"
                  density="comfortable"
                  :prepend-icon="$globals.icons.potSteam"
                  @click="cookToday(mealplan)"
                >
                  {{ $t("meal-plan.cooking-it-today") }}
                </v-btn>
                <MealPlanScaleControl v-if="mealplan.recipe" class="ms-auto flex-shrink-0" :meal="mealplan" :actions="actions" />
              </div>
            </div>
          </VueDraggable>
        </MealPlanDay>
      </template>
    </MealPlanLayout>
  </v-container>
</template>

<script setup lang="ts">
import { useMediaQuery } from "@vueuse/core";
import { format } from "date-fns";
import { VueDraggable } from "vue-draggable-plus";
import MealPlanNoteMenu from "~/components/Domain/Mealplan/MealPlanNoteMenu.vue";
import MealPlanScaleControl from "~/components/Domain/Mealplan/MealPlanScaleControl.vue";
import RecipeCardMobile from "~/components/Domain/Recipe/RecipeCardMobile.vue";
import type { MealsByDate } from "~/composables/use-group-mealplan";
import { getEntryTypeText } from "~/composables/use-group-mealplan";
import { planKey, useMealPlanDrag } from "~/composables/use-mealplan-drag";
import type { PlanEntryOut } from "~/lib/api/types/meal-plan";

const props = defineProps<{
  mealplans: MealsByDate[];
  actions: ReturnType<typeof useMealplans>["actions"];
}>();

const { lists, dragging, onStart, onEnd } = useMealPlanDrag(() => props.mealplans, props.actions);
// Touch devices drag by the handle, so a long press on a card still opens the link menu and a swipe still scrolls
const coarsePointer = useMediaQuery("(pointer: coarse)");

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

/** Moves a week entry onto today, so it's treated like any other meal made today */
function cookToday(mealplan: PlanEntryOut) {
  props.actions.updateOne({ ...mealplan, date: format(new Date(), "yyyy-MM-dd"), endDate: null });
}
</script>

<style scoped>
/*
  Empty days take drops: they fill the column next to fuller days and keep a fixed height otherwise.
  The height doesn't change during a drag, so the page doesn't move under the pointer.
*/
.meal-drop-zone {
  flex-grow: 1;
  min-height: 3rem;
}

.is-dragging .meal-drop-zone {
  outline: 2px dashed rgba(var(--v-theme-primary), 0.3);
  outline-offset: -4px;
  border-radius: 4px;
}

.meal-ghost {
  opacity: 0.4;
}

/*
  RecipeCardMobile lays out a fixed-width thumbnail + a favorite/rating/menu action row
  side-by-side. Below ~320px the action row no longer fits and the "..." menu button gets
  clipped by the card's overflow:hidden. Enforcing a min-width here makes the day columns
  wrap to fewer per row instead of shrinking past that point.
*/
.col-borders {
  min-width: 340px;
}
</style>
