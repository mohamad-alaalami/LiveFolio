import { defineConfig } from 'vite';

const apiOrigin = process.env.LIVEFOLIO_DEV_API_ORIGIN || 'http://127.0.0.1:8000';
const proxy = { '/api': apiOrigin, '/health': apiOrigin };

export default defineConfig({
  server: { host: '127.0.0.1', proxy },
  preview: { host: '127.0.0.1', proxy },
});
