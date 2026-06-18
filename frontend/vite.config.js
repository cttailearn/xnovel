import { defineConfig, loadEnv } from "vite";
import vue from "@vitejs/plugin-vue";

// Vite + Vue 3 配置
// - dev server 默认监听 5173
// - /api/* 反向代理到后端（默认 http://localhost:8000，可在 frontend/.env 中通过 VITE_BACKEND_URL 修改）
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const backendTarget = env.VITE_BACKEND_URL || "http://localhost:8000";

  return {
    plugins: [vue()],
    server: {
      port: 5173,
      host: "127.0.0.1",
      proxy: {
        "/api": {
          target: backendTarget,
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api/, ""),
        },
      },
    },
  };
});