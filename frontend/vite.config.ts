/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      input: {
        visualDirections: fileURLToPath(
          new URL("./visual-directions.html", import.meta.url),
        ),
        app: fileURLToPath(new URL("./index.html", import.meta.url)),
        designSystem: fileURLToPath(
          new URL("./design-system.html", import.meta.url),
        ),
      },
    },
  },
  server: {
    // Адрес сервера обработки можно переопределить: API_PROXY=http://127.0.0.1:8765 npm run dev
    proxy: { "/api": process.env.API_PROXY || "http://127.0.0.1:8000" },
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    css: false,
  },
});
