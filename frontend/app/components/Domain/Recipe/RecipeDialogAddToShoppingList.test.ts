import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { reactive, ref } from "vue";
import RecipeDialogAddToShoppingList, { type RecipeWithScale } from "./RecipeDialogAddToShoppingList.vue";
import type { RecipeIngredient, ShoppingListAddRecipeParamsBulk, ShoppingListSummary } from "~/lib/api/types/household";
import type { RecipeOut } from "~/lib/api/types/recipe";
import { makeRecipe, makeRecipeSummary } from "~/tests/factories";

const mocks = vi.hoisted(() => ({
  getOne: vi.fn(),
  addRecipes: vi.fn(),
}));

vi.mock("~/composables/api", () => ({
  useUserApi: () => ({
    recipes: { getOne: mocks.getOne },
    shopping: { lists: { addRecipes: mocks.addRecipes } },
  }),
}));

vi.mock("~/composables/recipes", () => ({
  useIngredientTextParser: () => ({ parseIngredientText: () => "" }),
}));

vi.mock("~/composables/use-users/preferences", () => ({
  useShoppingListPreferences: () => ref({ viewAllLists: false }),
}));

vi.mock("~/composables/shopping-list-page/use-add-to-shopping-list-dialog", () => ({
  useNewShoppingListForm: () => ({
    form: reactive({ show: false, name: "", loading: false }),
    reset: vi.fn(),
    create: vi.fn(),
  }),
}));

vi.mock("~/composables/use-toast", () => ({
  alert: { success: vi.fn(), error: vi.fn() },
}));

const wrappers: VueWrapper[] = [];

const shoppingList = { id: "list-id", name: "Groceries", userId: "user-id" } as ShoppingListSummary;

function food(note: string): RecipeIngredient {
  return { quantity: 1, note, referenceId: note } as RecipeIngredient;
}

function linked(recipe: RecipeOut, quantity = 1): RecipeIngredient {
  return { quantity, note: "", referenceId: `ref-${recipe.slug}`, referencedRecipe: recipe } as RecipeIngredient;
}

function recipe(name: string, recipeIngredient: RecipeIngredient[]): RecipeOut {
  const slug = name.toLowerCase();
  return makeRecipe({ id: `${slug}-id`, name, slug, recipeIngredient });
}

const oil = recipe("Oil", [food("2 clove garlic")]);
const sauce = recipe("Sauce", [food("1 cup milk"), linked(oil)]);
const pasta = recipe("Pasta", [food("100 gram flour"), linked(sauce)]);
const pizza = recipe("Pizza", [food("1 pizza dough"), linked(sauce)]);
const lasagna = recipe("Lasagna", [food("12 lasagna sheets"), linked(sauce, 2)]);
const allRecipes = [oil, sauce, pasta, pizza, lasagna];

function planned(data: RecipeOut, scale = 1): RecipeWithScale {
  return { ...makeRecipeSummary({ id: data.id, name: data.name, slug: data.slug }), scale };
}

async function addToList(recipes: RecipeWithScale[]) {
  const wrapper = mount(RecipeDialogAddToShoppingList, {
    props: { modelValue: false, recipes, shoppingLists: [shoppingList] },
    global: {
      mocks: {
        $globals: { icons: {} },
        $vuetify: { display: { smAndDown: false } },
      },
      stubs: {
        BaseDialog: { template: "<div><slot /><button class=\"submit\" @click=\"$emit('submit')\" /></div>" },
        BaseButtonGroup: true,
        RecipeIngredientListItem: true,
      },
    },
  });
  wrappers.push(wrapper);

  await wrapper.setProps({ modelValue: true });
  await flushPromises();
  await wrapper.find("button.submit").trigger("click");
  await flushPromises();

  expect(mocks.addRecipes).toHaveBeenCalledExactlyOnceWith(shoppingList.id, expect.any(Array));
  const recipeData: ShoppingListAddRecipeParamsBulk[] = mocks.addRecipes.mock.lastCall?.[1] ?? [];
  return recipeData.map(({ recipeId, recipeIncrementQuantity }) => [recipeId, recipeIncrementQuantity]);
}

describe("RecipeDialogAddToShoppingList", () => {
  beforeEach(() => {
    mocks.getOne.mockImplementation((slug: string) =>
      Promise.resolve({ data: allRecipes.find(r => r.slug === slug) ?? null }),
    );
    mocks.addRecipes.mockResolvedValue({ error: null });
    vi.stubGlobal("useMealieAuth", () => ({
      user: ref({ id: "user-id", householdSlug: "home" }),
    }));
    vi.stubGlobal("useRouter", () => ({ push: vi.fn() }));
  });

  afterEach(() => {
    wrappers.forEach(wrapper => wrapper.unmount());
    wrappers.length = 0;
    mocks.getOne.mockReset();
    mocks.addRecipes.mockReset();
    vi.unstubAllGlobals();
  });

  test("adds one recipe and its linked recipes at the recipe scale", async () => {
    expect(await addToList([planned(pasta)])).toEqual([
      ["pasta-id", 1],
      ["sauce-id", 1],
      ["oil-id", 1],
    ]);
  });

  test("adds one scaled recipe and its linked recipes at that scale", async () => {
    expect(await addToList([planned(pasta, 2)])).toEqual([
      ["pasta-id", 2],
      ["sauce-id", 2],
      ["oil-id", 2],
    ]);
  });

  test("adds the linked recipes again when the same recipe is planned two times", async () => {
    expect(await addToList([planned(pasta), planned(pasta)])).toEqual([
      ["pasta-id", 2],
      ["sauce-id", 2],
      ["oil-id", 2],
    ]);
    expect(mocks.getOne).toHaveBeenCalledOnce();
  });

  test("adds the scales when two recipes share one linked recipe", async () => {
    expect(await addToList([planned(pasta), planned(pizza)])).toEqual([
      ["pasta-id", 1],
      ["sauce-id", 2],
      ["oil-id", 2],
      ["pizza-id", 1],
    ]);
  });

  test("multiplies the linked recipe quantity by the summed scale of a repeated recipe", async () => {
    expect(await addToList([planned(lasagna, 1.5), planned(lasagna, 0.5), planned(pasta)])).toEqual([
      ["lasagna-id", 2],
      ["sauce-id", 5],
      ["oil-id", 5],
      ["pasta-id", 1],
    ]);
  });

  test("adds the scales when one recipe uses the same linked recipe two times", async () => {
    const dish = recipe("Dish", [food("1 egg"), linked(sauce), linked(oil)]);
    expect(await addToList([{ ...dish, scale: 1 }])).toEqual([
      ["dish-id", 1],
      ["sauce-id", 1],
      ["oil-id", 2],
    ]);
  });

  test("keeps a recipe planned on its own apart from the same recipe as a linked recipe", async () => {
    expect(await addToList([planned(pasta), planned(sauce)])).toEqual([
      ["pasta-id", 1],
      ["sauce-id", 1],
      ["oil-id", 2],
      ["sauce-id", 1],
    ]);
  });
});
