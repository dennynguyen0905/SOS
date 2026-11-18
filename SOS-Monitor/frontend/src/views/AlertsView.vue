<template>
  <div class="alerts-view">
    <!-- Filters -->
    <div class="filters-bar">
      <div class="filters-left">
        <select class="form-select filter-select" v-model="filterLevel" @change="loadAlerts">
          <option value="">Tất cả mức độ</option>
          <option value="robbery">🚨 Báo động cướp</option>
          <option value="attention">⚠️ Cảnh báo chú ý</option>
        </select>
        <select class="form-select filter-select" v-model="filterAck" @change="loadAlerts">
          <option value="">Tất cả trạng thái</option>
          <option value="false">Chưa xử lý</option>
          <option value="true">Đã xử lý</option>
        </select>
        <input
          class="form-input filter-search"
          placeholder="Tìm theo camera ID..."
          v-model="filterCamera"
          @input="debouncedLoad"
        />
      </div>
      <div class="filters-right">
        <span class="text-sm text-muted">{{ total }} cảnh báo</span>
        <button class="btn btn-ghost btn-sm" @click="loadAlerts">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M23 4v6h-6"/><path d="M1 20v-6h6"/>
            <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>
          </svg>
          Tải lại
        </button>
      </div>
    </div>

    <!-- Alerts Table -->
    <div class="card" style="padding: 0; overflow: hidden;">
      <div class="table-wrapper">
        <table class="data-table">
          <thead>
            <tr>
              <th>Mức độ</th>
              <th>Camera</th>
              <th>Điểm</th>
              <th>Hành vi phát hiện</th>
              <th>Thời gian</th>
              <th>Trạng thái</th>
              <th>Hành động</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="loading">
              <td colspan="7" style="text-align:center; padding: 32px; color: var(--text-muted)">
                Đang tải...
              </td>
            </tr>
            <tr v-else-if="alerts.length === 0">
              <td colspan="7" style="text-align:center; padding: 32px; color: var(--text-muted)">
                ✅ Không có cảnh báo nào
              </td>
            </tr>
            <tr v-for="alert in alerts" :key="alert.id">
              <td>
                <span class="badge" :class="`badge-${alert.level}`">
                  {{ alert.level === 'robbery' ? '🚨 Cướp' : '⚠ Chú ý' }}
                </span>
              </td>
              <td class="cell-primary mono">{{ alert.camera_id }}</td>
              <td>
                <span class="score-chip mono" :class="`score-${alert.level}`">{{ alert.score }}pt</span>
              </td>
              <td>
                <div class="behaviors-cell">
                  <span
                    v-for="b in (alert.behaviors || []).slice(0, 3)"
                    :key="b.behavior"
                    class="behavior-tag"
                  >{{ behaviorIcon(b.behavior) }} {{ b.label }}</span>
                  <span v-if="(alert.behaviors||[]).length > 3" class="text-muted text-xs">
                    +{{ alert.behaviors.length - 3 }} khác
                  </span>
                </div>
              </td>
              <td class="mono text-xs text-muted" style="white-space: nowrap">
                {{ formatTime(alert.timestamp) }}
              </td>
              <td>
                <span v-if="alert.is_acknowledged" class="badge badge-normal">✓ Đã xử lý</span>
                <span v-else class="badge badge-robbery" style="animation: pulse-badge 1.2s infinite">
                  ● Hoạt động
                </span>
              </td>
              <td>
                <div class="action-btns">
                  <button class="btn btn-xs btn-ghost" @click="viewAlert(alert)">
                    👁 Xem
                  </button>
                  <button
                    v-if="!alert.is_acknowledged"
                    class="btn btn-xs btn-success"
                    @click="acknowledgeAlert(alert)"
                  >
                    ✓ Xử lý
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Pagination -->
      <div v-if="total > limit" class="pagination">
        <button class="btn btn-ghost btn-sm" :disabled="offset === 0" @click="prevPage">← Trước</button>
        <span class="text-sm text-muted">
          {{ offset + 1 }} – {{ Math.min(offset + limit, total) }} / {{ total }}
        </span>
        <button class="btn btn-ghost btn-sm" :disabled="offset + limit >= total" @click="nextPage">Sau →</button>
      </div>
    </div>

    <!-- Alert Detail Modal -->
    <Transition name="fade">
      <div v-if="selectedAlert" class="modal-overlay" @click.self="selectedAlert = null">
        <div class="modal-box alert-detail-modal">
          <div class="modal-header">
            <div>
              <h3 class="modal-title">Chi tiết cảnh báo</h3>
              <div class="modal-subtitle mono text-sm text-muted">{{ selectedAlert.id }}</div>
            </div>
            <button class="btn btn-icon btn-ghost" @click="selectedAlert = null">✕</button>
          </div>

          <div class="modal-body">
            <!-- Level & Score -->
            <div class="detail-row">
              <span class="badge" :class="`badge-${selectedAlert.level}`">
                {{ selectedAlert.level === 'robbery' ? '🚨 Báo động cướp' : '⚠ Cảnh báo chú ý' }}
              </span>
              <span class="score-chip mono" :class="`score-${selectedAlert.level}`">
                {{ selectedAlert.score }} điểm
              </span>
              <span class="text-sm text-muted mono">{{ formatTime(selectedAlert.timestamp) }}</span>
            </div>

            <!-- Behaviors -->
            <div class="detail-section">
              <h4 class="detail-label">Hành vi phát hiện</h4>
              <div class="detail-behaviors">
                <div v-for="b in selectedAlert.behaviors" :key="b.behavior" class="detail-behavior">
                  <span class="db-icon">{{ behaviorIcon(b.behavior) }}</span>
                  <div class="db-info">
                    <div>{{ b.label }}</div>
                    <div class="text-xs text-muted">
                      {{ b.source === 'image' ? '🎥 Hình ảnh' : '🔊 Âm thanh' }} ·
                      Độ tin cậy: {{ Math.round(b.confidence * 100) }}%
                    </div>
                  </div>
                  <span class="db-score mono">+{{ b.score }}</span>
                </div>
              </div>
            </div>

            <!-- Snapshots -->
            <div v-if="selectedAlert.snapshots?.length > 0" class="detail-section">
              <h4 class="detail-label">Hình ảnh lúc cảnh báo ({{ selectedAlert.snapshots.length }})</h4>
              <div class="snapshots-grid">
                <img
                  v-for="(snap, i) in selectedAlert.snapshots"
                  :key="i"
                  :src="snap"
                  class="snapshot-img"
                  alt="Snapshot"
                  @click="openSnapshot(snap)"
                />
              </div>
            </div>

            <!-- Stream -->
            <div v-if="selectedAlert.stream_url" class="detail-section">
              <h4 class="detail-label">
                📡 Live Stream
                <span class="text-xs text-muted">
                  (hết hạn: {{ formatTime(selectedAlert.stream_expires_at) }})
                </span>
              </h4>
              <img
                :src="selectedAlert.stream_url"
                class="stream-preview"
                alt="Live stream"
                @error="e => e.target.style.display='none'"
              />
              <a :href="selectedAlert.stream_url" target="_blank" class="btn btn-ghost btn-sm" style="margin-top: 8px">
                Mở trong tab mới ↗
              </a>
            </div>
          </div>

          <div class="modal-footer">
            <button class="btn btn-ghost" @click="selectedAlert = null">Đóng</button>
            <button
              v-if="!selectedAlert.is_acknowledged"
              class="btn btn-success"
              @click="acknowledgeFromModal"
            >
              ✅ Xác nhận đã xử lý
            </button>
          </div>
        </div>
      </div>
    </Transition>

    <!-- Full snapshot viewer -->
    <Transition name="fade">
      <div v-if="fullSnapshotUrl" class="modal-overlay" @click="fullSnapshotUrl = null">
        <img :src="fullSnapshotUrl" style="max-width:90vw; max-height:90vh; border-radius:8px" />
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { api } from '../api.js'

