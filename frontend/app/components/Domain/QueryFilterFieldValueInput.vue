<template>
  <v-select
    v-if="field.fieldChoices"
    :model-value="field.values"
    :items="field.fieldChoices"
    item-title="label"
    item-value="value"
    multiple
    :variant="variant"
    @update:model-value="emit('update:values', $event)"
  />
  <v-text-field
    v-else-if="field.type === 'string'"
    :model-value="field.value"
    :variant="variant"
    @update:model-value="emit('update:value', $event)"
  />
  <v-number-input
    v-else-if="field.type === 'number'"
    :model-value="field.name === 'nutrition.calories_kcal' ? (typeof field.value === 'number' ? field.value : null) : field.value as number || 0"
    :variant="variant"
    inset
    :min="0"
    :max="field.name === 'nutrition.calories_kcal' ? 999999999.999999 : 5"
    :precision="null"
    @update:model-value="emit('update:value', $event)"
  />
  <v-checkbox
    v-else-if="field.type === 'boolean'"
    :model-value="field.value"
    @update:model-value="emit('update:value', $event!)"
  />
  <v-menu
    v-else-if="field.type === 'date'"
    v-model="datePicker"
    :close-on-content-click="false"
    transition="scale-transition"
    offset-y
    max-width="290px"
    min-width="auto"
  >
    <template #activator="{ props: activatorProps }">
      <v-text-field
        :model-value="$d(safeNewDate(field.value + 'T00:00:00'))"
        :variant="variant"
        color="primary"
        class="date-input"
        v-bind="activatorProps"
        readonly
      />
    </template>
    <v-date-picker
      :model-value="safeNewDate(field.value + 'T00:00:00')"
      hide-header
      :first-day-of-week="firstDayOfWeek"
      :local="$i18n.locale"
      @update:model-value="setDate"
    />
  </v-menu>
  <!--
    Relative dates are assumed to be negative intervals with a unit of days.
    The input is a *positive*, interpreted internally as a *negative* offset.
  -->
  <v-number-input
    v-else-if="field.type === 'relativeDate'"
    :model-value="parseRelativeDateOffset(field.value as string)"
    :suffix="$t('query-filter.dates.days-ago', parseRelativeDateOffset(field.value as string))"
    :variant="variant"
    density="compact"
    inset
    :min="0"
    :precision="0"
    class="date-input"
    @update:model-value="emit('update:value', `$NOW-${Math.abs($event)}d`)"
  />
  <RecipeTimeInput
    v-else-if="field.type === 'duration'"
    :seconds="field.value as number || null"
    hide-text
    class="w-100"
    @update:seconds="emit('update:value', $event ?? '')"
  />
  <RecipeOrganizerSelector
    v-else-if="isOrganizerType(field.type)"
    :key="field.type"
    :model-value="field.organizers"
    :selector-type="field.type"
    :show-add="false"
    :show-label="false"
    :show-icon="false"
    :variant="variant"
    @update:model-value="val => emit('update:organizers', (val || []) as OrganizerBase[])"
  />
</template>

<script setup lang="ts">
import { useHouseholdSelf } from "~/composables/use-households";
import RecipeOrganizerSelector from "~/components/Domain/Recipe/RecipeOrganizerSelector.vue";
import RecipeTimeInput from "~/components/Domain/Recipe/RecipeTimeInput.vue";
import { type Field, type FieldValue, type OrganizerBase, safeNewDate, toFilterDate, useQueryFilterBuilder } from "~/composables/use-query-filter-builder";

withDefaults(defineProps<{
  field: Field;
  variant?: "underlined" | "outlined";
}>(), {
  variant: "underlined",
});

const emit = defineEmits<{
  "update:value": [value: FieldValue];
  "update:values": [values: FieldValue[]];
  "update:organizers": [organizers: OrganizerBase[]];
}>();

const { household } = useHouseholdSelf();
const { placeholderKeywords, isOrganizerType } = useQueryFilterBuilder();

const firstDayOfWeek = computed(() => household.value?.preferences?.firstDayOfWeek || 0);
const datePicker = ref(false);

function setDate(value: Date | null) {
  datePicker.value = false;
  emit("update:value", value ? toFilterDate(value) : "");
}

/**
 * Parse a relative date string offset (e.g. $NOW-30d --> 30)
 *
 * Currently only values with a negative offset ('-') and a unit of days ('d') are supported
 */
function parseRelativeDateOffset(value: string): number {
  const defaultVal = 30;
  if (!value) {
    return defaultVal;
  }

  try {
    if (!value.startsWith(placeholderKeywords.value["$NOW"].value)) {
      return defaultVal;
    }

    const remainder = value.slice(placeholderKeywords.value["$NOW"].value.length);
    if (!remainder.startsWith("-")) {
      throw new Error("Invalid operator (not '-')");
    }

    if (remainder.slice(-1) !== "d") {
      throw new Error("Invalid unit (not 'd')");
    }

    // Slice off sign and unit
    return parseInt(remainder.slice(1, -1));
  }
  catch (error) {
    console.warn(`Unable to parse relative date offset from '${value}': ${error}`);
    return defaultVal;
  }
}
</script>

<style scoped>
.date-input :deep(input) {
  text-align: end;
  padding-right: 6px;
}

.date-input :deep(.v-field__field) {
  align-items: center;
}
</style>
