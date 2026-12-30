import { flushPromises, mount } from "@vue/test-utils";
import { ref } from "vue";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { createI18n } from "vue-i18n";
import { createVuetify } from "vuetify";
import * as components from "vuetify/components";
import messages from "@/lang/messages/en-US.json";
import ProfileEditPage from "./edit.vue";

const mocks = vi.hoisted(() => ({
  updateOne: vi.fn(),
  getSession: vi.fn(),
}));

vi.mock("~/composables/api", () => ({
  useUserApi: () => ({ users: { updateOne: mocks.updateOne, changePassword: vi.fn() } }),
}));
vi.mock("~/composables/use-users/preferences", () => ({
  useUserActivityPreferences: () => ref({ defaultActivity: "recipes" }),
  useShoppingListPreferences: () => ref({ viewAllLists: false, newListName: "blank" }),
}));
vi.mock("~/composables/use-default-activity", () => ({
  default: () => ({
    getDefaultActivityLabels: () => [],
    getActivityLabel: () => "",
    getActivityKey: () => undefined,
  }),
}));
vi.mock("~/components/Domain/User/UserAvatar.vue", () => ({ default: { render: () => null } }));
vi.mock("~/components/Domain/User/UserPasswordStrength.vue", () => ({ default: { render: () => null } }));

function mockUser(email: string) {
  return {
    id: "a5f4e3d2-0000-4000-8000-000000000001",
    username: "user",
    fullName: "Test User",
    email,
    authMethod: "Mealie",
    admin: false,
    group: "home",
    household: "family",
  };
}

describe("profile email validation", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.updateOne.mockResolvedValue({ response: { status: 200 } });
    vi.stubGlobal("definePageMeta", vi.fn());
    vi.stubGlobal("useSeoMeta", vi.fn());
  });

  afterEach(() => vi.unstubAllGlobals());

  function mountPage() {
    return mount(ProfileEditPage, {
      global: {
        plugins: [
          createVuetify({ components }),
          createI18n({ legacy: false, locale: "en-US", messages: { "en-US": messages } }),
        ],
        stubs: {
          BasePageTitle: true,
          BaseCardSectionTitle: true,
          BaseButton: true,
          AppButtonUpload: true,
          ToggleState: {
            setup: (_: unknown, { slots }: { slots: { default?: (p: object) => unknown } }) =>
              () => slots.default?.({ modelValue: false }),
          },
        },
        mocks: { $appInfo: { allowPasswordLogin: true }, $globals: { icons: {} } },
      },
    });
  }

  async function submitWithEmail(email: string) {
    vi.stubGlobal("useMealieAuth", () => ({ user: ref(mockUser(email)), getSession: mocks.getSession }));
    const wrapper = mountPage();
    try {
      await (wrapper.vm as unknown as { updateUser: () => Promise<void> }).updateUser();
      await flushPromises();
      return wrapper.text();
    }
    finally {
      wrapper.unmount();
    }
  }

  test("does not save a malformed email address", async () => {
    const text = await submitWithEmail("not-an-email");
    expect(mocks.updateOne).not.toHaveBeenCalled();
    expect(text).toContain("Email Must Be Valid");
  });

  test("saves a valid email address", async () => {
    await submitWithEmail("user@example.com");
    expect(mocks.updateOne).toHaveBeenCalledWith(
      "a5f4e3d2-0000-4000-8000-000000000001",
      expect.objectContaining({ email: "user@example.com" }),
    );
  });

  test.each([null, "", undefined])("saves the profile of a user without an email (%s)", async (email) => {
    vi.stubGlobal("useMealieAuth", () => ({
      user: ref({ ...mockUser(""), email, authMethod: "OIDC" }),
      getSession: mocks.getSession,
    }));
    const wrapper = mountPage();
    try {
      const inputs = wrapper.findAll("input");
      await inputs[0]!.setValue("new-username");
      await inputs[1]!.setValue("New Name");
      await (wrapper.vm as unknown as { updateUser: () => Promise<void> }).updateUser();
      await flushPromises();

      expect(mocks.updateOne).toHaveBeenCalledWith(
        "a5f4e3d2-0000-4000-8000-000000000001",
        expect.objectContaining({ username: "new-username", fullName: "New Name", email: null }),
      );
    }
    finally {
      wrapper.unmount();
    }
  });

  test.each(["", null])("sends null when a user without an email clears a newly typed one (%s)", async (cleared) => {
    vi.stubGlobal("useMealieAuth", () => ({
      user: ref({ ...mockUser(""), email: null, authMethod: "OIDC" }),
      getSession: mocks.getSession,
    }));
    const wrapper = mountPage();
    try {
      const emailInput = wrapper.findAllComponents(components.VTextField)
        .find(field => field.props("label") === messages.user.email)!;
      emailInput.vm.$emit("update:modelValue", "temporary@example.com");
      await flushPromises();
      emailInput.vm.$emit("update:modelValue", cleared);
      await flushPromises();
      await (wrapper.vm as unknown as { updateUser: () => Promise<void> }).updateUser();
      await flushPromises();

      expect(mocks.updateOne).toHaveBeenCalledWith(
        "a5f4e3d2-0000-4000-8000-000000000001",
        expect.objectContaining({ email: null }),
      );
    }
    finally {
      wrapper.unmount();
    }
  });

  test.each([
    [null, "not-an-email", false],
    ["", "   ", false],
    [null, "new@example.com", true],
    ["user@example.com", "", false],
    ["user@example.com", null, false],
  ])("validates a changed email (saved: %s, entered: %s)", async (saved, entered, valid) => {
    vi.stubGlobal("useMealieAuth", () => ({
      user: ref({ ...mockUser(""), email: saved, authMethod: saved ? "Mealie" : "OIDC" }),
      getSession: mocks.getSession,
    }));
    const wrapper = mountPage();
    try {
      const emailInput = wrapper.findAllComponents(components.VTextField)
        .find(field => field.props("label") === messages.user.email)!;
      emailInput.vm.$emit("update:modelValue", entered);
      await flushPromises();
      await (wrapper.vm as unknown as { updateUser: () => Promise<void> }).updateUser();
      await flushPromises();

      if (valid) {
        expect(mocks.updateOne).toHaveBeenCalledWith(
          "a5f4e3d2-0000-4000-8000-000000000001",
          expect.objectContaining({ email: entered }),
        );
      }
      else {
        expect(mocks.updateOne).not.toHaveBeenCalled();
      }
    }
    finally {
      wrapper.unmount();
    }
  });
});
