import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The web app talks to the prototype backend (server/index.ts, port 4000) through /api.
const api = { '/api': { target: 'http://localhost:4000', changeOrigin: true } };

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, open: false, proxy: api },
  preview: { port: 4173, proxy: api },
  build: { chunkSizeWarningLimit: 1500 },
});
