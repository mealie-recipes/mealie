import { mount } from "@vue/test-utils";
import { afterEach, describe, expect, test, vi } from "vitest";
import { defineComponent, h, nextTick, ref } from "vue";
import { createVuetify } from "vuetify";
import { VBtn, VForm, VIcon, VTextField } from "vuetify/components";
import messages from "~/lang/messages/en-US.json";
import BaseNumberInput from "./BaseNumberInput.vue";

vi.mock("~/composables/use-global-i18n", () => ({
  useGlobalI18n: () => ({
    t: (key: keyof typeof messages.validators, params: Record<string, unknown> = {}) => {
      const message = messages.validators[key.replace("validators.", "") as keyof typeof messages.validators];
      return message.replace(/\{(\w+)\}/g, (_, name) => String(params[name]));
    },
  }),
}));

let unmount = () => {};
afterEach(() => unmount());

function mountInput(initial: number | null, props: Record<string, unknown> = {}, locale = "en-US") {
  const value = ref<number | null>(initial);
  const emitted: (number | null)[] = [];
  const wrapper = mount(defineComponent({
    setup: () => () => h(VForm, () => h(BaseNumberInput, {
      "modelValue": value.value,
      "onUpdate:modelValue": (v: number | null | undefined) => {
        emitted.push(v ?? null);
        value.value = v ?? null;
      },
      ...props,
    })),
  }), {
    attachTo: document.body,
    global: { plugins: [createVuetify({ components: { VBtn, VForm, VIcon, VTextField }, locale: { locale } })] },
  });
  unmount = () => wrapper.unmount();

  const input = wrapper.find("input");
  return {
    wrapper,
    value,
    emitted,
    input,
    shown: () => input.element.value,
    type: async (text: string) => {
      input.element.focus();
      for (let i = 1; i <= text.length; i++) {
        await input.setValue(text.slice(0, i));
      }
    },
    blur: async () => {
      input.element.blur();
      await nextTick();
      await nextTick();
    },
    validate: async () => (await wrapper.findComponent(VForm).vm.validate()).valid,
  };
}

describe("typing", () => {
  test.each([
    ["1 1/2", "en-US", 1.5, "1.5"],
    ["1½", "en-US", 1.5, "1.5"],
    ["0,25", "en-US", 0.25, "0.25"],
    ["1,000", "en-US", 1000, "1000"],
    ["0.25", "nl-NL", 0.25, "0,25"],
    ["1.000", "nl-NL", 1000, "1000"],
  ])("%j in %s", async (text, locale, expected, tidied) => {
    const field = mountInput(0, { min: 0 }, locale);

    await field.type(text);
    expect(field.value.value).toBe(expected);
    expect(field.shown()).toBe(text);

    await field.blur();
    expect(field.shown()).toBe(tidied);
    expect(await field.validate()).toBe(true);
  });

  test("clearing the field empties the value", async () => {
    const field = mountInput(2);
    await field.input.setValue("");
    expect(field.value.value).toBeNull();
    expect(await field.validate()).toBe(true);
  });

  test("rounding a long decimal for display doesn't change the value", async () => {
    const field = mountInput(1 / 3);
    expect(field.shown()).toBe("0.333333");
    field.input.element.focus();
    await field.blur();
    expect(field.emitted).toEqual([]);
  });

  test("stays empty while typing when the parent stores an empty field as 0", async () => {
    const field = mountInput(2);
    field.input.element.focus();
    await field.input.setValue("");
    field.value.value = 0;
    await nextTick();
    expect(field.shown()).toBe("");
    await field.blur();
    expect(field.shown()).toBe("0");
  });
});

