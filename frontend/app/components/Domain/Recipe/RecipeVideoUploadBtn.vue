<template>
  <div class="text-center">
    <BaseDialog
      v-model="dialogDeleteVideo"
      bottom-sheet
      :title="$t('recipe.delete-video')"
      :icon="$globals.icons.alertCircle"
      color="error"
      can-delete
      @delete="deleteVideo"
    >
      <v-card-text>
        {{ $t("recipe.delete-video-confirmation") }}
      </v-card-text>
    </BaseDialog>
    <v-menu
      v-model="menu"
      offset-y
      top
      nudge-top="6"
      :close-on-content-click="false"
    >
      <template #activator="{ props: activatorProps }">
        <v-btn
          color="accent"
          dark
          :loading="uploading || loading"
          v-bind="activatorProps"
        >
          <v-icon start>
            {{ $globals.icons.fileVideo }}
          </v-icon>
          {{ $t("general.video") }}
        </v-btn>
      </template>
      <v-card width="400">
        <v-card-title class="headline flex-wrap mb-0">
          <div>
            {{ $t("recipe.recipe-video") }}
          </div>
          <div class="d-flex gap-2">
            <AppButtonUpload
              url="none"
              file-name="video"
              accept="video/mp4,video/quicktime,video/webm,.m4v"
              :text-btn="false"
              :post="false"
              @uploaded="uploadVideo"
            />
            <BaseButton
              class="ml-2"
              delete
              @click="dialogDeleteVideo = true"
            />
          </div>
        </v-card-title>
        <v-card-text class="mt-n5">
          <div>
            <v-text-field
              v-model="url"
              :label="$t('general.url')"
              class="pt-5"
              clearable
              :messages="messages"
            >
              <template #append>
                <v-btn
                  class="ml-2"
                  color="primary"
                  :loading="loading"
                  :disabled="!slug"
                  @click="getVideoFromURL"
                >
                  {{ $t("general.get") }}
                </v-btn>
              </template>
            </v-text-field>
          </div>
        </v-card-text>
      </v-card>
    </v-menu>
  </div>
</template>

<script setup lang="ts">
import { useUserApi } from "~/composables/api";

const UPLOAD_EVENT = "upload";
const DELETE_EVENT = "delete";
const REFRESH_EVENT = "refresh";

const props = defineProps<{ slug: string; uploading?: boolean }>();

const emit = defineEmits<{
  refresh: [video: string];
  upload: [fileObject: File];
  delete: [];
}>();

const i18n = useI18n();
const api = useUserApi();

const url = ref("");
const loading = ref(false);
const menu = ref(false);
const dialogDeleteVideo = ref(false);

function uploadVideo(fileObject: File) {
  emit(UPLOAD_EVENT, fileObject);
  menu.value = false;
}

async function deleteVideo() {
  loading.value = true;
  const { error } = await api.recipes.deleteVideo(props.slug);
  loading.value = false;

  if (error) {
    return;
  }

  emit(DELETE_EVENT);
  menu.value = false;
}

async function getVideoFromURL() {
  loading.value = true;
  const { data, error } = await api.recipes.updateVideobyURL(props.slug, url.value);
  loading.value = false;

  if (error) {
    return;
  }

  if (data?.video) {
    emit(REFRESH_EVENT, data.video);
  }
  menu.value = false;
}

const messages = computed(() =>
  props.slug ? [i18n.t("recipe.video-url-hint")] : [i18n.t("recipe.save-recipe-before-use")],
);
</script>

<style lang="scss" scoped></style>
