<template>
  <v-card
    class="filter-editor"
    :min-width="$vuetify.display.xs ? undefined : 360"
    :max-width="$vuetify.display.xs ? undefined : 420"
  >
    <v-card-title class="text-subtitle-1 font-weight-bold pb-0">
      {{ field.label }}
    </v-card-title>
    <v-card-text class="d-flex flex-column ga-2 pt-2">
      <v-select
        :model-value="field.relationalOperatorValue.value"
        :items="field.relationalOperatorChoices"
        item-title="label"
        item-value="value"
        variant="underlined"
        density="compact"
        hide-details
        @update:model-value="setOperator"
      />
      <v-form ref="form" @submit.prevent>
        <QueryFilterFieldValueInput
          v-if="!isNullOperator(field.relationalOperatorValue)"
          :field="field"
          @update:value="field = { ...field, value: $event }"
          @update:values="field = { ...field, values: $event }"
          @update:organizers="setOrganizers"
        />
      </v-form>
    </v-card-text>
    <v-card-actions>
      <v-btn
        color="error"
        variant="text"
        @click="emit('remove')"
      >
        {{ $t("general.delete") }}
      </v-btn>
      <v-spacer />
      <v-btn
        color="primary"
        variant="text"
        @click="done"
      >
        {{ $t("general.done") }}
      </v-btn>
    </v-card-actions>
  </v-card>
</template>

<script setup lang="ts">
import QueryFilterFieldValueInput from "~/components/Domain/QueryFilterFieldValueInput.vue";
import { type Field, type OrganizerBase, useQueryFilterBuilder } from "~/composables/use-query-filter-builder";
import type { RelationalKeyword, RelationalOperator } from "~/lib/api/types/non-generated";
import type { VForm } from "~/types/auto-forms";

const field = defineModel<Field>("field", { required: true });

const emit = defineEmits<{
  remove: [];
  done: [];
}>();

const { isNullOperator, updateRelationalOperator } = useQueryFilterBuilder();

const form = ref<VForm | null>(null);

async function done() {
  if ((await form.value?.validate())?.valid) {
    emit("done");
  }
}

function setOperator(value: RelationalKeyword | RelationalOperator) {
  const updated = { ...field.value };
  updateRelationalOperator(updated, value);
  field.value = updated;
}

function setOrganizers(organizers: OrganizerBase[]) {
  field.value = {
    ...field.value,
    organizers,
    values: organizers.map(organizer => organizer.id?.toString() || "").filter(id => id),
  };
}
</script>
