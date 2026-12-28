<template>
  <v-text-field
    ref="field"
    v-model="text"
    :rules="textRules"
    :inputmode="integer ? 'numeric' : 'decimal'"
    :readonly="readonly"
    :disabled="disabled"
    validate-on="blur invalid-input"
    autocomplete="off"
    @update:model-value="onInput"
    @update:focused="onFocused"
    @keydown.up.prevent="step(1)"
    @keydown.down.prevent="step(-1)"
    @keydown.enter="onEnter"
  >
    <template v-if="!hideControls" #append-inner>
      <!-- the arrow keys do the same for keyboard users, so the buttons stay out of the tab order -->
      <div class="number-controls" aria-hidden="true">
        <v-btn
          v-for="control in controls"
          :key="control.name"
          :data-testid="control.name"
          :disabled="disabled || readonly || nextValue(control.direction) === currentValue"
          variant="text"
          tabindex="-1"
          @mousedown.prevent
          @click.stop="step(control.direction)"
        >
          <v-icon :icon="control.icon" />
        </v-btn>
      </div>
    </template>
  </v-text-field>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { useLocale } from "vuetify";
import type { VTextField } from "vuetify/components/VTextField";
import { useGlobalI18n } from "~/composables/use-global-i18n";
import { formatNumber, parseNumber } from "~/lib/numbers";
import type { FormValidationRule } from "~/types/auto-forms";

type StepDirection = 1 | -1;

const props = withDefaults(defineProps<{
  min?: number;
  max?: number;
  /** Only accept whole numbers */
  integer?: boolean;
  /** Hides the up and down buttons. The arrow keys still work */
  hideControls?: boolean;
  /** Extra validation rules. They receive the number (or null when empty), not the text */
  rules?: FormValidationRule[];
  readonly?: boolean;
  disabled?: boolean;
}>(), {
  min: -Infinity,
  max: Infinity,
  rules: () => [],
});

/** Goes back to its value from before the edit while the text can't be read, so forms must validate before saving */
const model = defineModel<number | null>({ default: null });

const i18n = useGlobalI18n();
const { decimalSeparator, numericGroupSeparator } = useLocale();

const separators = computed(() => ({
  decimal: decimalSeparator.value,
  group: numericGroupSeparator.value,
}));

const controls: { name: string; icon: string; direction: StepDirection }[] = [
  { name: "increment", icon: "$collapse", direction: 1 },
  { name: "decrement", icon: "$expand", direction: -1 },
];

function modelText(): string {
  return model.value === null ? "" : formatNumber(model.value, separators.value);
}

const text = ref(modelText());

function readText(value: string | null): { value: number | null; error?: string } {
  if (!value?.trim()) {
    return { value: null };
  }

  const parsed = parseNumber(value, separators.value);
  if (parsed === null) {
    return { value: null, error: i18n.t("validators.invalid-number") };
  }
  if (props.integer && !Number.isInteger(parsed)) {
    return { value: null, error: i18n.t("validators.whole-number") };
  }
  if (parsed < props.min) {
    return { value: null, error: i18n.t("validators.min-value", { min: props.min }) };
  }
  if (parsed > props.max) {
    return { value: null, error: i18n.t("validators.max-value", { max: props.max }) };
  }
  return { value: parsed };
}

const textRules = computed(() => [
  (value: string | null) => readText(value).error ?? true,
  ...props.rules.map(rule => (value: string | null) => rule(readText(value).value)),
]);

const isFocused = ref(false);

let valueBeforeEdit = model.value;
let lastEmitted = valueBeforeEdit;

function emitValue(value: number | null) {
  lastEmitted = value;
  model.value = value;
}

function onInput(value: string | null) {
  const result = readText(value);
  // "1/" on the way to "1/2" must not leave the "1" behind
  emitValue(result.error ? valueBeforeEdit : result.value);

  // resetting a form empties the text, but the parent may not accept an empty value
  if (!value && !isFocused.value) {
    nextTick(() => text.value = modelText());
  }
}

const field = ref<VTextField | null>(null);

function onEnter(event: KeyboardEvent) {
  // Enter often saves, and the field only validates on blur
  if (readText(text.value).error) {
    event.preventDefault();
    event.stopImmediatePropagation();
    field.value?.validate();
  }
}

function onFocused(focused: boolean) {
  isFocused.value = focused;
  valueBeforeEdit = model.value;
  if (!focused && !readText(text.value).error) {
    text.value = modelText();
  }
}

/** A parent may store an empty field as 0, or round the value */
function isSameValue(a: number | null, b: number | null): boolean {
  return (a ?? 0).toFixed(3) === (b ?? 0).toFixed(3);
}

watch([model, separators], () => {
  // leave the text alone while the user is typing it
  if (isFocused.value && isSameValue(lastEmitted, model.value)) {
    return;
  }
  lastEmitted = valueBeforeEdit = model.value;
  text.value = modelText();
});

const currentValue = computed(() => {
  const result = readText(text.value);
  return result.error ? model.value : result.value;
});

function nextValue(direction: StepDirection): number {
  const next = currentValue.value === null ? 0 : currentValue.value + direction;
  // drops floating point noise, e.g. 1.1 - 1 = 0.10000000000000009
  return Math.min(props.max, Math.max(props.min, Number(next.toFixed(10))));
}

function step(direction: StepDirection) {
  if (props.disabled || props.readonly) {
    return;
  }
  const next = nextValue(direction);
  emitValue(next);
  text.value = formatNumber(next, separators.value);
}
</script>

<style scoped>
.number-controls {
  display: flex;
}

/* anything taller than 24px stretches compact underlined fields */
.number-controls .v-btn {
  min-width: 0;
  width: 20px;
  height: 24px;
  padding: 0;
  font-size: 14px;
}

@media (pointer: coarse) {
  .number-controls .v-btn {
    width: 24px;
    font-size: 16px;
  }
}
</style>
