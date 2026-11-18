<template>
  <div class="app-layout" :class="alertLevelClass">
    <!-- Header -->
    <header class="app-header">
      <div class="header-left">
        <div class="logo">
          <svg width="28" height="28" viewBox="0 0 28 28" fill="none">
            <circle cx="14" cy="14" r="13" stroke="#ef4444" stroke-width="2"/>
            <path d="M14 7v7l5 3" stroke="#ef4444" stroke-width="2" stroke-linecap="round"/>
            <circle cx="14" cy="14" r="3" fill="#ef4444"/>
          </svg>
          <span class="logo-text">SOS<span class="logo-accent">Camera</span></span>
        </div>
        <div class="camera-info">
          <span class="camera-id mono">{{ status.camera?.id || 'CAM-001' }}</span>
          <span class="separator">·</span>
          <span class="camera-name">{{ status.camera?.name || 'Camera Sảnh Chính' }}</span>
          <span class="separator">·</span>
          <span class="stream-status" :class="{ online: status.stream?.connected, offline: !status.stream?.connected }">
            <span class="dot"></span>
            {{ status.stream?.connected ? `Live · ${status.stream?.fps || 0} FPS` : 'Offline' }}
          </span>
        </div>
      </div>
      <div class="header-right">
        <div class="ai-mode-badge" :class="{ simulation: isSimulation }">
          <svg width="12" height="12" viewBox="0 0 12 12" fill="currentColor">
            <circle cx="6" cy="6" r="5"/>
          </svg>
          {{ isSimulation ? 'Simulation Mode' : 'YOLOv8 Active' }}
        </div>
        <div class="score-header-display" :class="alertLevelClass">
          <span class="score-icon">{{ alertIcon }}</span>
          <span class="score-value mono">{{ currentScore }}</span>
          <span class="score-label">pts</span>
        </div>
      </div>
    </header>

    <!-- Main Content -->
    <main class="app-main">
      <!-- Left: Video Stream -->
      <section class="video-section">
        <div class="video-wrapper" :class="{ 'robbery-border': alertLevel === 'robbery', 'attention-border': alertLevel === 'attention' }">
          <!-- MJPEG Stream -->
          <img
            v-if="streamActive"
            :src="streamUrl"
            class="video-feed"
            @error="handleStreamError"
            @load="streamLoaded = true"
            alt="Camera stream"
          />
          <!-- Placeholder when no stream -->
          <div v-else class="no-stream">
            <div class="no-stream-icon">
              <svg width="64" height="64" viewBox="0 0 64 64" fill="none">
                <rect x="4" y="12" width="56" height="40" rx="4" stroke="#475569" stroke-width="2"/>
                <circle cx="32" cy="32" r="10" stroke="#475569" stroke-width="2"/>
                <circle cx="32" cy="32" r="4" fill="#475569"/>
                <path d="M4 20 L60 44" stroke="#ef4444" stroke-width="2" stroke-linecap="round"/>
              </svg>
            </div>
            <p>Không kết nối được camera</p>
            <p class="text-sm text-muted">{{ config.rtsp_url }}</p>
            <button class="btn btn-primary" @click="retryStream" style="margin-top: 12px">
              Thử lại
            </button>
          </div>

          <!-- AI Overlay info on video -->
          <div class="video-overlay-top">
            <div class="overlay-badge mono">AI DETECT</div>
            <div class="overlay-time mono">{{ currentTime }}</div>
          </div>

          <!-- Detection boxes indicator -->
          <div class="video-overlay-bottom" v-if="detections.length > 0">
            <div
              v-for="det in detections.filter(d => d.bbox)"
              :key="det.behavior"
              class="detection-chip"
              :class="det.behavior === 'weapon' ? 'chip-danger' : 'chip-warning'"
            >
              {{ det.label }}
              <span class="chip-conf mono">{{ Math.round(det.confidence * 100) }}%</span>
            </div>
          </div>

          <!-- Robbery alert overlay on video -->
          <Transition name="fade">
            <div v-if="alertLevel === 'robbery'" class="robbery-video-overlay">
              <div class="robbery-video-text">⚠ CẢNH BÁO CƯỚP</div>
            </div>
          </Transition>
        </div>

        <!-- Score Gauge Bar -->
        <div class="score-gauge-row">
          <div class="score-gauge-labels">
            <span class="text-sm text-muted">0</span>
            <span class="text-sm" :class="`text-${alertLevel === 'normal' ? 'muted' : alertLevel === 'attention' ? 'attention' : 'robbery'}`">
              Score: <strong>{{ currentScore }}</strong> / 15
            </span>
            <span class="text-sm text-muted">15</span>
          </div>
          <div class="score-bar-container">
            <div
              class="score-bar-fill"
              :style="{
                width: `${Math.min(100, (currentScore / 15) * 100)}%`,
                background: scoreBarColor
              }"
            ></div>
          </div>
          <div class="score-thresholds">
            <div class="threshold-marker" style="left: 33.33%">
              <div class="threshold-line"></div>
              <span>5</span>
            </div>
            <div class="threshold-marker" style="left: 66.66%">
              <div class="threshold-line"></div>
              <span>10</span>
            </div>
          </div>
        </div>
      </section>

      <!-- Right: Detection Panel -->
      <aside class="detection-panel">
        <!-- Alert Level Card -->
        <div class="alert-level-card" :class="`level-${alertLevel}`">
          <div class="alert-level-header">
            <span class="alert-level-icon">{{ alertIcon }}</span>
            <div>
              <div class="alert-level-title">{{ alertLevelLabel }}</div>
              <div class="alert-level-sub text-sm">Tổng điểm: <span class="mono">{{ currentScore }}</span></div>
            </div>
          </div>
          <div class="score-breakdown">
            <div class="score-part">
              <span class="text-xs text-muted">Hình ảnh</span>
              <span class="mono text-sm">{{ imageScore }}</span>
            </div>
            <div class="score-part-sep">+</div>
            <div class="score-part">
              <span class="text-xs text-muted">Âm thanh</span>
              <span class="mono text-sm">{{ audioScore }}</span>
            </div>
            <div class="score-part-sep">=</div>
            <div class="score-part score-total">
              <span class="text-xs text-muted">Tổng</span>
              <span class="mono text-sm">{{ currentScore }}</span>
            </div>
          </div>
        </div>

        <!-- Detected Behaviors -->
        <div class="panel-section">
          <h3 class="panel-title">
            <svg width="14" height="14" viewBox="0 0 14 14" fill="currentColor"><path d="M7 1L8.5 5h4L9 7.5l1.5 4L7 9.5 3.5 11.5 5 7.5 1.5 5h4z"/></svg>
            Hành vi phát hiện
          </h3>
          <div class="behaviors-list" v-if="behaviorBreakdown.length > 0">
            <div
              v-for="b in behaviorBreakdown"
              :key="b.behavior"
              class="behavior-item"
              :class="b.behavior === 'weapon' ? 'behavior-critical' : ''"
            >
              <div class="behavior-info">
                <div class="behavior-icon">{{ behaviorIcon(b.behavior) }}</div>
                <div class="behavior-details">
                  <div class="behavior-label">{{ b.label }}</div>
                  <div class="behavior-meta text-xs text-muted">
                    {{ b.source === 'image' ? '🎥 Hình ảnh' : '🔊 Âm thanh' }}
                    · Độ tin cậy: {{ Math.round(b.max_confidence * 100) }}%
                  </div>
                </div>
              </div>
              <div class="behavior-score" :class="b.auto_robbery ? 'score-critical' : ''">
                +{{ b.score }}
              </div>
            </div>
          </div>
          <div v-else class="empty-state">
            <span class="text-muted text-sm">Không phát hiện hành vi nghi ngờ</span>
          </div>
        </div>

        <!-- Audio Detections -->
        <div class="panel-section" v-if="audioDetections.length > 0">
          <h3 class="panel-title">
            🔊 Phát hiện âm thanh
          </h3>
          <div class="behaviors-list">
            <div v-for="a in audioDetections" :key="a.behavior" class="behavior-item">
              <div class="behavior-info">
                <div class="behavior-icon">{{ audioIcon(a.behavior) }}</div>
                <div class="behavior-details">
                  <div class="behavior-label">{{ a.label }}</div>
                  <div class="behavior-meta text-xs text-muted">
                    dB: <span class="mono">{{ a.db_level?.toFixed(1) }}</span> · {{ Math.round(a.confidence * 100) }}%
                  </div>
                </div>
              </div>
              <div class="behavior-score">+{{ getBehaviorScore(a.behavior) }}</div>
            </div>
          </div>
        </div>

        <!-- Active Alerts -->
        <div class="panel-section" v-if="activeAlerts.length > 0">
          <h3 class="panel-title text-robbery">🚨 Cảnh báo đang hoạt động</h3>
          <div v-for="alert in activeAlerts" :key="alert.alert_id" class="alert-item">
            <div class="alert-item-header">
              <span class="badge" :class="`badge-${alert.level}`">{{ alert.level === 'robbery' ? '🚨 CỦA CƯỚP' : '⚠ Chú ý' }}</span>
              <span class="text-xs text-muted mono">{{ formatTime(alert.timestamp) }}</span>
            </div>
            <div class="alert-item-stream text-xs text-muted">
              Stream token: <span class="mono">{{ alert.stream_token_id?.slice(0, 12) }}...</span>
            </div>
            <button class="btn btn-ghost text-xs" style="margin-top: 6px; width: 100%" @click="acknowledgeAlert(alert.alert_id)">
              ✓ Đã xử lý
            </button>
          </div>
        </div>

        <!-- Quick Actions -->
        <div class="panel-section">
          <h3 class="panel-title">Thao tác nhanh</h3>
          <div class="actions-grid">
            <button class="btn btn-ghost" @click="testAlert('attention')">
              ⚠ Test Chú ý
            </button>
            <button class="btn btn-danger" @click="testAlert('robbery')">
              🚨 Test Cướp
            </button>
          </div>
        </div>

        <!-- Connection Status -->
        <div class="connection-status">
          <div class="conn-item" :class="{ active: wsConnected }">
            <span class="conn-dot"></span>
            <span class="text-xs">WebSocket {{ wsConnected ? 'Connected' : 'Disconnected' }}</span>
          </div>
          <div class="conn-item" :class="{ active: status.stream?.connected }">
            <span class="conn-dot"></span>
            <span class="text-xs">RTSP {{ status.stream?.connected ? 'Online' : 'Offline' }}</span>
          </div>
        </div>
      </aside>
    </main>

    <!-- Robbery Alert Full Overlay -->
    <Transition name="fade">
      <div v-if="showRobberyAlert" class="robbery-overlay" @click.self="dismissRobberyOverlay">
        <div class="robbery-modal">
          <div class="robbery-modal-header">
            <div class="robbery-alarm-icon">🚨</div>
            <h2>BÁO ĐỘNG CƯỚP</h2>
            <p>Phát hiện hành vi cướp ngân hàng!</p>
          </div>
          <div class="robbery-modal-score">
            Điểm nguy cơ: <span class="mono">{{ currentScore }}</span> / 15
          </div>
          <div class="robbery-modal-behaviors">
            <div v-for="b in behaviorBreakdown" :key="b.behavior" class="robbery-behavior">
              {{ behaviorIcon(b.behavior) }} {{ b.label }} (+{{ b.score }})
            </div>
          </div>
          <div class="robbery-modal-actions">
            <button class="btn btn-danger" style="flex: 1" @click="dismissRobberyOverlay">
              Đã biết / Đang xử lý
            </button>
          </div>
        </div>
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'

