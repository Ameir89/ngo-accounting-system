// frontend/vite.config.mjs - development server, production build and unit tests (Vitest).
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()], // Tailwind CSS 4: configured in src/index.css (@theme, @plugin)
  // REACT_APP_API_URL keeps its name from the Create React App days, so Docker, CI and
  // deployment settings did not change; it is read as import.meta.env.REACT_APP_API_URL.
  envPrefix: ["VITE_", "REACT_APP_"],
  server: {
    port: 3000, // the backend's development CORS default allows http://localhost:3000
  },
  preview: {
    port: 3000,
  },
  build: {
    outDir: "build", // served by nginx (docker/Dockerfile.frontend, scripts/deploy-production.sh)
    // Vite puts no inline script in index.html, so nginx's CSP can keep script-src 'self'
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/setupTests.js"],
    css: false,
  },
});
