<template>
  <div class="cameras-view">
    <!-- Header actions -->
    <div class="view-header">
      <div class="view-header-left">
        <span class="text-sm text-muted">{{ cameras.length }} camera</span>
      </div>
      <button class="btn btn-primary" @click="openAddModal">
        + Thêm Camera
      </button>
    </div>

    <!-- Camera Grid -->
    <div class="cameras-grid">
      <div
        v-for="cam in cameras"
        :key="cam.id"
        class="camera-card"
        :class="{
          'cam-robbery': cam.active_alerts > 0,
          'cam-offline': !cam.is_online
        }"
      >
        <!-- Status indicator -->
        <div class="cam-card-status">
          <div class="cam-status-dot-lg" :class="cam.is_online ? 'online' : 'offline'"></div>
          <span class="text-xs">{{ cam.is_online ? 'Online' : 'Offline' }}</span>
          <span v-if="cam.active_alerts > 0" class="badge badge-robbery cam-alert-badge">
            🚨 {{ cam.active_alerts }} báo động
          </span>
        </div>

        <!-- Camera info -->
        <div class="cam-card-header">
          <div class="cam-card-icon">📡</div>
          <div class="cam-card-id mono">{{ cam.id }}</div>
        </div>

        <h3 class="cam-card-name">{{ cam.name }}</h3>
        <p class="cam-card-location text-sm text-muted">📍 {{ cam.location }}</p>

        <div class="cam-card-coords mono text-xs text-muted">
          {{ cam.lat.toFixed(4) }}, {{ cam.lon.toFixed(4) }}
        </div>

        <!-- Stream link -->
        <div v-if="cam.stream_api_url" class="cam-card-stream">
          <a :href="`${cam.stream_api_url}/api/stream/public`" target="_blank" class="btn btn-ghost btn-xs">
            📹 Xem Live
          </a>
        </div>

        <!-- Actions -->
        <div class="cam-card-actions">
          <button class="btn btn-ghost btn-xs" @click="editCamera(cam)">✏️ Sửa</button>
          <button class="btn btn-danger btn-xs" @click="confirmDelete(cam)">🗑 Xóa</button>
        </div>
      </div>

      <!-- Add Camera Card -->
      <div class="camera-card cam-add-card" @click="openAddModal">
        <div class="cam-add-icon">+</div>
        <div class="cam-add-text">Thêm Camera mới</div>
      </div>
    </div>

    <!-- Add/Edit Camera Modal -->
    <Transition name="fade">
      <div v-if="showModal" class="modal-overlay" @click.self="closeModal">
        <div class="modal-box" style="max-width: 480px">
          <div class="modal-header">
            <h3 class="modal-title">{{ editMode ? 'Sửa Camera' : 'Thêm Camera mới' }}</h3>
            <button class="btn btn-icon btn-ghost" @click="closeModal">✕</button>
          </div>
          <form @submit.prevent="saveCamera" class="modal-form">
            <div class="form-grid">
              <div class="form-group" :class="editMode ? 'col-span-2' : ''">
                <label class="form-label">Camera ID *</label>
                <input class="form-input" v-model="form.id" placeholder="CAM-001" required :disabled="editMode" />
              </div>
              <div class="form-group col-span-2">
                <label class="form-label">Tên camera *</label>
                <input class="form-input" v-model="form.name" placeholder="Camera Sảnh Chính" required />
              </div>
              <div class="form-group col-span-2">
                <label class="form-label">Địa điểm *</label>
                <input class="form-input" v-model="form.location" placeholder="Ngân hàng Chi nhánh Quận 1" required />
              </div>
              <div class="form-group">
                <label class="form-label">Vĩ độ (Lat)</label>
                <input class="form-input" type="number" step="any" v-model="form.lat" placeholder="10.7769" required />
              </div>
              <div class="form-group">
                <label class="form-label">Kinh độ (Lon)</label>
                <input class="form-input" type="number" step="any" v-model="form.lon" placeholder="106.7009" required />
              </div>
              <div class="form-group col-span-2">
                <label class="form-label">SOS-Camera API URL</label>
                <input class="form-input" v-model="form.stream_api_url" placeholder="http://localhost:8001" />
              </div>
              <div class="form-group col-span-2">
                <label class="form-label">RTSP URL</label>
                <input class="form-input" v-model="form.rtsp_url" placeholder="rtsp://..." />
              </div>
              <div class="form-group col-span-2">
                <label class="form-label">Ghi chú</label>
                <input class="form-input" v-model="form.notes" placeholder="Ghi chú thêm..." />
              </div>
            </div>

            <div v-if="formError" class="form-error">{{ formError }}</div>

            <div class="modal-footer">
              <button type="button" class="btn btn-ghost" @click="closeModal">Hủy</button>
              <button type="submit" class="btn btn-primary" :disabled="saving">
                {{ saving ? 'Đang lưu...' : (editMode ? 'Cập nhật' : 'Thêm Camera') }}
              </button>
            </div>
          </form>
        </div>
      </div>
    </Transition>

    <!-- Delete Confirm -->
    <Transition name="fade">
      <div v-if="deletingCamera" class="modal-overlay" @click.self="deletingCamera = null">
        <div class="modal-box" style="max-width: 360px; padding: 28px">
          <h3 style="margin-bottom: 12px">Xác nhận xóa?</h3>
          <p class="text-sm text-muted">
            Xóa camera <strong>{{ deletingCamera.name }}</strong> sẽ xóa toàn bộ lịch sử cảnh báo liên quan.
          </p>
          <div style="display: flex; gap: 10px; margin-top: 20px; justify-content: flex-end">
            <button class="btn btn-ghost" @click="deletingCamera = null">Hủy</button>
            <button class="btn btn-danger" @click="deleteCamera">Xóa</button>
          </div>
        </div>
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { api } from '../api.js'

