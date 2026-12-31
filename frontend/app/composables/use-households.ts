import { useAdminApi, useUserApi } from "~/composables/api";
import type { HouseholdCreate, HouseholdOut } from "~/lib/api/types/household";

const householdSelfRef = ref<HouseholdOut | null>(null);
const loading = ref(false);

export function resetHouseholdSelf() {
  householdSelfRef.value = null;
  loading.value = false;
}

export const useHouseholdSelf = function ({ autoFetch = true } = {}) {
  const api = useUserApi();
  const auth = useMealieAuth();

  async function refreshHouseholdSelf() {
    const user = auth.user.value;
    if (!user) {
      householdSelfRef.value = null;
      return;
    }
    loading.value = true;
    const { data } = await api.households.getCurrentUserHousehold();
    if (auth.user.value?.id === user.id && auth.user.value.householdId === user.householdId) {
      householdSelfRef.value = data;
    }
    loading.value = false;
  }

  const actions = {
    get() {
      if (!(householdSelfRef.value || loading.value)) {
        refreshHouseholdSelf();
      }

      return householdSelfRef;
    },
    async updatePreferences() {
      if (!householdSelfRef.value) {
        await refreshHouseholdSelf();
      }
      if (!householdSelfRef.value?.preferences) {
        return;
      }

      const { data } = await api.households.setPreferences(householdSelfRef.value.preferences);

      if (data) {
        householdSelfRef.value.preferences = data;
      }

      return data || undefined;
    },
    async refresh() {
      await refreshHouseholdSelf();
    },
  };

  const household = autoFetch ? actions.get() : householdSelfRef;

  return { actions, household };
};

export const useAdminHouseholds = function () {
  const api = useAdminApi();
  const loading = ref(false);
  const households = ref<HouseholdOut[] | null>(null);

  async function getAllHouseholds() {
    loading.value = true;
    const { data } = await api.households.getAll(1, -1, { orderBy: "name, group.name", orderDirection: "asc" });

    if (data) {
      households.value = data.items;
    }
    else {
      households.value = null;
    }

    loading.value = false;
  }

  async function refreshAllHouseholds() {
    await getAllHouseholds();
  }

  async function deleteHousehold(id: string | number) {
    loading.value = true;
    const { data } = await api.households.deleteOne(id);
    loading.value = false;
    await refreshAllHouseholds();
    return data;
  }

  async function createHousehold(payload: HouseholdCreate) {
    loading.value = true;
    const { data } = await api.households.createOne(payload);

    if (data && households.value) {
      households.value.push(data);
    }
    loading.value = false;
  }

  function useHouseholdsInGroup(groupIdRef: Ref<string>) {
    return computed(
      () => {
        return (households.value && groupIdRef.value)
          ? households.value.filter(h => h.groupId === groupIdRef.value)
          : [];
      },
    );
  }

  if (!households.value) {
    getAllHouseholds();
  }

  return {
    households,
    useHouseholdsInGroup,
    getAllHouseholds,
    refreshAllHouseholds,
    deleteHousehold,
    createHousehold,
  };
};
