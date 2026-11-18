<template>
  <div class="app-shell">
    <!-- Login page: no shell -->
    <template v-if="isLoginPage">
      <RouterView />
    </template>

    <!-- Main app shell -->
    <template v-else>
      <!-- Sidebar -->
      <aside class="sidebar">
        <div class="sidebar-logo">
          <svg width="32" height="32" viewBox="0 0 32 32" fill="none">
            <circle cx="16" cy="16" r="15" stroke="#ef4444" stroke-width="2"/>
            <path d="M10 16h12M16 10l6 6-6 6" stroke="#ef4444" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
          </svg>
          <div>
            <div class="sidebar-logo-text">SOS Monitor</div>
            <div class="sidebar-logo-sub">Trung Tâm Chỉ Huy</div>
          </div>
        </div>

        <nav class="sidebar-nav">
          <RouterLink class="nav-item" to="/dashboard" active-class="nav-active">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/>
              <rect x="3" y="14" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/>
            </svg>
            Dashboard
          </RouterLink>

          <RouterLink class="nav-item" to="/map" active-class="nav-active">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <polygon points="3,6 9,3 15,6 21,3 21,18 15,21 9,18 3,21"/>
              <line x1="9" y1="3" x2="9" y2="18"/><line x1="15" y1="6" x2="15" y2="21"/>
            </svg>
            Bản đồ
            <span v-if="attentionCount > 0" class="nav-badge attention">{{ attentionCount }}</span>
          </RouterLink>

          <RouterLink class="nav-item" to="/alerts" active-class="nav-active">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/>
              <path d="M13.73 21a2 2 0 0 1-3.46 0"/>
            </svg>
            Cảnh báo
            <span v-if="robberyCount > 0" class="nav-badge robbery">{{ robberyCount }}</span>
          </RouterLink>

          <RouterLink class="nav-item" to="/cameras" active-class="nav-active">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M23 7l-7 5 7 5V7z"/>
              <rect x="1" y="5" width="15" height="14" rx="2" ry="2"/>
            </svg>
            Camera
          </RouterLink>

          <RouterLink
            v-if="hasPermission('manage_users')"
            class="nav-item"
            to="/users"
            active-class="nav-active"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/>
              <circle cx="9" cy="7" r="4"/>
              <path d="M23 21v-2a4 4 0 0 0-3-3.87"/>
              <path d="M16 3.13a4 4 0 0 1 0 7.75"/>
            </svg>
            Tài khoản
          </RouterLink>
        </nav>

        <!-- User info at bottom -->
        <div class="sidebar-user" v-if="currentUser">
          <div class="user-avatar">{{ currentUser.full_name?.charAt(0) || 'U' }}</div>
          <div class="user-info">
            <div class="user-name truncate">{{ currentUser.full_name }}</div>
            <div class="user-role">{{ currentUser.role_label }}</div>
          </div>
          <button class="btn btn-icon btn-ghost" @click="logout" title="Đăng xuất">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/>
              <polyline points="16 17 21 12 16 7"/>
              <line x1="21" y1="12" x2="9" y2="12"/>
            </svg>
          </button>
        </div>
      </aside>

      <!-- Content area -->
      <div class="content-area">
        <!-- Top bar -->
        <header class="topbar">
          <div class="topbar-left">
            <h1 class="page-title">{{ pageTitle }}</h1>
          </div>
          <div class="topbar-right">
            <!-- Live status -->
            <div class="live-status" :class="{ active: wsConnected }">
              <span class="live-dot"></span>
              <span class="text-xs">{{ wsConnected ? 'Live' : 'Offline' }}</span>
            </div>
            <!-- Alert counters -->
            <div class="header-stats">
              <div v-if="robberyCount > 0" class="header-stat danger">
                🚨 {{ robberyCount }} Cướp
              </div>
              <div v-if="attentionCount > 0" class="header-stat warning">
                ⚠️ {{ attentionCount }} Chú ý
              </div>
            </div>
          </div>
        </header>

        <!-- Page content -->
        <main class="page-content">
          <RouterView v-slot="{ Component }">
            <Transition name="page" mode="out-in">
              <component :is="Component" :alert-state="alertState" @refresh="refresh" />
            </Transition>
          </RouterView>
        </main>
      </div>
    </template>

    <!-- 🚨 Robbery Alert Modal (fullscreen) -->
    <Transition name="robbery-modal">
      <div v-if="activeRobberyAlert && !activeRobberyAlert.dismissed" class="robbery-fullscreen-overlay">
        <div class="robbery-fullscreen-modal">
          <!-- Pulsing alarm header -->
          <div class="rfm-header">
            <div class="rfm-alarm-icon">🚨</div>
            <h1>BÁO ĐỘNG CƯỚP</h1>
            <p class="rfm-camera">{{ activeRobberyAlert.camera_name }} — {{ activeRobberyAlert.camera_location }}</p>
            <p class="rfm-time mono">{{ formatTime(activeRobberyAlert.timestamp) }}</p>
          </div>

          <!-- Score and behaviors -->
          <div class="rfm-body">
            <div class="rfm-score-box">
              <span class="rfm-score-label">Điểm nguy cơ</span>
              <span class="rfm-score-value mono">{{ activeRobberyAlert.score }}</span>
            </div>

            <div class="rfm-behaviors">
              <div v-for="b in (activeRobberyAlert.behaviors || [])" :key="b.behavior" class="rfm-behavior">
                <span>{{ behaviorIcon(b.behavior) }} {{ b.label }}</span>
                <span class="mono">+{{ b.score }}</span>
              </div>
            </div>

            <!-- Snapshots -->
            <div v-if="activeRobberyAlert.snapshots?.length > 0" class="rfm-snapshots">
              <div class="rfm-snapshots-grid">
                <img
                  v-for="(snap, i) in activeRobberyAlert.snapshots.slice(0, 3)"
                  :key="i"
                  :src="snap"
                  class="rfm-snapshot"
                  alt="Snapshot"
                />
              </div>
            </div>

            <!-- Live stream -->
            <div v-if="activeRobberyAlert.stream_url" class="rfm-stream">
              <div class="rfm-stream-label">📡 Live Stream (token hợp lệ đến {{ formatTime(activeRobberyAlert.stream_expires_at) }})</div>
              <img
                :src="activeRobberyAlert.stream_url"
                class="rfm-stream-video"
                alt="Live stream"
                @error="streamError"
              />
            </div>
          </div>

          <!-- Actions -->
          <div class="rfm-actions">
            <button class="btn btn-success" style="flex: 1; padding: 14px" @click="acknowledgeRobberyAlert">
              ✅ Đã xử lý / Xác nhận
            </button>
            <button class="btn btn-ghost" style="padding: 14px 20px" @click="dismissRobberyAlert">
              Ẩn tạm
            </button>
          </div>
        </div>
      </div>
    </Transition>

    <!-- Attention alert toast (blinking map indicator) -->
    <Transition name="slide-in-right">
      <div v-if="latestAttentionAlert" class="attention-toast">
        <div class="at-icon">⚠️</div>
        <div class="at-content">
          <div class="at-title">Cảnh báo chú ý</div>
          <div class="at-camera">{{ latestAttentionAlert.camera_name }}</div>
          <div class="at-score mono">Điểm: {{ latestAttentionAlert.score }}</div>
        </div>
        <button class="btn btn-xs btn-ghost" @click="dismissAttentionAlert">✕</button>
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, provide, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { WS_URL, api } from './api.js'