const API_BASE = 'http://localhost:8001'
const WS_URL = 'ws://localhost:8001/ws/detection'
const STREAM_URL = `${API_BASE}/api/stream/public`

// State
const streamActive = ref(true)
const streamLoaded = ref(false)
const streamUrl = ref(STREAM_URL)
const wsConnected = ref(false)
const isSimulation = ref(true)
const currentTime = ref('')
const showRobberyAlert = ref(false)
const robberyDismissed = ref(false)

// Detection data
const detections = ref([])
const audioDetections = ref([])
const behaviorBreakdown = ref([])
const currentScore = ref(0)
const imageScore = ref(0)
const audioScore = ref(0)
const alertLevel = ref('normal')
const activeAlerts = ref([])
const status = ref({ stream: { connected: false, fps: 0 }, camera: {} })
const config = ref({ rtsp_url: 'rtsp://localhost:8554/stream' })

let ws = null
let timeInterval = null
let statusInterval = null

// Computed
const alertLevelClass = computed(() => `level-bg-${alertLevel.value}`)

const alertIcon = computed(() => {
  if (alertLevel.value === 'robbery') return '🚨'
  if (alertLevel.value === 'attention') return '⚠️'
  return '✅'
})

const alertLevelLabel = computed(() => {
  if (alertLevel.value === 'robbery') return 'BÁO ĐỘNG CƯỚP'
  if (alertLevel.value === 'attention') return 'CẢNH BÁO CHÚ Ý'
  return 'Bình thường'
})

