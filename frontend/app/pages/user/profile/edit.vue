<template>
  <v-container class="narrow-container">
    <BasePageTitle divider>
      <template #header>
        <div class="d-flex flex-column align-center justify-center">
          <UserAvatar
            :tooltip="false"
            size="96"
            :user-id="userCopy.id!"
          />
          <AppButtonUpload
            class="my-1"
            file-name="profile"
            accept="image/*"
            :url="`/api/users/${userCopy.id}/image`"
            @uploaded="auth.getSession()"
          />
        </div>
      </template>
      <template #title>
        {{ $t("profile.user-settings") }}
      </template>
    </BasePageTitle>

    <section class="mt-5">
      <ToggleState tag="article">
        <template #activator="{ toggle, modelValue: toggleState }">
          <v-btn
            v-if="!toggleState && $appInfo.allowPasswordLogin"
            color="info"
            class="mt-2 mb-n3"
            @click="toggle"
          >
            <v-icon start>
              {{ $globals.icons.lock }}
            </v-icon>
            {{ $t("settings.change-password") }}
          </v-btn>
          <v-btn
            v-else-if="$appInfo.allowPasswordLogin"
            color="info"
            class="mt-2 mb-n3"
            @click="toggle"
          >
            <v-icon start>
              {{ $globals.icons.user }}
            </v-icon>
            {{ $t("settings.profile") }}
          </v-btn>
        </template>
        <template #default="{ modelValue: toggleState }">
          <v-slide-x-transition
            leave-absolute
            hide-on-leave
          >
            <div
              v-if="!toggleState"
              key="personal-info"
            >
              <BaseCardSectionTitle
                class="mt-10"
                :title="$t('profile.personal-information')"
              />
              <v-card
                tag="article"
                variant="outlined"
                style="border-color: lightgrey;"
              >
                <v-card-text class="pb-0">
                  <v-form ref="userUpdate">
                    <v-text-field
                      v-model="userCopy.username"
                      :label="$t('user.username')"
                      required
                      validate-on="blur"
                      density="comfortable"
                      variant="underlined"
                    />
                    <v-text-field
                      v-model="userCopy.fullName"
                      :label="$t('user.full-name')"
                      required
                      validate-on="blur"
                      density="comfortable"
                      variant="underlined"
                    />
                    <v-text-field
                      v-model="userCopy.email"
                      :label="$t('user.email')"
                      :rules="emailRules"
                      validate-on="blur"
                      :required="emailRequired"
                      density="comfortable"
                      variant="underlined"
                    />
                  </v-form>
                </v-card-text>
                <v-card-actions>
                  <v-spacer />
                  <BaseButton
                    update
                    @click="updateUser"
                  />
                </v-card-actions>
              </v-card>
            </div>
            <div
              v-else
              key="change-password"
            >
              <BaseCardSectionTitle
                class="mt-10"
                :title="$t('settings.change-password')"
              />
              <v-card variant="outlined" style="border-color: lightgrey;">
                <v-card-text class="pb-0">
                  <v-form ref="passChange">
                    <v-text-field
                      v-model="password.current"
                      :prepend-icon="$globals.icons.lock"
                      :label="$t('user.current-password')"
                      validate-on="blur"
                      :type="showPassword ? 'text' : 'password'"
                      :append-icon="showPassword ? $globals.icons.eye : $globals.icons.eyeOff"
                      :rules="[validators.minLength(1)]"
                      density="comfortable"
                      variant="underlined"
                      @click:append="showPassword = !showPassword"
                    />
                    <v-text-field
                      v-model="password.newOne"
                      :prepend-icon="$globals.icons.lock"
                      :label="$t('user.new-password')"
                      :type="showPassword ? 'text' : 'password'"
                      :append-icon="showPassword ? $globals.icons.eye : $globals.icons.eyeOff"
                      :rules="[validators.minLength(8)]"
                      density="comfortable"
                      variant="underlined"
                      @click:append="showPassword = !showPassword"
                    />
                    <v-text-field
                      v-model="password.newTwo"
                      :prepend-icon="$globals.icons.lock"
                      :label="$t('user.confirm-password')"
                      :rules="[password.newOne === password.newTwo || $t('user.password-must-match')]"
                      validate-on="blur"
                      :type="showPassword ? 'text' : 'password'"
                      :append-icon="showPassword ? $globals.icons.eye : $globals.icons.eyeOff"
                      density="comfortable"
                      variant="underlined"
                      @click:append="showPassword = !showPassword"
                    />
                    <UserPasswordStrength v-model="password.newOne" />
                  </v-form>
                </v-card-text>
                <v-card-actions>
                  <v-spacer />
                  <BaseButton
                    update
                    :disabled="!passwordsMatch || password.current.length < 0"
                    @click="updatePassword"
                  />
                </v-card-actions>
              </v-card>
            </div>
          </v-slide-x-transition>
        </template>
      </ToggleState>
    </section>
    <section>
      <BaseCardSectionTitle
        class="mt-10"
        :title="$t('profile.preferences')"
      />
      <v-card variant="outlined" style="border-color: lightgrey;">
        <v-card-text>
          <v-combobox
            v-model="selectedDefaultActivity"
            :label="$t('user.default-activity')"
            :items="activityOptions"
            :hint="$t('user.default-activity-hint')"
            density="comfortable"
            variant="underlined"
            validate-on="blur"
            persistent-hint
          />
          <v-select
            v-model="shoppingListPreferences.newListName"
            class="mt-4"
            :label="$t('user.new-shopping-list-name')"
            :items="newListNameOptions"
            :hint="$t('user.new-shopping-list-name-hint')"
            density="comfortable"
            variant="underlined"
            persistent-hint
          />
          <v-checkbox
            v-model="userCopy.showAnnouncements"
            hide-details
            :label="$t('announcements.show-announcements-from-mealie')"
            color="primary"
            @change="updateUser"
          />
          <v-checkbox
            v-model="userCopy.advanced"
            hide-details
            :label="$t('profile.show-advanced-description')"
            color="primary"
            @change="updateUser"
          />
        </v-card-text>
      </v-card>
      <nuxt-link
        class="mt-5 d-flex flex-column justify-center text-center text-primary"
        :to="`/group`"
      > {{
        $t('profile.looking-for-privacy-settings') }} </nuxt-link>
      <div class="d-flex flex-wrap justify-center mt-5">
        <v-btn
          variant="outlined"
          class="rounded-xl my-1 mx-1"
          :to="`/user/profile`"
          nuxt
          exact
        >
          <v-icon start>
            {{ $globals.icons.backArrow }}
          </v-icon>
          {{ $t('profile.back-to-profile') }}
        </v-btn>
      </div>
    </section>
  </v-container>
