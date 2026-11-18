import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Server IP exported by start.sh (SERVER_HOST); fallback to localhost
const SERVER_HOST = process.env.SERVER_HOST || 'localhost'
// Set when building for hosting behind a reverse proxy at a sub-path (e.g. /camera/).
const BASE_PATH = process.env.VITE_BASE_PATH || '/'
// Public hostname the backend should see (it reads X-Forwarded-Host/Proto to build
// absolute stream URLs in /api/stream/info — changeOrigin overwrites the real Host
// header before the request reaches it, so we inject these explicitly instead).
const PUBLIC_HOST = process.env.VITE_PUBLIC_HOST || 'sos.dtree.dev'
function withForwardedHost(proxy) {
  proxy.on('proxyReq', (proxyReq) => {
    proxyReq.setHeader('X-Forwarded-Host', PUBLIC_HOST)
    proxyReq.setHeader('X-Forwarded-Proto', 'https')
  })
}

// Vite's preview server 404s on the bare base path without a trailing slash
// (e.g. /camera instead of /camera/) — redirect it instead of showing an error page.
function redirectBareBase(basePath) {
  const bare = basePath.replace(/\/$/, '')
  return {
    name: 'redirect-bare-base',
    configurePreviewServer(server) {
      if (!bare) return
      server.middlewares.use((req, res, next) => {
        const path = (req.url || '').split('?')[0]
        if (path === bare) {
          res.statusCode = 302
          res.setHeader('Location', req.url.replace(bare, basePath))
          res.end()
          return
        }
        next()
      })
    }
  }
}

export default defineConfig({
  base: BASE_PATH,
  plugins: [react(), redirectBareBase(BASE_PATH)],
  server: {
    host: '0.0.0.0',   // listen on all interfaces so LAN clients can reach the dev server
    port: 5173,
    proxy: {
      '/api': { target: `http://${SERVER_HOST}:8001`, changeOrigin: true },
      '/ws': { target: `ws://${SERVER_HOST}:8001`, ws: true },
      '/snapshots': { target: `http://${SERVER_HOST}:8001`, changeOrigin: true },
    }
  },
  // Serves the production build (vite preview) for hosting behind Cloudflare
  // Tunnel at sos.dtree.dev/camera — strips the /camera prefix before proxying.
  preview: {
    host: '0.0.0.0',
    port: 5273,
    allowedHosts: ['sos.dtree.dev'],
    proxy: {
      '/camera/api': { target: 'http://localhost:8001', changeOrigin: true, rewrite: p => p.replace(/^\/camera/, ''), configure: withForwardedHost },
      '/camera/ws': { target: 'ws://localhost:8001', ws: true, rewrite: p => p.replace(/^\/camera/, '') },
      '/camera/snapshots': { target: 'http://localhost:8001', changeOrigin: true, rewrite: p => p.replace(/^\/camera/, '') },
      // Backend returns self-referencing absolute stream URLs rooted at /api/stream/...
      '/api': { target: 'http://localhost:8001', changeOrigin: true, configure: withForwardedHost },
    }
  }
})
