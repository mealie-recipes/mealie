<template>
  <v-menu v-if="options.length" max-height="50dvh" max-width="400">
    <template #activator="{ props: activatorProps }">
      <BaseButton
        v-bind="activatorProps"
        class="my-2"
        small
        minor
        color="info"
      >
        <template #icon>
          {{ $globals.icons.createAlt }}
        </template>
        {{ $t("recipe.insert-amount") }}
      </BaseButton>
    </template>
    <v-list density="compact">
      <v-list-item
        v-for="option in options"
        :key="option.ingredient.referenceId"
        @click="$emit('insert', option)"
      >
        <RecipeIngredientHtml :ingredient="option.ingredient" :scale="scale" />
      </v-list-item>
      <v-divider />
      <p class="text-body-2 text-medium-emphasis px-4 py-2">
        {{ $t("recipe.insert-amount-hint", { example: portionExample }) }}
      </p>
    </v-list>
  </v-menu>
</template>

<script setup lang="ts">
import RecipeIngredientHtml from "~/components/Domain/Recipe/RecipeIngredientHtml.vue";
import { ingredientPlaceholder } from "~/composables/recipes";
import type { RecipeIngredient } from "~/lib/api/types/recipe";

interface AmountOption {
  ingredient: RecipeIngredient;
  placeholder: string;
}

const { ingredients, scale = 1 } = defineProps<{
  ingredients: RecipeIngredient[];
  scale?: number;
}>();

defineEmits<{ insert: [option: AmountOption] }>();

const options = computed(() => ingredients.flatMap((ingredient): AmountOption[] => {
  const placeholder = ingredientPlaceholder(ingredient, ingredients);
  return placeholder ? [{ ingredient, placeholder }] : [];
}));

const portionExample = computed(() => options.value[0]?.placeholder.replace("}", ":1/2}"));
</script>
