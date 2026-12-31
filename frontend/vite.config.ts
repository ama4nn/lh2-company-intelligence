import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // The Python app serves this folder. Fonts stay files: the page's policy refuses inline ones.
  build: { outDir: "../app/web", emptyOutDir: true, assetsInlineLimit: 0 },
});
