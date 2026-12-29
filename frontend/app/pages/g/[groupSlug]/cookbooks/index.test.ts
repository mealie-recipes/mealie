import { mount } from "@vue/test-utils";
import { nextTick, ref } from "vue";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import CookbooksPage from "./index.vue";
import type { CookBookOut } from "~/lib/api/types/cookbook";

const mocks = vi.hoisted(() => ({ updateAll: vi.fn() }));
const store = ref<CookBookOut[]>([]);

vi.mock("~/composables/store/use-cookbook-store", () => ({
  useCookbookStore: () => ({ store, actions: {}, updateAll: mocks.updateAll }),
}));
vi.mock("@/composables/use-households", () => ({
  useHouseholdSelf: () => ({ household: ref(null) }),
}));
vi.mock("~/composables/use-users/preferences", () => ({
  useCookbookPreferences: () => ref({ hideOtherHouseholds: false }),
}));
vi.mock("~/components/Domain/Cookbook/CookbookEditor.vue", () => ({ default: { render: () => null } }));

const draggableStub = {
  name: "VueDraggable",
  props: ["modelValue"],
  emits: ["update:modelValue", "end"],
  template: "<div><slot /></div>",
};
const slotStub = { template: "<div><slot /></div>" };

function cookbook(name: string, position: number, householdId = "family") {
  return { id: name, name, position, householdId } as CookBookOut;
}

function mountPage() {
  return mount(CookbooksPage, {
    global: {
      mocks: { $globals: { icons: {} } },
      stubs: {
        BaseButton: true,
        BaseDialog: true,
        BasePageTitle: true,
        VBtn: true,
        VCard: slotStub,
        VCardText: slotStub,
        VCardTitle: { template: "<h2><slot /></h2>" },
        VCheckbox: true,
        VContainer: slotStub,
        VIcon: true,
        VImg: true,
        VSpacer: true,
        VueDraggable: draggableStub,
      },
    },
  });
}

describe("cookbook editor page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubGlobal("definePageMeta", vi.fn());
    vi.stubGlobal("useSeoMeta", vi.fn());
    vi.stubGlobal("useMealieAuth", () => ({ user: ref({ householdId: "family" }) }));
    // the API returns the cookbooks in alphabetical order
    store.value = [
      cookbook("Appetizers", 10),
      cookbook("Breakfast", 2),
      cookbook("Brunch", 1, "neighbors"),
      cookbook("Desserts", 0),
    ];
  });

  afterEach(() => vi.unstubAllGlobals());

  test("lists the household's cookbooks by position", async () => {
    const wrapper = mountPage();
    const names = () => wrapper.findAll("h2").map(title => title.text());
    expect(names()).toEqual(["Desserts", "Breakfast", "Appetizers"]);

    store.value = [cookbook("Appetizers", 1), cookbook("Breakfast", 2), cookbook("Desserts", 0)];
    await nextTick();
    expect(names()).toEqual(["Desserts", "Appetizers", "Breakfast"]);
    wrapper.unmount();
  });

  test("keeps the order of the other cookbooks when the user moves one", async () => {
    const wrapper = mountPage();
    const draggable = wrapper.getComponent(draggableStub);
    const [first, ...others] = draggable.props("modelValue") as CookBookOut[];
    await draggable.vm.$emit("update:modelValue", [...others, first]);
    await draggable.vm.$emit("end");

    const saved = mocks.updateAll.mock.calls[0]![0] as CookBookOut[];
    expect(saved.map(({ name }) => name)).toEqual(["Breakfast", "Appetizers", "Desserts"]);
    wrapper.unmount();
  });
});
