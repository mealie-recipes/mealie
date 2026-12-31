<template>
  <v-carousel
    v-if="recipe.image && recipe.video"
    v-model="slide"
    class="media-carousel d-print-none"
    :height="mediaHeight"
    :style="{ maxWidth }"
    :continuous="false"
    hide-delimiters
    show-arrows
  >
    <v-carousel-item value="image">
      <RecipePageInfoCardImage :recipe="recipe" />
    </v-carousel-item>
    <v-carousel-item value="video">
      <RecipePageInfoCardVideo
        :recipe="recipe"
        :height="mediaHeight"
        :active="slide === 'video'"
        :above-actions="!!maxWidth"
      />
    </v-carousel-item>
  </v-carousel>
  <RecipePageInfoCardVideo
    v-else-if="recipe.video"
    :recipe="recipe"
    :height="mediaHeight"
    :above-actions="!!maxWidth"
    :style="{ maxWidth }"
  />
  <RecipePageInfoCardImage
    v-else
    :recipe="recipe"
    :max-width="maxWidth"
  />
</template>

<script setup lang="ts">
import RecipePageInfoCardImage from "~/components/Domain/Recipe/RecipePage/RecipePageParts/RecipePageInfoCardImage.vue";
import RecipePageInfoCardVideo from "~/components/Domain/Recipe/RecipePage/RecipePageParts/RecipePageInfoCardVideo.vue";
import type { RecipeOut } from "~/lib/api/types/recipe";

interface Props {
  recipe: RecipeOut;
  maxWidth?: string;
}
withDefaults(defineProps<Props>(), {
  maxWidth: undefined,
});

const display = useDisplay();
const slide = ref("image");

const mediaHeight = computed(() => {
  return display.xs.value ? "200" : "400";
});
</script>

<style scoped>
/* Without this, browsers also treat a horizontal swipe as "go back" and leave the recipe */
.media-carousel {
  touch-action: pan-y pinch-zoom;
}
</style>
