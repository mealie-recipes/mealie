import { format } from "date-fns";
import type { ShoppingListNameFormat } from "~/composables/use-users/preferences";
import { useShoppingListPreferences } from "~/composables/use-users/preferences";

/** The name a new shopping list starts out with, as set in the user's preferences for this device. */
export function useNewShoppingListName() {
  const i18n = useI18n();
  const preferences = useShoppingListPreferences();

  function formatName(nameFormat: ShoppingListNameFormat, date = new Date()): string {
    switch (nameFormat) {
      case "day":
        return i18n.d(date, { weekday: "short", month: "short", day: "numeric" });
      case "iso":
        return format(date, "yyyy-MM-dd");
      default:
        return "";
    }
  }

  /** Numbers the name if a list already has it, so two lists made on the same day can be told apart. */
  function getNewListName(lists: { name?: string | null }[] = []): string {
    const name = formatName(preferences.value.newListName);
    if (!name) {
      return "";
    }

    const taken = new Set(lists.map(list => list.name));
    let unique = name;
    for (let i = 2; taken.has(unique); i++) {
      unique = `${name} (${i})`;
    }

    return unique;
  }

  return { formatName, getNewListName };
}
