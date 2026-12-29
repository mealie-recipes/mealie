<template>
  <v-card class="ma-0" flat fluid>
    <v-card-text class="ma-0 pa-0">
      <v-form v-model="inputsValid" @submit.prevent>
        <VueDraggable
          v-model="fields"
          handle=".handle"
          :delay="250"
          :delay-on-touch-only="true"
          v-bind="{
            animation: 200,
            group: 'recipe-instructions',
            ghostClass: 'ghost',
          }"
          @start="drag = true"
          @end="onDragEnd"
        >
          <v-row
            v-for="(field, index) in fields"
            :key="field.id"
            class="d-flex flex-row flex-wrap mx-auto pb-2"
            :class="$vuetify.display.xs ? (Math.floor(index / 1) % 2 === 0 ? 'bg-dark' : 'bg-light') : ''"
            style="max-width: 100%;"
          >
            <!-- drag handle -->
            <v-col
              :cols="config.items.icon.cols(index)"
              :sm="config.items.icon.sm(index)"
              :class="$vuetify.display.smAndDown ? 'd-flex pa-0' : 'd-flex'"
            >
              <v-icon class="handle my-auto" :size="28" style="cursor: move;">
                {{ $globals.icons.arrowUpDown }}
              </v-icon>
            </v-col>

            <!-- and / or  -->
            <v-col
              v-if="index != 0 || $vuetify.display.smAndUp"
              :cols="config.items.logicalOperator.cols(index)"
              :sm="config.items.logicalOperator.sm(index)"
              :class="config.col.class"
            >
              <v-select
                v-if="index"
                :model-value="field.logicalOperator?.value"
                :items="[logOps.AND, logOps.OR]"
                item-title="label"
                item-value="value"
                variant="underlined"
                class="text-center"
                @update:model-value="setLogicalOperatorValue(field, index, $event as unknown as LogicalOperator)"
              />
            </v-col>

            <!-- left parenthesis -->
            <v-col
              v-if="showAdvanced"
              :cols="config.items.leftParens.cols(index)"
              :sm="config.items.leftParens.sm(index)"
              :class="config.col.class"
            >
              <v-select
                :model-value="field.leftParenthesis"
                :items="['', '(', '((', '(((']"
                variant="underlined"
                class="text-center"
                @update:model-value="setLeftParenthesisValue(field, index, $event)"
              />
            </v-col>

            <!-- field name -->
            <v-col
              :cols="config.items.fieldName.cols(index)"
              :sm="config.items.fieldName.sm(index)"
              :class="config.col.class"
            >
              <v-select
                :model-value="field.label"
                :items="fieldDefs"
                variant="underlined"
                item-title="label"
                item-value="label"
                class="text-center"
                @update:model-value="setField(index, $event)"
              />
            </v-col>

            <!-- relational operator -->
            <v-col
              :cols="config.items.relationalOperator.cols(index)"
              :sm="config.items.relationalOperator.sm(index)"
              :class="config.col.class"
            >
              <v-select
                v-if="field.type !== 'boolean'"
                :model-value="field.relationalOperatorValue?.value"
                :items="field.relationalOperatorChoices"
                item-title="label"
                item-value="value"
                variant="underlined"
                class="text-center"
                @update:model-value="updateRelationalOperator(field, $event as unknown as RelationalKeyword | RelationalOperator)"
              />
            </v-col>

            <!-- field value -->
            <v-col
              v-if="!isNullOperator(field.relationalOperatorValue)"
              :cols="config.items.fieldValue.cols(index)"
              :sm="config.items.fieldValue.sm(index)"
              :class="config.col.class"
            >
              <QueryFilterFieldValueInput
                :field="field"
                @update:value="setFieldValue(index, $event)"
                @update:values="setFieldValues(index, $event)"
                @update:organizers="setFieldOrganizers(index, $event)"
              />
            </v-col>

            <!-- right parenthesis -->
            <v-col
              v-if="showAdvanced"
              :cols="config.items.rightParens.cols(index)"
              :sm="config.items.rightParens.sm(index)"
              :class="config.col.class"
            >
              <v-select
                :model-value="field.rightParenthesis"
                :items="['', ')', '))', ')))']"
                variant="underlined"
                class="text-center"
                @update:model-value="setRightParenthesisValue(field, index, $event)"
              />
            </v-col>

            <!-- field actions -->
            <!-- kept on sm rows without a delete button so the columns line up -->
            <v-col
              v-if="!$vuetify.display.xs || index === fields.length - 1"
              :cols="config.items.fieldActions.cols(index)"
              :sm="config.items.fieldActions.sm(index)"
              :class="config.col.class"
            >
              <BaseButtonGroup
                v-if="!$vuetify.display.smAndDown || index === fields.length - 1"
                :buttons="[
                  {
                    icon: $globals.icons.delete,
                    text: $t('general.delete'),
                    event: 'delete',
                    disabled: fields.length === 1,
                  },
                ]"
                class="my-auto"
                @delete="removeField(index)"
              />
            </v-col>
          </v-row>
        </VueDraggable>
      </v-form>
    </v-card-text>
    <v-card-actions>
      <v-row fluid class="d-flex justify-end ma-2">
        <v-spacer />
        <v-checkbox
          v-model="showAdvanced"
          hide-details
          :label="$t('general.show-advanced')"
          class="my-auto mr-4"
          color="primary"
        />
        <BaseButton
          create
          :text="$t('general.add-field')"
          class="my-auto"
          @click="addField(fieldDefs[0]!)"
        />
      </v-row>
    </v-card-actions>
  </v-card>
