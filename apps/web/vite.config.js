import { defineConfig } from 'vite';

const proxy = { '/api/session': 'http://127.0.0.1:8000', '/health': 'http://127.0.0.1:8000' };

export default defineConfig({
  server: { host: '127.0.0.1', proxy },
  preview: { host: '127.0.0.1', proxy },
});
