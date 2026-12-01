export const pwaConfig = {
  registerType: "autoUpdate" as const,
  devOptions: {
    enabled: false,
    suppressWarnings: true,
  },
  workbox: {
    navigateFallback: "/",
    navigateFallbackAllowlist: [/^(?!\/api|\/docs)/],
    globPatterns: ["**/*.{js,css,html,png,svg,ico}"],
    globIgnores: ["404.html", "200.html", "index.html"],
    cleanupOutdatedCaches: true,
    skipWaiting: true,
    clientsClaim: true,
  },
  client: {
    installPrompt: true,
  },
  includeAssets: ["favicon.ico", "apple-touch-icon.png", "safari-pinned-tab.svg"],
  manifest: false,
};
