import { beforeEach, describe, expect, test, vi } from "vitest";
import { ingredientPlaceholder, useStepText } from "../use-step-text";
import { useLocales } from "~/composables/use-locales";
import type { RecipeIngredient, RecipeStep } from "~/lib/api/types/recipe";
import { makeRecipe } from "~/tests/factories";
// Shared with tests/unit_tests/services_tests/test_step_text.py
import { cases, ingredients as sharedIngredients } from "../../../../../tests/data/step_text_cases.json";

vi.mock("~/composables/use-locales");

const ingredients = sharedIngredients as RecipeIngredient[];
const [sugar, , , coldButter] = ingredients as [RecipeIngredient, RecipeIngredient, RecipeIngredient, RecipeIngredient];

function step(text: string, linked: string[] = []): RecipeStep {
  return { text, ingredientReferences: linked.map(referenceId => ({ referenceId })) };
}

describe("renderStepText", () => {
  let renderStepText: ReturnType<typeof useStepText>["renderStepText"];

  beforeEach(() => {
    vi.mocked(useLocales).mockReturnValue({
      locales: [{ value: "en-US", pluralFoodHandling: "without-unit" }],
      locale: { value: "en-US" },
    } as any);
    ({ renderStepText } = useStepText());
  });

  test.each(cases)("renders $text as $expected", ({ text, linked, expected }) => {
    expect(renderStepText(step(text, linked), ingredients)).toBe(expected);
  });

  test("scales whole and partial amounts", () => {
    expect(renderStepText(step("{sugar}, {sugar:1/4}, {eggs}"), ingredients, 2)).toBe("400 g Sugar, 100 g Sugar, 4 eggs");
  });

  test("renders a linked recipe by its name", () => {
    const stock: RecipeIngredient = { quantity: 2, referencedRecipe: makeRecipe({ name: "Chicken Stock" }) };
    expect(renderStepText(step("Pour in {chicken stock}"), [stock])).toBe("Pour in 2 Chicken Stock");
  });
});

describe("ingredientPlaceholder", () => {
  test("uses the food name, and adds the note only when the name is shared", () => {
    expect(ingredientPlaceholder(sugar, ingredients)).toBe("{Sugar}");
    expect(ingredientPlaceholder(coldButter, [sugar, coldButter])).toBe("{butter}");
    expect(ingredientPlaceholder(coldButter, ingredients)).toBe("{butter, cold}");
  });

  test("offers nothing for an ingredient without a usable name", () => {
    expect(ingredientPlaceholder({ note: "2 cups flour" }, ingredients)).toBeUndefined();
    expect(ingredientPlaceholder({ food: { name: "{odd}" } }, ingredients)).toBeUndefined();
  });
});
