<template>
  <section
    v-if="photos.length > 0"
    class="pa-4 d-print-none"
    :aria-label="$t('recipe.photos')"
  >
    <h2 class="text-h6 mb-3">
      {{ $t('recipe.photos') }}
    </h2>
    <v-row dense>
      <v-col
        v-for="photo in photos"
        :key="photo.fileName ?? photo.name"
        cols="6"
        sm="4"
        md="3"
        lg="2"
      >
        <v-card
          variant="outlined"
          rounded="lg"
          class="photo-card"
        >
          <button
            type="button"
            class="photo-preview"
            :aria-label="$t('recipe.view-photo', { name: photoLabel(photo) })"
            @click="openPhoto(photo)"
          >
            <v-img
              :src="assetURL(photo.fileName)"
              :alt="photoLabel(photo)"
              aspect-ratio="1"
              cover
              loading="lazy"
            />
          </button>
          <div class="text-body-2 text-truncate px-2 py-1">
            {{ photoLabel(photo) }}
          </div>
        </v-card>
      </v-col>
    </v-row>
    <RecipeImageLightbox
      v-if="lightbox.open"
      v-model="lightbox.open"
      v-model:index="lightbox.index"
      :items="lightboxItems"
    />
  </section>
</template>

<script setup lang="ts">
import { useStaticRoutes } from "~/composables/api";
import { findLightboxStartIndex, isImage, useRecipeLightboxItems } from "~/composables/recipe-page/use-recipe-lightbox-items";
import type { RecipeAsset } from "~/lib/api/types/recipe";
import RecipeImageLightbox from "./RecipeImageLightbox.vue";

interface Props {
  recipeId: string;
  assets?: RecipeAsset[] | null;
  heroImageUrl?: string;
  heroImageAlt?: string;
}

const props = withDefaults(defineProps<Props>(), {
  assets: () => [],
  heroImageUrl: undefined,
  heroImageAlt: undefined,
});

const { recipeAssetPath } = useStaticRoutes();
const { buildItems } = useRecipeLightboxItems();

const photos = computed(() => (props.assets ?? []).filter(asset => isImage(asset.fileName)));

const lightboxItems = computed(() => buildItems(props.recipeId, {
  heroUrl: props.heroImageUrl,
  heroAlt: props.heroImageAlt,
  assets: props.assets,
}));

const lightbox = reactive({
  open: false,
  index: 0,
});

function assetURL(fileName?: string | null) {
  return recipeAssetPath(props.recipeId, fileName ?? "");
}

function photoLabel(photo: RecipeAsset) {
  return photo.name || photo.fileName || "";
}

function openPhoto(photo: RecipeAsset) {
  lightbox.index = findLightboxStartIndex(lightboxItems.value, assetURL(photo.fileName));
  lightbox.open = true;
}
</script>

<style scoped>
.photo-card {
  overflow: hidden;
}

.photo-preview {
  display: block;
  width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  cursor: zoom-in;
}

.photo-preview:focus-visible {
  outline: 2px solid rgb(var(--v-theme-primary));
  outline-offset: -2px;
}

.photo-preview :deep(.v-img) {
  transition: transform 0.2s ease;
}

.photo-preview:hover :deep(.v-img) {
  transform: scale(1.03);
}
</style>
