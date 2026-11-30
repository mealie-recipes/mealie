import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { computed, effectScope, nextTick, reactive, ref } from "vue";
import { clearRecipeExplorerSearchState, useRecipeExplorerSearch } from "../use-recipe-explorer-search";

vi.mock("~/composables/store", () => {
  const store = () => ({ store: ref([]) });
  return Object.fromEntries(["Category", "Food", "Household", "Tag", "Tool"].flatMap(name => [
    [`use${name}Store`, store], [`usePublic${name}Store`, store],
  ]));
});
const context = vi.hoisted(() => ({ own: true }));
vi.mock("~/composables/use-logged-in-state", () => ({ useLoggedInState: () => ({ isOwnGroup: { value: context.own } }) }));
vi.mock("~/composables/use-users/preferences", () => ({
  useUserSearchQuery: () => savedSearch,
  useUserSortPreferences: () => ref({ orderBy: "created_at", orderDirection: "desc" }),
}));
vi.mock("vue-i18n", async original => ({
  ...await original<typeof import("vue-i18n")>(),
  useI18n: () => ({ t: (key: string) => key }),
}));

const savedSearch = ref({ recipe: "" });
let scope: ReturnType<typeof effectScope>;
let route: { query: Record<string, unknown> };
let search: ReturnType<typeof useRecipeExplorerSearch>;
let push: ReturnType<typeof vi.fn>;
let replaceRoute: ReturnType<typeof vi.fn>;

beforeEach(() => {
  context.own = true;
  savedSearch.value.recipe = "";
  route = reactive({ query: {} });
  const navigate = async ({ query }: { query: Record<string, unknown> }) => { route.query = query; await nextTick(); };
  push = vi.fn(navigate);
  replaceRoute = vi.fn(navigate);
  vi.stubGlobal("useMealieAuth", () => ({ user: ref({ id: "me", groupSlug: "home" }) }));
  vi.stubGlobal("useRoute", () => route);
  vi.stubGlobal("useRouter", () => ({ currentRoute: ref(route), push, replace: replaceRoute }));
  scope = effectScope();
});
afterEach(() => {
  scope.stop();
  clearRecipeExplorerSearchState("home");
  vi.unstubAllGlobals();
});

function create() {
  search = scope.run(() => useRecipeExplorerSearch(computed(() => "home")))!;
  return search;
}

const flushHistory = async () => {
  await nextTick();
  await nextTick();
  await nextTick();
};

