import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  test: {
    environment: "jsdom",
    include: ["{src,e2e/live}/**/*.test.{ts,tsx}"],
    setupFiles: ["vitest.setup.ts"],
  },
});
