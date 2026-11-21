import type { NextConfig } from "next";

// The Python API (FastAPI) runs on port 8000. The browser only talks to Next.js,
// which forwards every /api/* call there, so there are no CORS issues.
const API_URL = process.env.STAGEAI_API_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  cacheComponents: true,
  devIndicators: false,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  experimental: {
    // Room analysis on the first upload loads three vision models; give it time.
    proxyTimeout: 300_000,
    proxyClientMaxBodySize: "25mb",
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_URL}/api/:path*` }];
  },
};

export default nextConfig;
