import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Máy chủ backend hợp nhất chạy ở MỘT cổng duy nhất (8000) — không còn 8001/8002.
const SERVER_HOST = process.env.SERVER_HOST || 'localhost'
const BACKEND_PORT = process.env.SOSALERT_BACKEND_PORT || 8000
const BASE_PATH = process.env.VITE_BASE_PATH || '/'

export default defineConfig({
  base: BASE_PATH,
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 5273,
    proxy: {
      '/api': { target: `http://${SERVER_HOST}:${BACKEND_PORT}`, changeOrigin: true },
      '/ws': { target: `ws://${SERVER_HOST}:${BACKEND_PORT}`, ws: true },
      '/snapshots': { target: `http://${SERVER_HOST}:${BACKEND_PORT}`, changeOrigin: true },
    },
  },
  preview: {
    host: '0.0.0.0',
    port: 5273,
    allowedHosts: ['sos.dtree.dev'],
    // `vite preview` KHÔNG tự áp dụng `server.proxy` ở trên — bản build tĩnh
    // chạy qua panel quản trị (management/lib/hosting.js spawn `vite preview`)
    // nên phải khai báo proxy riêng ở đây, không chỉ ở `server`.
    proxy: {
      '/api': { target: `http://${SERVER_HOST}:${BACKEND_PORT}`, changeOrigin: true },
      '/ws': { target: `ws://${SERVER_HOST}:${BACKEND_PORT}`, ws: true },
      '/snapshots': { target: `http://${SERVER_HOST}:${BACKEND_PORT}`, changeOrigin: true },
    },
  },
})
