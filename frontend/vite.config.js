import { defineConfig, loadEnv } from "vite";
import vue from "@vitejs/plugin-vue";

// Vite + Vue 3 配置
// - dev server 默认监听 5173（被占用时自动顺延）
// - 所有非 Vite 自身资源的请求都代理到后端 :8000（默认），实现"同源调用"，避免 CORS
// - 仍兼容旧的 /api/* 路径（被重写为去掉 /api 前缀）
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const backendTarget = env.VITE_BACKEND_URL || "http://localhost:8000";

  // Vite 内部资源（HMR / @vite / @id / @fs / node_modules）必须放行，否则代理会拦截
  const viteInternal = /^\/(?:@vite|@id|@fs|node_modules|favicon\.ico|src\/)/;

  return {
    plugins: [vue()],
    server: {
      port: 5173,
      // 关闭 strictPort：5173 被占用时自动顺延到下一个可用端口（5174/5175/…），
      // 并在终端打印实际监听的 URL。
      strictPort: false,
      host: "127.0.0.1",
      proxy: {
        // 旧路径：/api/xxx → 后端 /xxx
        "/api": {
          target: backendTarget,
          changeOrigin: true,
          secure: false,
          rewrite: (path) => path.replace(/^\/api/, ""),
        },
        // 新增：后端 API 路径直连代理。client.js 默认会请求 /api/*，这里主要兜底
        // 某些旧代码仍请求 /novels /models /skills 等同源路径的情况。
        "^/(novels|models|extraction|skills|chat|generation|health|db-check)(/.*)?$": {
          target: backendTarget,
          changeOrigin: true,
          secure: false,
        },
      },
    },
  };
});