const scoreBarColor = computed(() => {
  if (currentScore.value >= 10) return 'linear-gradient(90deg, #ef4444, #dc2626)'
  if (currentScore.value >= 5) return 'linear-gradient(90deg, #f59e0b, #d97706)'
  return 'linear-gradient(90deg, #10b981, #059669)'
})

// Methods
function behaviorIcon(behavior) {
  const icons = {
    weapon: '🔫', mask_backpack: '🎭', hands_up: '🙌',
    fear_crouch: '😱', threat_fight: '👊', person: '👤',
    gunshot: '💥', glass_break: '💢', screaming: '📣'
  }
  return icons[behavior] || '⚠️'
}

function audioIcon(behavior) {
  const icons = { gunshot: '💥', glass_break: '💢', screaming: '📣' }
  return icons[behavior] || '🔊'
}

function getBehaviorScore(behavior) {
  const scores = {
    weapon: 10, mask_backpack: 3, hands_up: 2,
    fear_crouch: 2, threat_fight: 3, gunshot: 3, glass_break: 2, screaming: 1
  }
  return scores[behavior] || 1
}

function formatTime(timestamp) {
  return new Date(timestamp * 1000).toLocaleTimeString('vi-VN')
}

function updateTime() {
  currentTime.value = new Date().toLocaleTimeString('vi-VN', { hour12: false })
}

