import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, test, vi } from "vitest";
import { nextTick } from "vue";
import { createVuetify } from "vuetify";
import { VBtn, VForm, VIcon } from "vuetify/components";
import AppButtonUpload from "./AppButtonUpload.vue";

const upload = vi.hoisted(() => vi.fn());
vi.mock("~/composables/api", () => ({ useUserApi: () => ({ upload: { file: upload } }) }));

function mountUpload(post: boolean, multiple = false) {
  vi.stubGlobal("useNuxtApp", () => ({ $globals: { icons: { upload: "mdi-upload" } } }));
  const wrapper = mount(AppButtonUpload, {
    props: { post, multiple },
    global: { plugins: [createVuetify({ components: { VBtn, VForm, VIcon } })] },
  });
  return { wrapper, input: wrapper.get("input"), button: wrapper.getComponent(VBtn) };
}

enableAutoUnmount(afterEach);
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  upload.mockReset();
});

describe("AppButtonUpload", () => {
  test("accepts a file after the user cancels the picker without a window focus event", async () => {
    const { wrapper, input, button } = mountUpload(false);
    const open = vi.spyOn(input.element, "click");

    await button.trigger("click");
    await input.trigger("cancel");
    expect(button.props("loading")).toBe(false);
    expect(wrapper.emitted("uploaded")).toBeUndefined();

    await button.trigger("click");
    expect(open).toHaveBeenCalledTimes(2);
    const file = new File(["x"], "photo.png", { type: "image/png" });
    Object.defineProperty(input.element, "files", { value: [file] });
    await input.trigger("change");

    expect(wrapper.emitted("uploaded")).toEqual([[file]]);
    expect(upload).not.toHaveBeenCalled();
  });

  test("passes all files to the parent when multiple files are allowed", async () => {
    const { wrapper, input } = mountUpload(false, true);
    const files = [new File(["x"], "one.png"), new File(["y"], "two.png")];
    Object.defineProperty(input.element, "files", { value: files });
    await input.trigger("change");

    expect(wrapper.emitted("uploaded")).toEqual([[files]]);
    expect(upload).not.toHaveBeenCalled();
  });

  test("keeps the button busy until the upload ends even if the window gains focus", async () => {
    const { wrapper, input, button } = mountUpload(true);
    const request = Promise.withResolvers<string>();
    upload.mockReturnValueOnce(request.promise);

    await button.trigger("click");
    Object.defineProperty(input.element, "files", { value: [new File(["x"], "photo.png")] });
    await input.trigger("change");
    window.dispatchEvent(new Event("focus"));
    await nextTick();
    expect(button.props("loading")).toBe(true);

    request.resolve("ok");
    await flushPromises();
    expect(button.props("loading")).toBe(false);
    expect(wrapper.emitted("uploaded")).toEqual([["ok"]]);
  });
});