const router = useRouter()
const route = useRoute()

// Auth state
const currentUser = ref(null)
const wsConnected = ref(false)

// Alert state
const activeAlerts = ref([]) // All unacknowledged alerts
const robberyQueue = ref([])  // Queue of robbery alerts to show
const attentionAlerts = ref([])

const activeRobberyAlert = ref(null)
const latestAttentionAlert = ref(null)
const alertState = ref({ cameras: {} }) // Camera -> active alert status

let ws = null

// Computed
const isLoginPage = computed(() => route.name === 'login')

const robberyCount = computed(() =>
  activeAlerts.value.filter(a => a.level === 'robbery').length
)
const attentionCount = computed(() =>
  activeAlerts.value.filter(a => a.level === 'attention').length
)

const pageTitle = computed(() => {
  const map = {
    dashboard: 'Dashboard',
    map: 'Bản đồ Camera',
    alerts: 'Quản lý Cảnh báo',
    cameras: 'Danh sách Camera',
    users: 'Quản lý Tài khoản',
  }
  return map[route.name] || 'SOS Monitor'
})

function hasPermission(perm) {
  const perms = currentUser.value?.permissions || []
  return perms.includes('*') || perms.includes(perm)
}

function formatTime(ts) {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  return d.toLocaleString('vi-VN')
}

