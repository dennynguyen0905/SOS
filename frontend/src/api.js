// Client API trung tâm. Theo đúng quy ước đã có ở SOS-Monitor/frontend/src/api.js:
// base URL lấy từ VITE_API_BASE lúc build (dùng khi hosting sau reverse proxy
// ở một sub-path), mặc định rỗng = cùng origin với trang (qua Vite dev proxy
// hoặc Cloudflare Tunnel route thẳng /api, /ws, /snapshots về backend).
const API_BASE = import.meta.env.VITE_API_BASE || ''
const WS_BASE = /^https?:\/\//.test(API_BASE)
  ? API_BASE.replace(/^http/, 'ws')
  : `${window.location.protocol === 'https:' ? 'wss' : 'ws'}://${window.location.host}${API_BASE}`

const TOKEN_KEY = 'sosalert_token'
const USER_KEY = 'sosalert_user'

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

export function setSession(token, user) {
  try {
    localStorage.setItem(TOKEN_KEY, token)
    localStorage.setItem(USER_KEY, JSON.stringify(user))
  } catch {
    /* localStorage có thể bị chặn (chế độ ẩn danh) — token vẫn dùng được trong tab này */
  }
}

export function getUser() {
  try {
    const raw = localStorage.getItem(USER_KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

export function clearSession() {
  try {
    localStorage.removeItem(TOKEN_KEY)
    localStorage.removeItem(USER_KEY)
  } catch {
    /* ignore */
  }
}

function headers() {
  const h = { 'Content-Type': 'application/json' }
  const token = getToken()
  if (token) h['Authorization'] = `Bearer ${token}`
  return h
}

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, { headers: headers(), ...options })

  if (res.status === 401) {
    clearSession()
    if (!window.location.pathname.startsWith('/login')) {
      window.location.href = '/login'
    }
    throw new Error('Phiên đăng nhập đã hết hạn')
  }

  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }))
    throw new Error(body.detail || `HTTP ${res.status}`)
  }
  if (res.status === 204) return null
  return res.json()
}

function qs(params = {}) {
  const entries = Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
  return entries.length ? `?${new URLSearchParams(entries)}` : ''
}

