import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { ref } from "vue";
import { useNewShoppingListName } from "../use-new-shopping-list-name";
import type { ShoppingListNameFormat } from "~/composables/use-users/preferences";

const preferences = ref({ viewAllLists: false, newListName: "blank" as ShoppingListNameFormat });
const locale = ref("en-US");

vi.mock("~/composables/use-users/preferences", () => ({
  useShoppingListPreferences: () => preferences,
}));
vi.mock("vue-i18n", async importOriginal => ({
  ...(await importOriginal<typeof import("vue-i18n")>()),
  useI18n: () => ({
    d: (date: Date, options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(locale.value, options).format(date),
  }),
}));

function named(...names: (string | null)[]) {
  return names.map(name => ({ name }));
}

describe("useNewShoppingListName", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    // late in the evening, when the date in UTC can already be the next day
    vi.setSystemTime(new Date(2026, 11, 26, 23, 30));
    locale.value = "en-US";
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test.each<[ShoppingListNameFormat, string]>([
    ["blank", ""],
    ["day", "Sat, Dec 26"],
    ["iso", "2026-12-26"],
  ])("names a new list with the %s format", (nameFormat, expected) => {
    preferences.value.newListName = nameFormat;
    expect(useNewShoppingListName().getNewListName()).toBe(expected);
  });

  test("uses the language of the app", () => {
    preferences.value.newListName = "day";
    locale.value = "de-DE";
    expect(useNewShoppingListName().getNewListName()).toBe("Sa., 26. Dez.");
  });

  test("numbers the name when lists already have it", () => {
    preferences.value.newListName = "iso";
    const { getNewListName } = useNewShoppingListName();

    expect(getNewListName(named("Groceries", null))).toBe("2026-12-26");
    expect(getNewListName(named("2026-12-26"))).toBe("2026-12-26 (2)");
    expect(getNewListName(named("2026-12-26", "2026-12-26 (2)"))).toBe("2026-12-26 (3)");
  });

  test("stays blank whatever lists there are", () => {
    preferences.value.newListName = "blank";
    expect(useNewShoppingListName().getNewListName(named("", "Groceries"))).toBe("");
  });
});
