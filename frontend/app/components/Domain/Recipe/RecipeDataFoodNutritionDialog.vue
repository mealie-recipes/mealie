<template>
  <div>
    <BaseDialog
      v-model="dialog"
      :title="$t('recipe.nutrition')"
      :icon="$globals.icons.calculator"
      :submit-icon="$globals.icons.check"
      :submit-text="$t('general.confirm')"
      :loading="loading"
      :submit-disabled="!nutrition"
      width="700"
      can-submit
      @submit="savePortions"
      @cancel="$emit('cancel')"
    >
      <v-card-text>
        <p class="text-subtitle-2 mb-1">
          {{ nutrition?.nutrientBasis === "milliliter"
            ? $t("data-pages.foods.nutrients-per-100-milliliters")
            : $t("data-pages.foods.nutrients-per-100-grams") }}
        </p>
        <p
          v-if="!nutrition?.nutrients.length"
          class="text-body-2"
        >
          {{ $t("data-pages.foods.no-nutrition-data") }}
        </p>
        <v-table
          v-else
          density="compact"
          class="mb-4"
        >
          <tbody>
            <tr
              v-for="nutrient in nutrients"
              :key="nutrient.key"
            >
              <td>{{ nutrient.label }}</td>
              <td class="text-right">
                {{ nutrient.value }} {{ nutrient.suffix }}
              </td>
            </tr>
          </tbody>
        </v-table>

        <p class="text-subtitle-2 mb-1">
          {{ $t("data-pages.foods.portions") }}
        </p>
        <p class="text-body-2 mb-2">
          {{ $t("data-pages.foods.portions-description") }}
        </p>
        <v-row
          v-for="(portion, i) in portions"
          :key="i"
          dense
          align="center"
        >
          <v-col cols="3">
            <v-number-input
              v-model="portion.amount"
              :label="$t('data-pages.foods.portion-amount')"
              :min="0"
              :precision="null"
              control-variant="hidden"
              density="compact"
              hide-details="auto"
              :rules="[validators.required]"
              @update:model-value="markChanged(portion)"
            />
          </v-col>
          <v-col cols="4">
            <v-text-field
              v-model="portion.unit"
              :label="$t('recipe.unit')"
              density="compact"
              hide-details="auto"
              :rules="[validators.required]"
              @update:model-value="markChanged(portion)"
            />
          </v-col>
          <v-col cols="3">
            <v-number-input
              v-model="portion.gramWeight"
              :label="$t('data-pages.foods.portion-weight')"
              :min="0"
              :precision="null"
              control-variant="hidden"
              density="compact"
              hide-details="auto"
              :rules="[validators.required]"
              @update:model-value="markChanged(portion)"
            />
          </v-col>
          <v-col
            cols="2"
            class="d-flex align-center"
          >
            <v-chip
              v-if="portion.source === 'fdc'"
              size="x-small"
              label
            >
              {{ $t("data-pages.foods.portion-source-fdc") }}
            </v-chip>
            <v-spacer />
            <BaseButtonGroup
              :buttons="[
                {
                  icon: $globals.icons.delete,
                  text: $t('general.delete'),
                  event: 'delete',
                },
              ]"
              @delete="portions.splice(i, 1)"
            />
          </v-col>
        </v-row>
      </v-card-text>
      <template #custom-card-action>
        <BaseButton
          edit
          @click="addPortion"
        >
          {{ $t("data-pages.foods.add-portion") }}
          <template #icon>
            {{ $globals.icons.create }}
          </template>
        </BaseButton>
      </template>
    </BaseDialog>
  </div>
</template>

<script setup lang="ts">
import { whenever } from "@vueuse/core";
import { useUserApi } from "~/composables/api";
import { useNutritionLabels } from "~/composables/recipes";
import { validators } from "~/composables/use-validators";
import type { IngredientFoodNutritionOut, IngredientFoodOut, IngredientFoodPortion } from "~/lib/api/types/recipe";

interface Props {
  data: IngredientFoodOut;
}

const props = defineProps<Props>();

const emit = defineEmits<{
  submit: [portions: IngredientFoodPortion[]];
  cancel: [];
}>();

const dialog = defineModel<boolean>({ default: false });

const api = useUserApi();
const { labels } = useNutritionLabels();

const loading = ref(false);
const nutrition = ref<IngredientFoodNutritionOut | null>(null);
const portions = ref<IngredientFoodPortion[]>([]);

// the nutrient names are the snake_case field names of the recipe nutrition
const nutrients = computed(() =>
  (nutrition.value?.nutrients ?? []).flatMap((nutrient) => {
    const key = nutrient.name.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase());
    const label = labels[key];
    return label ? [{ key, label: label.label, suffix: label.suffix, value: Number(nutrient.value.toFixed(2)) }] : [];
  }),
);

async function loadNutrition() {
  nutrition.value = null;
  portions.value = [];
  loading.value = true;
  const { data } = await api.foods.getNutrition(props.data.id);
  loading.value = false;
  nutrition.value = data;
  portions.value = (data?.portions ?? []).map(portion => ({ ...portion }));
}

whenever(() => dialog.value, loadNutrition);

function addPortion() {
  portions.value.push({ amount: 1, unit: "", gramWeight: 0, source: "user" });
}

function markChanged(portion: IngredientFoodPortion) {
  portion.source = "user";
}

function savePortions() {
  if (!nutrition.value) {
    return;
  }
  const keepPortions = portions.value
    .map(portion => ({ ...portion, unit: portion.unit.trim() }))
    .filter(portion => portion.unit && portion.amount > 0 && portion.gramWeight > 0);
  emit("submit", keepPortions);
}
</script>
