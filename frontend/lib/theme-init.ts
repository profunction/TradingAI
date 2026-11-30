// 主题常量与「hydration 前」初始化脚本。
// 本文件刻意不加 "use client"：根布局（Server Component）需要直接 import 脚本字符串，
// 若从 Client Module 导入常量会跨越 RSC 边界，风险更高，故单独拆分为纯模块。

export const THEME_STORAGE_KEY = "nightbrew-theme";

/**
 * 在 React hydration 之前同步应用 .dark class，避免深色/浅色闪烁。
 * 默认深色；读取失败（如禁用 localStorage）也回退深色，绝不影响渲染。
 * 该脚本只读取本地偏好，不请求网络、不生成任何数据。
 */
export const THEME_INIT_SCRIPT = `(function(){try{var t=localStorage.getItem('${THEME_STORAGE_KEY}');if(t==='light'){document.documentElement.classList.remove('dark')}else{document.documentElement.classList.add('dark')}}catch(e){document.documentElement.classList.add('dark')}})();`;
