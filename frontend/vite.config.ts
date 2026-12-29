import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    // `npm run dev` with an SSH tunnel to the API: ssh -L 8481:127.0.0.1:8481 raush-dev
    proxy: { "/api": "http://127.0.0.1:8481" },
  },
  build: { sourcemap: false },
  test: {
    environment: "jsdom",
    globals: true,
    css: true, // src/look.test.ts reads index.css
    setupFiles: ["src/test/setup.ts"],
  },
});