function handleStreamError() {
  streamLoaded.value = false
  setTimeout(() => {
    streamUrl.value = STREAM_URL + '?t=' + Date.now()
  }, 2000)
}

function retryStream() {
  streamActive.value = true
  streamUrl.value = STREAM_URL + '?t=' + Date.now()
}

// WebSocket connection
function connectWebSocket() {
  if (ws) {
    ws.close()
    ws = null
  }

  ws = new WebSocket(WS_URL)

  ws.onopen = () => {
    wsConnected.value = true
    console.log('✅ WebSocket connected')
    // Start ping
    setInterval(() => {
      if (ws?.readyState === WebSocket.OPEN) ws.send('ping')
    }, 10000)
  }

  ws.onmessage = (event) => {
    const data = JSON.parse(event.data)
    handleWSMessage(data)
  }

  ws.onclose = () => {
    wsConnected.value = false
    console.log('❌ WebSocket disconnected, retrying...')
    setTimeout(connectWebSocket, 3000)
  }

  ws.onerror = (err) => {
    console.error('WebSocket error:', err)
  }
}

function handleWSMessage(data) {
  if (data.type === 'connected') {
    config.value.rtsp_url = data.camera?.rtsp_url || ''
    isSimulation.value = data.config ? false : true
    return
  }

  if (data.type === 'pong') return

  if (data.type === 'analysis') {
    // Update detections
    detections.value = data.detections || []
    audioDetections.value = data.audio_detections || []
    behaviorBreakdown.value = data.behaviors_breakdown || []

    // Update scores
    currentScore.value = data.score?.total || 0
    imageScore.value = data.score?.image || 0
    audioScore.value = data.score?.audio || 0

    const prevLevel = alertLevel.value
    alertLevel.value = data.score?.level || 'normal'

    // Update stream status
    if (data.stream) {
      status.value.stream = data.stream
    }
    if (data.camera) {
      status.value.camera = data.camera
    }

    // Handle new robbery alert
    if (data.alert && data.alert.level === 'robbery') {
      if (!robberyDismissed.value) {
        showRobberyAlert.value = true
        // Play alert sound
        playAlertSound()
      }
      // Add to active alerts
      if (!activeAlerts.value.find(a => a.alert_id === data.alert.id)) {
        activeAlerts.value.unshift({
          alert_id: data.alert.id,
          level: data.alert.level,
          timestamp: Date.now() / 1000,
        })
      }
    }
    if (data.alert && data.alert.level === 'attention' && !activeAlerts.value.find(a => a.alert_id === data.alert.id)) {
      activeAlerts.value.unshift({
        alert_id: data.alert.id,
        level: data.alert.level,
        timestamp: Date.now() / 1000,
      })
    }
  }
}

