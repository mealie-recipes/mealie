import { mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { defineComponent, ref } from "vue";
import RecipeIngredientEditor from "./RecipeIngredientEditor.vue";

const mocks = vi.hoisted(() => ({
  useFoodStore: vi.fn(),
  useFoodData: vi.fn(),
  useUnitStore: vi.fn(),
  useUnitData: vi.fn(),
  createFood: vi.fn(),
  createUnit: vi.fn(),
}));

vi.mock("~/composables/api", () => ({
  useUserApi: () => ({}),
  usePublicExploreApi: () => ({ explore: {} }),
}));

vi.mock("~/composables/store", () => ({
  useFoodStore: mocks.useFoodStore,
  useFoodData: mocks.useFoodData,
  useUnitStore: mocks.useUnitStore,
  useUnitData: mocks.useUnitData,
}));

vi.mock("~/composables/recipes/use-recipe-search", async () => {
  const { ref } = await import("vue");
  return {
    useRecipeSearch: () => ({ data: ref([]), query: ref(""), trigger: vi.fn() }),
  };
});

vi.mock("~/composables/use-search", async () => {
  const { computed, ref } = await import("vue");

  return {
    useSearch: (items: unknown) => {
      const search = ref("");
      const filtered = computed(() => {
        const list = (Array.isArray(items) ? items : (items as { value: { name: string }[] }).value) ?? [];
        const term = search.value.trim().toLowerCase();
        return term ? list.filter(item => item.name.toLowerCase().includes(term)) : list;
      });
      return { search, filtered };
    },
  };
});

// Vuetify selects the first matching item on Enter. The stub copies that behaviour so the
// component's keyup handler and enterkeyhint attribute are exercised without mounting Vuetify.
const VAutocomplete = defineComponent({
  name: "VAutocomplete",
  inheritAttrs: false,
  props: {
    modelValue: { type: null, default: undefined },
    search: { type: String, default: "" },
    items: { type: Array as () => { name: string }[], default: () => [] },
    menuProps: { type: Object as () => Record<string, unknown>, default: () => ({}) },
  },
  emits: ["update:modelValue", "update:search"],
  computed: {
    inputAttrs(): Record<string, unknown> {
      const attrs = this.$attrs as Record<string, unknown>;
      return {
        class: attrs.class,
        style: attrs.style,
        placeholder: attrs.placeholder,
        enterkeyhint: attrs.enterkeyhint,
        onKeyup: attrs.onKeyup,
      };
    },
  },
  methods: {
    onInput(event: Event) {
      this.$emit("update:search", (event.target as HTMLInputElement).value);
    },
    blur() {
      (this.$el as HTMLElement).blur();
    },
    onKeydown(event: KeyboardEvent) {
      if (event.key !== "Enter" || !this.search) {
        return;
      }
      const first = this.items[0];
      if (first) {
        this.$emit("update:modelValue", first);
        this.$emit("update:search", first.name);
      }
    },
  },
  template: `<input v-bind="inputAttrs" :value="search" @input="onInput" @keydown="onKeydown" />`,
});

const VTextField = defineComponent({
  name: "VTextField",
  props: { modelValue: { type: String, default: "" } },
  emits: ["update:modelValue"],
  template: `<input class="text-field" :value="modelValue" @input="$emit('update:modelValue', $event.target.value)" />`,
});

const VNumberInput = defineComponent({
  name: "VNumberInput",
  props: { modelValue: { type: Number, default: null } },
  template: `<input class="quantity-field" type="number" :value="modelValue" />`,
});

const stubs = {
  BaseButton: { template: "<button type=\"button\"><slot /></button>" },
  BaseButtonGroup: { template: "<div />" },
  RecipeIngredientEditorLayout: { template: "<div><slot name=\"form\" /></div>" },
  RecipeIngredientSubstitutionEditor: true,
  VAutocomplete,
  VIcon: { template: "<span />" },
  VNumberInput,
  VTextField,
  VTooltip: true,
};

const wrappers: VueWrapper[] = [];

function stubPointer(pointer: "coarse" | "fine") {
  vi.stubGlobal("matchMedia", vi.fn().mockImplementation((query: string) => ({
    matches: pointer === "coarse" && query === "(pointer: coarse)",
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })));
}

function mountEditor(pointer: "coarse" | "fine" = "coarse") {
  stubPointer(pointer);

  const ingredient = ref({
    quantity: 1,
    unit: null,
    food: null,
    note: "",
    title: "",
    substitutions: [],
    referencedRecipe: null,
  });

  const wrapper = mount({
    components: { RecipeIngredientEditor },
    setup: () => ({ ingredient }),
    template: `<RecipeIngredientEditor v-model="ingredient" />`,
  }, {
    attachTo: document.body,
    global: {
      mocks: {
        $globals: {
          icons: { arrowUpDown: "", dotsVertical: "", delete: "", alert: "", swapHorizontal: "" },
        },
        $vuetify: { display: { mdAndDown: false } },
      },
      stubs,
    },
  });

  wrappers.push(wrapper);

  const autocompletes = wrapper.findAllComponents({ name: "VAutocomplete" });
  const unitInput = autocompletes[0]!.find("input");
  const foodInput = autocompletes[1]!.find("input");
  const noteInput = wrapper.find("input.text-field");

  return { wrapper, ingredient, unitInput, foodInput, noteInput };
}

describe("RecipeIngredientEditor mobile keyboard", () => {
  beforeEach(() => {
    const units = ref([{ id: "u1", name: "cup" }, { id: "u2", name: "tablespoon" }]);
    const foods = ref([{ id: "f1", name: "Butter" }, { id: "f2", name: "Garlic" }]);

    mocks.useUnitStore.mockReturnValue({ store: units, actions: { createOne: mocks.createUnit } });
    mocks.useUnitData.mockReturnValue({ data: { name: "" }, reset: vi.fn() });
    mocks.useFoodStore.mockReturnValue({ store: foods, actions: { createOne: mocks.createFood } });
    mocks.useFoodData.mockReturnValue({ data: { name: "" }, reset: vi.fn() });
    mocks.createUnit.mockReset();
    mocks.createFood.mockReset();

    vi.stubGlobal("useRoute", () => ({ params: { groupSlug: "family" } }));
    vi.stubGlobal("useMealieAuth", () => ({ user: ref({ groupSlug: "family" }) }));
    vi.stubGlobal("useLoggedInState", () => ({ isOwnGroup: ref(true) }));
    vi.stubGlobal("useNuxtApp", () => ({
      $globals: {
        icons: { arrowUpDown: "", dotsVertical: "", delete: "", alert: "", swapHorizontal: "" },
      },
    }));
  });

  afterEach(() => {
    wrappers.splice(0).forEach(wrapper => wrapper.unmount());
  });

  test("asks the mobile keyboard to show a next key on the unit and food fields", () => {
    const { unitInput, foodInput } = mountEditor();

    expect(unitInput.attributes("enterkeyhint")).toBe("next");
    expect(foodInput.attributes("enterkeyhint")).toBe("next");
  });

  test("selects the highlighted unit and moves focus to the food field", async () => {
    const { unitInput, foodInput, ingredient } = mountEditor("coarse");

    await unitInput.setValue("cu");
    await unitInput.trigger("keydown", { key: "Enter" });
    await unitInput.trigger("keyup", { key: "Enter" });

    expect(ingredient.value.unit).toMatchObject({ name: "cup" });
    expect(document.activeElement).toBe(foodInput.element);
  });

  test("selects the highlighted food and moves focus to the note field", async () => {
    const { foodInput, noteInput, ingredient } = mountEditor("coarse");

    await foodInput.setValue("gar");
    await foodInput.trigger("keydown", { key: "Enter" });
    await foodInput.trigger("keyup", { key: "Enter" });

    expect(ingredient.value.food).toMatchObject({ name: "Garlic" });
    expect(document.activeElement).toBe(noteInput.element);
  });

  test("moves to the next field from an empty unit field without creating a unit", async () => {
    const { unitInput, foodInput } = mountEditor("coarse");

    await unitInput.trigger("keydown", { key: "Enter" });
    await unitInput.trigger("keyup", { key: "Enter" });

    expect(mocks.createUnit).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(foodInput.element);
  });

  test("keeps desktop Enter behaviour", async () => {
    const { unitInput, ingredient } = mountEditor("fine");
    unitInput.element.focus();

    await unitInput.setValue("cu");
    await unitInput.trigger("keydown", { key: "Enter" });
    await unitInput.trigger("keyup", { key: "Enter" });

    expect(ingredient.value.unit).toMatchObject({ name: "cup" });
    expect(document.activeElement).toBe(unitInput.element);
  });

  test("bounds the unit and food dropdown menus to their input widths", () => {
    const { wrapper } = mountEditor();
    const autocompletes = wrapper.findAllComponents({ name: "VAutocomplete" });

    expect(autocompletes[0]!.props("menuProps")).toMatchObject({ maxWidth: "0px" });
    expect(autocompletes[1]!.props("menuProps")).toMatchObject({ maxWidth: "0px" });
  });
});
