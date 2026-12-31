<template>
  <video
    ref="videoRef"
    :key="videoUrl"
    :src="videoUrl"
    :height="height"
    :aria-label="recipe.name"
    class="recipe-video d-block d-print-none"
    :class="{ 'recipe-video--above-actions': aboveActions }"
    controls
    playsinline
    preload="metadata"
    @touchstart="keepTouchOnControls"
  />
</template>

<script setup lang="ts">
import { useStaticRoutes } from "~/composables/api";
import type { RecipeOut } from "~/lib/api/types/recipe";

interface Props {
  recipe: RecipeOut;
  height: string;
  active?: boolean;
  /** Leaves room below the controls, where the recipe action buttons overlap the video. */
  aboveActions?: boolean;
}
const props = withDefaults(defineProps<Props>(), {
  active: true,
  aboveActions: false,
});

const { recipeVideo } = useStaticRoutes();
const videoRef = ref<HTMLVideoElement | null>(null);
const videoUrl = computed(() => recipeVideo(props.recipe.id, props.recipe.video));

// The carousel keeps hidden slides in the page, where the video would keep playing
watch(() => props.active, (active) => {
  if (!active) {
    videoRef.value?.pause();
  }
});

const CONTROLS_HEIGHT = 72;

// Dragging along the seek bar must not swipe the carousel
function keepTouchOnControls(event: TouchEvent) {
  const touch = event.touches[0];
  const bottom = videoRef.value?.getBoundingClientRect().bottom;
  if (touch && bottom !== undefined && touch.clientY > bottom - CONTROLS_HEIGHT) {
    event.stopPropagation();
  }
}
</script>

<style scoped>
.recipe-video {
  width: 100%;
  background-color: black;
  object-fit: contain;
}

.recipe-video--above-actions {
  box-sizing: border-box;
  padding-bottom: 28px;
}
</style>
