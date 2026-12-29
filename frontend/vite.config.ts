import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const backend = "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": backend, "/ws": { target: backend, ws: true } } },
  // Monaco is large, but it is only fetched when someone opens the advanced editor.
  build: { chunkSizeWarningLimit: 4500 },
  test: { environment: "jsdom", setupFiles: "src/test/setup.ts", testTimeout: 20000 },
});
