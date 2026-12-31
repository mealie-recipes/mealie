import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { nextTick } from "vue";
import GroupAIProviderDialog from "./GroupAIProviderDialog.vue";
import type { AIProviderOut } from "~/lib/api/types/group";

const wrappers: VueWrapper[] = [];

const mocks = vi.hoisted(() => ({
  getOne: vi.fn(),
  testSavedOne: vi.fn(),
}));

vi.mock("~/composables/use-ai-providers", () => ({
  useAIProviders: () => ({
    loading: ref(false),
    getOne: mocks.getOne,
    testOne: vi.fn(),
    testSavedOne: mocks.testSavedOne,
  }),
}));

function provider(overrides: Partial<AIProviderOut>): AIProviderOut {
  return {
    id: "id",
    name: "name",
    model: "model",
    baseUrl: null,
    timeout: 300,
    requestHeaders: {},
    requestParams: {},
    requestBodyParams: {},
    ...overrides,
  } as AIProviderOut;
}

function mountDialog(providerId?: string) {
  const wrapper = mount(GroupAIProviderDialog, {
    props: {
      modelValue: true,
      providerId,
    },
    global: {
      mocks: {
        $globals: { icons: { robot: "robot", save: "save", createAlt: "createAlt" } },
      },
      stubs: {
        BaseDialog: {
          template: "<div><slot /><slot name=\"custom-card-action\" /></div>",
        },
        AppLoader: { template: "<div />" },
        BaseKeyValueEditor: { template: "<div />" },
        VForm: { template: "<form><slot /></form>" },
        VTextField: {
          props: ["modelValue"],
          template: "<input :value=\"modelValue\" @input=\"$emit('update:modelValue', $event.target.value)\">",
        },
        BaseNumberInput: { template: "<div />" },
        VExpansionPanels: { template: "<div><slot /></div>" },
        VExpansionPanel: { template: "<div><slot /></div>" },
        VExpansionPanelTitle: { template: "<div><slot /></div>" },
        VExpansionPanelText: { template: "<div><slot /></div>" },
        VAlert: { template: "<div><slot /></div>" },
        VDivider: { template: "<div />" },
        VBtn: { props: ["disabled"], template: "<button type=\"button\" :disabled=\"disabled\"><slot /></button>" },
      },
    },
  });

  wrappers.push(wrapper);
  return wrapper;
}

