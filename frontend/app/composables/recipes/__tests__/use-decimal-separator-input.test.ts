import { mount } from "@vue/test-utils";
import { describe, expect, test } from "vitest";
import { defineComponent, ref } from "vue";
import { createVuetify } from "vuetify";
import { VNumberInput } from "vuetify/components";
import { localizeDecimalInput, useDecimalSeparatorInput } from "../use-decimal-separator-input";

describe("localizeDecimalInput", () => {
  test.each([
    { data: ",", value: "0", start: 1, end: 1, separator: ".", expected: { text: "0.", cursor: 2 } },
    { data: ".", value: "0", start: 1, end: 1, separator: ",", expected: { text: "0,", cursor: 2 } },
    { data: ",", value: "", start: 0, end: 0, separator: ".", expected: { text: ".", cursor: 1 } },
    { data: ",", value: "125", start: 1, end: 1, separator: ".", expected: { text: "1.25", cursor: 2 } },
    { data: "0,25", value: "", start: 0, end: 0, separator: ".", expected: { text: "0.25", cursor: 4 } },
    { data: "1,5", value: "300", start: 0, end: 3, separator: ".", expected: { text: "1.5", cursor: 3 } },
  ])("replaces \"$data\" in \"$value\" with the \"$separator\" separator", ({ data, value, start, end, separator, expected }) => {
    expect(localizeDecimalInput(data, value, start, end, separator)).toEqual(expected);
  });

  test.each([
    { name: "a digit", data: "5", value: "0", separator: "." },
    { name: "the locale separator", data: ".", value: "0", separator: "." },
    { name: "a second separator", data: ",", value: "0.5", separator: "." },
    { name: "more than one separator in a paste", data: "1,000,5", value: "", separator: "." },
    { name: "both separators in a paste", data: "1.000,5", value: "", separator: "." },
    { name: "text that is not a number", data: "a,b", value: "", separator: "." },
    { name: "a locale separator that is not \".\" or \",\"", data: ",", value: "0", separator: "٫" },
  ])("makes no change for $name", ({ data, value, separator }) => {
    expect(localizeDecimalInput(data, value, value.length, value.length, separator)).toBeNull();
  });
});

function mountQuantityInput(locale: string, withHandler: boolean) {
  const vuetify = createVuetify({ components: { VNumberInput }, locale: { locale } });
  const quantity = ref<number | null>(0);

  const Harness = defineComponent({
    components: { VNumberInput },
    setup() {
      const { onBeforeInput } = useDecimalSeparatorInput();
      return { quantity, onBeforeInput: withHandler ? onBeforeInput : () => {} };
    },
    template: `<v-number-input v-model="quantity" :precision="null" :min="0" @beforeinput.capture="onBeforeInput" />`,
  });

  const wrapper = mount(Harness, { global: { plugins: [vuetify] }, attachTo: document.body });
  return { wrapper, quantity, input: wrapper.find("input").element as HTMLInputElement };
}

function type(input: HTMLInputElement, data: string) {
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
  const event = new InputEvent("beforeinput", { data, inputType: "insertText", bubbles: true, cancelable: true });
  input.dispatchEvent(event);
  return event;
}

describe("useDecimalSeparatorInput on v-number-input", () => {
  test("without the handler, an English locale drops a typed comma", async () => {
    const { wrapper, input } = mountQuantityInput("en", false);

    const event = type(input, ",");
    await wrapper.vm.$nextTick();

    expect(event.defaultPrevented).toBe(true);
    expect(input.value).toBe("0");
    wrapper.unmount();
  });

  test("an English locale accepts a comma from the keypad as the decimal point", async () => {
    const { wrapper, input, quantity } = mountQuantityInput("en", true);

    type(input, ",");
    await wrapper.vm.$nextTick();
    expect(input.value).toBe("0.");

    // jsdom does not insert text for a dispatched beforeinput, so add the digits as the browser would
    input.value = "0.25";
    input.dispatchEvent(new Event("input", { bubbles: true }));
    await wrapper.vm.$nextTick();
    expect(quantity.value).toBe(0.25);
    wrapper.unmount();
  });

  test("an English locale accepts a pasted comma decimal", async () => {
    const { wrapper, input, quantity } = mountQuantityInput("en", true);
    input.value = "";

    type(input, "1,5");
    await wrapper.vm.$nextTick();

    expect(input.value).toBe("1.5");
    expect(quantity.value).toBe(1.5);
    wrapper.unmount();
  });

  test("a Dutch locale accepts a point from the keypad as the decimal comma", async () => {
    const { wrapper, input, quantity } = mountQuantityInput("nl", true);
    input.value = "";

    type(input, "0.5");
    await wrapper.vm.$nextTick();

    expect(input.value).toBe("0,5");
    expect(quantity.value).toBe(0.5);
    wrapper.unmount();
  });
});
