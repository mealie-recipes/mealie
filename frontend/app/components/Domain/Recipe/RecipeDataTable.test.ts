import { mount } from "@vue/test-utils";
import { afterEach, describe, expect, test, vi } from "vitest";
import { createVuetify } from "vuetify";
import { VDataTable } from "vuetify/components";
import RecipeDataTable from "./RecipeDataTable.vue";
import { makeRecipeSummary } from "~/tests/factories";

vi.mock("~/composables/api", () => ({
  useUserApi: () => ({ groups: { fetchMembers: () => Promise.resolve({ data: { items: [] } }) } }),
}));

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("RecipeDataTable", () => {
  test.each(["America/New_York", "UTC", "Asia/Kolkata"])("shows the date added as the same calendar day in %s", (timeZone) => {
    vi.stubEnv("TZ", timeZone);
    vi.stubGlobal("useMealieAuth", () => ({ user: ref({ groupSlug: "home" }) }));
    vi.stubGlobal("useRouter", () => ({ push: vi.fn() }));
    vi.stubGlobal("ResizeObserver", class {
      observe() {}
      unobserve() {}
      disconnect() {}
    });

    const wrapper = mount(RecipeDataTable, {
      props: { recipes: [makeRecipeSummary({ name: "Tomato Soup", dateAdded: "2026-12-18" })] },
      global: {
        plugins: [createVuetify({ components: { VDataTable } })],
        stubs: { RecipeChip: true, UserAvatar: true },
      },
    });

    try {
      const cells = wrapper.findAll("tbody > tr > td");
      expect(cells.at(-1)!.text()).toBe("12/18/2026");
    }
    finally {
      wrapper.unmount();
    }
  });
});
