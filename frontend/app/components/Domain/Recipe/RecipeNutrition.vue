<template>
  <div v-if="valueNotNull || edit">
    <v-card class="mt-2">
      <v-card-title class="pt-2 pb-0">
        {{ $t("recipe.nutrition") }}
      </v-card-title>
      <v-card-subtitle class="pb-1">
        {{ $t("recipe.per-serving") }}
      </v-card-subtitle>
      <v-divider class="mx-2 my-1" />
      <v-card-text v-if="edit">
        <template v-if="canCalculate">
          <BaseButton
            class="mb-2"
            :loading="calculating"
            @click="calculate"
          >
            <template #icon>
              {{ $globals.icons.calculator }}
            </template>
            {{ $t("recipe.calculate-nutrition") }}
          </BaseButton>
          <v-alert
            v-if="calculationMessage"
            type="info"
            variant="tonal"
            density="compact"
            class="mb-2 text-body-2"
          >
            {{ calculationMessage }}
            <ul
              v-if="skippedIngredients.length"
              class="pl-4"
            >
              <li
                v-for="ingredient in skippedIngredients"
                :key="ingredient.referenceId"
              >
                {{ ingredient.display }} ({{ $t(skipReasonMessages[ingredient.reason]) }})
              </li>
            </ul>
            <p
              v-if="ingredientsWithoutAmount.length"
              class="mt-1 mb-0"
            >
              {{ $t("recipe.nutrition-calculation-without-amount", {
                ingredients: ingredientsWithoutAmount.map(ingredient => ingredient.display).join(", "),
              }) }}
            </p>
          </v-alert>
        </template>
        <div
          v-for="(item, key, index) in modelValue"
          :key="index"
        >
          <v-number-input
            :model-value="parseNutritionValue(modelValue[key])"
            :label="labels[key].label"
            :suffix="labels[key].suffix"
            density="compact"
            autocomplete="off"
            variant="underlined"
            inset
            :precision="null"
            :min="0"
            @update:model-value="updateValue(key, $event)"
          />
        </div>
      </v-card-text>
      <v-list
        v-if="showViewer"
        density="compact"
        class="mt-0 pt-0"
      >
        <v-list-item
          v-for="(item, key, index) in renderedList"
          :key="index"
          style="min-height: 25px"
        >
          <v-list-item-title class="pl-2 d-flex">
            <div>{{ item.label }}</div>
            <div class="ml-auto mr-1">
              {{ item.value }}
            </div>
            <div>{{ item.suffix }}</div>
          </v-list-item-title>
        </v-list-item>
      </v-list>
    </v-card>
  </div>
</template>

<script setup lang="ts">
import { parseNutritionValue, useNutritionLabels } from "~/composables/recipes";
import { useUserApi } from "~/composables/api";
import type {
  Nutrition,
  NutritionIngredientReference,
  NutritionSkippedIngredient,
  NutritionSkipReason,
  RecipeIngredient,
} from "~/lib/api/types/recipe";
import type { NutritionLabelType } from "~/composables/recipes/use-recipe-nutrition";

interface Props {
  edit?: boolean;
  ingredients?: RecipeIngredient[];
  servings?: number;
}
const props = withDefaults(defineProps<Props>(), {
  edit: true,
  ingredients: () => [],
  servings: 0,
});

const modelValue = defineModel<Nutrition>({ required: true });

const { labels } = useNutritionLabels();
const valueNotNull = computed(() => {
  let key: keyof Nutrition;
  for (key in modelValue.value) {
    if (modelValue.value[key] !== null) {
      return true;
    }
  }
  return false;
});

const showViewer = computed(() => !props.edit && valueNotNull.value);

const { $appInfo } = useNuxtApp();
const i18n = useI18n();
const api = useUserApi();

const canCalculate = computed(() => $appInfo.enableFdc && props.ingredients.length > 0);
const calculating = ref(false);
const calculationMessage = ref("");
const skippedIngredients = ref<NutritionSkippedIngredient[]>([]);
const ingredientsWithoutAmount = ref<NutritionIngredientReference[]>([]);

const skipReasonMessages: Record<NutritionSkipReason, string> = {
  no_food: "recipe.nutrition-skip-no-food",
  no_nutrition_data: "recipe.nutrition-skip-no-nutrition-data",
  unit_not_convertible: "recipe.nutrition-skip-unit-not-convertible",
  no_portion_weight: "recipe.nutrition-skip-no-portion-weight",
  referenced_recipe: "recipe.nutrition-skip-referenced-recipe",
};

async function calculate() {
  calculating.value = true;
  const { data } = await api.recipes.calculateNutrition({
    ingredients: props.ingredients,
    servings: props.servings,
  });
  calculating.value = false;
  if (!data) {
    return;
  }

  skippedIngredients.value = data.skippedIngredients;
  ingredientsWithoutAmount.value = data.ingredientsWithoutAmount;
  const hasValues = Object.values(data.nutrition).some(value => value !== null && value !== undefined);
  if (!hasValues) {
    calculationMessage.value = i18n.t("recipe.nutrition-calculation-empty");
    return;
  }

  modelValue.value = { ...modelValue.value, ...data.nutrition };
  if (data.skippedIngredients.length) {
    calculationMessage.value = i18n.t("recipe.nutrition-calculation-skipped");
  }
  else {
    calculationMessage.value = data.ingredientsWithoutAmount.length ? i18n.t("recipe.nutrition-calculation-done") : "";
  }
}

function updateValue(key: number | string, value: number | null) {
  modelValue.value = { ...modelValue.value, [key]: value?.toString() ?? null };
}

// Build a new list that only contains nutritional information that has a value
const renderedList = computed(() => {
  return Object.entries(labels).reduce((item: NutritionLabelType, [key, label]) => {
    if (modelValue.value[key]?.trim()) {
      item[key] = {
        ...label,
        value: modelValue.value[key],
      };
    }
    return item;
  }, {});
});
</script>

<style lang="scss" scoped></style>
