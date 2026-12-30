import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

import pkg from "./package.json";

// AGPL, section 13: users of the panel get the source of the version that is installed. The build
// gives the address of its commit; without one it is the release with this version.
const source =
  loadEnv("", ".", "RPBX_").RPBX_SOURCE_URL || `https://github.com/gid0ra/RaushPBX/tree/v${pkg.version}`;

export default defineConfig({
  define: { __SOURCE_URL__: JSON.stringify(source), __VERSION__: JSON.stringify(pkg.version) },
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
