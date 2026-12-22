import type { NextConfig } from "next";

// 浏览器统一访问同源 /api/v1，由 Next 转发到后端，避免跨域与 Cookie 域问题
const apiUrl = process.env.NOBADY_API_INTERNAL_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  output: "standalone",
  reactStrictMode: true,
  poweredByHeader: false,
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: `${apiUrl}/api/v1/:path*`,
      },
    ];
  },
};

export default nextConfig;
