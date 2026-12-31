import react from "@vitejs/plugin-react";
// @ts-expect-error: the types of Node are not installed.
import { existsSync, readFileSync } from "node:fs";
import { defineConfig } from "vite";

/** What `scripts/warm_start.mjs` asked the simulator, for the form to know before anything has been loaded. */
const start = new URL("public/wheels/start.json", import.meta.url);
const rates = existsSync(start) ? JSON.parse(readFileSync(start, "utf8")).catalog.rates : {};

export default defineConfig({
  // The address the app is served from on GitHub Pages.
  base: "/life-model/",
  // Tells results that this build saved in a browser from those of another build.
  define: { __BUILD__: JSON.stringify(new Date().toISOString()), __RATES__: JSON.stringify(rates) },
  plugins: [react()],
  worker: { format: "es" },
  // Pyodide finds its own files at run time, which pre-bundling breaks.
  optimizeDeps: { exclude: ["pyodide"] },
});
