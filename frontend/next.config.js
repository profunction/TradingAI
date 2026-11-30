/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Phase 1 骨架未引入 ESLint 配置；CI 以 next build（含 TypeScript 检查）为准。
  // 前端 lint 规则可在 UI 组件落地后（Phase 2+）补充。
  eslint: { ignoreDuringBuilds: true },
};

module.exports = nextConfig;
