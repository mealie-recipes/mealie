<template>
  <v-radio-group v-model="ends" :label="$t('meal-plan.repeat-ends')" :disabled="disabled" inline hide-details>
    <v-radio :label="$t('meal-plan.repeat-never')" :value="false" />
    <v-radio :label="$t('meal-plan.repeat-on-date')" :value="true" />
  </v-radio-group>
  <v-text-field
    v-if="ends"
    v-model="until"
    type="date"
    :min="minDate"
    :disabled="disabled"
    :label="$t('meal-plan.repeat-end-date')"
    hide-details
  />
</template>

<script setup lang="ts">
defineProps<{ minDate: string; disabled?: boolean }>();
const ends = defineModel<boolean>("ends", { required: true });
const until = defineModel<string>("until", { required: true });
</script>
