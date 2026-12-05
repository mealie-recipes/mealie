import { shallowMount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import RecipeAssets from "./RecipeAssets.vue";
import type { RecipeAsset } from "~/lib/api/types/recipe";

vi.mock("~/composables/api", () => ({
  useUserApi: () => ({}),
  useStaticRoutes: () => ({ recipeAssetPath: (id: string, name: string) => `/api/media/${id}/${name}` }),
}));
vi.mock("~/composables/use-copy", () => ({ useCopy: () => ({ copyText: vi.fn() }) }));
vi.mock("~/composables/use-toast", () => ({ alert: { error: vi.fn() } }));

const photo: RecipeAsset = { name: "Dish", fileName: "dish.JPG", icon: "mdi-file-image" };
const document: RecipeAsset = { name: "Notes", fileName: "notes.pdf", icon: "mdi-file-pdf-box" };
const pass = { template: "<div><slot /></div>" };

function mountAssets(assets: RecipeAsset[]) {
  return shallowMount(RecipeAssets, {
    props: { modelValue: assets, slug: "recipe", recipeId: "1", edit: false, hideImages: true },
    global: {
      mocks: { $globals: { icons: {} } },
      stubs: {
        VCard: pass,
        VCardTitle: pass,
        VList: pass,
        VListItem: pass,
        VListItemTitle: pass,
        VAvatar: true,
        VBtn: true,
        VCardText: true,
        VDivider: true,
        VIcon: true,
        VImg: true,
        VMenu: true,
        VSelect: true,
        VSpacer: true,
        VTextField: true,
        AppButtonUpload: true,
        BaseDialog: true,
        RecipeImageLightbox: true,
      },
    },
  });
}

beforeEach(() => {
  vi.stubGlobal("useNuxtApp", () => ({ $globals: { icons: {} } }));
  vi.stubGlobal("useRequestURL", () => new URL("https://example.com"));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("RecipeAssets", () => {
  test("displays only non-image attachments while the Photos section is shown", async () => {
    const assets = [photo, document];
    const wrapper = mountAssets(assets);
    expect(wrapper.text()).toContain("Notes");
    expect(wrapper.text()).not.toContain("Dish");
    expect(assets).toEqual([photo, document]);

    await wrapper.setProps({ hideImages: false });
    expect(wrapper.text()).toContain("Dish");
    wrapper.unmount();
  });

  test("hides an image-only Assets section in view mode and shows it in edit mode", async () => {
    const wrapper = mountAssets([photo]);
    expect(wrapper.text()).toBe("");

    await wrapper.setProps({ edit: true });
    expect(wrapper.text()).toContain("Dish");
    wrapper.unmount();
  });
});
