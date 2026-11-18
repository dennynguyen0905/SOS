import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Server IP exported by start.sh (SERVER_HOST); fallback to localhost
const SERVER_HOST = process.env.SERVER_HOST || 'localhost'
// Set when building for hosting behind a reverse proxy at a sub-path (e.g. /monitor/).
const BASE_PATH = process.env.VITE_BASE_PATH || '/'

// Vite's preview server 404s on the bare base path without a trailing slash
// (e.g. /monitor instead of /monitor/) — redirect it instead of showing an error page.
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
    port: 5174,
    proxy: {
      '/api': { target: `http://${SERVER_HOST}:8002`, changeOrigin: true },
      '/ws': { target: `ws://${SERVER_HOST}:8002`, ws: true },
    }
  },
  // Serves the production build (vite preview) for hosting behind Cloudflare
  // Tunnel at sos.dtree.dev/monitor — strips the /monitor prefix before proxying.
  preview: {
    host: '0.0.0.0',
    port: 5274,
    allowedHosts: ['sos.dtree.dev'],
    proxy: {
      '/monitor/api': { target: 'http://localhost:8002', changeOrigin: true, rewrite: p => p.replace(/^\/monitor/, '') },
      '/monitor/ws': { target: 'ws://localhost:8002', ws: true, rewrite: p => p.replace(/^\/monitor/, '') },
    }
  }
})
