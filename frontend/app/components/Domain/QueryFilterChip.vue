<template>
  <component
    :is="$vuetify.display.xs ? VBottomSheet : VMenu"
    v-model="open"
    :close-on-content-click="false"
    location="bottom start"
  >
    <template #activator="{ props: activatorProps }">
      <v-chip
        v-bind="activatorProps"
        :variant="isValid ? 'tonal' : 'outlined'"
        color="accent"
        density="comfortable"
        class="filter-chip"
        closable
        @click:close="emit('remove')"
      >
        <span class="font-weight-bold text-high-emphasis">{{ field.label }}</span>
        <span class="mx-1 text-medium-emphasis">{{ field.relationalOperatorValue.label }}</span>
        <span class="filter-chip__value text-high-emphasis">{{ valueText }}</span>
      </v-chip>
    </template>
    <QueryFilterChipEditor
      v-model:field="field"
      @remove="emit('remove')"
      @done="open = false"
    />
  </component>
</template>

<script setup lang="ts">
import { VBottomSheet, VMenu } from "vuetify/components";
import QueryFilterChipEditor from "~/components/Domain/QueryFilterChipEditor.vue";
import { type Field, useQueryFilterBuilder } from "~/composables/use-query-filter-builder";

const MAX_NAMES = 2;

const field = defineModel<Field>("field", { required: true });
const open = defineModel<boolean>("open", { default: false });

const emit = defineEmits<{
  remove: [];
}>();

const { buildQueryFilterString, formatFieldValue, isNullOperator, isOrganizerType } = useQueryFilterBuilder();

const isValid = computed(() => !!buildQueryFilterString([field.value], false));

const valueText = computed(() => {
  if (isNullOperator(field.value.relationalOperatorValue)) {
    return "";
  }

  if (isOrganizerType(field.value.type) || field.value.fieldChoices?.length) {
    const names = isOrganizerType(field.value.type)
      ? field.value.organizers.map(organizer => organizer.fullName || organizer.name)
      : field.value.values.map(value => field.value.fieldChoices?.find(choice => choice.value === value)?.label ?? String(value));

    if (!names.length) {
      return "…";
    }

    const shown = names.slice(0, MAX_NAMES).join(", ");
    return names.length > MAX_NAMES ? `${shown} +${names.length - MAX_NAMES}` : shown;
  }

  if (field.value.value === "" || field.value.value === null || field.value.value === undefined) {
    return "…";
  }

  return formatFieldValue(field.value, String(field.value.value));
});
</script>

<style scoped>
/* Long chips shrink to fit their row and cut off the text, so the close button stays visible */
.filter-chip {
  max-width: 100%;
}

.filter-chip :deep(.v-chip__content) {
  display: block;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.filter-chip__value {
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 16em;
}
</style>
