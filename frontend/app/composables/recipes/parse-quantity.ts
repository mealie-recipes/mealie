export function parseQuantity(text: string): number | null | undefined {
  const value = text.trim();
  if (!value) {
    return null;
  }

  const mixed = value.match(/^(\d+)\s+(\d+)\s*\/\s*(\d+)$/);
  if (mixed) {
    const [, whole, numerator, denominator] = mixed;
    const wholeNumber = Number(whole);
    const numeratorNumber = Number(numerator);
    const denominatorNumber = Number(denominator);
    if (
      denominatorNumber === 0
      || !Number.isFinite(wholeNumber)
      || !Number.isFinite(numeratorNumber)
      || !Number.isFinite(denominatorNumber)
    ) {
      return undefined;
    }

    return wholeNumber + numeratorNumber / denominatorNumber;
  }

  const fraction = value.match(/^(\d+)\s*\/\s*(\d+)$/);
  if (fraction) {
    const [, numerator, denominator] = fraction;
    const numeratorNumber = Number(numerator);
    const denominatorNumber = Number(denominator);
    if (
      denominatorNumber === 0
      || !Number.isFinite(numeratorNumber)
      || !Number.isFinite(denominatorNumber)
    ) {
      return undefined;
    }

    return numeratorNumber / denominatorNumber;
  }

  if (/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(value)) {
    const quantity = Number(value);
    return Number.isFinite(quantity) ? quantity : undefined;
  }

  return undefined;
}
