import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  root: 'web',
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/api': 'http://localhost:8080', '/grafana': 'http://localhost:3000' },
  },
  build: { outDir: '../dist', emptyOutDir: true },
})
