import { mount } from "@vue/test-utils";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { ref } from "vue";
import RecipeIngredientListItem from "./RecipeIngredientListItem.vue";
import type { RecipeIngredient } from "~/lib/api/types/recipe";
import { useLocales } from "~/composables/use-locales";

vi.mock("~/composables/use-locales");

function mountItem(ingredient: RecipeIngredient) {
  return mount(RecipeIngredientListItem, {
    props: { ingredient },
    global: {
      stubs: {
        SafeMarkdown: {
          props: ["source"],
          template: "<span>{{ source }}</span>",
        },
        RecipeIngredientSubstitutions: true,
      },
    },
  });
}

describe("RecipeIngredientListItem", () => {
  beforeEach(() => {
    vi.stubGlobal("useRoute", () => ({ params: { groupSlug: "home" } }));
    vi.stubGlobal("useMealieAuth", () => ({ user: ref({ groupSlug: "home" }) }));
    vi.mocked(useLocales).mockReturnValue({
      locales: [{ value: "en-US", pluralFoodHandling: "without-unit" }],
      locale: { value: "en-US" },
    } as any);
  });

  test("renders optional marker when ingredient is optional", () => {
    const wrapper = mountItem({
      quantity: 1,
      food: { id: "food-1", name: "cilantro" },
      optional: true,
    });

    expect(wrapper.find(".optional-label").exists()).toBe(true);
    expect(wrapper.find(".optional-label").text()).toBe("(optional)");
  });

  test("omits optional marker when ingredient is required or unset", () => {
    const requiredWrapper = mountItem({
      quantity: 1,
      food: { id: "food-1", name: "cilantro" },
      optional: false,
    });
    const unsetWrapper = mountItem({
      quantity: 1,
      food: { id: "food-1", name: "cilantro" },
    });

    expect(requiredWrapper.find(".optional-label").exists()).toBe(false);
    expect(unsetWrapper.find(".optional-label").exists()).toBe(false);
  });
});
