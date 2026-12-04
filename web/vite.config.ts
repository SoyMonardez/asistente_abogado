import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// En desarrollo la API corre en el puerto 8000 y se ve desde el mismo origen que la pantalla:
// así la cookie de sesión (SameSite=Strict, ruta /api) funciona igual que en producción.
// Si esos puertos están ocupados: WEB_PUERTO=5180 API_URL=http://127.0.0.1:8010 npm run dev
// (y ASISTENTE_ORIGENES=["http://localhost:5180"] en la API).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { extensions: [".ts", ".tsx", ".mjs", ".js", ".jsx", ".json"], alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: {
    port: Number(process.env.WEB_PUERTO ?? 5173),
    strictPort: true,
    proxy: { "/api": process.env.API_URL ?? "http://127.0.0.1:8000" },
  },
  build: { sourcemap: false },
});
