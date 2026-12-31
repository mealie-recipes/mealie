import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, test, vi } from "vitest";
import RecipeVideoUploadBtn from "./RecipeVideoUploadBtn.vue";

const mocks = vi.hoisted(() => ({ readText: vi.fn(), warning: vi.fn() }));

vi.mock("~/composables/api", () => ({ useUserApi: () => ({ recipes: {} }) }));
vi.mock("~/composables/use-toast", () => ({ alert: { warning: mocks.warning } }));

function mountButton() {
  return mount(RecipeVideoUploadBtn, {
    props: { slug: "pancakes" },
    global: {
      mocks: { $globals: { icons: { fileVideo: "mdi-file-video", contentPaste: "mdi-content-paste", alertCircle: "mdi-alert" } } },
      stubs: {
        "BaseDialog": true,
        "BaseButton": true,
        "AppButtonUpload": true,
        "v-menu": { template: "<div><slot /></div>" },
        "v-card": { template: "<div><slot /></div>" },
        "v-card-title": { template: "<div><slot /></div>" },
        "v-card-text": { template: "<div><slot /></div>" },
        "v-text-field": { props: ["modelValue"], template: "<input :value=\"modelValue\">" },
        "v-icon": true,
        "v-btn": { props: ["loading"], template: "<button><slot /></button>" },
      },
    },
  });
}

async function paste() {
  const wrapper = mountButton();
  await wrapper.findAll("button").find(b => b.text() === "Paste")!.trigger("click");
  await flushPromises();
  return wrapper.find("input").element.value;
}

describe("RecipeVideoUploadBtn paste button", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Object.defineProperty(navigator, "clipboard", { value: { readText: mocks.readText }, configurable: true });
  });

  test("puts the link from the clipboard in the URL field", async () => {
    mocks.readText.mockResolvedValue(" https://example.com/clip.mp4\n");

    expect(await paste()).toBe("https://example.com/clip.mp4");
    expect(mocks.warning).not.toHaveBeenCalled();
  });

  test("warns when the clipboard has no link", async () => {
    mocks.readText.mockResolvedValue("clip.mp4");

    expect(await paste()).toBe("");
    expect(mocks.warning).toHaveBeenCalledOnce();
  });

  test("warns when the clipboard is unavailable", async () => {
    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });

    expect(await paste()).toBe("");
    expect(mocks.warning).toHaveBeenCalledOnce();
  });
});
