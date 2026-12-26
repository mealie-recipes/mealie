import { flushPromises, mount } from "@vue/test-utils";
import { ref } from "vue";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import HtmlImportPage from "./html.vue";
import { i18n } from "~/tests/setup";

const mocks = vi.hoisted(() => ({
  createOneByHtmlOrJson: vi.fn(),
  navigateToRecipe: vi.fn(),
  refreshTags: vi.fn(),
}));

vi.mock("~/composables/api", () => ({
  useUserApi: () => ({
    recipes: {
      createOneByHtmlOrJson: mocks.createOneByHtmlOrJson,
    },
  }),
}));

vi.mock("~/composables/store/use-tag-store", () => ({
  useTagStore: () => ({
    actions: {
      refresh: mocks.refreshTags,
    },
  }),
}));

vi.mock("~/composables/use-groups", () => ({
  useGroupSelf: () => ({
    group: ref({ aiProviderSettings: { aiEnabled: false } }),
  }),
}));

vi.mock("~/composables/use-new-recipe-options", () => ({
  useNewRecipeOptions: () => ({
    importKeywordsAsTags: false,
    importCategories: false,
    stayInEditMode: false,
    parseRecipe: vi.fn(),
    navigateToRecipe: mocks.navigateToRecipe,
  }),
}));

vi.mock("~/composables/use-validators", () => ({
  validators: {
    required: () => true,
  },
}));

describe("HTML/JSON recipe import page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(i18n.global, "t").mockImplementation((key: string | number) => String(key));
    vi.stubGlobal("useMealieAuth", () => ({
      user: ref({ groupSlug: "home" }),
    }));
    vi.stubGlobal("useRoute", () => ({
      params: { groupSlug: "home" },
    }));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function mountPage() {
    return mount(HtmlImportPage, {
      global: {
        mocks: {
          $globals: { icons: { robot: "mdi-robot" } },
        },
        stubs: {
          "v-form": {
            template: "<form @submit.prevent=\"$emit('submit', $event)\"><slot /></form>",
            methods: {
              validate: async () => ({ valid: true }),
            },
          },
          "v-textarea": {
            props: ["modelValue"],
            template: "<textarea :value=\"modelValue\" @input=\"$emit('update:modelValue', $event.target.value)\" />",
          },
          "v-alert": {
            template: "<div data-testid=\"import-error-alert\"><slot /></div>",
          },
          "BaseButton": {
            props: ["loading"],
            template: "<button type=\"submit\" :data-loading=\"String(loading)\"><slot /></button>",
          },
          "v-card": { template: "<div><slot /></div>" },
          "v-card-title": { template: "<div><slot /></div>" },
          "v-card-text": { template: "<div data-testid=\"progress-text\"><slot /></div>" },
          "v-card-actions": { template: "<div><slot /></div>" },
          "v-divider": true,
          "v-icon": true,
          "v-switch": true,
          "v-checkbox": true,
          "v-text-field": true,
          "v-expand-transition": { template: "<div><slot /></div>" },
          "client-only": { template: "<div><slot /></div>" },
          "RecipeJsonEditor": true,
          "router-link": { template: "<a><slot /></a>" },
          "DomainRecipeNewRecipeOptions": true,
        },
      },
    });
  }

  test("shows error, stops loading, clears progress, and preserves input when createOneByHtmlOrJson rejects", async () => {
    const pastedInput = '{"name":"Not a recipe"}';
    mocks.createOneByHtmlOrJson.mockImplementation(async (_data, _tags, _cats, _url, onProgress) => {
      onProgress?.("Importing...");
      throw new Error("Network failure");
    });

    const wrapper = mountPage();
    const textarea = wrapper.find("textarea");
    await textarea.setValue(pastedInput);

    await wrapper.find("form").trigger("submit");
    await flushPromises();

    expect(wrapper.find('[data-testid="import-error-alert"]').exists()).toBe(true);
    expect(wrapper.find('button[type="submit"]').attributes("data-loading")).toBe("false");
    expect(wrapper.text()).not.toContain("Importing...");
    expect((wrapper.find("textarea").element as HTMLTextAreaElement).value).toBe(pastedInput);
  });

  test("shows error, stops loading, and preserves input when stream returns BAD_RECIPE_DATA", async () => {
    const pastedInput = '{"name":"Not a recipe"}';
    mocks.createOneByHtmlOrJson.mockResolvedValue({
      response: null,
      data: null,
      error: new Error("BAD_RECIPE_DATA"),
    });

    const wrapper = mountPage();
    await wrapper.find("textarea").setValue(pastedInput);
    await wrapper.find("form").trigger("submit");
    await flushPromises();

    expect(wrapper.find('[data-testid="import-error-alert"]').exists()).toBe(true);
    expect(wrapper.find('button[type="submit"]').attributes("data-loading")).toBe("false");
    expect((wrapper.find("textarea").element as HTMLTextAreaElement).value).toBe(pastedInput);
  });

  test("navigates to recipe when import succeeds", async () => {
    const validInput = '{"@context":"https://schema.org/","@type":"Recipe","name":"Test"}';
    mocks.createOneByHtmlOrJson.mockResolvedValue({
      response: { status: 201, data: "test-recipe" },
      data: "test-recipe",
      error: null,
    });

    const wrapper = mountPage();
    await wrapper.find("textarea").setValue(validInput);
    await wrapper.find("form").trigger("submit");
    await flushPromises();

    expect(mocks.navigateToRecipe).toHaveBeenCalledWith("test-recipe", "home", "/g/home/r/create/html");
  });
});
