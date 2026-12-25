import axios from "axios";
import type { AppInfo } from "~/lib/api/types/admin";

export default defineNuxtPlugin({
  async setup() {
    const { data } = await axios.get<AppInfo>("/api/app/about");

    useHead({
      title: data.brandingName,
      link: [
        ...(data.brandingLogoUrl
          ? [
              { rel: "icon", href: data.brandingLogoUrl },
              { rel: "shortcut icon", href: data.brandingLogoUrl },
            ]
          : []),
        ...(data.customCssUrl
          ? [{ key: "mealie-custom-css", rel: "stylesheet", href: data.customCssUrl, tagPriority: "low" as const }]
          : []),
      ],
    });

    return {
      provide: {
        appInfo: data,
      },
    };
  },
});