</template>

<script setup lang="ts">
import { VueDraggable } from "vue-draggable-plus";
import { useDebounceFn } from "@vueuse/core";
import QueryFilterFieldValueInput from "~/components/Domain/QueryFilterFieldValueInput.vue";
import type {
  LogicalOperator,
  QueryFilterJSON,
  RelationalKeyword,
  RelationalOperator,
} from "~/lib/api/types/non-generated";
import { useOrganizerStores } from "~/composables/store";
import { type Field, type FieldDefinition, type FieldValue, type OrganizerBase, getDefaultFieldValue, useQueryFilterBuilder } from "~/composables/use-query-filter-builder";

const props = defineProps({
  fieldDefs: {
    type: Array as () => FieldDefinition[],
    required: true,
  },
  initialQueryFilter: {
    type: Object as () => QueryFilterJSON | null,
    default: null,
  },
});

const emit = defineEmits<{
  (event: "input", value: string | undefined): void;
  (event: "inputJSON", value: QueryFilterJSON | undefined): void;
}>();

const {
  logOps,
  buildQueryFilterString,
  fieldsFromJSON,
  fieldsToJSON,
  getFieldFromFieldDef,
  isOrganizerType,
  isNullOperator,
  updateRelationalOperator,
} = useQueryFilterBuilder();

const state = reactive({
  showAdvanced: false,
  qfValid: false,
  drag: false,
});
const { showAdvanced, drag } = toRefs(state);

const storeMap = useOrganizerStores(props.fieldDefs.map(fieldDef => fieldDef.type).filter(isOrganizerType));

function onDragEnd() {
  state.drag = false;
}

// add id to fields to prevent reactivity issues
type FieldWithId = Field & { id: number };
const fields = ref<FieldWithId[]>([]);

const uid = ref(1); // init uid to pass to fields
function useUid() {
  return uid.value++;
}
function addField(field: FieldDefinition) {
  fields.value.push({
    ...getFieldFromFieldDef(field),
    id: useUid(),
  });
}

function setField(index: number, fieldLabel: string) {
  const fieldDef = props.fieldDefs.find(fieldDef => fieldDef.label === fieldLabel);
  if (!fieldDef) {
    return;
  }

  const resetValue = (fieldDef.type !== fields.value[index]!.type) || (fieldDef.fieldChoices !== fields.value[index]!.fieldChoices);
  const updatedField = { ...fields.value[index], ...fieldDef };

  // we have to set this explicitly since it might be undefined
  updatedField.fieldChoices = fieldDef.fieldChoices;

  fields.value[index] = {
    ...getFieldFromFieldDef(updatedField, resetValue),
    id: fields.value[index]!.id, // keep the id
  };

  const defaultValue = getDefaultFieldValue(fields.value[index].type);
  if (defaultValue !== undefined) {
    fields.value[index].value = defaultValue;
  }
}

function setLeftParenthesisValue(field: FieldWithId, index: number, value: string) {
  fields.value[index]!.leftParenthesis = value;
}

function setRightParenthesisValue(field: FieldWithId, index: number, value: string) {
  fields.value[index]!.rightParenthesis = value;
}