describe("recipe explorer search", () => {
  test("applies favorites and clears filters without losing the search text", async () => {
    create();
    await search.initialize();
    search.state.value.search = "pork";
    search.state.value.favoritesOnly = true;
    expect(search.passedQueryWithSeed.value.search).toBe("");
    await search.search();
    expect(search.passedQueryWithSeed.value.search).toBe("pork");
    expect(search.passedQueryWithSeed.value.queryFilter).toBe("favoritedBy.id = \"me\"");
    expect(route.query.favoritesOnly).toBe("true");
    expect(JSON.parse(savedSearch.value.recipe).favoritesOnly).toBe("true");
    search.clearFilters();
    expect(search.state.value.search).toBe("pork");
    await search.search();
    expect(search.passedQueryWithSeed.value.queryFilter).toBe("");
  });

  test("restores URL sorting and filters on history navigation", async () => {
    route.query = { search: "lettuce", orderBy: "rating", orderDirection: "asc", favoritesOnly: "true", auto: "false" };
    create();
    await search.initialize();
    expect(search.state.value.orderBy).toBe("rating");
    expect(search.state.value.orderDirection).toBe("asc");
    expect(search.state.value.favoritesOnly).toBe(true);
    expect(search.state.value.auto).toBe(false);
    route.query = { search: "pork", orderBy: "name", orderDirection: "desc" };
    await flushHistory();
    expect(search.passedQueryWithSeed.value.search).toBe("pork");
    expect(search.state.value.favoritesOnly).toBe(false);
    expect(search.state.value.auto).toBe(true);
    expect(search.passedQueryWithSeed.value.orderBy).toBe("name");
    expect(JSON.parse(savedSearch.value.recipe)).toEqual(route.query);
  });

  test("restores the original sort after navigating back to an initially bare URL", async () => {
    create();
    await search.initialize();
    const initialQuery = { ...route.query };
    expect(replaceRoute).toHaveBeenCalledWith({ query: { orderBy: "created_at", orderDirection: "desc" } });
    expect(push).not.toHaveBeenCalled();

    search.setOrderBy("name");
    await search.search();
    const nextQuery = { ...route.query };
    expect(nextQuery.orderBy).toBe("name");

    route.query = initialQuery;
    await flushHistory();
    expect(search.state.value.orderBy).toBe("created_at");
    expect(search.passedQueryWithSeed.value.orderDirection).toBe("desc");

    route.query = nextQuery;
    await flushHistory();
    expect(search.passedQueryWithSeed.value.orderBy).toBe("name");
  });

  test("saves both Auto Search choices without applying draft filters", async () => {
    vi.useFakeTimers();
    try {
      route.query = { search: "lettuce" };
      create();
      await search.initialize();
      const results = search.passedQueryWithSeed.value;

      search.state.value.search = "beef";
      await search.setAutoSearch(false);
      expect(route.query).toMatchObject({ auto: "false", search: "lettuce" });
      expect(JSON.parse(savedSearch.value.recipe).auto).toBe("false");

      search.state.value.search = "pork";
      await vi.advanceTimersByTimeAsync(100);
      await search.setAutoSearch(true);
      expect(route.query.auto).toBeUndefined();
      expect(JSON.parse(savedSearch.value.recipe).auto).toBeUndefined();
      await vi.advanceTimersByTimeAsync(600);
      expect(search.passedQueryWithSeed.value).toBe(results);
      expect(search.state.value.search).toBe("pork");

      search.state.value.search = "salad";
      await vi.advanceTimersByTimeAsync(600);
      expect(search.passedQueryWithSeed.value.search).toBe("salad");
    }
    finally {
      vi.useRealTimers();
    }
  });

  test("keeps the applied search when the mode changes during navigation", async () => {
    create();
    await search.initialize();

    search.state.value.search = "pork";
    await Promise.all([search.search(), search.setAutoSearch(false)]);

    expect(route.query).toMatchObject({ auto: "false", search: "pork" });
    expect(search.passedQueryWithSeed.value.search).toBe("pork");
  });

  test("restores the persisted filters when the URL has no query", async () => {
    savedSearch.value.recipe = JSON.stringify({
      search: "lettuce",
      favoritesOnly: "true",
      orderBy: "rating",
      orderDirection: "asc",
      auto: "false",
    });
    create();
    await search.initialize();
    expect(search.state.value.favoritesOnly).toBe(true);
    expect(search.state.value.auto).toBe(false);
    expect(search.passedQueryWithSeed.value).toMatchObject({
      search: "lettuce",
      queryFilter: "favoritedBy.id = \"me\"",
      orderBy: "rating",
      orderDirection: "asc",
    });
  });

  test("honors manual search and resets the search and filters", async () => {
    vi.useFakeTimers();
    try {
      route.query = { auto: "false" };
      create();
      await search.initialize();
      push.mockClear();
      search.state.value.search = "pork";
      search.state.value.favoritesOnly = true;
      await nextTick();
      await vi.advanceTimersByTimeAsync(600);
      expect(push).not.toHaveBeenCalled();
      await search.search();
      expect(search.passedQueryWithSeed.value.search).toBe("pork");
      expect(route.query.auto).toBe("false");
      search.reset();
      expect(search.state.value.search).toBe("");
      expect(search.state.value.favoritesOnly).toBe(false);
      expect(search.state.value.orderBy).toBe("created_at");
      expect(search.state.value.orderDirection).toBe("desc");
      expect(search.state.value.auto).toBe(false);
    }
    finally {
      vi.useRealTimers();
    }
  });

  test("ignores old advanced filter URLs", async () => {
    route.query = { advancedFilter: "invalid JSON" };
    create();
    await search.initialize();
    expect(search.passedQueryWithSeed.value.queryFilter).toBe("");
  });

  test("ignores private filters and last-made sort on public groups", async () => {
    context.own = false;
    route.query = { favoritesOnly: "true", advancedFilter: "invalid JSON", orderBy: "last_made" };
    create();
    await search.initialize();
    expect(search.state.value.favoritesOnly).toBe(false);
    expect(search.passedQueryWithSeed.value.queryFilter).toBeUndefined();
    expect(search.passedQueryWithSeed.value.orderBy).toBe("created_at");
  });
});
