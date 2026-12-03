import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5174,
    proxy: {
      '/api': 'http://127.0.0.1:8765',
      '/slide-editor': 'http://127.0.0.1:5175',
    },
  },
  build: { chunkSizeWarningLimit: 900 },
});