function playAlertSound() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)()
    const oscillator = ctx.createOscillator()
    const gainNode = ctx.createGain()
    oscillator.connect(gainNode)
    gainNode.connect(ctx.destination)
    oscillator.type = 'square'
    oscillator.frequency.setValueAtTime(880, ctx.currentTime)
    oscillator.frequency.setValueAtTime(440, ctx.currentTime + 0.2)
    gainNode.gain.setValueAtTime(0.3, ctx.currentTime)
    gainNode.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.5)
    oscillator.start(ctx.currentTime)
    oscillator.stop(ctx.currentTime + 0.5)
  } catch (e) {}
}

function dismissRobberyOverlay() {
  showRobberyAlert.value = false
  robberyDismissed.value = true
  setTimeout(() => { robberyDismissed.value = false }, 30000) // Re-enable after 30s
}

async function testAlert(level) {
  try {
    const res = await fetch(`${API_BASE}/api/test/trigger-alert?level=${level}`, { method: 'POST' })
    const data = await res.json()
    console.log('Test alert triggered:', data)
  } catch (e) {
    console.error('Test alert failed:', e)
  }
}

async function acknowledgeAlert(alertId) {
  try {
    await fetch(`${API_BASE}/api/alerts/${alertId}/acknowledge`, { method: 'POST' })
    activeAlerts.value = activeAlerts.value.filter(a => a.alert_id !== alertId)
  } catch (e) {
    console.error('Acknowledge failed:', e)
  }
}

async function fetchInitialStatus() {
  try {
    const res = await fetch(`${API_BASE}/api/health`)
    const data = await res.json()
    isSimulation.value = data.ai_mode === 'simulation'
    status.value.stream = { connected: data.stream_connected, fps: data.stream_fps }
    config.value.rtsp_url = data.rtsp_url || ''
  } catch (e) {
    console.log('Backend not ready yet')
  }
}

async function fetchConfig() {
  try {
    const res = await fetch(`${API_BASE}/api/config`)
    const data = await res.json()
    config.value = { ...data.camera }
  } catch (e) {}
}

onMounted(() => {
  updateTime()
  timeInterval = setInterval(updateTime, 1000)
  connectWebSocket()
  fetchInitialStatus()
  fetchConfig()

  // Periodically refresh status
  statusInterval = setInterval(fetchInitialStatus, 10000)
})

onUnmounted(() => {
  clearInterval(timeInterval)
  clearInterval(statusInterval)
  ws?.close()
})
</script>

<style scoped>
/* Layout */
.app-layout {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: var(--bg-primary);
  transition: background 0.5s ease;
}

.level-bg-robbery {
  animation: robbery-flash 1.5s ease-in-out infinite;
}
.level-bg-attention {
  animation: attention-glow 2s ease-in-out infinite;
}

/* Header */
.app-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 20px;
  background: var(--bg-secondary);
  border-bottom: 1px solid var(--border-color);
  flex-shrink: 0;
  gap: 16px;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 16px;
}

.logo {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 800;
  font-size: 16px;
  color: var(--text-primary);
}
.logo-accent { color: var(--color-robbery); }

.camera-info {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}
.camera-id { color: var(--color-info); }
.separator { color: var(--text-muted); }
.camera-name { color: var(--text-secondary); }

.stream-status {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
}
.stream-status.online { color: var(--color-normal); }
.stream-status.offline { color: var(--color-robbery); }
.stream-status .dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  animation: pulse-badge 1.5s infinite;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.ai-mode-badge {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 100px;
  background: rgba(59, 130, 246, 0.15);
  color: var(--color-info);
  border: 1px solid rgba(59, 130, 246, 0.3);
}
.ai-mode-badge.simulation {
  background: rgba(245, 158, 11, 0.15);
  color: var(--color-attention);
  border-color: rgba(245, 158, 11, 0.3);
}

.score-header-display {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px 14px;
  border-radius: var(--radius-sm);
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid var(--border-color);
  transition: all var(--transition-base);
}
.score-header-display.level-bg-robbery, .level-robbery .score-header-display {
  border-color: rgba(239, 68, 68, 0.5);
  background: rgba(239, 68, 68, 0.1);
}
.score-header-display.level-bg-attention, .level-attention .score-header-display {
  border-color: rgba(245, 158, 11, 0.5);
  background: rgba(245, 158, 11, 0.1);
}
.score-value { font-size: 18px; font-weight: 700; }
.score-label { font-size: 11px; color: var(--text-muted); }

