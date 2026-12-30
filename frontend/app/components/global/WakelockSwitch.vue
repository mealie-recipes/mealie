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
let shouldAskAgain = false;
let isUnmounted = false;
async function lockScreen() {
  if (wakeIsSupported) {
    // useWakeLock would ask by itself once the page is visible, and nothing would handle a refusal
    if (document.visibilityState !== "visible") {
      shouldAskAgain = true;
      return;
    }

    console.debug("Wake Lock Requested");
    try {
      await request("screen");
      // the lock may arrive after the user has turned the switch off or left the page
      if (isUnmounted || !userExperiencePreferences.value.lockScreen) {
        await release();
      }
    }
    catch (error) {
      // Safari refuses the lock until the user has clicked or tapped the page
      console.debug("Wake Lock Refused", error);
      shouldAskAgain = true;
    }
  }
}
async function unlockScreen() {
  if (wakeIsSupported || isActive.value) {
    console.debug("Wake Lock Released");
    await release();
  }
}
function askAgain() {
  if (shouldAskAgain) {
    shouldAskAgain = false;
    // wait until the click is handled, since it may turn the switch off
    setTimeout(handleLock);
  }
}
// some elements stop the click before it bubbles up to the window
useEventListener(window, "click", askAgain, { capture: true });
useEventListener(document, "visibilitychange", askAgain);
onMounted(() => handleLock());
onUnmounted(() => {
  isUnmounted = true;
  unlockScreen();
});
</script>
