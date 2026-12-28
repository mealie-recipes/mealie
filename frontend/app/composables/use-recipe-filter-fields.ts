import { Organizer } from "~/lib/api/types/non-generated";
import type { FieldDefinition } from "~/composables/use-query-filter-builder";
import { icons } from "~/lib/icons";
import { useLoggedInState } from "~/composables/use-logged-in-state";

/**
 * Names of all recipe fields that can be used in a recipe query filter.
 */
export type RecipeFilterFieldName
  = | "recipe_category.id"
    | "tags.id"
    | "recipe_ingredient.food.id"
    | "recipe_ingredient.food.label_id"
    | "tools.id"
    | "household_id"
    | "user_id"
    | "favorited_by.id"
    | "rating"
    | "nutrition.calories_kcal"
    | "total_time_seconds"
    | "last_made"
    | "created_at"
    | "updated_at";

/** The recipe fields listed in a filter chip menu unless a page picks its own. */
export const DEFAULT_RECIPE_MENU_FIELDS: RecipeFilterFieldName[] = [
  "recipe_category.id",
  "tags.id",
  "recipe_ingredient.food.id",
  "tools.id",
  "household_id",
  "user_id",
  "favorited_by.id",
  "rating",
  "total_time_seconds",
  "last_made",
];

export interface RecipeFilterFieldOptions {
  includeCalories?: boolean;
  /**
   * Fields to leave out in this context.
   *
   * Only exclude a field when the surrounding page already covers it in a way
   * that would conflict with a second filter for the same thing.
   */
  exclude?: RecipeFilterFieldName[];
}

/**
 * The single list of recipe fields offered by the query filter builder.
 *
 * Cookbooks, meal plan rules and the recipe finder all filter recipes, so they
 * share this list. A new filterable field only needs to be added here to show
 * up everywhere.
 */
export function useRecipeFilterFields(options: RecipeFilterFieldOptions = {}): FieldDefinition[] {
  const i18n = useI18n();
  const { isOwnGroup } = useLoggedInState();
  const excluded = new Set(options.exclude ?? []);

  // Users are private, so only members of the group can filter by them
  if (!isOwnGroup.value) {
    excluded.add("user_id");
    excluded.add("favorited_by.id");
  }

  const fields: (FieldDefinition & { name: RecipeFilterFieldName })[] = [
    {
      name: "recipe_category.id",
      label: i18n.t("category.categories"),
      type: Organizer.Category,
      icon: icons.categories,
    },
    {
      name: "tags.id",
      label: i18n.t("tag.tags"),
      type: Organizer.Tag,
      icon: icons.tags,
    },
    {
      name: "recipe_ingredient.food.id",
      label: i18n.t("recipe.ingredients"),
      type: Organizer.Food,
      icon: icons.foods,
    },
    {
      name: "recipe_ingredient.food.label_id",
      label: i18n.t("data-pages.foods.food-label"),
      type: Organizer.Label,
      icon: icons.tagArrowRight,
    },
    {
      name: "tools.id",
      label: i18n.t("tool.tools"),
      type: Organizer.Tool,
      icon: icons.potSteam,
    },
    {
      name: "household_id",
      label: i18n.t("household.households"),
      type: Organizer.Household,
      icon: icons.household,
    },
    {
      name: "user_id",
      label: i18n.t("general.owners"),
      type: Organizer.User,
      icon: icons.user,
    },
    {
      name: "favorited_by.id",
      label: i18n.t("general.favorites"),
      type: Organizer.User,
      icon: icons.heart,
    },
    {
      name: "rating",
      label: i18n.t("general.rating"),
      type: "number",
      icon: icons.star,
    },
    {
      name: "total_time_seconds",
      label: i18n.t("recipe.total-time"),
      type: "duration",
      icon: icons.clockOutline,
    },
    {
      name: "last_made",
      label: i18n.t("general.last-made"),
      type: "relativeDate",
      icon: icons.chefHat,
    },
    {
      name: "created_at",
      label: i18n.t("general.date-created"),
      type: "date",
      icon: icons.newBox,
    },
    {
      name: "updated_at",
      label: i18n.t("general.date-updated"),
      type: "date",
      icon: icons.update,
    },
  ];

  if (options.includeCalories) {
    fields.push({ name: "nutrition.calories_kcal", label: i18n.t("recipe.calories"), type: "number" });
  }

  return fields.filter(field => !excluded.has(field.name));
}