/* Main layout */
.app-main {
  display: grid;
  grid-template-columns: 1fr 340px;
  gap: 0;
  flex: 1;
  overflow: hidden;
}

/* Video Section */
.video-section {
  display: flex;
  flex-direction: column;
  background: #000;
  position: relative;
}

.video-wrapper {
  flex: 1;
  position: relative;
  overflow: hidden;
  border: 2px solid transparent;
  transition: border-color 0.3s ease, box-shadow 0.3s ease;
}
.video-wrapper.robbery-border {
  border-color: rgba(239, 68, 68, 0.7);
  box-shadow: inset 0 0 30px rgba(239, 68, 68, 0.2);
  animation: robbery-flash 1s ease-in-out infinite;
}
.video-wrapper.attention-border {
  border-color: rgba(245, 158, 11, 0.5);
  box-shadow: inset 0 0 20px rgba(245, 158, 11, 0.1);
}

.video-feed {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}

.no-stream {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  color: var(--text-muted);
  gap: 12px;
}

/* Video Overlays */
.video-overlay-top {
  position: absolute;
  top: 12px;
  left: 12px;
  right: 12px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  pointer-events: none;
}
.overlay-badge {
  font-size: 10px;
  font-weight: 700;
  padding: 3px 8px;
  background: rgba(59, 130, 246, 0.8);
  color: white;
  border-radius: 4px;
  letter-spacing: 0.05em;
}
.overlay-time {
  font-size: 12px;
  color: rgba(255,255,255,0.8);
  background: rgba(0,0,0,0.5);
  padding: 2px 8px;
  border-radius: 4px;
}

.video-overlay-bottom {
  position: absolute;
  bottom: 12px;
  left: 12px;
  right: 12px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  pointer-events: none;
}

.detection-chip {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 3px 10px;
  border-radius: 100px;
  font-size: 11px;
  font-weight: 600;
}
.chip-danger { background: rgba(239, 68, 68, 0.9); color: white; }
.chip-warning { background: rgba(245, 158, 11, 0.9); color: black; }
.chip-conf { opacity: 0.8; }

/* Robbery video overlay */
.robbery-video-overlay {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  pointer-events: none;
}
.robbery-video-text {
  font-size: 28px;
  font-weight: 800;
  color: #ef4444;
  text-shadow: 0 0 20px rgba(239,68,68,0.8);
  letter-spacing: 0.05em;
  animation: pulse-badge 0.8s ease-in-out infinite;
}

/* Score gauge */
.score-gauge-row {
  padding: 10px 16px;
  background: var(--bg-secondary);
  border-top: 1px solid var(--border-color);
  flex-shrink: 0;
  position: relative;
}
.score-gauge-labels {
  display: flex;
  justify-content: space-between;
  margin-bottom: 6px;
}
.score-thresholds {
  position: relative;
  height: 14px;
}
.threshold-marker {
  position: absolute;
  transform: translateX(-50%);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 1px;
}
.threshold-line {
  width: 1px;
  height: 6px;
  background: var(--text-muted);
}
.threshold-marker span {
  font-size: 10px;
  color: var(--text-muted);
  font-family: var(--text-mono);
}

/* Detection Panel */
.detection-panel {
  background: var(--bg-secondary);
  border-left: 1px solid var(--border-color);
  display: flex;
  flex-direction: column;
  overflow-y: auto;
  gap: 1px;
}

.panel-section {
  padding: 14px 16px;
  border-bottom: 1px solid var(--border-color);
}

.panel-title {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-muted);
  margin-bottom: 10px;
  display: flex;
  align-items: center;
  gap: 6px;
}
.panel-title.text-robbery { color: var(--color-robbery); }

/* Alert Level Card */
.alert-level-card {
  padding: 14px 16px;
  border-bottom: 1px solid var(--border-color);
  transition: background 0.3s ease;
}
.alert-level-card.level-normal { background: rgba(16, 185, 129, 0.05); }
.alert-level-card.level-attention { background: rgba(245, 158, 11, 0.08); }
.alert-level-card.level-robbery { background: rgba(239, 68, 68, 0.1); animation: robbery-flash 1.5s ease-in-out infinite; }

