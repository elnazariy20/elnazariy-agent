import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Qurilgan ilova Python server ichiga tushadi: elnazariy/server/static (server uni / va /static da beradi)
export default defineConfig({
  plugins: [react()],
  base: "/static/",
  build: {
    outDir: "../elnazariy/server/static",
    emptyOutDir: true,
    assetsInlineLimit: 0,
    chunkSizeWarningLimit: 1500,
  },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8765",
      "/health": "http://127.0.0.1:8765",
      "/ws": { target: "ws://127.0.0.1:8765", ws: true },
    },
  },
  test: { environment: "node" },
} as any);
