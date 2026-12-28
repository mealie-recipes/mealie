export function normalizeMissingItemLimit(value: number | null | undefined): number {
  return Math.max(0, value ?? 0);
}

export interface RecipeFinderCriteria {
  foodCount: number;
  toolCount: number;
  queryFilter: string;
  includeFoodsOnHand: boolean;
}

/**
 * Returns true if the finder has criteria for a search.
 * If the user selects no foods and no tools, the finder uses the On Hand foods.
 */
export function hasSearchCriteria(criteria: RecipeFinderCriteria): boolean {
  return criteria.foodCount > 0 || criteria.toolCount > 0 || !!criteria.queryFilter || criteria.includeFoodsOnHand;
}
