<template>
  <BaseDialog
    v-model="open"
    :title="$t(mode === 'edit' ? 'meal-plan.edit-recurring-meal' : 'meal-plan.delete-recurring-meal')"
    :submit-text="$t(mode === 'edit' ? 'general.update' : 'general.delete')"
    :icon="$globals.icons.repeat"
    :color="mode === 'edit' ? 'primary' : 'error'"
    can-submit
    disable-submit-on-enter
    @submit="emit('submit', scope)"
  >
    <v-card-text>
      <v-radio-group v-model="scope" hide-details>
        <v-radio :label="$t('meal-plan.scope-this')" value="this" />
        <v-radio :label="$t('meal-plan.scope-following')" value="following" />
      </v-radio-group>
      <p v-if="scope === 'following'" class="mt-3">
        {{ $t(mode === 'edit' ? 'meal-plan.scope-replace-warning' : 'meal-plan.scope-delete-warning') }}
      </p>
    </v-card-text>
  </BaseDialog>
</template>

<script setup lang="ts">
import type { PlanSeriesScope } from "~/lib/api/types/meal-plan";

defineProps<{ mode: "edit" | "delete" }>();
const emit = defineEmits<{ submit: [scope: PlanSeriesScope] }>();
const open = defineModel<boolean>({ required: true });
const scope = ref<PlanSeriesScope>("this");
watch(open, (value) => {
  if (value) scope.value = "this";
});
</script>