</template>

<script setup lang="ts">
import { useUserApi } from "~/composables/api";
import UserAvatar from "~/components/Domain/User/UserAvatar.vue";
import UserPasswordStrength from "~/components/Domain/User/UserPasswordStrength.vue";
import { validators } from "~/composables/use-validators";
import { useNewShoppingListName } from "~/composables/shopping-list-page/use-new-shopping-list-name";
import { useShoppingListPreferences, useUserActivityPreferences } from "~/composables/use-users/preferences";
import useDefaultActivity from "~/composables/use-default-activity";
import { ActivityKey } from "~/lib/api/types/activity";
import type { UserBase } from "~/lib/api/types/user";
import type { VForm } from "~/types/auto-forms";

definePageMeta({
  middleware: ["auth"],
});

const i18n = useI18n();
const auth = useMealieAuth();
const { getDefaultActivityLabels, getActivityLabel, getActivityKey } = useDefaultActivity();
const user = computed(() => auth.user.value);

useSeoMeta({
  title: i18n.t("settings.profile"),
});

const activityPreferences = useUserActivityPreferences();
const activityOptions = getDefaultActivityLabels(i18n);
const selectedDefaultActivity = ref(getActivityLabel(i18n, activityPreferences.value.defaultActivity));
watch(selectedDefaultActivity, () => {
  activityPreferences.value.defaultActivity = getActivityKey(i18n, selectedDefaultActivity.value) ?? ActivityKey.RECIPES;
});

const shoppingListPreferences = useShoppingListPreferences();
const { formatName } = useNewShoppingListName();
const newListNameOptions = computed(() => [
  { value: "blank", title: i18n.t("user.new-shopping-list-name-blank") },
  { value: "day", title: formatName("day") },
  { value: "iso", title: formatName("iso") },
]);

const userCopy = ref({ ...user.value });
watch(user, () => {
  userCopy.value = { ...user.value };
});

const api = useUserApi();
const showPassword = ref(false);
const password = reactive({
  current: "",
  newOne: "",
  newTwo: "",
});

const passwordsMatch = computed(() => password.newOne === password.newTwo && password.newOne.length > 0);

const userUpdate = ref<VForm | null>(null);

// Users without a saved email (for example, OIDC users) can save their profile without adding one.
const emailRequired = computed(() => !!user.value?.email);
const emailRules = computed(() => {
  if (emailRequired.value) {
    return [validators.required, validators.email];
  }
  return [(v: string | null | undefined) => (v ? validators.email(v) : true)];
});

async function updateUser() {
  const { valid } = (await userUpdate.value?.validate()) ?? { valid: false };
  if (!valid) return;

  const userData = userCopy.value;
  if (!userData?.id || (emailRequired.value && !userData.email)) return;

  const updatePayload: UserBase = {
    id: userData.id,
    username: userData.username,
    fullName: userData.fullName,
    email: userData.email || null,
    authMethod: userData.authMethod,
    admin: userData.admin,
    group: userData.group,
    household: userData.household,
    showAnnouncements: userData.showAnnouncements,
    advanced: userData.advanced,
    canInvite: userData.canInvite,
    canManage: userData.canManage,
    canManageHousehold: userData.canManageHousehold,
    canOrganize: userData.canOrganize,
  };

  const { response } = await api.users.updateOne(userData.id, updatePayload);
  if (response?.status === 200) {
    auth.getSession();
  }
}

async function updatePassword() {
  if (!userCopy.value?.id) {
    return;
  }
  const { response } = await api.users.changePassword({
    currentPassword: password.current,
    newPassword: password.newOne,
  });

  if (response?.status === 200) {
    // The new password invalidates this session server-side, so end it here rather than letting the
    // next request fail its way to the login page.
    await auth.signOut();
  }
}
</script>
