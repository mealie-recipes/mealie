import { afterEach, expect, test, vi } from "vitest";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

test.each([null, "/api/app/about/custom.css"])("adds a stylesheet only when configured (%s)", async (customCssUrl) => {
  const logo = "/api/app/about/branding-logo";
  const data = { brandingName: "My Recipes", brandingLogoUrl: logo, customCssUrl };
  vi.resetModules();
  const { default: axios } = await import("axios");
  vi.spyOn(axios, "get").mockResolvedValue({ data });
  const useHead = vi.fn();
  vi.stubGlobal("useHead", useHead);
  vi.stubGlobal("defineNuxtPlugin", (plugin: unknown) => plugin);

  const plugin = (await import("../app-info.client")).default as unknown as {
    setup: () => Promise<{ provide: { appInfo: typeof data } }>;
  };
  expect(await plugin.setup()).toEqual({ provide: { appInfo: data } });
  expect(useHead).toHaveBeenCalledExactlyOnceWith({
    title: data.brandingName,
    link: [
      { rel: "icon", href: logo },
      { rel: "shortcut icon", href: logo },
      ...(customCssUrl
        ? [{ key: "mealie-custom-css", rel: "stylesheet", href: customCssUrl, tagPriority: "low" }]
        : []),
    ],
  });
});
