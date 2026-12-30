import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

const api = 'http://localhost:8700'

export default defineConfig({
  plugins: [vue()],
  // Vercel serves this folder from its network. See docs/adr/0005-hosting.md.
  build: { outDir: '../public', emptyOutDir: true },
  server: { port: 5700, proxy: { '/api': api, '/.well-known': api } },
  test: { environment: 'happy-dom' },
})
