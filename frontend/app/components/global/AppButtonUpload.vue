<template>
  <v-form ref="form">
    <input
      ref="uploader"
      class="d-none"
      type="file"
      :accept="accept"
      :multiple="multiple"
      @change="onFileChanged"
    >
    <slot v-bind="{ isSelecting, onButtonClick }">
      <v-btn
        :loading="isSelecting"
        :small="small"
        :color="color"
        :variant="textBtn ? 'text' : 'elevated'"
        :disabled="disabled"
        @click="onButtonClick"
      >
        <v-icon start>
          {{ effIcon }}
        </v-icon>
        {{ text ? text : defaultText }}
      </v-btn>
    </slot>
  </v-form>
</template>

<script setup lang="ts">
import { useUserApi } from "~/composables/api";

const UPLOAD_EVENT = "uploaded";

const props = defineProps({
  small: {
    type: Boolean,
    default: false,
  },
  post: {
    type: Boolean,
    default: true,
  },
  url: {
    type: String,
    default: "",
  },
  text: {
    type: String,
    default: "",
  },
  icon: {
    type: String,
    default: null,
  },
  fileName: {
    type: String,
    default: "archive",
  },
  textBtn: {
    type: Boolean,
    default: true,
  },
  accept: {
    type: String,
    default: "",
  },
  color: {
    type: String,
    default: "info",
  },
  disabled: {
    type: Boolean,
    default: false,
  },
  multiple: {
    type: Boolean,
    default: false,
  },
});

const emit = defineEmits<{
  (e: "uploaded", payload: File | File[] | unknown | null): void;
}>();

const uploader = ref<HTMLInputElement | null>(null);
const isSelecting = ref(false);

const i18n = useI18n();
const { $globals } = useNuxtApp();
const effIcon = props.icon ? props.icon : $globals.icons.upload;

const defaultText = i18n.t("general.upload");

const api = useUserApi();
async function onFileChanged(e: Event) {
  const files = (e.target as HTMLInputElement).files;
  if (!files?.[0]) {
    return;
  }

  const file = files[0];
  if (!props.post) {
    emit(UPLOAD_EVENT, props.multiple ? Array.from(files) : file);
    return;
  }

  if (props.multiple && files.length > 1) {
    console.warn("Multiple file uploads are not supported by the API.");
    return;
  }

  const formData = new FormData();
  formData.append(props.fileName, file);

  isSelecting.value = true;
  try {
    const response = await api.upload.file(props.url, formData);
    if (response) {
      emit(UPLOAD_EVENT, response);
    }
  }
  catch (e) {
    console.error(e);
    emit(UPLOAD_EVENT, null);
  }
  finally {
    isSelecting.value = false;
  }
}

function onButtonClick() {
  uploader.value?.click();
}
</script>

<style></style>
