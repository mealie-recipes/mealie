<template>
  <v-container class="mx-0 pa-0">
    <GroupMealPlanEntryDialog
      v-model="dialog.open"
      :entry="dialog.entry"
      :date="dialog.date"
      @create="actions.createOne($event)"
      @update="actions.updateOne($event)"
    />
    <MealPlanSeriesScopeDialog v-model="deleteScopeOpen" mode="delete" @submit="confirmDelete" />
    <MealPlanLayout :mealplans="mealplans">
      <template #default="{ day }">
        <MealPlanDay :day="day.date" :end-date="day.endDate" :actions="actions" :recipes="day.recipes">
          <SpinTransition>
            <v-card
              v-if="day.sections.length"
              variant="flat"
              class="pl-4 pr-2"
              :color="day.endDate ? 'transparent' : undefined"
            >
              <SpinTransition>
                <div v-for="section in day.sections" :key="section.meals[0].id">
                  <div class="py-2 d-flex flex-column">
                    <p class="text-overline my-0">
                      {{ section.title }}
                    </p>
                  </div>
                  <div :class="{ 'week-meals': day.endDate }">
                    <SpinTransition>
                      <div
                        v-for="mealplan in section.meals"
                        :key="mealplan.id"
                        class="mb-2"
                      >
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
                          @mealplan-remove="deleteMeal(mealplan)"
                          @mealplan-edit="editMeal(mealplan)"
                        >
                          <template v-if="!mealplan.recipe" #context-menu>
                            <MealPlanNoteMenu
                              @mealplan-remove="deleteMeal(mealplan)"
                              @mealplan-edit="editMeal(mealplan)"
                            />
                          </template>
                        </RecipeCardMobile>
                        <div v-if="mealplan.recipe || mealplan.endDate || mealplan.series" class="d-flex flex-wrap align-center ga-2 pt-1">
                          <MealPlanSeriesChip v-if="mealplan.series" :series="mealplan.series" />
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
                    </SpinTransition>
                  </div>
                </div>
              </SpinTransition>
            </v-card>
          </SpinTransition>
        </MealPlanDay>
      </template>
    </MealPlanLayout>
  </v-container>
</template>

<script setup lang="ts">
import { format } from "date-fns";
import MealPlanNoteMenu from "~/components/Domain/Mealplan/MealPlanNoteMenu.vue";
import MealPlanScaleControl from "~/components/Domain/Mealplan/MealPlanScaleControl.vue";
import MealPlanSeriesChip from "~/components/Domain/Mealplan/MealPlanSeriesChip.vue";
import MealPlanSeriesScopeDialog from "~/components/Domain/Mealplan/MealPlanSeriesScopeDialog.vue";
import RecipeCardMobile from "~/components/Domain/Recipe/RecipeCardMobile.vue";
import type { MealsByDate } from "~/composables/use-group-mealplan";
import { useDeleteMealPlanEntry } from "~/composables/use-meal-plan-series";
import type { PlanEntryOut } from "~/lib/api/types/meal-plan";

const props = defineProps<{
  mealplans: MealsByDate[];
  actions: ReturnType<typeof useMealplans>["actions"];
}>();

const { deleteScopeOpen, deleteMeal, confirmDelete } = useDeleteMealPlanEntry((id, scope) => props.actions.deleteOne(id, scope));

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
  RecipeCardMobile lays out a fixed-width thumbnail + a favorite/rating/menu action row
  side-by-side. Below ~320px the action row no longer fits and the "..." menu button gets
  clipped by the card's overflow:hidden. Enforcing a min-width here makes the day columns
  wrap to fewer per row instead of shrinking past that point.
*/
.col-borders {
  min-width: 340px;
}
</style>
