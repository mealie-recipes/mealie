import { describe, expect, test } from "vitest";
import { pwaConfig } from "./pwa.config";

describe("PWA update configuration", () => {
  test("does not poll for updates on a timer", () => {
    expect(pwaConfig.client).not.toHaveProperty("periodicSyncForUpdates");
  });

  test("keeps automatic service worker updates enabled", () => {
    expect(pwaConfig.registerType).toBe("autoUpdate");
    expect(pwaConfig.workbox.skipWaiting).toBe(true);
    expect(pwaConfig.workbox.clientsClaim).toBe(true);
  });
});
