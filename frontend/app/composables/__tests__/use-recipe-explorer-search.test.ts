import { describe, expect, test, vi } from "vitest";
import type { Field } from "~/composables/use-query-filter-builder";

vi.mock("~/composables/store", () => ({ useOrganizerStores: () => ({}) }));

const { isAdvancedFilter, legacyParamsToQueryFilter } = await import("../use-recipe-explorer-search");

function field(name: string, extra: object = {}) {
  return { name, label: name, type: "number", value: 1, values: [], organizers: [], ...extra } as unknown as Field;
}

describe("legacyParamsToQueryFilter", () => {
  test("converts organizer params, honoring require-all flags", () => {
    expect(legacyParamsToQueryFilter({
      tags: ["t1", "t2"],
      requireAllTags: "true",
      categories: "c1",
      households: ["h1"],
      search: "chicken",
    })).toEqual({
      parts: [
        { attributeName: "recipe_category.id", logicalOperator: undefined, relationalOperator: "IN", value: ["c1"] },
        { attributeName: "tags.id", logicalOperator: "AND", relationalOperator: "CONTAINS ALL", value: ["t1", "t2"] },
        { attributeName: "household_id", logicalOperator: "AND", relationalOperator: "IN", value: ["h1"] },
      ],
    });
  });

  test("returns nothing when there are no legacy filter params", () => {
    expect(legacyParamsToQueryFilter({ search: "chicken", requireAllFoods: "true", queryFilter: "rating >= 4" })).toBeNull();
  });
});

describe("isAdvancedFilter", () => {
  test("shows AND rules for different fields as chips", () => {
    expect(isAdvancedFilter([field("rating"), field("total_time_seconds", { logicalOperator: { value: "AND" } })])).toBe(false);
  });

  test.each([
    ["an OR", [field("rating"), field("total_time_seconds", { logicalOperator: { value: "OR" } })]],
    ["grouping", [field("rating", { leftParenthesis: "(" }), field("total_time_seconds", { rightParenthesis: ")" })]],
    ["the same field twice", [field("rating"), field("rating")]],
  ])("needs the builder for %s", (_, fields) => {
    expect(isAdvancedFilter(fields)).toBe(true);
  });
});
