const desktop = process.env.NIGHTBREW_DESKTOP_BUILD === "1";

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Phase 1 骨架未引入 ESLint 配置；CI 以 next build（含 TypeScript 检查）为准。
  // 前端 lint 规则可在 UI 组件落地后（Phase 2+）补充。
  eslint: { ignoreDuringBuilds: true },
  // 把健康检查与 API 请求反向代理到 FastAPI（默认 127.0.0.1:8000）。
  // 生产部署可用 BACKEND_URL 环境变量覆盖；不要把后端直接暴露到公网。
  ...(desktop ? { output: "export", trailingSlash: true } : {
    async rewrites() {
      const backend = process.env.BACKEND_URL || "http://127.0.0.1:8000";
      return [
        { source: "/health", destination: `${backend}/health` },
        { source: "/api/:path*", destination: `${backend}/api/:path*` },
      ];
    },
  }),
};

module.exports = nextConfig;
