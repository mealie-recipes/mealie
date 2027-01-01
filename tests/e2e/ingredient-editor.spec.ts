import { test, expect, Locator, Page } from "@playwright/test";

const username = "changeme@example.com";
const password = "MyPassword";

// a long unit and a 3-digit quantity, the examples from PR #9404
async function createUnitAndRecipe(page: Page, recipeName: string) {
  // logging in through the API sets the session cookie for the page as well
  const login = await page.request.post("/api/auth/token", { form: { username, password } });
  expect(login.ok()).toBeTruthy();

  const unit = await page.request.post("/api/units", { data: { name: "tablespoons" } });
  expect(unit.ok()).toBeTruthy();
  const food = await page.request.post("/api/foods", { data: { name: "sugar" } });
  expect(food.ok()).toBeTruthy();
  const recipe = await page.request.post("/api/recipes", { data: { name: recipeName } });
  expect(recipe.ok()).toBeTruthy();

  return { unit: await unit.json(), food: await food.json(), slug: await recipe.json() };
}

async function cleanUp(page: Page, { unit, food, slug }: Awaited<ReturnType<typeof createUnitAndRecipe>>) {
  await page.request.delete(`/api/recipes/${slug}`);
  await page.request.delete(`/api/foods/${food.id}`);
  await page.request.delete(`/api/units/${unit.id}`);
}

// text that does not fit is wider than the box that shows it
async function expectNotCutOff(field: Locator) {
  await expect(field).toBeVisible();
  await expect.poll(() => field.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
}

// 1180px: one row with very little space, 1400px: the width from issue #7615
for (const width of [1180, 1400]) {
  test(`recipe editor shows the full quantity and unit (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    const data = await createUnitAndRecipe(page, `Ingredient Editor ${width} ${Date.now()}`);

    try {
      const patched = await page.request.patch(`/api/recipes/${data.slug}`, {
        data: { recipeIngredient: [{ quantity: 250, unit: data.unit, food: data.food }] },
      });
      expect(patched.ok()).toBeTruthy();

      await page.goto(`/g/home/r/${data.slug}?edit=true`);
      const quantity = page.getByPlaceholder("Quantity");
      // on a busy machine the app can take more than 5 seconds to load
      await expect(quantity).toHaveValue("250", { timeout: 20_000 });

      await expectNotCutOff(quantity);
      await expectNotCutOff(page.getByText("tablespoons", { exact: true }));
    } finally {
      await cleanUp(page, data);
    }
  });
}

test("review of parsed ingredients shows the full quantity and unit (1180px)", async ({ page }) => {
  test.slow();
  await page.setViewportSize({ width: 1180, height: 1000 });
  const data = await createUnitAndRecipe(page, `Ingredient Review ${Date.now()}`);

  try {
    const patched = await page.request.patch(`/api/recipes/${data.slug}`, {
      data: { recipeIngredient: [{ note: "250 tablespoons sugar" }] },
    });
    expect(patched.ok()).toBeTruthy();

    await page.goto(`/g/home/r/${data.slug}?edit=true`);
    await page.getByRole("button", { name: "Parse", exact: true }).click();
    const dialog = page.getByRole("dialog");
    // the first parse after a start also loads the language model
    await expect(dialog.getByText("Review Parsed Ingredients")).toBeVisible({ timeout: 30_000 });
    const quantity = dialog.getByPlaceholder("Quantity");
    await expect(quantity).toHaveValue("250");

    await expectNotCutOff(quantity);
    await expectNotCutOff(dialog.getByText("tablespoons", { exact: true }));
  } finally {
    await cleanUp(page, data);
  }
});
