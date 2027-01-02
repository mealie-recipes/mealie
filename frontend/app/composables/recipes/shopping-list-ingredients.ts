import type { RecipeDraft, RecipeIngredient } from "~/lib/api/types/recipe";

type Recipe = Pick<RecipeDraft, "id" | "name" | "recipeIngredient">;

interface RecipeSection {
  recipeId: string;
  recipeName: string;
  recipeScale: number;
  optional: boolean;
  parentRecipe?: Pick<RecipeDraft, "name">;
  ingredients: { ingredient: RecipeIngredient; checked: boolean }[];
}

/** Keep optional portions separate so the user can select them without changing the required quantity. */
export function shoppingListRecipeSections(
  recipes: { recipe: Recipe; scale: number }[],
  householdSlug: string,
) {
  const sections = new Map<string, RecipeSection>();

  function addRecipe(
    recipe: Recipe,
    scale: number,
    optional = false,
    parentRecipe?: Pick<RecipeDraft, "name">,
  ) {
    if (!recipe.id || !recipe.recipeIngredient?.length) {
      return;
    }

    const key = `${recipe.id}:${optional}`;
    const existing = sections.get(key);
    if (existing) {
      existing.recipeScale += scale;
      if (existing.parentRecipe?.name !== parentRecipe?.name) {
        existing.parentRecipe = undefined;
      }
    }
    else {
      const ingredients = recipe.recipeIngredient.filter(ing => !ing.referencedRecipe).map(ingredient => ({
        ingredient,
        checked: !optional && !ingredient.optional && !ingredient.food?.householdsWithIngredientFood?.includes(householdSlug),
      }));
      sections.set(key, {
        recipeId: recipe.id,
        recipeName: recipe.name || "",
        recipeScale: scale,
        optional,
        parentRecipe,
        ingredients,
      });
    }

    // Each occurrence also contributes its scale to all descendants.
    for (const ingredient of recipe.recipeIngredient) {
      if (ingredient.referencedRecipe) {
        addRecipe(ingredient.referencedRecipe, scale * (ingredient.quantity || 1), optional || !!ingredient.optional, recipe);
      }
    }
  }

  for (const { recipe, scale } of recipes) {
    addRecipe(recipe, scale);
  }
  return [...sections.values()];
}
