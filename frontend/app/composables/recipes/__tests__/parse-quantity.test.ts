import { describe, expect, test } from "vitest";
import { parseQuantity } from "../parse-quantity";

describe("parseQuantity", () => {
  test.each([
    ["1 1/2", 1.5],
    ["2 3/4", 2.75],
    ["1/2", 0.5],
    ["2", 2],
    ["1.25", 1.25],
  ])("parses %s as %s", (text, expected) => {
    expect(parseQuantity(text)).toBe(expected);
  });

  test("treats an empty quantity as null", () => {
    expect(parseQuantity("  ")).toBeNull();
  });

  test.each(["1/0", "1 1/0", "1 1/2 extra", "-1", "1/", "9".repeat(400)])("rejects invalid input %s", (text) => {
    expect(parseQuantity(text)).toBeUndefined();
  });
});
