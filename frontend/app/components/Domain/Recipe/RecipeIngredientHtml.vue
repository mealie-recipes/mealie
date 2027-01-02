<template>
  <div class="ingredient-link-label links-disabled">
    <SafeMarkdown v-if="baseText" class="d-inline" :source="baseText" />
    <span v-if="baseText && ingredient?.optional" class="optional-label">{{ $t("recipe.optional-marker") }}</span>
    <SafeMarkdown
      v-if="ingredient?.note"
      class="d-inline"
      :source="baseText ? ` ${ingredient.note}` : ingredient.note"
    />
    <span v-if="!baseText && ingredient?.optional" class="optional-label">{{ $t("recipe.optional-marker") }}</span>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { RecipeIngredient } from "~/lib/api/types/recipe";
import { useIngredientTextParser } from "~/composables/recipes";

interface Props {
  ingredient?: RecipeIngredient;
  scale?: number;
}

const { ingredient, scale = 1 } = defineProps<Props>();
const { useParsedIngredientText } = useIngredientTextParser();

const baseText = computed(() => {
  if (!ingredient) return "";
  const parsed = useParsedIngredientText(ingredient, scale);
  return [parsed.quantity, parsed.unit, parsed.name].filter(Boolean).join(" ").trim();
});
</script>

<style scoped>
.ingredient-link-label {
  display: block;
  line-height: 1.25;
  word-break: break-word;
  font-size: 0.95rem;
}
.ingredient-link-label :deep(p) {
  display: inline;
  margin: 0;
}
.optional-label {
  margin-inline-start: 0.3em;
  font-size: 0.85em;
  opacity: 0.7;
}
.links-disabled :deep(a) {
  pointer-events: none;
  cursor: default;
  color: var(--v-theme-primary);
  text-decoration: none;
}
</style>
