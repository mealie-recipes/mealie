import { mount } from "@vue/test-utils";
import { nextTick, ref } from "vue";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { createVuetify } from "vuetify";
import * as components from "vuetify/components";
import CookbooksEditorPage from "./index.vue";
import type { CookBookOut } from "~/lib/api/types/cookbook";
import "~/tests/setup";

const allCookbooksRef = ref<CookBookOut[]>([]);
const mockUpdateAll = vi.fn();

vi.mock("~/composables/store/use-cookbook-store", () => ({
  useCookbookStore: () => ({
    store: allCookbooksRef,
    actions: {
      createOne: vi.fn(),
      updateOne: vi.fn(),
      deleteOne: vi.fn(),
    },
    updateAll: mockUpdateAll,
  }),
}));

vi.mock("@/composables/use-households", () => ({
  useHouseholdSelf: () => ({ household: ref({ id: "household-1", name: "Family" }) }),
}));

vi.mock("~/composables/use-users/preferences", () => ({
  useCookbookPreferences: () => ref({ hideOtherHouseholds: false }),
}));

vi.mock("~/components/Domain/Cookbook/CookbookEditor.vue", () => ({
  default: { render: () => null },
}));

function makeCookbook(overrides: Partial<CookBookOut> = {}): CookBookOut {
  return {
    id: "cookbook-id",
    name: "Cookbook",
    description: "",
    slug: "cookbook",
    position: 0,
    public: false,
    queryFilterString: "",
    groupId: "group-1",
    householdId: "household-1",
    queryFilter: { parts: [] },
    household: { id: "household-1", name: "Family" },
    ...overrides,
  };
}

describe("cookbooks editor page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    allCookbooksRef.value = [];
    vi.stubGlobal("definePageMeta", vi.fn());
    vi.stubGlobal("useSeoMeta", vi.fn());
    vi.stubGlobal("useMealieAuth", () => ({
      user: ref({ householdId: "household-1" }),
    }));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function mountPage() {
    return mount(CookbooksEditorPage, {
      global: {
        plugins: [createVuetify({ components })],
        stubs: {
          BaseDialog: true,
          BasePageTitle: true,
          BaseButton: true,
          VueDraggable: {
            props: ["modelValue"],
            template: "<div><slot /></div>",
          },
        },
        mocks: {
          $globals: {
            icons: {
              pages: "pages",
              save: "save",
              alertCircle: "alert",
              edit: "edit",
              arrowUpDown: "drag",
            },
          },
        },
      },
    });
  }

  test("lists household cookbooks sorted by position rather than incoming alphabetical order", async () => {
    // Store returns cookbooks ordered alphabetically by name (orderBy=name&orderDirection=asc)
    allCookbooksRef.value = [
      makeCookbook({ id: "cb-a", name: "Alpha", slug: "alpha", position: 1 }),
      makeCookbook({ id: "cb-b", name: "Beta", slug: "beta", position: 2 }),
      makeCookbook({ id: "cb-g", name: "Gamma", slug: "gamma", position: 0 }),
      makeCookbook({ id: "cb-other", name: "Other Household", slug: "other", position: 0, householdId: "household-2" }),
    ];

    const wrapper = mountPage();
    try {
      await nextTick();
      expect(wrapper.findAll(".v-card-title").map(el => el.text().trim())).toEqual(["Gamma", "Alpha", "Beta"]);

      // Re-sort when the store updates
      allCookbooksRef.value = [
        makeCookbook({ id: "cb-a", name: "Alpha", slug: "alpha", position: 2 }),
        makeCookbook({ id: "cb-b", name: "Beta", slug: "beta", position: 0 }),
        makeCookbook({ id: "cb-g", name: "Gamma", slug: "gamma", position: 1 }),
      ];
      await nextTick();
      expect(wrapper.findAll(".v-card-title").map(el => el.text().trim())).toEqual(["Beta", "Gamma", "Alpha"]);
    }
    finally {
      wrapper.unmount();
    }
  });
});
