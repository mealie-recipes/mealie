import { useLocale } from "vuetify";

export interface DecimalInputResult {
  text: string;
  cursor: number;
}

/**
 * Replaces a typed or pasted "." or "," with the decimal separator of the current locale.
 *
 * The iOS decimal keypad shows only the separator of the device region. When that is not the
 * separator of the Mealie locale (for example a Dutch region with an English UI), the number input
 * drops the key and the user cannot type a decimal.
 *
 * Returns the new input text and cursor position, or `null` when the input does not need a change
 * (no other separator, more than one, or a result that is not a plain decimal number).
 */
export function localizeDecimalInput(
  data: string,
  value: string,
  selectionStart: number,
  selectionEnd: number,
  decimalSeparator: string,
): DecimalInputResult | null {
  const otherSeparator = { ".": ",", ",": "." }[decimalSeparator];
  if (!otherSeparator || !data.includes(otherSeparator) || data.includes(decimalSeparator)) {
    return null;
  }
  if (data.indexOf(otherSeparator) !== data.lastIndexOf(otherSeparator)) {
    return null;
  }

  const localized = data.replace(otherSeparator, decimalSeparator);
  const text = value.slice(0, selectionStart) + localized + value.slice(selectionEnd);
  const plainDecimal = new RegExp(`^\\d*\\${decimalSeparator}?\\d*$`);
  if (!plainDecimal.test(text)) {
    return null;
  }

  return { text, cursor: selectionStart + localized.length };
}

/**
 * A `beforeinput` handler for `v-number-input` that accepts both "." and "," as the decimal
 * separator. Bind it in the capture phase (`@beforeinput.capture`), so that it runs before the
 * number input removes the other separator.
 */
export function useDecimalSeparatorInput() {
  const { decimalSeparator } = useLocale();

  function onBeforeInput(event: Event) {
    const input = event.target;
    if (!(event instanceof InputEvent) || !event.data || !(input instanceof HTMLInputElement)) {
      return;
    }

    const result = localizeDecimalInput(
      event.data,
      input.value,
      input.selectionStart ?? input.value.length,
      input.selectionEnd ?? input.value.length,
      decimalSeparator.value,
    );
    if (!result) {
      return;
    }

    event.preventDefault();
    event.stopPropagation();
    input.value = result.text;
    input.setSelectionRange(result.cursor, result.cursor);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }

  return { onBeforeInput };
}
