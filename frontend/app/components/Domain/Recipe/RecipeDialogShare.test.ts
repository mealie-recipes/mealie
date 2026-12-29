import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { ref } from "vue";
import RecipeDialogShare from "./RecipeDialogShare.vue";

const mocks = vi.hoisted(() => ({ createOne: vi.fn(), getAll: vi.fn() }));

vi.mock("~/composables/api", () => ({
  useUserApi: () => ({ recipes: { share: { createOne: mocks.createOne, getAll: mocks.getAll } } }),
}));

vi.mock("~/composables/use-households", () => ({
  useHouseholdSelf: () => ({ household: ref(null) }),
}));

const slotStub = { template: "<div><slot /></div>" };
const datePickerStub = { name: "VDatePicker", emits: ["update:modelValue"], template: "<div />" };

async function openDialog() {
  const wrapper = mount(RecipeDialogShare, {
    props: { recipeId: "recipe-id", name: "Tomato Soup", modelValue: false },
    global: {
      mocks: { $globals: { icons: {} } },
      stubs: {
        BaseButton: { template: "<button type=\"button\"><slot /></button>" },
        BaseDialog: slotStub,
        VCardActions: slotStub,
        VCardText: slotStub,
        VDatePicker: datePickerStub,
        VListItem: slotStub,
        VMenu: slotStub,
      },
    },
  });
  await wrapper.setProps({ modelValue: true });
  await flushPromises();

  return wrapper;
}

describe("RecipeDialogShare", () => {
  beforeEach(() => {
    vi.useFakeTimers({ now: new Date(2026, 5, 15, 14, 30), toFake: ["Date"] });
    vi.stubGlobal("useMealieAuth", () => ({ user: ref({ groupSlug: "home" }) }));
    vi.stubGlobal("useRoute", () => ({ params: { groupSlug: "home" } }));
    mocks.getAll.mockResolvedValue({ data: [] });
    mocks.createOne.mockResolvedValue({ data: null });
  });

  afterEach(() => {
    vi.clearAllMocks();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  test("keeps the link valid until the end of the selected day", async () => {
    const wrapper = await openDialog();

    // the date picker returns the start of the selected day
    await wrapper.findComponent(datePickerStub).vm.$emit("update:modelValue", new Date(2026, 5, 15));
    await wrapper.get("button").trigger("click");

    expect(mocks.createOne).toHaveBeenCalledExactlyOnceWith({
      recipeId: "recipe-id",
      expiresAt: new Date(2026, 5, 15, 23, 59, 59, 999).toISOString(),
    });
  });

  test("keeps the link valid until the end of the default day, 30 days from today", async () => {
    const wrapper = await openDialog();

    await wrapper.get("button").trigger("click");

    expect(mocks.createOne).toHaveBeenCalledExactlyOnceWith({
      recipeId: "recipe-id",
      expiresAt: new Date(2026, 6, 15, 23, 59, 59, 999).toISOString(),
    });
  });
});
