import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { createVuetify } from "vuetify";
import { VSwitch } from "vuetify/components";
import WakelockSwitch from "./WakelockSwitch.vue";

/** The browser's side of a granted lock */
class FakeLock extends EventTarget {
  released = false;
  type = "screen";
  release = async () => {
    this.released = true;
  };
}

/** Safari's answer until the user has clicked or tapped the page */
const refuse = () => Promise.reject(new DOMException("Permission was denied", "NotAllowedError"));

const requestLock = vi.fn<() => Promise<FakeLock>>();
let locks: FakeLock[];
let unmount = () => {};

async function mountSwitch() {
  const wrapper = mount(WakelockSwitch, {
    attachTo: document.body,
    global: { plugins: [createVuetify({ components: { VSwitch } })] },
  });
  unmount = () => wrapper.unmount();
  await flushPromises();
  return wrapper;
}

async function clickPage() {
  document.body.click();
  // the switch answers a click after the browser has handled it
  await new Promise(resolve => setTimeout(resolve));
  await flushPromises();
}

const isScreenLocked = () => locks.some(lock => !lock.released);

describe("WakelockSwitch", () => {
  beforeEach(() => {
    localStorage.clear();
    locks = [];
    requestLock.mockReset().mockImplementation(async () => {
      const lock = new FakeLock();
      locks.push(lock);
      return lock;
    });
    Object.defineProperty(navigator, "wakeLock", { configurable: true, value: { request: requestLock } });
  });

  afterEach(() => {
    unmount();
    Reflect.deleteProperty(navigator, "wakeLock");
  });

  test("keeps the screen awake as soon as the page opens", async () => {
    await mountSwitch();
    expect(isScreenLocked()).toBe(true);

    await clickPage();
    expect(requestLock).toHaveBeenCalledTimes(1);
  });

  test("asks again on the next click after the browser refused", async () => {
    requestLock.mockImplementationOnce(refuse).mockImplementationOnce(refuse);
    await mountSwitch();
    expect(isScreenLocked()).toBe(false);

    await clickPage();
    expect(isScreenLocked()).toBe(false);

    await clickPage();
    expect(isScreenLocked()).toBe(true);
    expect(requestLock).toHaveBeenCalledTimes(3);
  });

  test("doesn't ask again when the click turns the switch off", async () => {
    requestLock.mockImplementationOnce(refuse);
    const wrapper = await mountSwitch();

    wrapper.find("input").element.click();
    await clickPage();
    expect(wrapper.find("input").element.checked).toBe(false);
    expect(requestLock).toHaveBeenCalledTimes(1);
  });

  test("doesn't keep the screen awake when the click leaves the page", async () => {
    requestLock.mockImplementationOnce(refuse);
    const wrapper = await mountSwitch();

    document.body.click();
    wrapper.unmount();
    unmount = () => {};
    await clickPage();
    expect(isScreenLocked()).toBe(false);
  });
});
