import fs from 'node:fs'
import path from 'node:path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// `vite preview` mặc định trả index.html (200, text/html) cho MỌI đường dẫn không
// tồn tại, kể cả /assets/*.css. Cloudflare đổi `no-cache` thành max-age=14400 và
// cache file .css/.js ở edge + trình duyệt → nếu trình duyệt xin CSS đúng lúc đang
// `vite build` (dist bị xoá) hoặc còn giữ index.html cũ trỏ tới hash cũ, nó nhận
// HTML thay vì CSS, cache lại 4 tiếng → trang mất hết màu.
// Plugin này: asset thiếu → 404 no-store; asset có hash → cache immutable 1 năm.
function previewAssetHeaders() {
  return {
    name: 'preview-asset-headers',
    configurePreviewServer(server) {
      const outDir = path.resolve(server.config.root, server.config.build.outDir)
      server.middlewares.use((req, res, next) => {
        const urlPath = decodeURIComponent((req.url || '').split('?')[0])
        if (!urlPath.startsWith('/assets/')) return next()
        const file = path.join(outDir, urlPath)
        if (!file.startsWith(outDir + path.sep) || !fs.existsSync(file)) {
          res.statusCode = 404
          res.setHeader('Cache-Control', 'no-store')
          res.setHeader('Content-Type', 'text/plain; charset=utf-8')
          return res.end('Not found')
        }
        const setHeader = res.setHeader.bind(res)
        res.setHeader = (name, value) =>
          name.toLowerCase() === 'cache-control'
            ? setHeader(name, 'public, max-age=31536000, immutable')
            : setHeader(name, value)
        res.setHeader('Cache-Control', '')
        next()
      })
    },
  }
}

// Máy chủ backend hợp nhất chạy ở MỘT cổng duy nhất (8000) — không còn 8001/8002.
const SERVER_HOST = process.env.SERVER_HOST || 'localhost'
const BACKEND_PORT = process.env.SOSALERT_BACKEND_PORT || 8000
const BASE_PATH = process.env.VITE_BASE_PATH || '/'
// Mỗi lần build ra tên file asset mới → luôn vượt qua mọi cache cũ (trình duyệt,
// Cloudflare edge), kể cả cache bị "nhiễm" HTML thay cho CSS.
const BUILD_ID = Date.now().toString(36)

export default defineConfig({
  base: BASE_PATH,
  plugins: [react(), previewAssetHeaders()],
  build: {
    rollupOptions: {
      output: {
        entryFileNames: `assets/[name]-[hash]-${BUILD_ID}.js`,
        chunkFileNames: `assets/[name]-[hash]-${BUILD_ID}.js`,
        assetFileNames: `assets/[name]-[hash]-${BUILD_ID}[extname]`,
      },
    },
  },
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
