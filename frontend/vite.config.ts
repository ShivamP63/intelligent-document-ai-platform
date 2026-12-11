import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// In development, /api goes to the local backend, matching the same-origin setup that
// Vercel provides in production. Override the target with VITE_PROXY_TARGET.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5174,
    proxy: { '/api': process.env.VITE_PROXY_TARGET ?? 'http://127.0.0.1:8000' },
  },
});
