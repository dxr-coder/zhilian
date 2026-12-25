import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 前后端分离：前端只打 REST，/api 代理到 Java 8081
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: 'http://localhost:8081', changeOrigin: true },
      '/ws': { target: 'ws://localhost:8081', ws: true },
    },
  },
})
