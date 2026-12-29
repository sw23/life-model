import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  // The address the app is served from on GitHub Pages.
  base: "/life-model/",
  // Tells results that this build saved in a browser from those of another build.
  define: { __BUILD__: JSON.stringify(new Date().toISOString()) },
  plugins: [react()],
  worker: { format: "es" },
  // Pyodide finds its own files at run time, which pre-bundling breaks.
  optimizeDeps: { exclude: ["pyodide"] },
});
