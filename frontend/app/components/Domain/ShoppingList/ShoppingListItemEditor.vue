<template>
  <v-card variant="elevated" class="pa-2" border="primary s-lg opacity-100">
    <v-form ref="form" class="d-flex flex-column ga-3" @submit.prevent>
      <InputLabelType
        v-model="listItem.food"
        v-model:item-id="listItem.foodId!"
        :items="foods"
        :label="$t('shopping-list.food')"
        :icon="$globals.icons.foods"
        :autofocus="autoFocus === 'food'"
        create
        @create="createAssignFood"
      />
      <ShoppingListItemDetails
        v-model="listItem"
        :labels="labels"
        :units="units"
        @save="save"
      />
    </v-form>
    <v-card-actions class="justify-end pa-0">
      <BaseButtonGroup
        :buttons="[
          {
            icon: $globals.icons.delete,
            text: $t('general.delete'),
            event: 'delete',
          },
          {
            icon: $globals.icons.close,
            text: $t('general.cancel'),
            event: 'cancel',
          },
          {
            icon: $globals.icons.save,
            text: $t('general.save'),
            event: 'save',
          },
        ]"
        @save="save"
        @cancel="$emit('cancel')"
        @delete="$emit('delete')"
      />
    </v-card-actions>
  </v-card>
</template>

<script setup lang="ts">
import { useShoppingListItemEditor } from "~/composables/shopping-list-page/use-shopping-list-item-editor";
import type { ShoppingListItemOut } from "~/lib/api/types/household";
import type { MultiPurposeLabelOut } from "~/lib/api/types/labels";
import type { IngredientFoodOut, IngredientUnitOut } from "~/lib/api/types/recipe";
import type { VForm } from "~/types/auto-forms";
import ShoppingListItemDetails from "./ShoppingListItemDetails.vue";

// modelValue as reactive v-model
const listItem = defineModel<ShoppingListItemOut>({ required: true });

defineProps({
  labels: {
    type: Array as () => MultiPurposeLabelOut[],
    required: true,
  },
  units: {
    type: Array as () => IngredientUnitOut[],
    required: true,
  },
  foods: {
    type: Array as () => IngredientFoodOut[],
    required: true,
  },
});

const emit = defineEmits<{
  (e: "save" | "cancel" | "delete"): void;
}>();

const form = ref<VForm | null>(null);

async function save() {
  if ((await form.value?.validate())?.valid) {
    emit("save");
  }
}

const { createAssignFood } = useShoppingListItemEditor(listItem);

watch(
  () => listItem.value.quantity,
  (newQty) => {
    if (!newQty) {
      listItem.value.quantity = 0;
    }
  },
);

watch(
  () => listItem.value.food,
  (newFood) => {
    listItem.value.label = newFood?.label || null;
    listItem.value.labelId = listItem.value.label?.id || null;
  },
);

const autoFocus = computed(() => (!listItem.value.food && listItem.value.note ? "note" : "food"));
</script>