.alert-level-header {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.alert-level-icon { font-size: 24px; }
.alert-level-title {
  font-weight: 700;
  font-size: 14px;
  color: var(--text-primary);
}
.alert-level-sub { color: var(--text-muted); }

.score-breakdown {
  display: flex;
  align-items: center;
  gap: 8px;
  background: var(--bg-primary);
  padding: 8px 12px;
  border-radius: var(--radius-sm);
}
.score-part { display: flex; flex-direction: column; align-items: center; gap: 2px; flex: 1; }
.score-part-sep { color: var(--text-muted); font-size: 12px; }
.score-total .mono { color: var(--color-info); font-weight: 700; }

/* Behaviors List */
.behaviors-list { display: flex; flex-direction: column; gap: 6px; }

.behavior-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px;
  background: var(--bg-card);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-color);
  animation: fade-in 0.3s ease;
  transition: border-color 0.2s;
}
.behavior-item.behavior-critical {
  border-color: rgba(239, 68, 68, 0.4);
  background: rgba(239, 68, 68, 0.08);
}

.behavior-info {
  display: flex;
  align-items: center;
  gap: 8px;
}
.behavior-icon { font-size: 16px; }
.behavior-label { font-size: 13px; font-weight: 500; }
.behavior-meta { margin-top: 1px; }

.behavior-score {
  font-family: var(--text-mono);
  font-size: 14px;
  font-weight: 700;
  color: var(--color-attention);
  padding: 2px 8px;
  background: rgba(245, 158, 11, 0.1);
  border-radius: var(--radius-sm);
}
.behavior-score.score-critical {
  color: var(--color-robbery);
  background: rgba(239, 68, 68, 0.15);
}

.empty-state {
  padding: 16px;
  text-align: center;
}

/* Alert Items */
.alert-item {
  background: var(--bg-card);
  border: 1px solid rgba(239, 68, 68, 0.3);
  border-radius: var(--radius-sm);
  padding: 10px;
  margin-bottom: 6px;
  animation: fade-in 0.3s ease;
}
.alert-item-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 4px;
}

/* Actions Grid */
.actions-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

/* Connection Status */
.connection-status {
  padding: 10px 16px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: auto;
  border-top: 1px solid var(--border-color);
  background: var(--bg-primary);
}
.conn-item {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--text-muted);
}
.conn-item.active { color: var(--color-normal); }
.conn-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}
.conn-item.active .conn-dot { animation: pulse-badge 2s infinite; }

/* Robbery Full Overlay */
.robbery-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0,0,0,0.85);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 9999;
  animation: fade-in 0.2s ease;
}

.robbery-modal {
  background: var(--bg-card);
  border: 2px solid rgba(239, 68, 68, 0.6);
  border-radius: var(--radius-lg);
  padding: 32px;
  max-width: 480px;
  width: 90%;
  box-shadow: 0 0 60px rgba(239, 68, 68, 0.4);
  animation: robbery-flash 1.5s ease-in-out infinite;
}

.robbery-modal-header {
  text-align: center;
  margin-bottom: 20px;
}
.robbery-alarm-icon { font-size: 64px; margin-bottom: 12px; }
.robbery-modal-header h2 {
  font-size: 28px;
  font-weight: 800;
  color: var(--color-robbery);
  letter-spacing: 0.05em;
}
.robbery-modal-header p { color: var(--text-secondary); margin-top: 4px; }

.robbery-modal-score {
  text-align: center;
  font-size: 18px;
  font-weight: 600;
  color: var(--color-robbery);
  padding: 12px;
  background: rgba(239, 68, 68, 0.1);
  border-radius: var(--radius-sm);
  margin-bottom: 16px;
}

.robbery-modal-behaviors {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 20px;
}
.robbery-behavior {
  padding: 8px 12px;
  background: var(--bg-secondary);
  border-radius: var(--radius-sm);
  font-size: 13px;
}

.robbery-modal-actions {
  display: flex;
  gap: 10px;
}

/* Transitions */
.fade-enter-active, .fade-leave-active { transition: opacity 0.25s ease; }
.fade-enter-from, .fade-leave-to { opacity: 0; }
</style>