function behaviorIcon(behavior) {
  const icons = {
    weapon: '🔫', mask_backpack: '🎭', hands_up: '🙌',
    fear_crouch: '😱', threat_fight: '👊', person: '👤',
    gunshot: '💥', glass_break: '💢', screaming: '📣'
  }
  return icons[behavior] || '⚠️'
}

function streamError(e) {
  console.warn('Stream error in modal')
}

// Auth
async function loadUser() {
  const token = localStorage.getItem('sos_token')
  if (!token) return

  try {
    const stored = localStorage.getItem('sos_user')
    if (stored) currentUser.value = JSON.parse(stored)
    const user = await api.getMe()
    currentUser.value = user
    localStorage.setItem('sos_user', JSON.stringify(user))
  } catch (e) {
    localStorage.removeItem('sos_token')
    localStorage.removeItem('sos_user')
    currentUser.value = null
    router.push('/login')
  }
}

function logout() {
  localStorage.removeItem('sos_token')
  localStorage.removeItem('sos_user')
  currentUser.value = null
  if (ws) ws.close()
  router.push('/login')
}

// WebSocket
function connectWS() {
  const token = localStorage.getItem('sos_token')
  if (!token) return

  if (ws) ws.close()
  ws = new WebSocket(WS_URL)

  ws.onopen = () => {
    wsConnected.value = true
    pingInterval = setInterval(() => {
      if (ws?.readyState === WebSocket.OPEN) ws.send('ping')
    }, 15000)
  }

  ws.onmessage = (event) => {
    const data = JSON.parse(event.data)
    handleWSMessage(data)
  }

  ws.onclose = () => {
    wsConnected.value = false
    clearInterval(pingInterval)
    setTimeout(connectWS, 3000)
  }
}

let pingInterval = null

function handleWSMessage(data) {
  if (data.type === 'new_alert') {
    const alert = data.alert
    activeAlerts.value.unshift(alert)

    // Update camera alert state for map
    alertState.value.cameras[alert.camera_id] = {
      level: alert.level,
      alert_id: alert.id,
      timestamp: alert.timestamp,
    }

    if (alert.level === 'robbery') {
      // Show robbery modal if no unacknowledged robbery from same camera
      if (!alert.has_active_robbery) {
        showRobberyModal(alert)
      }
    } else if (alert.level === 'attention') {
      latestAttentionAlert.value = alert
      // Auto-dismiss toast after 10s
      setTimeout(() => {
        if (latestAttentionAlert.value?.id === alert.id) {
          latestAttentionAlert.value = null
        }
      }, 10000)
    }
  }

  if (data.type === 'alert_acknowledged') {
    // Remove from active alerts
    activeAlerts.value = activeAlerts.value.filter(a => a.id !== data.alert_id)

    // Clear camera alert state if no more active alerts
    const stillActive = activeAlerts.value.find(a => a.camera_id === data.camera_id)
    if (!stillActive) {
      delete alertState.value.cameras[data.camera_id]
    }

    // Dismiss robbery modal if it's for this alert
    if (activeRobberyAlert.value?.id === data.alert_id) {
      activeRobberyAlert.value = null
    }
  }
}

function showRobberyModal(alert) {
  activeRobberyAlert.value = { ...alert, dismissed: false }
  // Play alarm
  playAlarm()
}

function playAlarm() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)()
    for (let i = 0; i < 3; i++) {
      const osc = ctx.createOscillator()
      const gain = ctx.createGain()
      osc.connect(gain); gain.connect(ctx.destination)
      osc.type = 'sawtooth'
      osc.frequency.value = 880
      gain.gain.setValueAtTime(0.2, ctx.currentTime + i * 0.4)
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.4 + 0.35)
      osc.start(ctx.currentTime + i * 0.4)
      osc.stop(ctx.currentTime + i * 0.4 + 0.35)
    }
  } catch (e) {}
}

async function acknowledgeRobberyAlert() {
  if (!activeRobberyAlert.value) return
  try {
    await api.acknowledgeAlert(activeRobberyAlert.value.id, 'Đã xử lý qua Monitor')
    activeAlerts.value = activeAlerts.value.filter(a => a.id !== activeRobberyAlert.value.id)
    activeRobberyAlert.value = null
  } catch (e) {
    console.error('Acknowledge failed:', e)
  }
}

