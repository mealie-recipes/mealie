<template>
  <div
    v-if="wakeIsSupported"
    class="d-print-none d-flex px-2"
    :class="$vuetify.display.smAndDown ? 'justify-center' : 'justify-end'"
  >
    <v-switch
      v-model="wakeLock"
      color="primary"
      :label="$t('recipe.screen-awake')"
    />
  </div>
</template>

<script setup lang="ts">
import { useEventListener, useWakeLock } from "@vueuse/core";
import { useUserExperiencePreferences } from "~/composables/use-users/preferences";

const { isSupported: wakeIsSupported, isActive, request, release } = useWakeLock();
const userExperiencePreferences = useUserExperiencePreferences();

function handleLock() {
  if (userExperiencePreferences.value.lockScreen) {
    lockScreen();
  }
  else {
    unlockScreen();
  }
}

const wakeLock = computed({
  get: () => userExperiencePreferences.value.lockScreen,
  set: () => {
    userExperiencePreferences.value.lockScreen = !userExperiencePreferences.value.lockScreen;
    handleLock();
  },
});
// Safari refuses the lock until the user has clicked or tapped the page
let wasRefused = false;
let isUnmounted = false;
async function lockScreen() {
  if (wakeIsSupported) {
    console.debug("Wake Lock Requested");
    try {
      await request("screen");
      // the lock may arrive after the user has left the page
      if (isUnmounted) {
        await release();
      }
    }
    catch (error) {
      console.debug("Wake Lock Refused", error);
      wasRefused = true;
    }
  }
}
async function unlockScreen() {
  if (wakeIsSupported || isActive.value) {
    console.debug("Wake Lock Released");
    await release();
  }
}
useEventListener(window, "click", () => {
  if (wasRefused) {
    wasRefused = false;
    // wait until the click is handled, since it may turn the switch off
    setTimeout(handleLock);
  }
});
onMounted(() => handleLock());
onUnmounted(() => {
  isUnmounted = true;
  unlockScreen();
});
</script>
