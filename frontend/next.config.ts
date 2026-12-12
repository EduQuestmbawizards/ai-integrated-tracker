import type { NextConfig } from "next";

const rawBackendUrl = (process.env.BACKEND_URL || "http://localhost:8000").trim();
const backendUrl = rawBackendUrl.replace(/\/+$/, "").replace(/\/api$/i, "");

const nextConfig: NextConfig = {
  experimental: {
    proxyTimeout: 120_000,
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${backendUrl}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