describe("groupAIProviderDialog", () => {
  beforeEach(() => {
    mocks.getOne.mockReset();
    mocks.testSavedOne.mockReset();
    vi.stubGlobal("useNuxtApp", () => ({ $globals: { icons: {} } }));
  });

  afterEach(() => {
    wrappers.forEach(wrapper => wrapper.unmount());
    wrappers.length = 0;
    vi.unstubAllGlobals();
  });

  test("a stale fetch for a previously-selected provider does not clobber the form after switching providers", async () => {
    let resolveA: (value: unknown) => void;
    let resolveB: (value: unknown) => void;
    const pendingA = new Promise((resolve) => { resolveA = resolve; });
    const pendingB = new Promise((resolve) => { resolveB = resolve; });

    mocks.getOne.mockImplementation((id: string) => {
      if (id === "provider-a") return pendingA;
      if (id === "provider-b") return pendingB;
      throw new Error(`unexpected provider id: ${id}`);
    });

    const wrapper = mountDialog("provider-a");
    await nextTick();

    // Switch to provider B before A's fetch has resolved (e.g. the user closed A's
    // edit dialog and opened B's before the network responded).
    await wrapper.setProps({ providerId: "provider-b" });
    await nextTick();

    // B's fetch resolves first...
    resolveB!({ data: provider({ id: "provider-b", name: "Provider B", model: "model-b" }) });
    await flushPromises();

    const nameInput = () => wrapper.findAll("input")[0];
    expect(nameInput().element.value).toBe("Provider B");

    // ...and A's now-stale fetch resolves afterward. It must be ignored rather than
    // overwriting the form with provider A's data while provider B is being edited.
    resolveA!({ data: provider({ id: "provider-a", name: "Provider A", model: "model-a" }) });
    await flushPromises();

    expect(nameInput().element.value).toBe("Provider B");
  });

  async function runSavedProviderTest(supportsImages: boolean | null) {
    mocks.getOne.mockResolvedValue({ data: provider({ id: "provider-a", name: "Provider A", model: "model-a" }) });
    mocks.testSavedOne.mockResolvedValue({ data: { success: true, message: null, supportsImages } });

    const wrapper = mountDialog("provider-a");
    await flushPromises();

    const testButton = wrapper.findAll("button").find(button => button.text() === "Test Connection");
    await testButton!.trigger("click");
    await flushPromises();

    return wrapper.text();
  }

  test("a successful test with no image check does not call the provider text-only", async () => {
    // An audio-only provider is tested by transcription, so its image support is never checked
    // and comes back as null. That must not be read as "can't do images".
    const text = await runSavedProviderTest(null);

    expect(text).toContain("Connection successful");
    expect(text).not.toContain("Text-only");
    expect(text).not.toContain("Supports images");
  });

  test.each([
    [true, "Supports images"],
    [false, "Text-only, can't be your image provider"],
  ])("a successful test with supportsImages %s still shows the image note", async (supportsImages, note) => {
    const text = await runSavedProviderTest(supportsImages);

    expect(text).toContain("Connection successful");
    expect(text).toContain(note);
  });

  describe("changing the base URL of a saved provider", () => {
    async function mountSaved(overrides: Partial<AIProviderOut> = {}) {
      mocks.getOne.mockResolvedValue({
        data: provider({ id: "provider-a", baseUrl: "https://api.example.com/v1", ...overrides }),
      });
      const wrapper = mountDialog("provider-a");
      await flushPromises();

      const [, , apiKey, baseUrl] = wrapper.findAll("input");
      const testButton = () => wrapper.findAll("button").find(button => button.text() === "Test Connection")!;
      return { wrapper, apiKey: apiKey!, baseUrl: baseUrl!, testButton };
    }

    test("needs a new API key before the provider can be tested", async () => {
      const { apiKey, baseUrl, testButton } = await mountSaved();
      expect(testButton().attributes("disabled")).toBeUndefined();

      await baseUrl.setValue("https://other.example.com/v1");
      expect(testButton().attributes("disabled")).toBeDefined();

      await apiKey.setValue("new-key");
      expect(testButton().attributes("disabled")).toBeUndefined();
    });

    test("needs hidden header values re-entered even with a new API key", async () => {
      const { wrapper, apiKey, baseUrl, testButton } = await mountSaved({
        requestHeaders: { Authorization: "********" },
      });

      await baseUrl.setValue("https://other.example.com/v1");
      await apiKey.setValue("new-key");
      expect(testButton().attributes("disabled")).toBeDefined();
      expect(wrapper.text()).toContain("re-enter each hidden");

      await baseUrl.setValue("https://api.example.com/v1");
      expect(testButton().attributes("disabled")).toBeUndefined();
      expect(wrapper.text()).not.toContain("re-enter each hidden");
    });

    test("needs hidden body parameter values re-entered even with a new API key", async () => {
      const { wrapper, apiKey, baseUrl, testButton } = await mountSaved({
        requestBodyParams: { reasoning_effort: "********" },
      });

      await baseUrl.setValue("https://other.example.com/v1");
      await apiKey.setValue("new-key");
      expect(testButton().attributes("disabled")).toBeDefined();
      expect(wrapper.text()).toContain("re-enter each hidden");
    });
  });

  test("a saved provider test sends the stored body parameters", async () => {
    mocks.getOne.mockResolvedValue({
      data: provider({ id: "provider-a", requestBodyParams: { reasoning_effort: "********" } }),
    });
    mocks.testSavedOne.mockResolvedValue({ data: { success: true, message: null, supportsImages: null } });

    const wrapper = mountDialog("provider-a");
    await flushPromises();

    const testButton = wrapper.findAll("button").find(button => button.text() === "Test Connection");
    await testButton!.trigger("click");
    await flushPromises();

    expect(mocks.testSavedOne).toHaveBeenCalledWith(
      "provider-a",
      expect.objectContaining({ requestBodyParams: { reasoning_effort: "********" } }),
    );
  });
});
