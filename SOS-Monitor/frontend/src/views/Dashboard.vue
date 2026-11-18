<template>
  <div class="dashboard">
    <!-- Stat cards -->
    <div class="stats-grid">
      <div class="stat-card stat-robbery">
        <div class="stat-icon">🚨</div>
        <div class="stat-label">Báo động cướp</div>
        <div class="stat-value">{{ stats.alerts?.active_robbery || 0 }}</div>
        <div class="stat-sub">Chưa xử lý</div>
      </div>
      <div class="stat-card stat-attention">
        <div class="stat-icon">⚠️</div>
        <div class="stat-label">Cảnh báo chú ý</div>
        <div class="stat-value">{{ stats.alerts?.active_attention || 0 }}</div>
        <div class="stat-sub">Chưa xử lý</div>
      </div>
      <div class="stat-card stat-online">
        <div class="stat-icon">📡</div>
        <div class="stat-label">Camera trực tuyến</div>
        <div class="stat-value">{{ stats.cameras?.online || 0 }}</div>
        <div class="stat-sub">/ {{ stats.cameras?.total || 0 }} tổng</div>
      </div>
      <div class="stat-card stat-info">
        <div class="stat-icon">📋</div>
        <div class="stat-label">Cảnh báo hôm nay</div>
        <div class="stat-value">{{ stats.alerts?.today || 0 }}</div>
        <div class="stat-sub">{{ stats.alerts?.week || 0 }} tuần này</div>
      </div>
    </div>

    <!-- Content grid -->
    <div class="content-grid">
      <!-- Recent Alerts -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Cảnh báo gần đây</h3>
          <RouterLink to="/alerts" class="btn btn-ghost btn-sm">Xem tất cả →</RouterLink>
        </div>
        <div v-if="recentAlerts.length === 0" class="empty-state">
          <p>✅ Không có cảnh báo gần đây</p>
        </div>
        <div v-else class="alerts-list">
          <div
            v-for="alert in recentAlerts"
            :key="alert.id"
            class="alert-row"
            :class="`alert-row-${alert.level}`"
          >
            <div class="alert-row-left">
              <span class="badge" :class="`badge-${alert.level}`">
                {{ alert.level === 'robbery' ? '🚨 Cướp' : '⚠ Chú ý' }}
              </span>
              <div class="alert-row-info">
                <div class="alert-row-camera">{{ alert.camera_id }}</div>
                <div class="alert-row-time text-xs text-muted mono">{{ formatTime(alert.timestamp) }}</div>
              </div>
            </div>
            <div class="alert-row-right">
              <span class="mono text-sm">{{ alert.score }}pt</span>
              <span v-if="alert.is_acknowledged" class="badge badge-normal">✓ Đã xử lý</span>
              <span v-else class="badge badge-robbery" style="font-size:10px">Đang hoạt động</span>
            </div>
          </div>
        </div>
      </div>

      <!-- Camera Status -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Trạng thái Camera</h3>
          <RouterLink to="/cameras" class="btn btn-ghost btn-sm">Quản lý →</RouterLink>
        </div>
        <div class="camera-status-list">
          <div v-for="cam in cameras" :key="cam.id" class="cam-status-item">
            <div class="cam-status-dot" :class="cam.is_online ? 'online' : 'offline'"></div>
            <div class="cam-status-info">
              <div class="cam-status-name">{{ cam.name }}</div>
              <div class="cam-status-loc text-xs text-muted">{{ cam.location }}</div>
            </div>
            <div class="cam-status-right">
              <span v-if="cam.active_alerts > 0" class="badge badge-robbery">
                {{ cam.active_alerts }} báo động
              </span>
              <span v-else-if="cam.is_online" class="badge badge-normal">Online</span>
              <span v-else class="badge" style="background: rgba(100,100,100,0.15); color: #666; border: 1px solid #333">Offline</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '../api.js'

const stats = ref({})
const recentAlerts = ref([])
const cameras = ref([])

let refreshInterval = null

function formatTime(ts) {
  return new Date(ts * 1000).toLocaleString('vi-VN')
}

async function loadData() {
  try {
    const [statsData, alertsData, camerasData] = await Promise.all([
      api.getStats(),
      api.getAlerts({ limit: 10 }),
      api.getCameras(),
    ])
    stats.value = statsData
    recentAlerts.value = alertsData.alerts || []
    cameras.value = (camerasData.cameras || []).slice(0, 8)
  } catch (e) {
    console.error('Dashboard load error:', e)
  }
}

onMounted(() => {
  loadData()
  refreshInterval = setInterval(loadData, 15000)
})
onUnmounted(() => clearInterval(refreshInterval))
</script>

<style scoped>
.dashboard { display: flex; flex-direction: column; gap: 24px; }

.stats-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
}

.stat-card {
  position: relative;
  overflow: hidden;
}
.stat-card::before {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 3px;
}
.stat-robbery::before { background: var(--color-robbery); }
.stat-attention::before { background: var(--color-attention); }
.stat-online::before { background: var(--color-normal); }
.stat-info::before { background: var(--color-info); }

.stat-icon { font-size: 28px; margin-bottom: 4px; }
.stat-label {
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
}
.stat-value {
  font-size: 36px;
  font-weight: 800;
  font-family: var(--font-mono);
  line-height: 1;
  margin: 6px 0 4px;
}
.stat-sub { font-size: 12px; color: var(--text-muted); }
.stat-robbery .stat-value { color: var(--color-robbery); }
.stat-attention .stat-value { color: var(--color-attention); }
.stat-online .stat-value { color: var(--color-normal); }
.stat-info .stat-value { color: var(--color-info); }

.content-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 20px;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}
.card-title { font-size: 15px; font-weight: 600; }

.empty-state { text-align: center; padding: 24px; color: var(--text-muted); font-size: 14px; }

.alerts-list { display: flex; flex-direction: column; gap: 8px; }
.alert-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--bg-secondary);
  border-left: 3px solid transparent;
  animation: fade-in 0.3s ease;
}
.alert-row-robbery { border-left-color: var(--color-robbery); }
.alert-row-attention { border-left-color: var(--color-attention); }
.alert-row-left { display: flex; align-items: center; gap: 10px; }
.alert-row-right { display: flex; align-items: center; gap: 8px; }
.alert-row-camera { font-size: 13px; font-weight: 500; }
.alert-row-time { margin-top: 2px; }
.alert-row-info {}

.camera-status-list { display: flex; flex-direction: column; gap: 8px; }
.cam-status-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  background: var(--bg-secondary);
  border-radius: 8px;
}
.cam-status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.cam-status-dot.online { background: var(--color-normal); animation: pulse-badge 2s infinite; }
.cam-status-dot.offline { background: var(--text-muted); }
.cam-status-info { flex: 1; }
.cam-status-name { font-size: 13px; font-weight: 500; }
.cam-status-loc { margin-top: 2px; }
.cam-status-right {}
</style>
