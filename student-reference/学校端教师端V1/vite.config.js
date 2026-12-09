import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

const projectDir = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig({
  base: "/teacher/",
  resolve: {
    alias: {
      "@question-block-shared": resolve(projectDir, "../question-block-shared"),
    },
  },
  server: { fs: { allow: [".."] } },
  build: {
    rollupOptions: {
      input: {
        main: resolve(projectDir, "index.html"),
      },
    },
  },
});
