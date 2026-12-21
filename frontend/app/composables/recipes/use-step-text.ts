import { useIngredientTextParser } from "./use-recipe-ingredients";
import type { RecipeIngredient, RecipeStep } from "~/lib/api/types/recipe";

const PLACEHOLDER = /\{([^{}\n]+)\}/g;
const PORTION = /^(.+):\s*(\d+(?:\.\d+)?)(?:\/(\d+))?$/;

function ingredientNames(ingredient: RecipeIngredient): string[] {
  const names = [ingredient.food?.name, ingredient.food?.pluralName, ingredient.referencedRecipe?.name]
    .filter((name): name is string => !!name);
  const withNote = ingredient.note ? names.map(name => `${name}, ${ingredient.note}`) : [];

  return [...names, ...withNote].map(name => name.trim().toLowerCase());
}

function findIngredients(name: string, ingredients: RecipeIngredient[]): RecipeIngredient[] {
  const search = name.trim().toLowerCase();
  return ingredients.filter(ingredient => ingredientNames(ingredient).includes(search));
}

/**
 * Two ingredients can share a name, such as butter for a crust and butter for its filling.
 * The step's linked ingredients then decide, and undefined means they could not.
 */
function resolveIngredient(name: string, ingredients: RecipeIngredient[], step: RecipeStep): RecipeIngredient | undefined {
  const matches = findIngredients(name, ingredients);
  if (matches.length <= 1) {
    return matches[0];
  }

  const linkedIds = new Set(step.ingredientReferences?.map(ref => ref.referenceId));
  const linked = matches.filter(ingredient => linkedIds.has(ingredient.referenceId));
  return linked.length === 1 ? linked[0] : undefined;
}

function parsePortion(numerator: string, denominator?: string): number | undefined {
  const portion = Number(numerator) / Number(denominator ?? 1);
  return portion > 0 && portion <= 1 ? portion : undefined;
}

/** The placeholder that shows this ingredient's amount, or undefined if the ingredient has no name to refer to. */
export function ingredientPlaceholder(ingredient: RecipeIngredient, ingredients: RecipeIngredient[]): string | undefined {
  const name = (ingredient.food?.name || ingredient.referencedRecipe?.name)?.trim();
  if (!name) {
    return undefined;
  }

  const candidates = [name, ...(ingredient.note ? [`${name}, ${ingredient.note.trim()}`] : [])]
    .filter(candidate => !/[{}\n]/.test(candidate));
  const chosen = candidates.find(candidate => findIngredients(candidate, ingredients).length === 1) ?? candidates[0];

  return chosen && `{${chosen}}`;
}

export function useStepText() {
  const { parseIngredientText } = useIngredientTextParser();

  /**
   * Replaces `{flour}` with the ingredient's scaled amount, and `{flour:1/2}` with that share of it.
   * A placeholder that does not resolve to one amount stays as written.
   */
  function renderStepText(step: RecipeStep, ingredients: RecipeIngredient[], scale = 1): string {
    return step.text.replace(PLACEHOLDER, (placeholder, content: string) => {
      let ingredient = resolveIngredient(content, ingredients, step);
      let portion: number | undefined = 1;

      if (!ingredient) {
        const [, name, numerator, denominator] = content.match(PORTION) ?? [];
        if (!name || !numerator) {
          return placeholder;
        }

        ingredient = resolveIngredient(name, ingredients, step);
        portion = parsePortion(numerator, denominator);
      }

      if (!ingredient || !portion || (portion < 1 && !ingredient.quantity)) {
        return placeholder;
      }

      return parseIngredientText({ ...ingredient, note: "" }, scale * portion);
    });
  }

  return { renderStepText };
}
