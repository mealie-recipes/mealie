import { describe, expect, it } from "vitest";

import { hasSearchCriteria, normalizeMissingItemLimit } from "./recipe-finder";

describe("normalizeMissingItemLimit", () => {
  it("preserves non-negative limits", () => {
    expect(normalizeMissingItemLimit(0)).toBe(0);
    expect(normalizeMissingItemLimit(20)).toBe(20);
  });

  it("clamps negative limits to zero", () => {
    expect(normalizeMissingItemLimit(-1)).toBe(0);
  });

  it("normalizes an empty input to zero", () => {
    expect(normalizeMissingItemLimit(null)).toBe(0);
    expect(normalizeMissingItemLimit(undefined)).toBe(0);
  });
});

describe("hasSearchCriteria", () => {
  const nothing = { foodCount: 0, toolCount: 0, queryFilter: "", includeFoodsOnHand: false };

  it("has nothing to search with when nothing is picked and On Hand foods are off", () => {
    expect(hasSearchCriteria(nothing)).toBe(false);
  });

  it("searches On Hand foods when nothing is picked", () => {
    expect(hasSearchCriteria({ ...nothing, includeFoodsOnHand: true })).toBe(true);
  });

  it("searches picked foods, picked tools or a filter", () => {
    expect(hasSearchCriteria({ ...nothing, foodCount: 1 })).toBe(true);
    expect(hasSearchCriteria({ ...nothing, toolCount: 1 })).toBe(true);
    expect(hasSearchCriteria({ ...nothing, queryFilter: "name IS NOT NULL" })).toBe(true);
  });
});
