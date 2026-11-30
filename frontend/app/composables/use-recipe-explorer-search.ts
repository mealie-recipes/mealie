import { watchDebounced } from "@vueuse/shared";
import type { LocationQuery } from "vue-router";
import type { CategoryOut, TagOut, ToolOut } from "~/lib/api/types/recipe";
import type { QueryFilterJSON, QueryFilterJSONPart } from "~/lib/api/types/non-generated";
import type { RecipeSearchQuery } from "~/lib/api/user/recipes/recipe";
import { useOrganizerStores } from "~/composables/store";
import { useLoggedInState } from "~/composables/use-logged-in-state";
import { useUserSearchQuery, useUserSortPreferences } from "~/composables/use-users/preferences";
import {
  type Field,
  type FieldDefinition,
  useQueryFilterBuilder,
} from "~/composables/use-query-filter-builder";
import { type RecipeFilterFieldName, useRecipeFilterFields } from "~/composables/use-recipe-filter-fields";

/**
 * Whether the filter can't be shown as one chip per field: it uses OR, grouping,
 * or more than one rule for the same field.
 */
export function isAdvancedFilter(fields: Field[]): boolean {
  const names = new Set(fields.map(field => field.name));
  return names.size < fields.length || fields.some((field, index) =>
    (index > 0 && field.logicalOperator?.value === "OR") || !!field.leftParenthesis || !!field.rightParenthesis,
  );
}

/**
 * Filters used to be separate `?tags=...&requireAllTags=true` style params. Convert those
 * to query filter parts so old links and saved searches keep working.
 */
export function legacyParamsToQueryFilter(query: LocationQuery): QueryFilterJSON | null {
  const legacyFields: { param: string; requireAll?: string; attributeName: RecipeFilterFieldName }[] = [
    { param: "categories", requireAll: "requireAllCategories", attributeName: "recipe_category.id" },
    { param: "tags", requireAll: "requireAllTags", attributeName: "tags.id" },
    { param: "tools", requireAll: "requireAllTools", attributeName: "tools.id" },
    { param: "foods", requireAll: "requireAllFoods", attributeName: "recipe_ingredient.food.id" },
    { param: "households", attributeName: "household_id" },
  ];

  const parts: QueryFilterJSONPart[] = [];
  for (const { param, requireAll, attributeName } of legacyFields) {
    const raw = query[param];
    const ids = (Array.isArray(raw) ? raw : [raw]).filter((id): id is string => !!id);
    if (!ids.length) {
      continue;
    }

    parts.push({
      attributeName,
      logicalOperator: parts.length ? "AND" : undefined,
      relationalOperator: requireAll && query[requireAll] === "true" ? "CONTAINS ALL" : "IN",
      value: ids,
    });
  }

  return parts.length ? { parts } : null;
}

const LEGACY_PARAMS = [
  "categories",
  "tags",
  "tools",
  "foods",
  "households",
  "requireAllCategories",
  "requireAllTags",
  "requireAllTools",
  "requireAllFoods",
];

const ORGANIZER_FIELDS: Record<string, RecipeFilterFieldName> = {
  categories: "recipe_category.id",
  tags: "tags.id",
  tools: "tools.id",
};

interface RecipeExplorerSearchState {
  state: Ref<{
    auto: boolean;
    ready: boolean;
    search: string;
    orderBy: string;
    orderDirection: "asc" | "desc";
    randomSeed: number;
  }>;
  fieldDefs: FieldDefinition[];
  filterFields: Ref<Field[]>;
  passedQueryWithSeed: ComputedRef<RecipeSearchQuery & { _searchSeed: string }>;
  search: () => Promise<void>;
  reset: () => void;
  toggleOrderDirection: () => void;
  setOrderBy: (value: string) => void;
  setRandomOrderBy: () => void;
  filterItems: (item: CategoryOut | TagOut | ToolOut, urlPrefix: string) => void;
  initialize: () => Promise<void>;
}