function dismissRobberyAlert() {
  if (activeRobberyAlert.value) {
    activeRobberyAlert.value.dismissed = true
  }
}

function dismissAttentionAlert() {
  latestAttentionAlert.value = null
}

async function refresh() {
  try {
    const alertsData = await api.getAlerts({ acknowledged: false, limit: 100 })
    activeAlerts.value = alertsData.alerts || []
  } catch (e) {}
}

function provide_state() {
  provide('alertState', alertState)
  provide('currentUser', currentUser)
  provide('hasPermission', hasPermission)
  provide('refresh', refresh)
}

provide_state()

onMounted(async () => {
  await loadUser()
  if (localStorage.getItem('sos_token')) {
    connectWS()
    await refresh()
  }
})

onUnmounted(() => {
  ws?.close()
  clearInterval(pingInterval)
})

// Re-connect ws on login
watch(() => route.name, (name) => {
  if (name !== 'login' && !ws?.readyState) {
    connectWS()
  }
})
</script>

<style scoped>
.app-shell {
  display: flex;
  height: 100vh;
  overflow: hidden;
}

/* Sidebar */
.sidebar {
  width: var(--sidebar-width);
  background: var(--bg-sidebar);
  border-right: 1px solid var(--border-color);
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
}

.sidebar-logo {
  padding: 18px 16px;
  display: flex;
  align-items: center;
  gap: 10px;
  border-bottom: 1px solid var(--border-color);
}
.sidebar-logo-text {
  font-weight: 800;
  font-size: 15px;
  color: var(--text-primary);
}
.sidebar-logo-sub {
  font-size: 10px;
  color: var(--text-muted);
  letter-spacing: 0.04em;
}

.sidebar-nav {
  display: flex;
  flex-direction: column;
  padding: 12px 10px;
  gap: 2px;
  flex: 1;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 12px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 500;
  color: var(--text-secondary);
  text-decoration: none;
  transition: all var(--t-fast);
  position: relative;
}
.nav-item:hover { background: rgba(255,255,255,0.04); color: var(--text-primary); }
.nav-active { background: rgba(59, 130, 246, 0.12) !important; color: var(--color-info) !important; }

.nav-badge {
  margin-left: auto;
  padding: 2px 7px;
  border-radius: 100px;
  font-size: 10px;
  font-weight: 700;
}
.nav-badge.robbery {
  background: rgba(239, 68, 68, 0.15);
  color: var(--color-robbery);
  animation: pulse-badge 1.2s infinite;
}
.nav-badge.attention {
  background: rgba(245, 158, 11, 0.15);
  color: var(--color-attention);
}

.sidebar-user {
  padding: 14px 16px;
  border-top: 1px solid var(--border-color);
  display: flex;
  align-items: center;
  gap: 10px;
}
.user-avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: linear-gradient(135deg, #3b82f6, #8b5cf6);
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  font-size: 13px;
  flex-shrink: 0;
}
.user-name { font-size: 13px; font-weight: 500; color: var(--text-primary); max-width: 110px; }
.user-role { font-size: 11px; color: var(--text-muted); }
.user-info { flex: 1; overflow: hidden; }

/* Content area */
.content-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.topbar {
  height: var(--header-height);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  background: var(--bg-secondary);
  border-bottom: 1px solid var(--border-color);
  flex-shrink: 0;
}

.page-title {
  font-size: 18px;
  font-weight: 700;
  color: var(--text-primary);
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.live-status {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--text-muted);
  font-size: 12px;
}
.live-status.active { color: var(--color-normal); }
.live-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
}
.live-status.active .live-dot { animation: pulse-badge 1.5s infinite; }

.header-stats {
  display: flex;
  gap: 8px;
}
.header-stat {
  padding: 4px 12px;
  border-radius: 100px;
  font-size: 12px;
  font-weight: 600;
}
.header-stat.danger {
  background: rgba(239, 68, 68, 0.15);
  color: var(--color-robbery);
  border: 1px solid rgba(239, 68, 68, 0.3);
  animation: pulse-badge 1.2s infinite;
}
.header-stat.warning {
  background: rgba(245, 158, 11, 0.12);
  color: var(--color-attention);
  border: 1px solid rgba(245, 158, 11, 0.25);
}

