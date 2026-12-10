import type { MetadataRoute } from "next";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: ["/", "/login", "/register", "/search"],
        disallow: ["/admin", "/admin/*", "/api/*", "/onboarding", "/settings", "/invite/*"],
      },
    ],
    sitemap: "/sitemap.xml",
  };
}
