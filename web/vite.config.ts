import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: the FastAPI server runs on :8010 (../../.venv-rag/bin/python -m server); Vite proxies /api to it.
// Set KC_API=http://127.0.0.1:8765 to point the proxy at another port.
const api = process.env.KC_API ?? "http://127.0.0.1:8010";
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: api, changeOrigin: true } },
  },
  build: { outDir: "dist", emptyOutDir: true, chunkSizeWarningLimit: 4000 },
});
