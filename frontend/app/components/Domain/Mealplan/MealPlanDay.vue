<template>
  <RecipeDialogAddToShoppingList
    v-model="shoppingListDialog"
    :recipes="recipes"
    :shopping-lists="shoppingLists"
    @list-created="addShoppingList"
  />
  <GroupMealPlanEntryDialog
    v-model="dialog.open"
    :entry="dialog.entry"
    :date="dialog.date"
    :end-date="endDate"
    @create="actions.createOne($event)"
    @update="actions.updateOne($event)"
  />
  <MealPlanRepeatWeekDialog
    v-if="repeatWeekOpen && endDate"
    v-model="repeatWeekOpen"
    :start-date="day"
    :end-date="endDate"
    :repeat-week="payload => actions.repeatWeek(payload)"
  />
  <template v-if="inlineActions">
    <MealPlanDayHeader :day="day" :end-date="endDate" />
    <slot />
    <!-- Day Column Actions -->
    <div class="d-flex flex-wrap align-center justify-end">
      <v-btn
        v-if="endDate"
        variant="text"
        :prepend-icon="$globals.icons.repeat"
        @click="openRepeatWeek"
      >
        {{ $t('meal-plan.repeat-this-week') }}
      </v-btn>
      <BaseButtonGroup
        v-bind="bindings"
        :buttons="[...commonButtons, ...inlineButtons]"
      />
    </div>
  </template>
  <template v-else>
    <MealPlanDayHeader :day="day" :end-date="endDate">
      <BaseButtonGroup
        v-bind="bindings"
        :buttons="[{
          icon: $globals.icons.dotsVertical,
          event: '',
          text: '',
          children: [
            {
              text: endDate ? $t('meal-plan.add-week-to-list') : $t('meal-plan.add-day-to-list'),
              icon: $globals.icons.cartCheck,
              event: 'shopping-list',
              loading: addAllLoading,
              disabled: !props.recipes.length,
            },
            ...commonButtons,
            ...inlineButtons,
            ...(endDate ? [{ text: $t('meal-plan.repeat-this-week'), icon: $globals.icons.repeat, event: 'repeat-week' }] : []),
          ],
        }]"
      />
    </MealPlanDayHeader>
    <slot />
  </template>
</template>

<script setup lang="ts">
import { format } from "date-fns";
import MealPlanRepeatWeekDialog from "./MealPlanRepeatWeekDialog.vue";
import { useUserApi } from "~/composables/api";
import { useAddToShoppingListDialog } from "~/composables/shopping-list-page/use-add-to-shopping-list-dialog";
import type { ScaledRecipe } from "~/composables/use-group-mealplan";
import type { PlanEntryType, PlanEntryOut } from "~/lib/api/types/meal-plan";

interface Props {
  recipes?: ScaledRecipe[];
  day: Date;
  /** Set for a week, whose meals aren't planned for a specific day */
  endDate?: Date | null;
  actions: ReturnType<typeof useMealplans>["actions"];
  inlineActions?: boolean;
}

const { open: shoppingListDialog, shoppingLists, addAllLoading, addAllToList, addShoppingList } = useAddToShoppingListDialog();
const { $globals } = useNuxtApp();
const i18n = useI18n();
const api = useUserApi();
const props = withDefaults(defineProps<Props>(), {
  recipes: () => [],
  endDate: null,
});

const commonButtons = [
  {
    icon: $globals.icons.createAlt,
    text: i18n.t("general.new"),
    event: "create",
  },
  {
    icon: $globals.icons.potSteam,
    text: i18n.t("meal-plan.random-dinner"),
    event: "randomDinner",
  },
  {
    icon: $globals.icons.bowlMixOutline,
    text: i18n.t("meal-plan.random-side"),
    event: "randomSide",
  },
];
const randomButtons = [
  {
    icon: $globals.icons.diceMultiple,
    text: i18n.t("meal-plan.breakfast"),
    event: "randomBreakfast",
  },
  {
    icon: $globals.icons.diceMultiple,
    text: i18n.t("meal-plan.lunch"),
    event: "randomLunch",
  },
  {
    icon: $globals.icons.diceMultiple,
    text: i18n.t("meal-plan.side"),
    event: "randomSide",
  },
  {
    icon: $globals.icons.diceMultiple,
    text: i18n.t("meal-plan.snack"),
    event: "randomSnack",
  },
  {
    icon: $globals.icons.diceMultiple,
    text: i18n.t("meal-plan.drink"),
    event: "randomDrink",
  },
  {
    icon: $globals.icons.diceMultiple,
    text: i18n.t("meal-plan.dessert"),
    event: "randomDessert",
  },
];
const repeatWeekOpen = ref(false);
const inlineButtons = [
  {
    icon: $globals.icons.diceMultiple,
    text: i18n.t("meal-plan.random-meal"),
    event: "random",
    children: randomButtons,
  },
];

function openRepeatWeek() {
  repeatWeekOpen.value = true;
}

async function randomMeal(date: Date, type: PlanEntryType) {
  const { data } = await api.mealplans.setRandom({
    date: format(date, "yyyy-MM-dd"),
    endDate: props.endDate ? format(props.endDate, "yyyy-MM-dd") : null,
    entryType: type,
  });

  if (data) {
    props.actions.refreshAll();
  }
}

const dialog = reactive({
  open: false,
  entry: null as PlanEntryOut | null,
  date: null as Date | null,
});

function openDialog() {
  dialog.entry = null;
  dialog.date = props.day;
  dialog.open = true;
}

const bindings = {
  onCreate: openDialog,
  onRandomBreakfast: () => randomMeal(props.day, "breakfast"),
  onRandomLunch: () => randomMeal(props.day, "lunch"),
  onRandomDinner: () => randomMeal(props.day, "dinner"),
  onRandomSide: () => randomMeal(props.day, "side"),
  onRandomSnack: () => randomMeal(props.day, "snack"),
  onRandomDrink: () => randomMeal(props.day, "drink"),
  onRandomDessert: () => randomMeal(props.day, "dessert"),
  onShoppingList: addAllToList,
  onRepeatWeek: openRepeatWeek,
};
</script>
