import { flushPromises, mount } from "@vue/test-utils";
import { ref } from "vue";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import RecipeFinderPage from "./index.vue";

const mocks = vi.hoisted(() => ({ getSuggestions: vi.fn() }));

vi.mock("~/composables/api", () => ({
  useUserApi: () => ({ recipes: { getSuggestions: mocks.getSuggestions } }),
}));
vi.mock("~/composables/api/api-client", () => ({ usePublicExploreApi: vi.fn() }));
vi.mock("~/composables/use-logged-in-state", () => ({
  useLoggedInState: () => ({ isOwnGroup: ref(true) }),
}));
vi.mock("~/composables/store", () => ({
  useFoodStore: () => ({ store: ref([{ id: "alpha", name: "Alpha" }, { id: "beta", name: "Beta" }]) }),
  useToolStore: () => ({ store: ref([]) }),
  usePublicFoodStore: vi.fn(),
  usePublicToolStore: vi.fn(),
  useOrganizerStores: () => ({}),
}));
vi.mock("~/composables/use-recipe-filter-fields", () => ({ useRecipeFilterFields: () => [] }));
vi.mock("~/components/Domain/QueryFilterChips.vue", () => ({ default: { render: () => null } }));
vi.mock("~/composables/use-users/preferences", () => ({
  useRecipeFinderPreferences: () => ref({
    foodIds: [],
    toolIds: [],
    queryFilter: "",
    queryFilterJSON: { parts: [] },
    maxMissingFoods: 20,
    maxMissingTools: 20,
    includeFoodsOnHand: false,
    includeToolsOnHand: false,
    includeSubstitutions: false,
  }),
}));

const slotStub = { template: "<div><slot /></div>" };
const searchFilterStub = { name: "SearchFilter", emits: ["update:modelValue"], template: "<div />" };
const suggestionStub = {
  name: "RecipeSuggestion",
  props: ["recipe", "disableCheckbox"],
  template: "<h3>{{ recipe.name }}</h3>",
};

function respondWith(name: string) {
  return { data: { items: [{ recipe: { id: name, name }, missingFoods: [], missingTools: [] }] } };
}

// a search whose response the test sends later
function delayNextSearch() {
  let respond!: (response: ReturnType<typeof respondWith>) => void;
  mocks.getSuggestions.mockImplementationOnce(() => new Promise(resolve => respond = resolve));
  return (name: string) => {
    respond(respondWith(name));
    return flushPromises();
  };
}

async function openFinder() {
  const wrapper = mount(RecipeFinderPage, {
    global: {
      mocks: { $globals: { icons: {} } },
      stubs: {
        AppLoader: true,
        BaseNumberInput: true,
        BasePageTitle: true,
        RecipeSuggestion: suggestionStub,
        SearchFilter: searchFilterStub,
        VBtn: true,
        VCard: true,
        VCardText: slotStub,
        VCardTitle: slotStub,
        VCheckbox: true,
        VChip: slotStub,
        VCol: slotStub,
        VContainer: slotStub,
        VDivider: true,
        VIcon: true,
        VImg: true,
        VLazy: slotStub,
        VMenu: { template: "<div />" },
        VRow: slotStub,
      },
    },
  });
  await flushPromises();

  return {
    wrapper,
    recipes: () => wrapper.findAll("h3").map(recipe => recipe.text()),
    async selectFoods(...ids: string[]) {
      wrapper.getComponent(searchFilterStub).vm.$emit("update:modelValue", ids.map(id => ({ id, name: id })));
      await vi.advanceTimersByTimeAsync(500);
    },
  };
}

describe("recipe finder", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    mocks.getSuggestions.mockReset();
    vi.stubGlobal("useSeoMeta", vi.fn());
    vi.stubGlobal("useDisplay", () => ({ smAndDown: ref(false) }));
    vi.stubGlobal("useMealieAuth", () => ({ user: ref({ groupSlug: "home" }) }));
    vi.stubGlobal("useRoute", () => ({ params: { groupSlug: "home" } }));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  test("ignores the response of an outdated search", async () => {
    const { wrapper, recipes, selectFoods } = await openFinder();
    const respondToOldSearch = delayNextSearch();
    await selectFoods("alpha");
    mocks.getSuggestions.mockResolvedValueOnce(respondWith("Beta Soup"));
    await selectFoods("beta");
    expect(mocks.getSuggestions).toHaveBeenCalledTimes(2);
    expect(recipes()).toEqual(["Beta Soup"]);

    await respondToOldSearch("Alpha Soup");
    expect(recipes()).toEqual(["Beta Soup"]);
    wrapper.unmount();
  });

  test("stays empty when a response comes after the user removes all foods", async () => {
    const { wrapper, recipes, selectFoods } = await openFinder();
    const respondToOldSearch = delayNextSearch();
    await selectFoods("alpha");
    await selectFoods();

    await respondToOldSearch("Alpha Soup");
    expect(recipes()).toEqual([]);
    wrapper.unmount();
  });

  test("keeps the checkboxes disabled until the latest search responds", async () => {
    const { wrapper, recipes, selectFoods } = await openFinder();
    mocks.getSuggestions.mockResolvedValueOnce(respondWith("Alpha Soup"));
    await selectFoods("alpha");
    const respondToOldSearch = delayNextSearch();
    await selectFoods("alpha", "beta");
    const respondToLatestSearch = delayNextSearch();
    await selectFoods("beta");
    const checkboxDisabled = () => wrapper.getComponent(suggestionStub).props("disableCheckbox");

    await respondToOldSearch("Alpha Beta Soup");
    expect(recipes()).toEqual(["Alpha Soup"]);
    expect(checkboxDisabled()).toBe(true);

    await respondToLatestSearch("Beta Soup");
    expect(recipes()).toEqual(["Beta Soup"]);
    expect(checkboxDisabled()).toBe(false);
    wrapper.unmount();
  });
});
