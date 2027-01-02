import { beforeEach, describe, expect, it, vi } from "vitest";
import { RecipeAPI } from "./recipe";

const sseMock = vi.hoisted(() => {
  class FakeSSE {
    static CLOSED = 2;
    static instances: FakeSSE[] = [];
    static streamError: Error | null = null;

    listeners = new Map<string, Array<(event: { data: string; readyState?: number }) => void>>();
    options: Record<string, unknown>;
    close = vi.fn();
    stream = vi.fn(() => {
      if (FakeSSE.streamError) {
        throw FakeSSE.streamError;
      }
    });

    constructor(
      public url: string,
      options: Record<string, unknown>,
    ) {
      this.options = options;
      FakeSSE.instances.push(this);
    }

    addEventListener(type: string, listener: (event: { data: string; readyState?: number }) => void) {
      this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
    }

    emit(type: string, data: string) {
      for (const listener of this.listeners.get(type) ?? []) {
        listener({ data });
      }
    }
  }

  return { FakeSSE };
});

vi.mock("sse.js", () => ({ SSE: sseMock.FakeSSE }));

describe("RecipeAPI stream creation", () => {
  beforeEach(() => {
    sseMock.FakeSSE.instances = [];
    sseMock.FakeSSE.streamError = null;
    vi.stubGlobal("useMealieAuth", () => ({ token: { value: "token" } }));
    vi.stubGlobal("useGlobalI18n", () => ({ locale: { value: "en-US" } }));
  });

  function createRecipe() {
    const api = new RecipeAPI({} as never);
    const result = api.createOneByHtmlOrJson("not a recipe", false, false);
    return { result, sse: sseMock.FakeSSE.instances[0] };
  }

  it("returns the backend error message", async () => {
    const { result, sse } = createRecipe();

    sse.emit("error", JSON.stringify({ message: "BAD_RECIPE_DATA" }));

    await expect(result).resolves.toMatchObject({
      response: null,
      data: null,
      error: new Error("BAD_RECIPE_DATA"),
    });
  });

  it("returns an error when the stream cannot start", async () => {
    sseMock.FakeSSE.streamError = new Error("stream failed");
    const api = new RecipeAPI({} as never);

    await expect(api.createOneByHtmlOrJson("not a recipe", false, false)).resolves.toMatchObject({
      response: null,
      data: null,
      error: new Error("Recipe creation failed"),
    });
  });

  it("returns an error when the done event has bad data", async () => {
    const { result, sse } = createRecipe();

    sse.emit("done", "not json");

    await expect(result).resolves.toMatchObject({
      response: null,
      data: null,
      error: new Error("Recipe creation failed"),
    });
  });

  it("keeps the stream open when a progress event has bad data", async () => {
    const onProgress = vi.fn();
    const api = new RecipeAPI({} as never);
    const result = api.createOneByHtmlOrJson("not a recipe", false, false, null, onProgress);
    const sse = sseMock.FakeSSE.instances[0];

    sse.emit("progress", "not json");
    sse.emit("error", JSON.stringify({ message: "BAD_RECIPE_DATA" }));

    await expect(result).resolves.toMatchObject({ error: new Error("BAD_RECIPE_DATA") });
    expect(onProgress).not.toHaveBeenCalled();
  });

  it("returns the slug when creation succeeds", async () => {
    const { result, sse } = createRecipe();

    expect(sse.options.start).toBe(false);
    sse.emit("done", JSON.stringify({ slug: "new-recipe" }));

    await expect(result).resolves.toMatchObject({
      data: "new-recipe",
      error: null,
      response: { status: 201, data: "new-recipe" },
    });
  });
});
