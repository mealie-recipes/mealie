<template>
  <BaseDialog
    :model-value="modelValue"
    :title="$t('recipe.parse-ingredients')"
    :icon="$globals.icons.fileSign"
    disable-submit-on-enter
    @update:model-value="emit('update:modelValue', $event)"
  >
    <v-form ref="form" @submit.prevent>
      <v-container fluid class="pa-2 ma-0">
        <SwipeTransition direction="left">
          <!-- These wrapping divs appear to be load-bearing in making sure the transition renders correctly -->
          <div v-if="state.step === ParseStep.LOADING">
            <AppLoader class="my-6" :waiting-text="$t('recipe.parser.parsing-ingredients')" />
          </div>
          <div v-else-if="state.step === ParseStep.INFO">
            <ParseDialogInfo v-model="dontShowInfoPage" :auto-parsed="autoParsedIngredientsCount" :to-review="ingredientsToReviewCount" />
          </div>
          <div
            v-else-if="state.step === ParseStep.PARSE && currentIng"
            :key="currentIng.ingredient.referenceId"
          >
            <ParseDialogParse :dialog-state="dialogState" />
          </div>
          <div v-else>
            <ParseDialogReview
              v-model="parsedIngs"
              :available-parsers="availableParsers"
              :parser="parser"
              :show-nlp-language-hint="showNlpLanguageHint"
              @parse="parseIngredients"
              @change-parser="(newParser) => parser = newParser"
            />
          </div>
        </SwipeTransition>
      </v-container>
    </v-form>
    <template v-if="state.step !== ParseStep.LOADING" #custom-card-action>
      <SwipeTransition direction="left">
        <BaseButton
          v-if="state.step === ParseStep.INFO"
          color="info"
          icon-right
          :icon="$globals.icons.arrowRightBold"
          :text="$t('general.next')"
          @click="nextStep"
        />
        <BaseButton
          v-else-if="state.step === ParseStep.PARSE"
          :color="currentIngShouldDelete ? 'error' : 'info'"
          :icon="currentIngShouldDelete ? $globals.icons.delete : $globals.icons.arrowRightBold"
          :icon-right="!currentIngShouldDelete"
          :text="$t(currentIngShouldDelete ? 'recipe.parser.delete-item' : 'general.next')"
          @click="confirmIngredient"
        />
        <BaseButton
          v-else-if="state.step === ParseStep.REVIEW"
          create
          :text="$t('general.save')"
          :icon="$globals.icons.save"
          :loading="state.saveLoading"
          @click="confirmSave"
        />
      </SwipeTransition>
    </template>
  </BaseDialog>
</template>

<script setup lang="ts">
import { ParseStep, useParseIngredientsDialog } from "~/composables/recipes/use-parse-ingredients-dialog";
import type { NoUndefinedField } from "~/lib/api/types/non-generated";
import type { RecipeIngredient } from "~/lib/api/types/recipe";
import type { VForm } from "~/types/auto-forms";

const props = defineProps<{
  modelValue: boolean;
  ingredients: RecipeIngredient[];
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "save", value: NoUndefinedField<RecipeIngredient[]>): void;
}>();

const dialogState = useParseIngredientsDialog(() => props.ingredients, ings => emit("save", ings));

const {
  availableParsers,
  parser,
  showNlpLanguageHint,
  dontShowInfoPage,
  parsedIngs,
  currentIng,
  currentIngShouldDelete,
  state,
  autoParsedIngredientsCount,
  ingredientsToReviewCount,
  nextStep,
  saveIngs,
  nextIngredient,
  parseIngredients,
} = dialogState;

const form = ref<VForm | null>(null);

async function isFormValid(): Promise<boolean> {
  return !!(await form.value?.validate())?.valid;
}

async function confirmIngredient() {
  if (currentIngShouldDelete.value || await isFormValid()) {
    nextIngredient();
  }
}

async function confirmSave() {
  if (await isFormValid()) {
    saveIngs();
  }
}

watch(() => props.modelValue, () => {
  if (!props.modelValue) {
    return;
  }

  parseIngredients();
});
</script>
