import { mount } from "@vue/test-utils";
import { describe, expect, test, vi } from "vitest";
import RecipePhotos from "./RecipePhotos.vue";
import type { RecipeAsset } from "~/lib/api/types/recipe";

vi.mock("~/composables/api", () => ({
  useStaticRoutes: () => ({
    recipeAssetPath: (id: string, name: string) => `/api/media/recipes/${id}/assets/${name}`,
  }),
}));

const photo: RecipeAsset = { name: "Dish", fileName: "dish.jpg", icon: "mdi-file-image" };
const card: RecipeAsset = { name: "Card", fileName: "card.png", icon: "mdi-file-image" };
const document: RecipeAsset = { name: "Notes", fileName: "notes.pdf", icon: "mdi-file-pdf-box" };

const pass = { template: "<div><slot /></div>" };

function mountPhotos(assets: RecipeAsset[] = [photo, card, document], heroImageUrl?: string) {
  return mount(RecipePhotos, {
    props: {
      recipeId: "recipe-1",
      assets,
      heroImageUrl,
      heroImageAlt: "Recipe",
    },
    global: {
      stubs: {
        VRow: pass,
        VCol: pass,
        VCard: pass,
        VImg: {
          props: ["src", "alt"],
          template: "<img :src=\"src\" :alt=\"alt\">",
        },
        RecipeImageLightbox: {
          name: "RecipeImageLightbox",
          props: ["modelValue", "index", "items"],
          emits: ["update:modelValue", "update:index"],
          template: "<div />",
        },
      },
    },
  });
}

describe("RecipePhotos", () => {
  test("shows only image assets and hides the section when there are none", () => {
    const withPhotos = mountPhotos([photo, document, card]);
    expect(withPhotos.findAll(".photo-preview")).toHaveLength(2);
    withPhotos.unmount();

    const withoutPhotos = mountPhotos([document]);
    expect(withoutPhotos.find("section").exists()).toBe(false);
    withoutPhotos.unmount();
  });

  test("opens the clicked photo at its index in the combined gallery", async () => {
    const wrapper = mountPhotos([photo, card], "/api/media/recipes/recipe-1/images/original.webp");
    const previews = wrapper.findAll(".photo-preview");
    await previews[1].trigger("click");

    const lightbox = wrapper.findComponent({ name: "RecipeImageLightbox" });
    expect(lightbox.props("index")).toBe(2);
    expect(lightbox.props("items")).toHaveLength(3);
    expect(lightbox.props("items")[2]).toMatchObject({ src: "/api/media/recipes/recipe-1/assets/card.png" });
    wrapper.unmount();
  });

  test("opens the first photo at index zero when there is no cover image", async () => {
    const wrapper = mountPhotos([photo, card]);
    await wrapper.findAll(".photo-preview")[0].trigger("click");

    const lightbox = wrapper.findComponent({ name: "RecipeImageLightbox" });
    expect(lightbox.props("index")).toBe(0);
    expect(lightbox.props("items")).toHaveLength(2);
    wrapper.unmount();
  });

  test("provides accessible labels and alt text", () => {
    const wrapper = mountPhotos([photo]);
    const preview = wrapper.get(".photo-preview");
    expect(preview.attributes("aria-label")).toBe("View photo: Dish");
    expect(wrapper.get("img").attributes("alt")).toBe("Dish");
    wrapper.unmount();
  });
});
