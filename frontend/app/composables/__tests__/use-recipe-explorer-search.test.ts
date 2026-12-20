import { describe, expect, test, vi } from "vitest";

vi.mock("~/composables/store", () => ({ useOrganizerStores: () => ({}) }));

const { legacyParamsToQueryFilter } = await import("../use-recipe-explorer-search");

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

test("adds calories only to recipe search", async () => {
  const { recipeSearchFields } = await import("../use-recipe-explorer-search");
  const base = [{ name: "rating", label: "Rating", type: "number" as const }];
  expect(recipeSearchFields(base, "Calories")).toEqual([
    ...base,
    { name: "nutrition.calories_kcal", label: "Calories", type: "number" },
  ]);
  expect(base).toHaveLength(1);
});