describe("invalid text", () => {
  test.each([
    ["1/", {}, "Must Be A Valid Number"],
    ["two", {}, "Must Be A Valid Number"],
    ["-1", { min: 0 }, "Must Be At Least 0"],
    ["6", { max: 5 }, "Must Be At Most 5"],
    ["1.5", { integer: true }, "Must Be A Whole Number"],
  ])("%j with %j is kept, reported, and blocks the form", async (text, props, message) => {
    const field = mountInput(3, props);
    await field.type(text);
    await field.blur();

    expect(field.value.value).toBe(3);
    expect(field.shown()).toBe(text);
    expect(await field.validate()).toBe(false);
    expect(field.wrapper.text()).toContain(message);
  });

  test("can be corrected", async () => {
    const field = mountInput(3);
    await field.type("1/");
    await field.blur();
    await field.type("1/2");
    expect(field.value.value).toBe(0.5);
    await field.blur();
    expect(field.shown()).toBe("0.5");
    expect(await field.validate()).toBe(true);
  });

  test("is replaced when the value changes from outside", async () => {
    const field = mountInput(3);
    await field.type("1/");
    field.value.value = 4;
    await nextTick();
    expect(field.shown()).toBe("4");
    expect(await field.validate()).toBe(true);
  });
});

test("Enter only reaches the parent when the text is valid", async () => {
  const onEnter = vi.fn();
  const field = mountInput(3, { onKeydown: onEnter });
  await field.type("1/");
  await field.input.trigger("keydown", { key: "Enter" });
  await nextTick();
  expect(onEnter).not.toHaveBeenCalled();
  expect(field.wrapper.text()).toContain("Must Be A Valid Number");

  await field.type("1/2");
  await nextTick();
  expect(field.wrapper.text()).not.toContain("Must Be A Valid Number");
  await field.input.trigger("keydown", { key: "Enter" });
  expect(onEnter).toHaveBeenCalledOnce();
});

test("resetting the form shows the value the parent kept", async () => {
  const value = ref<number>(300);
  const field = mountInput(300, {
    "modelValue": value.value,
    "onUpdate:modelValue": (v: number | null) => value.value = v ?? value.value,
  });
  await field.type("1/");
  await field.blur();
  await field.wrapper.findComponent(VForm).vm.reset();
  await nextTick();
  await nextTick();
  expect(value.value).toBe(300);
  expect(field.shown()).toBe("300");
});

test("keeps the text while typing when the parent rounds the value", async () => {
  const field = mountInput(4);
  await field.type("1/3");
  field.value.value = 0.333;
  await nextTick();
  expect(field.shown()).toBe("1/3");
});

test("extra rules receive the number", async () => {
  const rule = vi.fn((value: number | null) => value === 1.5 || "nope");
  const field = mountInput(null, { rules: [rule] });
  await field.input.setValue("1 1/2");
  expect(await field.validate()).toBe(true);
  expect(rule).toHaveBeenLastCalledWith(1.5);
});

describe("stepping", () => {
  test("arrow keys and buttons change the value within its limits", async () => {
    const field = mountInput(1.5, { min: 0, max: 3 });
    await field.input.trigger("keydown", { key: "ArrowUp" });
    expect(field.value.value).toBe(2.5);
    expect(field.shown()).toBe("2.5");

    await field.wrapper.find("[data-testid=increment]").trigger("click");
    expect(field.value.value).toBe(3);
    expect(field.wrapper.find("[data-testid=increment]").attributes("disabled")).toBeDefined();

    await field.wrapper.find("[data-testid=decrement]").trigger("click");
    expect(field.value.value).toBe(2);
  });

  test("doesn't introduce floating point noise", async () => {
    const field = mountInput(1.1);
    await field.input.trigger("keydown", { key: "ArrowDown" });
    expect(field.value.value).toBe(0.1);
  });

  test("starts an empty field at the minimum", async () => {
    const field = mountInput(null, { min: 1 });
    await field.wrapper.find("[data-testid=increment]").trigger("click");
    expect(field.value.value).toBe(1);
  });

  test("does nothing when disabled or readonly", async () => {
    for (const props of [{ disabled: true }, { readonly: true }]) {
      const field = mountInput(1, props);
      await field.input.trigger("keydown", { key: "ArrowUp" });
      expect(field.emitted).toEqual([]);
      field.wrapper.unmount();
      unmount = () => {};
    }
  });

  test("without the buttons, the arrow keys still work", async () => {
    const field = mountInput(1, { hideControls: true });
    expect(field.wrapper.find("button").exists()).toBe(false);
    await field.input.trigger("keydown", { key: "ArrowUp" });
    expect(field.value.value).toBe(2);
  });
});
