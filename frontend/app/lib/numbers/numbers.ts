export interface NumberSeparators {
  decimal: string;
  group: string;
}

const MAX_DECIMALS = 6;

const FRACTION = /^(?:(\d+) )?(\d+) ?\/ ?(\d+)$/;
const FRACTION_CHARACTERS = /[¼-¾⅐-⅞]/g;

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function normalizeSpaces(text: string): string {
  return text.replace(/\s+/g, " ");
}

function parseFraction(text: string): number | null {
  const match = FRACTION.exec(text);
  if (!match) {
    return null;
  }

  const [, whole = "0", numerator, denominator] = match;
  if (Number(denominator) === 0) {
    return null;
  }
  return Number((Number(whole) + Number(numerator) / Number(denominator)).toFixed(MAX_DECIMALS));
}

function parseDecimal(text: string, separators: NumberSeparators): number | null {
  const decimal = escapeRegExp(separators.decimal);
  const group = escapeRegExp(normalizeSpaces(separators.group));

  // a leading zero rules out thousands, so "0,125" is a decimal even where "," groups digits
  const grouped = new RegExp(`^[1-9]\\d{0,2}(?:${group}\\d{3})+(?:${decimal}\\d*)?$`);
  if (group && grouped.test(text)) {
    return Number(text.replaceAll(normalizeSpaces(separators.group), "").replace(separators.decimal, "."));
  }

  // "." and "," are both decimal separators here: phone keypads offer the one from the device
  // region, which can differ from the one the Mealie locale uses
  const plain = new RegExp(`^(\\d*)(?:(?:[.,]|${decimal})(\\d*))?$`).exec(text);
  if (!plain || !(plain[1] || plain[2])) {
    return null;
  }
  return Number(`${plain[1] || "0"}.${plain[2] || "0"}`);
}

/**
 * Reads a number the way people write them: "1.5", "1,5", "1,000", "1/2", "1 1/2", "1½".
 * Returns null for anything that isn't a complete number.
 */
export function parseNumber(text: string, separators: NumberSeparators): number | null {
  const normalized = normalizeSpaces(
    text
      .replace(FRACTION_CHARACTERS, character => ` ${character.normalize("NFKD")}`)
      .replaceAll("⁄", "/")
      .replaceAll("−", "-"),
  ).trim();

  const isNegative = normalized.startsWith("-");
  const unsigned = isNegative ? normalized.slice(1).trimStart() : normalized;

  const value = parseFraction(unsigned) ?? parseDecimal(unsigned, separators);
  if (value === null || !Number.isFinite(value)) {
    return null;
  }
  return isNegative && value !== 0 ? -value : value;
}

/**
 * Formats a number for editing: no thousands separators, and long decimals are rounded for display.
 */
export function formatNumber(value: number, separators: NumberSeparators): string {
  return new Intl.NumberFormat("en-US", {
    useGrouping: false,
    maximumFractionDigits: MAX_DECIMALS,
  }).format(value).replace(".", separators.decimal);
}
