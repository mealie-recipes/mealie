import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ref } from "vue";
import Settings from "./settings.vue";
import { resetHouseholdSelf } from "~/composables/use-households";
import { makeHouseholdPreferences, makeUser } from "~/tests/factories";
import type { HouseholdOut, HouseholdPreferencesOut } from "~/lib/api/types/household";

const mocks = vi.hoisted(() => ({
  getCurrentUserHousehold: vi.fn(),
  setPreferences: vi.fn(),
  getRules: vi.fn(),
  error: vi.fn(),
  success: vi.fn(),
}));

vi.mock("~/composables/api", () => ({
  useUserApi: () => ({ households: mocks, mealplanRules: { getAll: mocks.getRules } }),
}));
vi.mock("~/composables/use-toast", () => ({ alert: { error: mocks.error, success: mocks.success } }));
vi.mock("~/components/Domain/Household/GroupMealPlanRuleForm.vue", () => ({ default: { template: "<form />" } }));

const user = ref(makeUser());
const toggleName = "Automatically Mark Planned Recipes as Made";

function mountSettings(manager = true) {
  user.value = makeUser({ canManageHousehold: manager });
  return mount(Settings, {
    global: {
      stubs: {
        "BasePageTitle": { template: "<header><slot name='title' /></header>" },
        "BaseCardSectionTitle": true,
        "BaseButton": true,
        "v-container": { template: "<main><slot /></main>" },
        "v-card": { template: "<section><slot /></section>" },
        "v-card-title": { template: "<h2><slot /></h2>" },
        "v-card-text": { template: "<div><slot /></div>" },
        "v-card-actions": true,
        "v-img": true,
        "v-divider": true,
        "v-btn": { template: "<button><slot /></button>" },
        "v-switch": {
          props: ["label", "modelValue", "disabled"],
          emits: ["update:modelValue"],
          template: `<div><input type="checkbox" :aria-label="label" :checked="modelValue" :disabled="disabled"
            @change="$emit('update:modelValue', $event.target.checked)"><slot name="details" /></div>`,
        },
      },
    },
  });
}

function household(preferences: HouseholdPreferencesOut): HouseholdOut {
  return {
    id: user.value.householdId,
    name: "Household",
    slug: "household",
    groupId: user.value.groupId,
    group: "Home",
    preferences,
    users: [],
    webhooks: [],
  };
}

beforeEach(() => {
  vi.resetAllMocks();
  resetHouseholdSelf();
  vi.stubGlobal("definePageMeta", vi.fn());
  vi.stubGlobal("useSeoMeta", vi.fn());
  vi.stubGlobal("useAsyncData", (_key: string, callback: () => Promise<void>) => callback());
  vi.stubGlobal("useMealieAuth", () => ({ user }));
  mocks.getRules.mockResolvedValue({ data: { items: [] } });
});

afterEach(() => vi.unstubAllGlobals());

describe("Meal Plan Settings", () => {
  it("shows the switch off for a new household and leaves rules available to managers and members", async () => {
    mocks.getCurrentUserHousehold.mockImplementation(async () => ({
      data: household(makeHouseholdPreferences()),
    }));
    const manager = mountSettings();
    const toggle = manager.get<HTMLInputElement>(`input[aria-label="${toggleName}"]`);
    expect(toggle.element.disabled).toBe(true);
    await flushPromises();
    expect(toggle.element.disabled).toBe(false);
    expect(toggle.element.checked).toBe(false);
    expect(manager.text()).toContain("When this is on");
    expect(manager.text()).toContain("You can always use I Made This");
    expect(manager.text()).toContain("New Rule");
    manager.unmount();

    mocks.getCurrentUserHousehold.mockClear();
    const member = mountSettings(false);
    await flushPromises();
    expect(member.find(`input[aria-label="${toggleName}"]`).exists()).toBe(false);
    expect(member.text()).toContain("New Rule");
    expect(mocks.getCurrentUserHousehold).not.toHaveBeenCalled();
    member.unmount();
  });

  it("sends the full preferences, disables the switch during the save, and shows the response", async () => {
    const preferences = makeHouseholdPreferences({ mealplanAutoTimelineEvents: true, firstDayOfWeek: 3, recipeShowNutrition: true });
    mocks.getCurrentUserHousehold.mockImplementation(async () => ({ data: household(preferences) }));
    const result = Promise.withResolvers<{ data: HouseholdPreferencesOut }>();
    mocks.setPreferences.mockReturnValue(result.promise);
    const wrapper = mountSettings();
    await flushPromises();
    const toggle = wrapper.get<HTMLInputElement>(`input[aria-label="${toggleName}"]`);
    expect(toggle.element.checked).toBe(true);
    await toggle.setValue(false);
    expect(toggle.element.disabled).toBe(true);
    expect(mocks.setPreferences).toHaveBeenCalledExactlyOnceWith({ ...preferences, mealplanAutoTimelineEvents: false });
    result.resolve({ data: { ...preferences, mealplanAutoTimelineEvents: false } });
    await flushPromises();
    expect(toggle.element.disabled).toBe(false);
    expect(toggle.element.checked).toBe(false);
    expect(mocks.success).toHaveBeenCalledOnce();
    wrapper.unmount();
  });

  it("restores the saved value after a failed update", async () => {
    mocks.getCurrentUserHousehold.mockImplementation(async () => ({
      data: household(makeHouseholdPreferences({ mealplanAutoTimelineEvents: false })),
    }));
    mocks.setPreferences.mockResolvedValue({ data: null });
    const wrapper = mountSettings();
    await flushPromises();
    const toggle = wrapper.get<HTMLInputElement>(`input[aria-label="${toggleName}"]`);
    await toggle.setValue(true);
    await flushPromises();
    expect(toggle.element.checked).toBe(false);
    expect(toggle.element.disabled).toBe(false);
    expect(mocks.error).toHaveBeenCalledWith("Settings update failed");
    wrapper.unmount();
  });

  it("allows a retry when household preferences cannot load", async () => {
    mocks.getCurrentUserHousehold.mockResolvedValueOnce({ data: null }).mockImplementation(async () => ({
      data: household(makeHouseholdPreferences()),
    }));
    const wrapper = mountSettings();
    await flushPromises();
    const toggle = wrapper.get<HTMLInputElement>(`input[aria-label="${toggleName}"]`);
    expect(toggle.element.disabled).toBe(true);
    expect(wrapper.get("[role=status]").text()).toContain("Could not load household preferences");
    const retry = wrapper.get("button");
    expect(retry.text()).toBe("Retry");
    await retry.trigger("click");
    await flushPromises();
    expect(toggle.element.disabled).toBe(false);
    expect(wrapper.find("[role=status]").exists()).toBe(false);
    wrapper.unmount();
  });
});
