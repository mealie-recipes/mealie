<template>
  <v-text-field
    :model-value="text"
    inputmode="decimal"
    autocomplete="off"
    hide-details="auto"
    :error-messages="showError ? $t('recipe.invalid-quantity') : undefined"
    @beforeinput.capture="onBeforeInput"
    @update:model-value="onInput"
    @update:focused="onFocused"
    @keydown.up.prevent.stop="step(1)"
    @keydown.down.prevent.stop="step(-1)"
  >
    <template #append-inner>
      <v-btn
        v-for="control in controls"
        :key="control.name"
        :data-testid="control.name"
        :icon="control.icon"
        :disabled="control.delta < 0 && quantity === 0"
        variant="text"
        size="small"
        density="compact"
        tabindex="-1"
        aria-hidden="true"
        @mousedown.prevent
        @click.stop="step(control.delta)"
      />
    </template>
  </v-text-field>
</template>

<script setup lang="ts">
import { ref, watch } from "vue";
import { useLocale } from "vuetify";
import { parseQuantity } from "~/composables/recipes/parse-quantity";
import { useDecimalSeparatorInput } from "~/composables/recipes/use-decimal-separator-input";

const quantity = defineModel<number | null>();

const { decimalSeparator } = useLocale();
const { onBeforeInput } = useDecimalSeparatorInput();

const controls = [
  { name: "decrement", icon: "$expand", delta: -1 },
  { name: "increment", icon: "$collapse", delta: 1 },
];

const text = ref(formatQuantity(quantity.value));
const showError = ref(false);

// invalid text restores this value, so that a partial entry such as "1 1/" does not save as 1
let quantityBeforeEdit = quantity.value;
// the model updates only after the parent renders, so the latest value is kept here
let currentQuantity = quantity.value;

function formatQuantity(value: number | null | undefined) {
  return value?.toString().replace(".", decimalSeparator.value) ?? "";
}

function setQuantity(value: number | null | undefined) {
  currentQuantity = value;
  quantity.value = value;
}

function showQuantity() {
  text.value = formatQuantity(currentQuantity);
  showError.value = false;
}

watch(quantity, (value) => {
  // a change that comes from this field must not replace the text while the user types
  if (value !== currentQuantity) {
    currentQuantity = value;
    quantityBeforeEdit = value;
    showQuantity();
  }
});

watch(decimalSeparator, showQuantity);

function onInput(value: string | null) {
  text.value = value ?? "";
  showError.value = false;
  const parsed = parseQuantity(text.value);
  setQuantity(parsed === undefined ? quantityBeforeEdit : parsed);
}

function onFocused(focused: boolean) {
  if (focused) {
    quantityBeforeEdit = currentQuantity;
  }
  else if (parseQuantity(text.value) === undefined) {
    showError.value = true;
  }
  else {
    showQuantity();
  }
}

function step(delta: number) {
  const next = currentQuantity == null ? 0 : Math.max(0, currentQuantity + delta);
  // removes floating-point noise, for example 1.1 - 1 = 0.10000000000000009
  setQuantity(Number(next.toPrecision(15)));
  quantityBeforeEdit = currentQuantity;
  showQuantity();
}
</script>