function setLogicalOperatorValue(field: FieldWithId, index: number, value: LogicalOperator | undefined) {
  if (!value) {
    value = logOps.value.AND.value;
  }

  fields.value[index]!.logicalOperator = value ? logOps.value[value] : undefined;
}

function setFieldValue(index: number, value: FieldValue) {
  fields.value[index]!.value = value;
}

function setFieldValues(index: number, values: FieldValue[]) {
  fields.value[index]!.values = values;
}

function setFieldOrganizers(index: number, organizers: OrganizerBase[]) {
  fields.value[index]!.organizers = organizers;
  // Sync the values array with the organizers array
  fields.value[index]!.values = organizers.map(org => org.id?.toString() || "").filter(id => id);
}

function removeField(index: number) {
  fields.value.splice(index, 1);
}

// null until the inputs have been validated
const inputsValid = ref<boolean | null>(null);

function emitQueryFilter() {
  const qf = inputsValid.value === false ? "" : buildQueryFilterString(fields.value, state.showAdvanced);
  if (qf) {
    console.debug(`Set query filter: ${qf}`);
  }
  state.qfValid = !!qf;

  emit("input", qf || undefined);
  emit("inputJSON", qf ? fieldsToJSON(fields.value) : undefined);
}

watch(fields, useDebounceFn(emitQueryFilter, 500), { deep: true });
watch(() => inputsValid.value === false, emitQueryFilter);

function initFieldsError(error = "") {
  if (error) {
    console.error(error);
  }

  fields.value = [];
  if (props.fieldDefs.length) {
    addField(props.fieldDefs[0]!);
  }
}

async function initializeFields() {
  if (!props.initialQueryFilter?.parts?.length) {
    return initFieldsError();
  }

  let initFields: Field[];
  try {
    initFields = await fieldsFromJSON(props.initialQueryFilter, props.fieldDefs, storeMap);
  }
  catch (error) {
    return initFieldsError((error as Error).message);
  }

  if (!initFields.length) {
    return initFieldsError();
  }

  state.showAdvanced = initFields.some(field => field.leftParenthesis || field.rightParenthesis);
  fields.value = initFields.map(field => ({ ...field, id: useUid() }));
}

onMounted(async () => {
  try {
    await initializeFields();
  }
  catch (error) {
    initFieldsError(`Error initializing fields: ${(error || "").toString()}`);
  }
});

const config = computed(() => {
  const adv = state.showAdvanced;

  return {
    col: {
      class: "d-flex justify-center align-end py-0",
    },
    items: {
      icon: {
        cols: (_index: number) => 2,
        sm: (_index: number) => "auto",
        style: "width: fit-content;",
      },
      leftParens: {
        cols: (index: number) => (adv ? (index === 0 ? 2 : 0) : 0),
        sm: (_index: number) => (adv ? 1 : 0),
      },
      logicalOperator: {
        cols: (_index: number) => 0,
        // Fills the space left by the auto-width icon column
        sm: (_index: number) => true,
      },
      fieldName: {
        cols: (index: number) => {
          if (adv) return index === 0 ? 8 : 12;
          return index === 0 ? 10 : 12;
        },
        sm: (_index: number) => (adv ? 2 : 3),
      },
      relationalOperator: {
        cols: (_index: number) => 12,
        sm: (_index: number) => 2,
      },
      fieldValue: {
        cols: (index: number) => {
          const last = index === fields.value.length - 1;
          if (adv) return last ? 8 : 10;
          return last ? 10 : 12;
        },
        sm: (_index: number) => (adv ? 3 : 4),
      },
      rightParens: {
        cols: (index: number) => (adv ? (index === fields.value.length - 1 ? 2 : 0) : 0),
        sm: (_index: number) => (adv ? 1 : 0),
      },
      fieldActions: {
        cols: (index: number) => (index === fields.value.length - 1 ? 2 : 0),
        sm: (_index: number) => 1,
      },
    },
  };
});
</script>

<style scoped>
* {
  font-size: 1em;
  --bg-opactity: calc(var(--v-hover-opacity) * var(--v-theme-overlay-multiplier));
}

.bg-dark {
  background-color: rgba(0, 0, 0, var(--bg-opactity));
}

.bg-light {
  background-color: rgba(255, 255, 255, var(--bg-opactity));
}
</style>
