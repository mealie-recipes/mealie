<template>
  <div class="filter-row">
    <v-menu location="bottom start">
      <template #activator="{ props: menuProps }">
        <v-btn
          v-bind="menuProps"
          size="small"
          color="accent"
          :prepend-icon="$globals.icons.filter"
        >
          {{ $t("search.add-filter") }}
        </v-btn>
      </template>
      <v-list density="compact">
        <template v-if="!isAdvanced">
          <v-list-item
            v-for="fieldDef in pickableFieldDefs"
            :key="fieldDef.name"
            :title="fieldDef.label"
            :prepend-icon="fieldDef.icon"
            :append-icon="fieldIndex(fieldDef) >= 0 ? $globals.icons.check : undefined"
            :active="fieldIndex(fieldDef) >= 0"
            slim
            @click="selectField(fieldDef)"
          />
          <v-divider />
        </template>
        <v-list-item
          :title="$t('search.advanced')"
          :prepend-icon="$globals.icons.cog"
          slim
          @click="openAdvanced"
        />
      </v-list>
    </v-menu>
    <div
      v-if="fields.length"
      class="filter-chips"
    >
      <v-tooltip
        v-if="isAdvanced"
        location="bottom"
      >
        <template #activator="{ props: tooltipProps }">
          <v-chip
            v-bind="tooltipProps"
            color="accent"
            variant="tonal"
            closable
            :prepend-icon="$globals.icons.filter"
            @click="openAdvanced"
            @click:close="fields = []"
          >
            <span class="font-weight-bold text-high-emphasis">{{ $t("search.custom-filter") }}</span>
            <span class="ml-1 text-medium-emphasis">({{ fields.length }})</span>
          </v-chip>
        </template>
        <QueryFilterSummary
          :field-defs="fieldDefs"
          :query-filter="fieldsToJSON(fields)"
        />
      </v-tooltip>
      <RecipeExplorerPageFilterChip
        v-for="(field, index) in fields"
        v-else
        :key="index"
        v-model:open="openChips[index]"
        :field="field"
        @update:field="setField(index, $event)"
        @remove="removeField(index)"
      />
    </div>

    <BaseDialog
      v-model="advanced.open"
      :title="$t('search.advanced')"
      :icon="$globals.icons.filter"
      width="100%"
      max-width="1100px"
      :submit-disabled="!advanced.valid"
      can-confirm
      @confirm="saveAdvanced"
    >
      <v-card-text>
        <QueryFilterBuilder
          :key="advanced.key"
          :initial-query-filter="advanced.initial"
          :field-defs="fieldDefs"
          @input="advanced.valid = !!$event"
          @input-j-s-o-n="advanced.json = $event"
        />
      </v-card-text>
    </BaseDialog>
  </div>
</template>

<script setup lang="ts">
import RecipeExplorerPageFilterChip from "./RecipeExplorerPageFilterChip.vue";
import QueryFilterBuilder from "~/components/Domain/QueryFilterBuilder.vue";
import QueryFilterSummary from "~/components/Domain/QueryFilterSummary.vue";
import { useOrganizerStores } from "~/composables/store";
import { type Field, type FieldDefinition, safeNewDate, useQueryFilterBuilder } from "~/composables/use-query-filter-builder";
import { isAdvancedFilter } from "~/composables/use-recipe-explorer-search";
import { Organizer, type QueryFilterJSON } from "~/lib/api/types/non-generated";

const props = defineProps<{
  fieldDefs: FieldDefinition[];
}>();

const fields = defineModel<Field[]>("fields", { required: true });

const { buildQueryFilterString, fieldsFromJSON, fieldsToJSON, getFieldFromFieldDef, isOrganizerType } = useQueryFilterBuilder();
const stores = useOrganizerStores(props.fieldDefs.map(fieldDef => fieldDef.type).filter(isOrganizerType));

const openChips = ref<boolean[]>([]);

const isAdvanced = computed(() => isAdvancedFilter(fields.value));

/** Filtering by household only makes sense when the group has more than one. */
const pickableFieldDefs = computed(() => props.fieldDefs.filter(fieldDef =>
  fieldDef.type !== Organizer.Household || (stores[Organizer.Household]?.store.value.length ?? 0) > 1,
));

function defaultValue(field: Field): Field["value"] {
  switch (field.type) {
    case "date": {
      const today = safeNewDate("");
      return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
    }
    case "relativeDate":
      return "$NOW-30d";
    case "duration":
      return 30 * 60;
    default:
      return field.value;
  }
}

function fieldIndex(fieldDef: FieldDefinition): number {
  return fields.value.findIndex(field => field.name === fieldDef.name);
}

/** Each field gets one chip; picking a field that already has one opens it instead of adding another. */
async function selectField(fieldDef: FieldDefinition) {
  if (fieldIndex(fieldDef) < 0) {
    const field = getFieldFromFieldDef(fieldDef);
    field.value = defaultValue(field);
    fields.value = [...fields.value, field];
  }

  // The parent passes the new list back and renders the new chip's activator by the next tick
  await nextTick();
  const index = fieldIndex(fieldDef);
  openChips.value = fields.value.map((_, i) => i === index);
}

function setField(index: number, field: Field) {
  fields.value = fields.value.map((existing, i) => (i === index ? field : existing));
}

function removeField(index: number) {
  fields.value = fields.value.filter((_, i) => i !== index);
  openChips.value = [];
}

const advanced = reactive({
  open: false,
  key: 0,
  valid: false,
  initial: null as QueryFilterJSON | null,
  json: undefined as QueryFilterJSON | undefined,
});

function openAdvanced() {
  const complete = isAdvanced.value ? fields.value : fields.value.filter(field => !!buildQueryFilterString([field], false));
  advanced.initial = fieldsToJSON(complete);
  advanced.json = advanced.initial;
  advanced.key++;
  advanced.open = true;
}

async function saveAdvanced() {
  if (!advanced.json) {
    return;
  }

  try {
    fields.value = await fieldsFromJSON(advanced.json, props.fieldDefs, stores);
  }
  catch (error) {
    console.error(error);
  }
}
</script>

<style scoped>
/* The add button and chip area join the parent search row, so they share a line with sort and settings */
.filter-row {
  display: contents;
}

.filter-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  flex: 1 1 0;
  min-width: 0;
}

/* On phones the chips get their own line below the buttons */
@media (max-width: 599.98px) {
  .filter-chips {
    order: 1;
    flex-basis: 100%;
  }
}
</style>
