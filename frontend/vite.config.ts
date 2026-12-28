import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

const service = 'http://127.0.0.1:29409'

export default defineConfig({
  plugins: [vue()],
  base: './',
  build: { outDir: '../web', emptyOutDir: true },
  server: { port: 29918, proxy: { '/admin': service, '/forge': { target: service, ws: true }, '/health': service } },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.ts'],
  },
})
