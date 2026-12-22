import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { readFileSync, writeFileSync } from "node:fs";
import { defineConfig } from "vitest/config";

// Hasil build masuk ke medasst/static/app dan ikut di-commit, supaya PC klinik tidak perlu Node.
export default defineConfig({
  base: "./",
  plugins: [react(), tailwindcss(), {
    // klinik.html sama persis dengan index.html, hanya memakai server sebenarnya.
    name: "halaman-klinik", apply: "build",
    writeBundle: ({ dir }) => writeFileSync(`${dir}/klinik.html`, readFileSync(`${dir}/index.html`, "utf8").replace('<html lang="id">', '<html lang="id" data-api="http">')),
  }],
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
