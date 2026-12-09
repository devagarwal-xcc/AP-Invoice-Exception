import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The web app talks to the FastAPI backend (backend/, port 8000, or API_PORT) through /api/v1.
const proxy = { '/api/v1': { target: `http://localhost:${process.env.API_PORT ?? 8000}`, changeOrigin: true } };

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, open: false, proxy },
  preview: { port: 4173, proxy },
  build: { chunkSizeWarningLimit: 1500 },
});
