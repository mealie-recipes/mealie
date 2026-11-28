<template>
  <div>
    <div
      v-for="(part, index) in parts"
      :key="index"
      class="d-flex flex-wrap align-center py-1"
      style="gap: 4px"
    >
      <span v-if="index && part.logicalOperator">{{ part.logicalOperator }}</span>
      <span v-if="part.leftParenthesis">{{ part.leftParenthesis }}</span>
      <strong>{{ part.label }}</strong>
      <span>{{ part.relationalOperator }}</span>
      <template v-if="part.organizers">
        <v-chip
          v-for="organizer in part.organizers"
          :key="organizer.id"
          label
          color="accent"
          size="small"
        >
          {{ organizer.name }}
        </v-chip>
      </template>
      <span v-else>{{ part.value }}</span>
      <span v-if="part.rightParenthesis">{{ part.rightParenthesis }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { QueryFilterJSON } from "~/lib/api/types/non-generated";
import { useOrganizerStores } from "~/composables/store";
import { type FieldDefinition, type OrganizerBase, useQueryFilterBuilder } from "~/composables/use-query-filter-builder";

const props = defineProps<{
  fieldDefs: FieldDefinition[];
  queryFilter?: QueryFilterJSON | null;
}>();

const { logOps, getRelOps, isOrganizerType, formatFieldValue } = useQueryFilterBuilder();

const storeMap = useOrganizerStores(props.fieldDefs.map(fieldDef => fieldDef.type).filter(isOrganizerType));

const parts = computed(() => (props.queryFilter?.parts || []).map((part) => {
  const fieldDef = props.fieldDefs.find(fieldDef => fieldDef.name === part.attributeName);
  const values = Array.isArray(part.value) ? part.value : (part.value ? [part.value] : []);
  const relOp = part.relationalOperator;

  let organizers: OrganizerBase[] | undefined;
  if (fieldDef && isOrganizerType(fieldDef.type)) {
    const items = storeMap[fieldDef.type]?.store.value ?? [];
    organizers = values.map((value) => {
      const item = items.find(item => item?.id?.toString() === value);
      const name = item?.fullName || item?.name;
      return { id: value, name: name || value };
    });
  }

  return {
    leftParenthesis: part.leftParenthesis,
    rightParenthesis: part.rightParenthesis,
    logicalOperator: part.logicalOperator ? logOps.value[part.logicalOperator]?.label : undefined,
    label: fieldDef?.label || part.attributeName,
    relationalOperator: relOp && fieldDef ? getRelOps(fieldDef.type).value[relOp]?.label : relOp,
    organizers,
    value: values.map(value => formatFieldValue(fieldDef, value)).join(", "),
  };
}));
</script>