const alerts = ref([])
const total = ref(0)
const loading = ref(false)
const offset = ref(0)
const limit = 20
const filterLevel = ref('')
const filterAck = ref('')
const filterCamera = ref('')
const selectedAlert = ref(null)
const fullSnapshotUrl = ref(null)

let debounceTimer = null

function formatTime(ts) {
  return new Date(ts * 1000).toLocaleString('vi-VN')
}

function behaviorIcon(behavior) {
  const icons = {
    weapon: '🔫', mask_backpack: '🎭', hands_up: '🙌',
    fear_crouch: '😱', threat_fight: '👊', person: '👤',
    gunshot: '💥', glass_break: '💢', screaming: '📣'
  }
  return icons[behavior] || '⚠️'
}

async function loadAlerts() {
  loading.value = true
  try {
    const params = { limit, offset: offset.value }
    if (filterLevel.value) params.level = filterLevel.value
    if (filterAck.value !== '') params.acknowledged = filterAck.value
    if (filterCamera.value) params.camera_id = filterCamera.value

    const data = await api.getAlerts(params)
    alerts.value = data.alerts || []
    total.value = data.total || 0
  } catch (e) {
    console.error(e)
  } finally {
    loading.value = false
  }
}

function debouncedLoad() {
  clearTimeout(debounceTimer)
  debounceTimer = setTimeout(loadAlerts, 400)
}

