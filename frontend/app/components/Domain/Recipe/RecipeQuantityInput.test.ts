import { mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, describe, expect, test } from "vitest";
import { nextTick } from "vue";
import { createVuetify } from "vuetify";
import { VBtn, VTextField } from "vuetify/components";
import RecipeQuantityInput from "./RecipeQuantityInput.vue";

let wrapper: VueWrapper;

function mountInput(modelValue: number | null, locale = "en") {
  const vuetify = createVuetify({ components: { VBtn, VTextField }, locale: { locale } });
  wrapper = mount(RecipeQuantityInput, {
    props: {
      modelValue,
      "onUpdate:modelValue": (value: number | null | undefined) => wrapper.setProps({ modelValue: value }),
    },
    global: { plugins: [vuetify] },
    attachTo: document.body,
  });
  const input = wrapper.find("input");
  return { input, element: input.element as HTMLInputElement };
}

const quantity = () => wrapper.props("modelValue");

async function typeAndLeave(element: HTMLInputElement, text: string) {
  element.focus();
  // one input event for each character, as a browser sends them
  for (let length = 1; length <= text.length; length++) {
    element.value = text.slice(0, length);
    element.dispatchEvent(new Event("input", { bubbles: true }));
    await nextTick();
    expect(element.value).toBe(text.slice(0, length));
  }
  element.blur();
  await nextTick();
}

afterEach(() => wrapper.unmount());

describe("RecipeQuantityInput", () => {
  test.each([
    { locale: "en", text: "1 1/2", expected: 1.5, shown: "1.5" },
    { locale: "en", text: "3/4", expected: 0.75, shown: "0.75" },
    { locale: "en", text: "1,5", expected: 1.5, shown: "1.5" },
    { locale: "nl", text: "1.5", expected: 1.5, shown: "1,5" },
    { locale: "nl", text: "2 1/4", expected: 2.25, shown: "2,25" },
  ])("reads \"$text\" as $expected in the $locale locale", async ({ locale, text, expected, shown }) => {
    const { element } = mountInput(0, locale);
    await typeAndLeave(element, text);

    expect(quantity()).toBe(expected);
    expect(element.value).toBe(shown);
    expect(wrapper.text()).not.toContain("Enter a number or a fraction");
  });

  test("keeps the previous quantity and shows an error for invalid text", async () => {
    const { element } = mountInput(3);
    await typeAndLeave(element, "1 1/");

    expect(quantity()).toBe(3);
    expect(element.value).toBe("1 1/");
    expect(wrapper.text()).toContain("Enter a number or a fraction");
  });

  test("clears the quantity when the text is empty", async () => {
    const { input } = mountInput(3);
    await input.setValue("");

    expect(quantity()).toBeNull();
  });

  test("shows a quantity that changes outside the field", async () => {
    const { element } = mountInput(3);
    await wrapper.setProps({ modelValue: 0.5 });

    expect(element.value).toBe("0.5");
  });

  test("steps with the buttons and the arrow keys, and stops at 0", async () => {
    const { input, element } = mountInput(1.1);

    await input.trigger("keydown", { key: "ArrowDown" });
    expect(quantity()).toBe(0.1);
    await wrapper.find("[data-testid=decrement]").trigger("click");
    expect(quantity()).toBe(0);
    await wrapper.find("[data-testid=increment]").trigger("click");
    expect(quantity()).toBe(1);
    expect(element.value).toBe("1");
  });
});
