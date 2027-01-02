import type { RecipeIngredient } from "~/lib/api/types/recipe";
import { useIngredientTextParser } from "~/composables/recipes";

function normalize(word: string): string {
  let normalizing = word;
  normalizing = removeTrailingPunctuation(normalizing);
  normalizing = removeStartingPunctuation(normalizing);
  return normalizing;
}

function removeTrailingPunctuation(word: string): string {
  const punctuationAtEnding = /\p{P}+$/u;
  return word.replace(punctuationAtEnding, "");
}

function removeStartingPunctuation(word: string): string {
  const punctuationAtBeginning = /^\p{P}+/u;
  return word.replace(punctuationAtBeginning, "");
}

function isBlackListedWord(word: string) {
  // Ignore matching blacklisted words when auto-linking - This is kind of a cludgey implementation. We're blacklisting common words but
  // other common phrases trigger false positives and I'm not sure how else to approach this. In the future I maybe look at looking directly
  // at the food variable and seeing if the food is in the instructions, but I still need to support those who don't want to provide the value
  // and only use the "notes" feature.
  const blackListedText: string[] = [
    "and",
    "the",
    "for",
    "with",
    "without",
  ];
  const blackListedRegexMatch = /\d/gm; // Match Any Number
  return blackListedText.includes(word) || word.match(blackListedRegexMatch);
}

const CJK = "[\\p{sc=Han}\\p{sc=Hiragana}\\p{sc=Katakana}\\p{sc=Hangul}ー]";
const cjkWords = new RegExp(`${CJK}{2,}`, "gu");
// for example "1개", "2 큰술", and "大さじ2"
const cjkAmounts = new RegExp(`(\\s${CJK}+)?\\p{N}\\s*${CJK}*`, "gu");

/**
 * Chinese and Japanese text has no spaces between words, and Korean adds particles to the end of a word.
 * For these languages, the text contains a word of the ingredient, but not as a separate word.
 */
function textContainsCjkIngredient(text: string, ingredient: RecipeIngredient): boolean {
  const name = ingredient.food?.name || (ingredient.note || "").replace(cjkAmounts, " ");
  return (name.toLowerCase().match(cjkWords) || []).some(word => text.includes(word));
}

export function useExtractIngredientReferences() {
  const { parseIngredientText } = useIngredientTextParser();

  function extractIngredientReferences(recipeIngredients: RecipeIngredient[], activeRefs: string[], text: string): Set<string> {
    function ingredientMatchesWord(ingredient: RecipeIngredient, word: string) {
      const searchText = parseIngredientText(ingredient);
      return searchText.toLowerCase().includes(word.toLowerCase());
    }

    const availableIngredients = recipeIngredients
      .filter(ingredient => ingredient.referenceId !== undefined)
      .filter(ingredient => !activeRefs.includes(ingredient.referenceId as string));

    const lowerCaseText = text.toLowerCase();
    const matchedCjkIngredientIds = availableIngredients
      .filter(ingredient => textContainsCjkIngredient(lowerCaseText, ingredient))
      .map(ingredient => ingredient.referenceId as string);

    const allMatchedIngredientIds: string[] = lowerCaseText
      .split(/\s/)
      .map(normalize)
      .filter(word => word.length > 2)
      .filter(word => !isBlackListedWord(word))
      .flatMap(word => availableIngredients.filter(ingredient => ingredientMatchesWord(ingredient, word)))
      .map(ingredient => ingredient.referenceId as string);
    //  deduplicate

    return new Set<string>([...allMatchedIngredientIds, ...matchedCjkIngredientIds]);
  }

  return {
    extractIngredientReferences,
  };
}