// Memo storage for singleton instances
const memo: Record<string, RecipeExplorerSearchState> = {};

function createRecipeExplorerSearchState(): RecipeExplorerSearchState {
  const router = useRouter();
  const route = useRoute();

  const { isOwnGroup } = useLoggedInState();
  const searchQuery = useUserSearchQuery();
  const sortPreferences = useUserSortPreferences();
  const { buildQueryFilterString, fieldsFromJSON, getFieldFromFieldDef, isOrganizerType, parseQueryFilterString } = useQueryFilterBuilder();

  // Users are private, so only members of the group can filter by them
  const fieldDefs = useRecipeFilterFields({ exclude: isOwnGroup.value ? [] : ["user_id"] });
  const stores = useOrganizerStores(fieldDefs.map(fieldDef => fieldDef.type).filter(isOrganizerType));

  const queryDefaults = {
    search: "",
    orderBy: "created_at",
    orderDirection: "desc" as "asc" | "desc",
  };

  const state = ref({
    auto: true,
    ready: false,
    search: queryDefaults.search,
    orderBy: queryDefaults.orderBy,
    orderDirection: queryDefaults.orderDirection,
    randomSeed: 0,
  });

  const filterFields = ref<Field[]>([]);

  watch(() => state.value.orderBy, (newValue) => {
    sortPreferences.value.orderBy = newValue;
  });

  watch(() => state.value.orderDirection, (newValue) => {
    sortPreferences.value.orderDirection = newValue;
  });

  /** Chips that are still being filled in are left out, so they don't invalidate the rest of the filter. */
  function buildFilterString(): string {
    if (isAdvancedFilter(filterFields.value)) {
      return buildQueryFilterString(filterFields.value, true);
    }

    const complete = filterFields.value.filter(field => !!buildQueryFilterString([field], false));
    return buildQueryFilterString(complete, false);
  }

  function calcPassedQuery(): RecipeSearchQuery {
    const orderBy = !isOwnGroup.value && state.value.orderBy === "last_made"
      ? queryDefaults.orderBy
      : state.value.orderBy;

    return {
      search: state.value.search ? state.value.search : "",
      orderBy,
      orderDirection: state.value.orderDirection,
      queryFilter: buildFilterString() || undefined,
    };
  }

  const passedQuery = ref<RecipeSearchQuery>(calcPassedQuery());

  const passedQueryWithSeed = computed(() => {
    return {
      ...passedQuery.value,
      _searchSeed: Date.now().toString(),
      _randomSeed: state.value.randomSeed,
    };
  });

  // Update the seed to trigger a new search
  function setRandomOrderBy() {
    state.value.orderBy = "random";
    state.value.randomSeed = Date.now();
  }

  function reset() {
    state.value.search = queryDefaults.search;
    state.value.orderBy = queryDefaults.orderBy;
    state.value.orderDirection = queryDefaults.orderDirection;
    sortPreferences.value.orderBy = queryDefaults.orderBy;
    sortPreferences.value.orderDirection = queryDefaults.orderDirection;
    filterFields.value = [];
  }

  function toggleOrderDirection() {
    state.value.orderDirection = state.value.orderDirection === "asc" ? "desc" : "asc";
    sortPreferences.value.orderDirection = state.value.orderDirection;
  }

  function setOrderBy(value: string) {
    if (!isOwnGroup.value && value === "last_made") {
      value = queryDefaults.orderBy;
    }

    state.value.orderBy = value;
    sortPreferences.value.orderBy = value;
  }

  async function search() {
    const oldQueryValueString = JSON.stringify(passedQuery.value);
    const newQueryValue = calcPassedQuery();
    const newQueryValueString = JSON.stringify(newQueryValue);
    if (oldQueryValueString === newQueryValueString) {
      return;
    }

    passedQuery.value = newQueryValue;
    // Only add a query param when it's not the default value
    const query = {
      auto: state.value.auto ? undefined : "false",
      search: passedQuery.value.search === queryDefaults.search ? undefined : passedQuery.value.search,
      queryFilter: passedQuery.value.queryFilter,
    };
    await router.push({ query });
    searchQuery.value.recipe = JSON.stringify(query);
  }

  /** Filter by an organizer clicked on a recipe card, replacing any existing filter for that organizer. */
  function filterItems(item: CategoryOut | TagOut | ToolOut, urlPrefix: string) {
    const fieldDef = fieldDefs.find(fieldDef => fieldDef.name === ORGANIZER_FIELDS[urlPrefix]);
    if (!fieldDef) {
      return;
    }

    const field = getFieldFromFieldDef(fieldDef);
    field.values = [item.id];
    field.organizers = [{ id: item.id, name: item.name }];

    if (isAdvancedFilter(filterFields.value)) {
      filterFields.value = [field];
      return;
    }

    const index = filterFields.value.findIndex(existing => existing.name === fieldDef.name);
    filterFields.value = index < 0
      ? [...filterFields.value, field]
      : filterFields.value.map((existing, i) => (i === index ? field : existing));
  }

  async function hydrateSearch() {
    const query = router.currentRoute.value.query;
    if (query.auto?.length) {
      state.value.auto = query.auto === "true";
    }

    state.value.search = (query.search as string) || queryDefaults.search;
    state.value.orderBy = sortPreferences.value.orderBy;
    state.value.orderDirection = sortPreferences.value.orderDirection as "asc" | "desc";

    filterFields.value = [];
    const queryFilter = query.queryFilter as string | undefined;
    if (!queryFilter) {
      return;
    }

    try {
      filterFields.value = await fieldsFromJSON(parseQueryFilterString(queryFilter), fieldDefs, stores);
    }
    catch (error) {
      console.error(error);
    }
  }

  async function initialize() {
    // Restore the user's last search query
    if (searchQuery.value.recipe && !(Object.keys(route.query).length > 0)) {
      try {
        const query = JSON.parse(searchQuery.value.recipe);
        await router.replace({ query });
      }
      catch {
        searchQuery.value.recipe = "";
        router.replace({ query: {} });
      }
    }

    const legacyFilter = legacyParamsToQueryFilter(route.query);
    if (legacyFilter) {
      const query: LocationQuery = Object.fromEntries(Object.entries(route.query).filter(([key]) => !LEGACY_PARAMS.includes(key)));
      try {
        const fields = await fieldsFromJSON(legacyFilter, fieldDefs, {});
        query.queryFilter = buildQueryFilterString(fields, false) || null;
      }
      catch (error) {
        console.error(error);
      }
      await router.replace({ query });
    }

    await hydrateSearch();
    await search();
    state.value.ready = true;
  }

  watch(
    () => route.query,
    () => {
      if (!Object.keys(route.query).length) {
        reset();
      }
    },
  );

  watchDebounced(
    [
      () => state.value.search,
      () => state.value.orderBy,
      () => state.value.orderDirection,
      filterFields,
    ],
    async () => {
      if (state.value.ready && state.value.auto) {
        await search();
      }
    },
    {
      debounce: 500,
    },
  );

  return {
    state,
    fieldDefs,
    filterFields,
    passedQueryWithSeed,
    search,
    reset,
    toggleOrderDirection,
    setOrderBy,
    setRandomOrderBy,
    filterItems,
    initialize,
  };
}

export function useRecipeExplorerSearch(groupSlug: ComputedRef<string>): RecipeExplorerSearchState {
  const key = groupSlug.value;

  if (!memo[key]) {
    memo[key] = createRecipeExplorerSearchState();
  }

  return memo[key];
}

export function clearRecipeExplorerSearchState(groupSlug: string) {
  // eslint-disable-next-line @typescript-eslint/no-dynamic-delete
  delete memo[groupSlug];
}
