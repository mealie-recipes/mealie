import { describe, expect, test, vi } from "vitest";
import type { ApiRequestInstance } from "~/lib/api/types/non-generated";
import { ValidatorsApi } from "../validators";

function createApi() {
  const get = vi.fn().mockResolvedValue({ data: { valid: true }, response: {} });
  const requests = { get } as unknown as ApiRequestInstance;
  return { api: new ValidatorsApi(requests), get };
}

describe("ValidatorsApi", () => {
  test("encodes email query parameter including plus signs", async () => {
    const { api, get } = createApi();
    await api.email("a+b@x.com");

    expect(get).toHaveBeenCalledTimes(1);
    const url = new URL(get.mock.calls[0][0], "http://localhost");
    expect(url.pathname).toBe("/api/validators/user/email");
    expect(url.searchParams.get("email")).toBe("a+b@x.com");
  });

  test("encodes username query parameter with reserved characters", async () => {
    const { api, get } = createApi();
    await api.username("user+1&admin#2");

    expect(get).toHaveBeenCalledTimes(1);
    const url = new URL(get.mock.calls[0][0], "http://localhost");
    expect(url.pathname).toBe("/api/validators/user/name");
    expect(url.searchParams.get("name")).toBe("user+1&admin#2");
  });

  test("encodes group name query parameter with reserved characters", async () => {
    const { api, get } = createApi();
    await api.group("Family & Friends #1");

    expect(get).toHaveBeenCalledTimes(1);
    const url = new URL(get.mock.calls[0][0], "http://localhost");
    expect(url.pathname).toBe("/api/validators/group");
    expect(url.searchParams.get("name")).toBe("Family & Friends #1");
  });

  test("encodes recipe query parameters and separates them with ampersand", async () => {
    const { api, get } = createApi();
    await api.recipe("group-1", "Mac & Cheese #1");

    expect(get).toHaveBeenCalledTimes(1);
    const url = new URL(get.mock.calls[0][0], "http://localhost");
    expect(url.pathname).toBe("/api/validators/group/recipe");
    expect(url.searchParams.get("group_id")).toBe("group-1");
    expect(url.searchParams.get("name")).toBe("Mac & Cheese #1");
  });
});
