import { describe, expect, test } from "vitest";
import { parseQuantity } from "../parse-quantity";

describe("parseQuantity", () => {
  test("plain numbers", () => {
    expect(parseQuantity("2")).toBe(2);
    expect(parseQuantity("0.5")).toBe(0.5);
  });

  test("fractions", () => {
    expect(parseQuantity("2/3")).toBeCloseTo(0.6667, 4);
    expect(parseQuantity("1/2")).toBe(0.5);
  });

  test("mixed numbers and unicode fractions", () => {
    expect(parseQuantity("1 1/2")).toBe(1.5);
    expect(parseQuantity("1½")).toBe(1.5);
    expect(parseQuantity("⅔")).toBeCloseTo(0.6667, 4);
  });

  test("invalid input", () => {
    expect(parseQuantity("1/0")).toBeNull();
    expect(parseQuantity("abc")).toBeNull();
    expect(parseQuantity("")).toBeNull();
  });
});
