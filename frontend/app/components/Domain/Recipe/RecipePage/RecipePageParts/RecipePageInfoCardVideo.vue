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
    loop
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
  /** Plays the video when true and pauses it when false. Leave unset outside a carousel. */
  active?: boolean;
  /** Leaves room below the controls, where the recipe action buttons overlap the video. */
  aboveActions?: boolean;
}
const props = withDefaults(defineProps<Props>(), {
  active: undefined,
  aboveActions: false,
});

const { recipeVideo } = useStaticRoutes();
const videoRef = ref<HTMLVideoElement | null>(null);
const videoUrl = computed(() => recipeVideo(props.recipe.id, props.recipe.video));

async function play() {
  const video = videoRef.value;
  try {
    await video?.play();
  }
  catch (error) {
    // Browsers can block autoplay with sound, but allow it when muted
    if (video && props.active && error instanceof DOMException && error.name === "NotAllowedError") {
      video.muted = true;
      video.play().catch(() => {});
    }
  }
}

function updatePlayback() {
  if (props.active) {
    play();
  }
  else if (props.active === false) {
    // The carousel keeps hidden slides in the page, where the video would keep playing
    videoRef.value?.pause();
  }
}

// The carousel only creates the slide when it is first shown, so it can already be active here
onMounted(updatePlayback);
watch(() => props.active, updatePlayback);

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
