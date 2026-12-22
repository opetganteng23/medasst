import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Hasil build masuk ke medasst/static/app dan ikut di-commit, supaya PC klinik tidak perlu Node.
export default defineConfig({
  base: "./",
  plugins: [react(), tailwindcss()],
  server: { fs: { allow: ["../.."] }, proxy: { "/api": "http://127.0.0.1:8000" } },
  build: {
    outDir: "../../medasst/static/app",
    emptyOutDir: true,
    chunkSizeWarningLimit: 900,
    // Satu berkas JS. Nama memakai hash supaya browser tidak memakai versi lama setelah git pull.
    rolldownOptions: { output: { codeSplitting: false, entryFileNames: "app-[hash].js", assetFileNames: "app-[hash][extname]" } },
  },
  test: { include: ["src/**/*.test.ts"], environment: "node" },
});