function prevPage() {
  offset.value = Math.max(0, offset.value - limit)
  loadAlerts()
}

function nextPage() {
  offset.value += limit
  loadAlerts()
}

async function viewAlert(alert) {
  try {
    const detail = await api.getAlert(alert.id)
    selectedAlert.value = detail
  } catch (e) {
    selectedAlert.value = alert
  }
}

async function acknowledgeAlert(alert) {
  try {
    await api.acknowledgeAlert(alert.id)
    alert.is_acknowledged = true
    await loadAlerts()
  } catch (e) {
    console.error(e)
  }
}

async function acknowledgeFromModal() {
  if (!selectedAlert.value) return
  try {
    await api.acknowledgeAlert(selectedAlert.value.id)
    selectedAlert.value.is_acknowledged = true
    await loadAlerts()
  } catch (e) {}
}

function openSnapshot(url) {
  fullSnapshotUrl.value = url
}

onMounted(loadAlerts)
</script>

<style scoped>
.alerts-view { display: flex; flex-direction: column; gap: 16px; }

.filters-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.filters-left { display: flex; gap: 10px; flex-wrap: wrap; }
.filters-right { display: flex; align-items: center; gap: 10px; }
.filter-select { width: 180px; }
.filter-search { width: 200px; }

.score-chip {
  padding: 2px 10px;
  border-radius: 100px;
  font-size: 12px;
  font-weight: 700;
}
.score-robbery { background: rgba(239,68,68,0.15); color: var(--color-robbery); }
.score-attention { background: rgba(245,158,11,0.15); color: var(--color-attention); }

.behaviors-cell { display: flex; flex-wrap: wrap; gap: 4px; max-width: 280px; }
.behavior-tag {
  font-size: 11px;
  padding: 2px 7px;
  background: var(--bg-secondary);
  border-radius: 4px;
  white-space: nowrap;
  color: var(--text-secondary);
}

.action-btns { display: flex; gap: 6px; }

.pagination {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 16px;
  padding: 14px;
  border-top: 1px solid var(--border-color);
}

/* Modal */
.alert-detail-modal { max-width: 680px; }

.modal-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  padding: 20px 24px;
  border-bottom: 1px solid var(--border-color);
}
.modal-title { font-size: 17px; font-weight: 700; }
.modal-subtitle { margin-top: 2px; }

.modal-body {
  padding: 20px 24px;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.detail-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }

.detail-section {}
.detail-label {
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-muted);
  margin-bottom: 10px;
}
.detail-behaviors { display: flex; flex-direction: column; gap: 6px; }
.detail-behavior {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  background: var(--bg-secondary);
  border-radius: 8px;
}
.db-icon { font-size: 18px; }
.db-info { flex: 1; font-size: 13px; }
.db-score {
  color: var(--color-attention);
  font-weight: 700;
  font-size: 14px;
}

.snapshots-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.snapshot-img {
  width: 100%;
  aspect-ratio: 16/9;
  object-fit: cover;
  border-radius: 8px;
  border: 1px solid var(--border-color);
  cursor: pointer;
  transition: opacity 0.2s;
}
.snapshot-img:hover { opacity: 0.85; }

.stream-preview {
  width: 100%;
  border-radius: 8px;
  border: 1px solid var(--border-color);
  max-height: 220px;
  object-fit: contain;
  background: #000;
}

.modal-footer {
  display: flex;
  gap: 10px;
  justify-content: flex-end;
  padding: 16px 24px;
  border-top: 1px solid var(--border-color);
}

/* Transitions */
.fade-enter-active, .fade-leave-active { transition: opacity 0.2s; }
.fade-enter-from, .fade-leave-to { opacity: 0; }
</style>
