import { resetCategoryStore, useCategoryStore, usePublicCategoryStore } from "./use-category-store";
import { resetFoodStore, useFoodStore, usePublicFoodStore } from "./use-food-store";
import { resetHouseholdStore, useHouseholdStore, usePublicHouseholdStore } from "./use-household-store";
import { resetLabelStore, useLabelStore, usePublicLabelStore } from "./use-label-store";
import { resetTagStore, usePublicTagStore, useTagStore } from "./use-tag-store";
import { resetToolStore, usePublicToolStore, useToolStore } from "./use-tool-store";
import { resetUnitStore } from "./use-unit-store";
import { resetCookbookStore } from "./use-cookbook-store";
import { resetUserStore, useUserStore } from "./use-user-store";
import { useLoggedInState } from "~/composables/use-logged-in-state";
import { Organizer } from "~/lib/api/types/non-generated";

export { useCategoryStore, usePublicCategoryStore, useCategoryData, resetCategoryStore } from "./use-category-store";
export { useFoodStore, usePublicFoodStore, useFoodData, resetFoodStore } from "./use-food-store";
export { useHouseholdStore, usePublicHouseholdStore, resetHouseholdStore } from "./use-household-store";
export { useLabelStore, usePublicLabelStore, useLabelData, resetLabelStore } from "./use-label-store";
export { useTagStore, usePublicTagStore, useTagData, resetTagStore } from "./use-tag-store";
export { useToolStore, usePublicToolStore, useToolData, resetToolStore } from "./use-tool-store";
export { useUnitStore, useUnitData, resetUnitStore } from "./use-unit-store";
export { useCookbookStore, usePublicCookbookStore, resetCookbookStore } from "./use-cookbook-store";
export { useUserStore, resetUserStore } from "./use-user-store";

export function clearAllStores() {
  resetCategoryStore();
  resetFoodStore();
  resetHouseholdStore();
  resetLabelStore();
  resetTagStore();
  resetToolStore();
  resetUnitStore();
  resetCookbookStore();
  resetUserStore();
}

export interface OrganizerStoreItem {
  id?: string | null;
  name?: string | null;
  fullName?: string | null;
}

export interface OrganizerStore {
  store: Ref<OrganizerStoreItem[]>;
  actions: {
    refresh: () => Promise<unknown>;
    createOne?: (item: { name: string }) => Promise<OrganizerStoreItem | null | undefined>;
  };
}

/**
 * Stores for the given organizer types, read from the public explore API when
 * the viewer isn't logged in to the current group.
 *
 * Users are private, so there's no public user store; `Organizer.User` is left
 * out of the result for those viewers.
 */
export function useOrganizerStores(types: Organizer[]): Partial<Record<Organizer, OrganizerStore>> {
  const auth = useMealieAuth();
  const route = useRoute();
  const { isOwnGroup } = useLoggedInState();
  const groupSlug = (route.params.groupSlug as string) || auth.user.value?.groupSlug || "";

  const privateStores: Record<Organizer, () => unknown> = {
    [Organizer.Category]: () => useCategoryStore(),
    [Organizer.Tag]: () => useTagStore(),
    [Organizer.Tool]: () => useToolStore(),
    [Organizer.Food]: () => useFoodStore(),
    [Organizer.Label]: () => useLabelStore(),
    [Organizer.Household]: () => useHouseholdStore(),
    [Organizer.User]: () => useUserStore(),
  };

  const publicStores: Partial<Record<Organizer, () => unknown>> = {
    [Organizer.Category]: () => usePublicCategoryStore(groupSlug),
    [Organizer.Tag]: () => usePublicTagStore(groupSlug),
    [Organizer.Tool]: () => usePublicToolStore(groupSlug),
    [Organizer.Food]: () => usePublicFoodStore(groupSlug),
    [Organizer.Label]: () => usePublicLabelStore(groupSlug),
    [Organizer.Household]: () => usePublicHouseholdStore(groupSlug),
  };

  const factories = isOwnGroup.value ? privateStores : publicStores;
  const stores: Partial<Record<Organizer, OrganizerStore>> = {};
  for (const type of new Set(types)) {
    const factory = factories[type];
    if (factory) {
      stores[type] = factory() as OrganizerStore;
    }
  }

  return stores;
}
