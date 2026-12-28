/**
 * Converts the text of a quantity field into a number. Accepts whole numbers, decimals with "." or ",",
 * fractions ("1/2") and mixed numbers ("1 1/2").
 *
 * Returns `null` for empty text, and `undefined` for text that is not a quantity.
 */
export function parseQuantity(text: string): number | null | undefined {
  const value = text.trim();
  if (!value) {
    return null;
  }

  let quantity: number | undefined;
  const fraction = value.match(/^(?:(\d+)\s+)?(\d+)\s*\/\s*(\d+)$/);
  if (fraction) {
    const [, whole = "0", numerator, denominator] = fraction;
    quantity = Number(whole) + Number(numerator) / Number(denominator);
  }
  else if (/^(?:\d+[.,]?\d*|[.,]\d+)$/.test(value)) {
    quantity = Number(value.replace(",", "."));
  }

  return Number.isFinite(quantity) ? quantity : undefined;
}