const cameras = ref([])
const showModal = ref(false)
const editMode = ref(false)
const saving = ref(false)
const formError = ref('')
const deletingCamera = ref(null)

const defaultForm = () => ({
  id: '', name: '', location: '',
  lat: 10.7769, lon: 106.7009,
  rtsp_url: '', stream_api_url: 'http://localhost:8001', notes: ''
})
const form = ref(defaultForm())

async function loadCameras() {
  try {
    const data = await api.getCameras()
    cameras.value = data.cameras || []
  } catch (e) { console.error(e) }
}

function openAddModal() {
  form.value = defaultForm()
  editMode.value = false
  formError.value = ''
  showModal.value = true
}

function editCamera(cam) {
  form.value = { ...cam }
  editMode.value = true
  formError.value = ''
  showModal.value = true
}

function closeModal() {
  showModal.value = false
  formError.value = ''
}

async function saveCamera() {
  saving.value = true
  formError.value = ''
  try {
    if (editMode.value) {
      const { id, ...updateData } = form.value
      await api.updateCamera(id, updateData)
    } else {
      await api.createCamera(form.value)
    }
    closeModal()
    await loadCameras()
  } catch (e) {
    formError.value = e.message
  } finally {
    saving.value = false
  }
}

function confirmDelete(cam) {
  deletingCamera.value = cam
}

async function deleteCamera() {
  if (!deletingCamera.value) return
  try {
    await api.deleteCamera(deletingCamera.value.id)
    deletingCamera.value = null
    await loadCameras()
  } catch (e) {
    console.error(e)
  }
}

onMounted(loadCameras)
</script>

<style scoped>
.cameras-view { display: flex; flex-direction: column; gap: 20px; }

.view-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.view-header-left { display: flex; align-items: center; gap: 12px; }

.cameras-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 16px;
}

.camera-card {
  background: var(--bg-card);
  border: 1px solid var(--border-color);
  border-radius: 14px;
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  transition: border-color var(--t-base), box-shadow var(--t-base);
  position: relative;
}
.camera-card:hover { border-color: var(--border-active); }
.camera-card.cam-robbery {
  border-color: rgba(239,68,68,0.5);
  box-shadow: 0 0 20px rgba(239,68,68,0.15);
  animation: robbery-flash 2s ease-in-out infinite;
}
.camera-card.cam-offline { opacity: 0.65; }

@keyframes robbery-flash {
  0%, 100% { border-color: rgba(239,68,68,0.5); }
  50% { border-color: rgba(239,68,68,0.8); }
}

.cam-card-status {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-muted);
}
.cam-status-dot-lg {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.cam-status-dot-lg.online { background: var(--color-normal); animation: pulse-badge 2s infinite; }
.cam-status-dot-lg.offline { background: var(--text-muted); }
.cam-alert-badge { margin-left: auto; }

.cam-card-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
}
.cam-card-icon { font-size: 24px; }
.cam-card-id { font-size: 12px; color: var(--color-info); }

.cam-card-name { font-size: 15px; font-weight: 700; color: var(--text-primary); }
.cam-card-location { line-height: 1.4; }
.cam-card-coords { }

.cam-card-stream { margin-top: 4px; }

.cam-card-actions {
  display: flex;
  gap: 8px;
  margin-top: 4px;
  padding-top: 10px;
  border-top: 1px solid var(--border-color);
}

/* Add camera card */
.cam-add-card {
  border-style: dashed;
  cursor: pointer;
  align-items: center;
  justify-content: center;
  min-height: 160px;
  color: var(--text-muted);
  transition: all var(--t-base);
}
.cam-add-card:hover {
  border-color: var(--color-info);
  color: var(--color-info);
  background: rgba(59,130,246,0.04);
}
.cam-add-icon { font-size: 36px; margin-bottom: 8px; }
.cam-add-text { font-size: 14px; font-weight: 500; }

/* Modal form */
.modal-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 20px 24px;
  border-bottom: 1px solid var(--border-color);
}
.modal-title { font-size: 17px; font-weight: 700; }
.modal-form { padding: 20px 24px; }
.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.col-span-2 { grid-column: span 2; }
.form-error {
  margin-top: 12px;
  padding: 10px 14px;
  background: rgba(239,68,68,0.1);
  border: 1px solid rgba(239,68,68,0.3);
  border-radius: 8px;
  font-size: 13px;
  color: var(--color-robbery);
}
.modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid var(--border-color);
}

.fade-enter-active, .fade-leave-active { transition: opacity 0.2s; }
.fade-enter-from, .fade-leave-to { opacity: 0; }
</style>
