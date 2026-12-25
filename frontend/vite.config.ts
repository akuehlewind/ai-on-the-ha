import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig({
  base: "./",
  plugins: [react()],
  // An open firmware dialog can still need chunks from the previous build.
  build: { emptyOutDir: false },
  server: {
    proxy: { "/api": { target: "http://127.0.0.1:8099", changeOrigin: true } },
  },
});
