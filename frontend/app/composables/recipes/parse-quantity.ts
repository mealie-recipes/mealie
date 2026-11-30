const UNICODE_FRACTIONS: Record<string, number> = {
  "½": 1 / 2, "⅓": 1 / 3, "⅔": 2 / 3, "¼": 1 / 4, "¾": 3 / 4,
  "⅕": 1 / 5, "⅖": 2 / 5, "⅗": 3 / 5, "⅘": 4 / 5,
  "⅙": 1 / 6, "⅚": 5 / 6, "⅛": 1 / 8, "⅜": 3 / 8, "⅝": 5 / 8, "⅞": 7 / 8,
};

/**
 * Parses "2/3", "1 1/2", "1½", "0.5", "2" into a number.
 * Returns null if the input is not a valid quantity.
 */
export function parseQuantity(input: string): number | null {
  const text = input.trim();
  if (text === "") return null;

  // plain decimal or integer: "2", "0.5", ".5"
  if (/^(\d+\.?\d*|\.\d+)$/.test(text)) return Number(text);

  // simple fraction: "2/3"
  let m = text.match(/^(\d+)\s*\/\s*(\d+)$/);
  if (m) {
    const den = Number(m[2]);
    return den === 0 ? null : Number(m[1]) / den;
  }

  // mixed number: "1 1/2"
  m = text.match(/^(\d+)\s+(\d+)\s*\/\s*(\d+)$/);
  if (m) {
    const den = Number(m[3]);
    return den === 0 ? null : Number(m[1]) + Number(m[2]) / den;
  }

  // unicode fraction, optionally with a whole part: "½", "1½", "1 ½"
  m = text.match(/^(\d+)?\s*([½⅓⅔¼¾⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞])$/);
  if (m) return (m[1] ? Number(m[1]) : 0) + UNICODE_FRACTIONS[m[2]];

  return null;
}
