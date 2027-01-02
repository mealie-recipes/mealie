import { mount } from "@vue/test-utils";
import { beforeEach, describe, expect, test, vi } from "vitest";
import RecipeIngredientHtml from "./RecipeIngredientHtml.vue";
import type { RecipeIngredient } from "~/lib/api/types/recipe";
import { useLocales } from "~/composables/use-locales";

vi.mock("~/composables/use-locales");

function mountHtml(ingredient: RecipeIngredient) {
  return mount(RecipeIngredientHtml, {
    props: { ingredient },
    global: {
      stubs: {
        SafeMarkdown: {
          props: ["source"],
          template: "<span>{{ source }}</span>",
        },
      },
    },
  });
}

describe("RecipeIngredientHtml", () => {
  beforeEach(() => {
    vi.mocked(useLocales).mockReturnValue({
      locales: [{ value: "en-US", pluralFoodHandling: "without-unit" }],
      locale: { value: "en-US" },
    } as any);
  });

  test("renders optional marker inline after base text", () => {
    const wrapper = mountHtml({
      quantity: 1,
      food: { id: "food-1", name: "cilantro" },
      note: "chopped",
      optional: true,
    });

    const base = wrapper.find("span");
    expect(base.classes()).toContain("d-inline");
    expect(wrapper.text()).toBe("1 cilantro(optional) chopped");
  });

  test("renders optional marker after note for note-only ingredients", () => {
    const wrapper = mountHtml({
      note: "1 tbsp sesame seeds",
      optional: true,
    });

    expect(wrapper.find(".optional-label").exists()).toBe(true);
    expect(wrapper.text()).toBe("1 tbsp sesame seeds(optional)");
  });
});
