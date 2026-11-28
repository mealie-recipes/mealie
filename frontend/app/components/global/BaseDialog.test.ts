import { mount } from "@vue/test-utils";
import { describe, expect, test } from "vitest";
import BaseDialog from "./BaseDialog.vue";
import BaseDialogContent from "./BaseDialogContent.vue";

const xsDisplay = {
  $vuetify: {
    display: {
      xs: true,
    },
  },
};

const BaseButton = {
  template: "<button type=\"button\"><slot /></button>",
};

describe("BaseDialog", () => {
  test("caps a mobile bottom sheet above the safe area inset", ({ onTestFinished }) => {
    const wrapper = mount(BaseDialog, {
      props: {
        bottomSheet: true,
        modelValue: true,
      },
      global: {
        components: { BaseDialogContent },
        mocks: xsDisplay,
        stubs: {
          BaseButton,
          VBottomSheet: {
            props: ["contentProps"],
            template: "<div><div class=\"sheet-style\">{{ contentProps.style }}</div><slot /></div>",
          },
        },
      },
    });

    onTestFinished(() => wrapper.unmount());

    const style = wrapper.get(".sheet-style").text();
    expect(style).toContain("100dvh");
    expect(style).toContain("env(safe-area-inset-bottom");
  });
});

describe("BaseDialogContent", () => {
  test("sizes a bottom sheet card to its content under the viewport cap", ({ onTestFinished }) => {
    const wrapper = mount(BaseDialogContent, {
      props: { bottomSheet: true },
      global: {
        mocks: xsDisplay,
        stubs: { BaseButton },
      },
    });

    onTestFinished(() => wrapper.unmount());

    expect(wrapper.classes()).toContain("base-dialog-sheet-card");
    expect(wrapper.attributes("height")).not.toBe("100%");
  });

  test("keeps a regular dialog card filling the overlay", ({ onTestFinished }) => {
    const wrapper = mount(BaseDialogContent, {
      props: { bottomSheet: false },
      global: {
        mocks: xsDisplay,
        stubs: { BaseButton },
      },
    });

    onTestFinished(() => wrapper.unmount());

    expect(wrapper.attributes("height")).toBe("100%");
  });
});

function mountDialog(props: Record<string, unknown>) {
  return mount(BaseDialog, {
    props: { modelValue: true, ...props },
    global: {
      mocks: {
        $vuetify: { display: { xs: false } },
      },
      stubs: {
        // the keydown listener falls through to this element
        VDialog: { template: "<div class=\"dialog\"><slot /></div>" },
        BaseDialogContent: { template: "<div><slot /></div>" },
      },
    },
  });
}

describe("BaseDialog submit on Enter", () => {
  test("submits when submit is enabled", async () => {
    const wrapper = mountDialog({ canSubmit: true });
    await wrapper.find(".dialog").trigger("keydown", { key: "Enter" });
    expect(wrapper.emitted("submit")).toHaveLength(1);
  });

  test("does not submit when submit is disabled", async () => {
    const wrapper = mountDialog({ canSubmit: true, submitDisabled: true });
    await wrapper.find(".dialog").trigger("keydown", { key: "Enter" });
    expect(wrapper.emitted("submit")).toBeUndefined();
  });

  test("does not confirm when submit is disabled", async () => {
    const wrapper = mountDialog({ canConfirm: true, submitDisabled: true });
    await wrapper.find(".dialog").trigger("keydown", { key: "Enter" });
    expect(wrapper.emitted("confirm")).toBeUndefined();
  });

  test("does not submit when submit on Enter is turned off", async () => {
    const wrapper = mountDialog({ canSubmit: true, disableSubmitOnEnter: true });
    await wrapper.find(".dialog").trigger("keydown", { key: "Enter" });
    expect(wrapper.emitted("submit")).toBeUndefined();
  });
});