export const api = {
  // ── Xác thực ──────────────────────────────────────────────────────────────
  login: (username, password) =>
    request('/api/auth/login', { method: 'POST', body: JSON.stringify({ username, password }) }),
  me: () => request('/api/auth/me'),
  changePassword: (current_password, new_password) =>
    request('/api/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({ current_password, new_password }),
    }),

  // ── Tổng quan ─────────────────────────────────────────────────────────────
  overview: (params) => request(`/api/dashboard/overview${qs(params)}`),

  // ── Cửa hàng ──────────────────────────────────────────────────────────────
  stores: (params) => request(`/api/stores${qs(params)}`),
  store: (id) => request(`/api/stores/${id}`),
  updateStore: (id, body) =>
    request(`/api/stores/${id}`, { method: 'PUT', body: JSON.stringify(body) }),

  // ── Camera ────────────────────────────────────────────────────────────────
  cameras: (params) => request(`/api/cameras${qs(params)}`),
  camera: (id) => request(`/api/cameras/${id}`),
  cameraConfig: (id) => request(`/api/cameras/${id}/config`),
  cameraStatus: (id) => request(`/api/cameras/${id}/status`),
  // Cấp token xem ngắn hạn + URL HLS/ảnh (endpoint /stream của backend).
  cameraStreamToken: (id) => request(`/api/cameras/${id}/stream`),
  cameraPanic: (id) => request(`/api/cameras/${id}/panic`, { method: 'POST' }),
  snapshotUrl: (id) => `${API_BASE}/api/cameras/${id}/snapshot?t=${Date.now()}`,
  hlsPlaylistUrl: (id, token) => `${API_BASE}/api/cameras/${id}/hls/playlist.m3u8${token ? `?token=${token}` : ''}`,

  // ── Cảnh báo ──────────────────────────────────────────────────────────────
  alerts: (params) => request(`/api/alerts${qs(params)}`),
  alert: (id) => request(`/api/alerts/${id}`),
  reviewAlert: (id) => request(`/api/alerts/${id}/review`, { method: 'POST' }),
  confirmAlert: (id, notes) =>
    request(`/api/alerts/${id}/confirm`, { method: 'POST', body: JSON.stringify({ notes }) }),
  falseAlarm: (id, notes) =>
    request(`/api/alerts/${id}/false-alarm`, { method: 'POST', body: JSON.stringify({ notes }) }),
  resolveAlert: (id, notes) =>
    request(`/api/alerts/${id}/resolve`, { method: 'POST', body: JSON.stringify({ notes }) }),

  // ── Cài đặt: người dùng, vai trò, khoá webhook ────────────────────────────
  roles: () => request('/api/roles'),
  users: (params) => request(`/api/users${qs(params)}`),
  createUser: (body) => request('/api/users', { method: 'POST', body: JSON.stringify(body) }),
  updateUser: (id, body) => request(`/api/users/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteUser: (id) => request(`/api/users/${id}`, { method: 'DELETE' }),
  regenerateCameraKey: (id) => request(`/api/cameras/${id}/regenerate-key`, { method: 'POST' }),
}

// Ảnh xem trước: <img> không gắn được header Authorization nên tải bằng fetch
// rồi tạo blob URL. Trả { url, source } (source: 'live' | 'alert'), hoặc null
// khi camera chưa có ảnh (404) / lỗi — bên gọi tự hiện khung mặc định.
// Bên gọi phải URL.revokeObjectURL(url) khi bỏ ảnh.
export async function fetchThumbnail(cameraId, { signal } = {}) {
  try {
    const res = await fetch(`${API_BASE}/api/cameras/${cameraId}/thumbnail`, {
      headers: { Authorization: `Bearer ${getToken() || ''}` },
      cache: 'no-store',
      signal,
    })
    if (!res.ok) return null
    return { url: URL.createObjectURL(await res.blob()), source: res.headers.get('X-Thumbnail-Source') || 'live' }
  } catch {
    return null
  }
}

// Ảnh bằng chứng của hành vi (đường dẫn tương đối kèm ?v=<thời điểm> từ status).
// Cache blob URL theo (đường dẫn+kích thước) — URL đã có phiên bản nên không đổi
// nội dung; thumbnail mới chỉ tải khi `v` đổi. Giữ tối đa 80 ảnh.
const _evidenceCache = new Map()
export async function fetchEvidenceImage(path, size = 'thumb') {
  const key = `${path}&size=${size}`
  if (_evidenceCache.has(key)) return _evidenceCache.get(key)
  try {
    const res = await fetch(`${API_BASE}${key}`, { headers: { Authorization: `Bearer ${getToken() || ''}` } })
    if (!res.ok) return null
    const url = URL.createObjectURL(await res.blob())
    _evidenceCache.set(key, url)
    if (_evidenceCache.size > 80) {
      const oldest = _evidenceCache.keys().next().value
      URL.revokeObjectURL(_evidenceCache.get(oldest))
      _evidenceCache.delete(oldest)
    }
    return url
  } catch {
    return null
  }
}

export function openAlertsSocket(onMessage) {
  const token = getToken()
  const ws = new WebSocket(`${WS_BASE}/ws/alerts${token ? `?token=${token}` : ''}`)
  ws.onmessage = (ev) => {
    try {
      onMessage(JSON.parse(ev.data))
    } catch {
      /* ping/pong văn bản thuần, không phải JSON — bỏ qua */
    }
  }
  return ws
}

export function openCameraSocket(cameraId, onMessage) {
  const token = getToken()
  const ws = new WebSocket(`${WS_BASE}/ws/cameras/${cameraId}${token ? `?token=${token}` : ''}`)
  ws.onmessage = (ev) => {
    try {
      onMessage(JSON.parse(ev.data))
    } catch {
      /* ignore */
    }
  }
  return ws
}