.page-content {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
}

/* Robbery fullscreen modal */
.robbery-fullscreen-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0,0,0,0.90);
  backdrop-filter: blur(6px);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 9998;
  padding: 20px;
}

.robbery-fullscreen-modal {
  background: var(--bg-card);
  border: 2px solid rgba(239, 68, 68, 0.7);
  border-radius: 20px;
  width: 100%;
  max-width: 750px;
  max-height: 90vh;
  overflow-y: auto;
  box-shadow: var(--glow-robbery);
  animation: robbery-enter 0.3s ease, robbery-flash 1.5s ease-in-out infinite;
}

@keyframes robbery-flash {
  0%, 100% { border-color: rgba(239, 68, 68, 0.7); box-shadow: 0 0 40px rgba(239,68,68,0.4); }
  50% { border-color: rgba(239, 68, 68, 1); box-shadow: 0 0 70px rgba(239,68,68,0.7); }
}

.rfm-header {
  text-align: center;
  padding: 32px 32px 20px;
  background: linear-gradient(to bottom, rgba(239,68,68,0.15), transparent);
  border-bottom: 1px solid var(--border-color);
}
.rfm-alarm-icon { font-size: 72px; animation: pulse-badge 0.8s infinite; }
.rfm-header h1 {
  font-size: 36px;
  font-weight: 900;
  color: var(--color-robbery);
  letter-spacing: 0.08em;
  margin: 8px 0 4px;
}
.rfm-camera { font-size: 16px; color: var(--text-secondary); }
.rfm-time { font-size: 13px; color: var(--text-muted); margin-top: 4px; }

.rfm-body { padding: 20px 32px; }

.rfm-score-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 20px;
  background: rgba(239, 68, 68, 0.1);
  border: 1px solid rgba(239, 68, 68, 0.3);
  border-radius: 10px;
  margin-bottom: 16px;
}
.rfm-score-label { font-size: 14px; color: var(--text-secondary); }
.rfm-score-value { font-size: 28px; font-weight: 800; color: var(--color-robbery); }

.rfm-behaviors { display: flex; flex-direction: column; gap: 6px; margin-bottom: 16px; }
.rfm-behavior {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 14px;
  background: var(--bg-secondary);
  border-radius: 8px;
  font-size: 14px;
}

.rfm-snapshots { margin-bottom: 16px; }
.rfm-snapshots-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.rfm-snapshot {
  width: 100%;
  aspect-ratio: 16/9;
  object-fit: cover;
  border-radius: 8px;
  border: 1px solid var(--border-color);
}

.rfm-stream { margin-bottom: 16px; }
.rfm-stream-label { font-size: 12px; color: var(--text-muted); margin-bottom: 8px; }
.rfm-stream-video {
  width: 100%;
  border-radius: 8px;
  border: 1px solid var(--border-color);
  max-height: 250px;
  object-fit: contain;
  background: #000;
}

.rfm-actions {
  display: flex;
  gap: 12px;
  padding: 16px 32px 24px;
  border-top: 1px solid var(--border-color);
}

/* Attention toast */
.attention-toast {
  position: fixed;
  bottom: 24px;
  right: 24px;
  z-index: 9000;
  background: var(--bg-card);
  border: 1px solid rgba(245, 158, 11, 0.4);
  border-radius: 12px;
  padding: 14px 16px;
  display: flex;
  align-items: center;
  gap: 12px;
  box-shadow: var(--glow-attention);
  max-width: 300px;
  animation: slide-in-right 0.3s ease;
}
.at-icon { font-size: 28px; }
.at-title { font-weight: 700; font-size: 13px; color: var(--color-attention); }
.at-camera { font-size: 12px; color: var(--text-secondary); }
.at-score { font-size: 12px; color: var(--text-muted); }
.at-content { flex: 1; }

/* Transitions */
.robbery-modal-enter-active, .robbery-modal-leave-active { transition: opacity 0.3s ease; }
.robbery-modal-enter-from, .robbery-modal-leave-to { opacity: 0; }
.slide-in-right-enter-active { animation: slide-in-right 0.3s ease; }
.slide-in-right-leave-active { transition: opacity 0.2s ease; }
.slide-in-right-leave-to { opacity: 0; }
</style>
