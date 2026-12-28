import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  // The address the app is served from on GitHub Pages.
  base: "/life-model/",
  plugins: [react()],
  worker: { format: "es" },
  // Pyodide finds its own files at run time, which pre-bundling breaks.
  optimizeDeps: { exclude: ["pyodide"] },
});
