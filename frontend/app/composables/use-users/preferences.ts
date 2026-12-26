import { useLocalStorage } from "@vueuse/core";
import { ActivityKey } from "~/lib/api/types/activity";
import type { RegisteredParser, TimelineEventType } from "~/lib/api/types/recipe";
import type { QueryFilterJSON } from "~/lib/api/types/non-generated";

export interface UserPrintPreferences {
  imagePosition: string;
  showDescription: boolean;
  showLinkedIngredients: boolean;
  showNotes: boolean;
  showNutrition: boolean;
  showSubstitutions: boolean;
  expandChildRecipes: boolean;
}

export interface UserSearchQuery {
  recipe: string;
}

export enum ImagePosition {
  hidden = "hidden",
  left = "left",
  right = "right",
}

export type MealPlanViewMode = "weeks" | "days";

export interface UserMealPlanPreferences {
  /** "days" shows an arbitrary range of days and leaves out meals planned for a whole week */
  mode: MealPlanViewMode;
  numberOfDaysPast: number;
  numberOfDays: number;
  numberOfWeeksPast: number;
  /** Includes the current week */
  numberOfWeeks: number;
}

export interface UserRecipePreferences {
  orderBy: string;
  orderDirection: string;
  filterNull: boolean;
  sortIcon: string;
  useMobileCards: boolean;
}

export type ShoppingListNameFormat = "blank" | "day" | "iso";

export interface UserShoppingListPreferences {
  viewAllLists: boolean;
  newListName: ShoppingListNameFormat;
}

export interface UserTimelinePreferences {
  orderDirection: string;
  types: TimelineEventType[];
}

export interface UserParsingPreferences {
  parser: RegisteredParser;
  dontShowInfoPage: boolean;
}

export interface UserCookbooksPreferences {
  hideOtherHouseholds: boolean;
}

export interface UserRecipeFinderPreferences {
  foodIds: string[];
  toolIds: string[];
  queryFilter: string;
  queryFilterJSON: QueryFilterJSON;
  maxMissingFoods: number;
  maxMissingTools: number;
  includeFoodsOnHand: boolean;
  includeToolsOnHand: boolean;
  includeSubstitutions: boolean;
}

export interface UserRecipeCreatePreferences {
  importKeywordsAsTags: boolean;
  importCategories: boolean;
  stayInEditMode: boolean;
  parseRecipe: boolean;
  translateRecipe: boolean;
  createNewOrganizers: boolean;
}

export interface UserActivityPreferences {
  defaultActivity: ActivityKey;
}

export interface UserExperiencePreferences {
  lockScreen: boolean;
}

export function useUserMealPlanPreferences(): Ref<UserMealPlanPreferences> {
  const fromStorage = useLocalStorage(
    "meal-planner-preferences",
    {
      mode: "weeks" as MealPlanViewMode,
      numberOfDaysPast: 0,
      numberOfDays: 7,
      numberOfWeeksPast: 0,
      numberOfWeeks: 1,
    },
    { mergeDefaults: true },
  );

  return fromStorage;
}

export function useUserPrintPreferences(): Ref<UserPrintPreferences> {
  const fromStorage = useLocalStorage(
    "recipe-print-preferences",
    {
      imagePosition: "left" as ImagePosition,
      showDescription: true,
      showLinkedIngredients: false,
      showNotes: true,
      showNutrition: false,
      showSubstitutions: true,
      expandChildRecipes: false,
    },
    { mergeDefaults: true },
  );

  return fromStorage;
}

export function useUserSortPreferences(): Ref<UserRecipePreferences> {
  const { $globals } = useNuxtApp();

  const fromStorage = useLocalStorage(
    "recipe-section-preferences",
    {
      orderBy: "created_at",
      orderDirection: "desc",
      filterNull: false,
      sortIcon: $globals.icons.sortAlphabeticalAscending,
      useMobileCards: false,
    },
    { mergeDefaults: true },
  );

  return fromStorage;
}

export function useUserActivityPreferences(): Ref<UserActivityPreferences> {
  const fromStorage = useLocalStorage(
    "activity-preferences",
    {
      defaultActivity: ActivityKey.RECIPES,
    },
    { mergeDefaults: true },
  );

  return fromStorage;
}

export function useUserSearchQuery(): Ref<UserSearchQuery> {
  const fromStorage = useLocalStorage(
    "search-query",
    {
      recipe: "",
    },
    { mergeDefaults: true },
  );

  return fromStorage;
}

export function useShoppingListPreferences(): Ref<UserShoppingListPreferences> {
  const fromStorage = useLocalStorage(
    "shopping-list-preferences",
    {
      viewAllLists: false,
      newListName: "blank" as ShoppingListNameFormat,
    },
    { mergeDefaults: true },
  );

  return fromStorage;
}

export function useTimelinePreferences(): Ref<UserTimelinePreferences> {
  const fromStorage = useLocalStorage(
    "timeline-preferences",
    {
      orderDirection: "asc",
      types: ["info", "system", "comment"] as TimelineEventType[],
    },
    { mergeDefaults: true },
  );

  return fromStorage;
}

/**
 * @param defaultParser used only when no preference has been stored yet. Callers that know the
 * user's locale can pass a parser better suited to it, since the natural language parser is
 * trained on English recipes.
 */
export function useParsingPreferences(defaultParser: RegisteredParser = "nlp" as RegisteredParser): Ref<UserParsingPreferences> {
  const fromStorage = useLocalStorage(
    "parsing-preferences",
    {
      parser: defaultParser,
      dontShowInfoPage: false,
    },
    { mergeDefaults: true },
  );

  return fromStorage;
}

export function useCookbookPreferences(): Ref<UserCookbooksPreferences> {
  const fromStorage = useLocalStorage(
    "cookbook-preferences",
    {
      hideOtherHouseholds: false,
    },
    { mergeDefaults: true },
  );

  return fromStorage;
}

export function useRecipeFinderPreferences(): Ref<UserRecipeFinderPreferences> {
  const fromStorage = useLocalStorage(
    "recipe-finder-preferences",
    {
      foodIds: [],
      toolIds: [],
      queryFilter: "",
      queryFilterJSON: { parts: [] } as QueryFilterJSON,
      maxMissingFoods: 20,
      maxMissingTools: 20,
      includeFoodsOnHand: true,
      includeToolsOnHand: true,
      includeSubstitutions: true,
    },
    { mergeDefaults: true },
  );

  return fromStorage;
}

export function useRecipeCreatePreferences(): Ref<UserRecipeCreatePreferences> {
  const fromStorage = useLocalStorage(
    "recipe-create-preferences",
    {
      importKeywordsAsTags: false,
      importCategories: false,
      stayInEditMode: false,
      parseRecipe: true,
      translateRecipe: false,
      createNewOrganizers: false,
    },
    { mergeDefaults: true },
  );

  return fromStorage;
}

export function useUserExperiencePreferences(): Ref<UserExperiencePreferences> {
  const fromStorage = useLocalStorage(
    "user-experience-preferences",
    {
      lockScreen: true,
    },
    { mergeDefaults: true },
  );

  return fromStorage;
}
