import { describe, expect, test } from "vitest";
import { parseQuantity } from "../parse-quantity";

describe("parseQuantity", () => {
  test.each([
    ["2", 2],
    ["1.25", 1.25],
    ["1,25", 1.25],
    [".5", 0.5],
    ["1.", 1],
    ["1/2", 0.5],
    ["3/2", 1.5],
    ["1 1/2", 1.5],
    ["  2  3 / 4 ", 2.75],
  ])("parses \"%s\" as %s", (text, expected) => {
    expect(parseQuantity(text)).toBe(expected);
  });

  test("returns null for empty text", () => {
    expect(parseQuantity("  ")).toBeNull();
  });

  test.each(["1/0", "0/0", "1 1/0", "1/", "/2", "1 1", "1 1/2 cups", "1.5/2", "1.000,5", "-1", ".", "abc", "9".repeat(400)])(
    "rejects \"%s\"",
    (text) => {
      expect(parseQuantity(text)).toBeUndefined();
    },
  );
});
