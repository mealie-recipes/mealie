import { beforeEach, describe, expect, test, vi } from "vitest";
import { Organizer } from "~/lib/api/types/non-generated";

const { isOwnGroup, privateStore, publicStore } = vi.hoisted(() => ({
  isOwnGroup: { value: true },
  privateStore: (name: string) => () => ({ name, public: false }),
  publicStore: (name: string) => (groupSlug: string) => ({ name, public: true, groupSlug }),
}));

vi.mock("~/composables/use-logged-in-state", () => ({ useLoggedInState: () => ({ isOwnGroup }) }));
vi.mock("../store/use-category-store", () => ({ useCategoryStore: privateStore("category"), usePublicCategoryStore: publicStore("category"), resetCategoryStore: vi.fn() }));
vi.mock("../store/use-tag-store", () => ({ useTagStore: privateStore("tag"), usePublicTagStore: publicStore("tag"), resetTagStore: vi.fn() }));
vi.mock("../store/use-tool-store", () => ({ useToolStore: privateStore("tool"), usePublicToolStore: publicStore("tool"), resetToolStore: vi.fn() }));
vi.mock("../store/use-food-store", () => ({ useFoodStore: privateStore("food"), usePublicFoodStore: publicStore("food"), resetFoodStore: vi.fn() }));
vi.mock("../store/use-label-store", () => ({ useLabelStore: privateStore("label"), usePublicLabelStore: publicStore("label"), resetLabelStore: vi.fn() }));
vi.mock("../store/use-household-store", () => ({ useHouseholdStore: privateStore("household"), usePublicHouseholdStore: publicStore("household"), resetHouseholdStore: vi.fn() }));
vi.mock("../store/use-user-store", () => ({ useUserStore: privateStore("user"), resetUserStore: vi.fn() }));
vi.mock("../store/use-unit-store", () => ({ resetUnitStore: vi.fn() }));
vi.mock("../store/use-cookbook-store", () => ({ resetCookbookStore: vi.fn() }));

const { useOrganizerStores } = await import("../store");

beforeEach(() => {
  vi.stubGlobal("useRoute", () => ({ params: { groupSlug: "home" } }));
  vi.stubGlobal("useMealieAuth", () => ({ user: { value: null } }));
});

describe("useOrganizerStores", () => {
  test("only creates the requested stores", () => {
    isOwnGroup.value = true;
    const stores = useOrganizerStores([Organizer.Tag, Organizer.Tag]);

    expect(Object.keys(stores)).toEqual([Organizer.Tag]);
  });

  test("uses the logged-in stores for the viewer's own group", () => {
    isOwnGroup.value = true;
    const stores = useOrganizerStores([Organizer.Label, Organizer.User]);

    expect(stores[Organizer.Label]).toMatchObject({ name: "label", public: false });
    expect(stores[Organizer.User]).toMatchObject({ name: "user", public: false });
  });

  test("uses the public stores and leaves out users for other viewers", () => {
    isOwnGroup.value = false;
    const stores = useOrganizerStores([Organizer.Label, Organizer.User]);

    expect(stores[Organizer.Label]).toMatchObject({ name: "label", public: true, groupSlug: "home" });
    expect(stores[Organizer.User]).toBeUndefined();
  });
});
