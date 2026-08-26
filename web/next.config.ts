import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Cloudflare Pages 向け静的エクスポート
  output: "export",
  images: { unoptimized: true },
  trailingSlash: true,
  transpilePackages: ["three"],
};

export default nextConfig;
