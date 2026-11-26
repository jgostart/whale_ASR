import { resolve } from "node:path";
import { defineConfig, loadEnv } from "vite";

// 本目录是 whale_ASR_web/frontend，.env.dev 放在仓库根目录（上两级）。
const envDir = resolve(import.meta.dirname, "../..");

export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, envDir, "");
  // 开发时把接口请求转发到本地 FastAPI 服务；优先读根目录 .env.dev。
  const backend = env.WHALEASR_BACKEND || "http://127.0.0.1:12888";
  const devPort = Number(env.WEB_DEV_PORT) || 5173;

  return {
    envDir,
    // 生产构建挂到 FastAPI 的 /static 下；开发服务器则挂在根路径。
    base: command === "build" ? "/static/" : "/",
    server: {
      port: devPort,
      strictPort: false,
      proxy: {
        "/api": { target: backend, changeOrigin: true },
        "/upload": { target: backend, changeOrigin: true },
        "/task": { target: backend, changeOrigin: true },
        "/stats": { target: backend, changeOrigin: true },
        "/health": { target: backend, changeOrigin: true },
      },
    },
    build: {
      outDir: "../static",
      emptyOutDir: true,
      assetsDir: "assets",
      target: "es2022",
      sourcemap: false,
    },
  };
});
