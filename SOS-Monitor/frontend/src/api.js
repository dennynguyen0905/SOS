// Centralized API client for SOS-Monitor
// Server IP is injected by start.sh (VITE_SERVER_HOST); fallback to the page's host
export const SERVER_HOST = import.meta.env.VITE_SERVER_HOST || window.location.hostname
// Local/LAN dev: SERVER_HOST + fixed port. Hosted behind a reverse proxy at a
// sub-path (e.g. /monitor): set VITE_API_BASE=/monitor at build time instead.
const RAW_BASE = import.meta.env.VITE_API_BASE || `http://${SERVER_HOST}:8002`
const API_BASE = RAW_BASE
const WS_BASE = /^https?:\/\//.test(RAW_BASE)
  ? RAW_BASE.replace(/^http/, 'ws')
  : `${window.location.protocol === 'https:' ? 'wss' : 'ws'}://${window.location.host}${RAW_BASE}`
export const CAMERA_API_DEFAULT = `http://${SERVER_HOST}:8001`

function getHeaders(includeAuth = true) {
  const headers = { 'Content-Type': 'application/json' }
  if (includeAuth) {
    const token = localStorage.getItem('sos_token')
    if (token) headers['Authorization'] = `Bearer ${token}`
  }
  return headers
}

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: getHeaders(),
    ...options,
  })

  if (response.status === 401) {
    localStorage.removeItem('sos_token')
    localStorage.removeItem('sos_user')
    window.location.hash = '#/login'
    throw new Error('Unauthorized')
  }

  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: 'Request failed' }))
    throw new Error(error.detail || `HTTP ${response.status}`)
  }

  return response.json()
}

export const api = {
  // Auth
  login: (username, password) => request('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify({ username, password }),
    headers: { 'Content-Type': 'application/json' },
  }),
  getMe: () => request('/api/auth/me'),

  // Dashboard
  getStats: () => request('/api/dashboard/stats'),

  // Cameras
  getCameras: (params = {}) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null))
    return request(`/api/cameras?${qs}`)
  },
  createCamera: (data) => request('/api/cameras', { method: 'POST', body: JSON.stringify(data) }),
  updateCamera: (id, data) => request(`/api/cameras/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteCamera: (id) => request(`/api/cameras/${id}`, { method: 'DELETE' }),
  regenerateWebhookKey: (id) => request(`/api/cameras/${id}/regenerate-key`, { method: 'POST' }),

  // Alerts
  getAlerts: (params = {}) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null))
    return request(`/api/alerts?${qs}`)
  },
  getAlert: (id) => request(`/api/alerts/${id}`),
  acknowledgeAlert: (id, notes = '') => request(`/api/alerts/${id}/acknowledge`, {
    method: 'POST',
    body: JSON.stringify({ notes }),
  }),

  // Users
  getUsers: (params = {}) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null))
    return request(`/api/users?${qs}`)
  },
  createUser: (data) => request('/api/users', { method: 'POST', body: JSON.stringify(data) }),
  updateUser: (id, data) => request(`/api/users/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteUser: (id) => request(`/api/users/${id}`, { method: 'DELETE' }),

  // Roles
  getRoles: () => request('/api/roles'),
}

export const WS_URL = `${WS_BASE}/ws/alerts`
