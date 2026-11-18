<template>
  <div class="map-view">
    <div ref="mapContainer" class="map-container"></div>

    <!-- Camera legend panel -->
    <div class="map-legend">
      <div class="legend-title">Trạng thái Camera</div>
      <div class="legend-items">
        <div class="legend-item">
          <div class="legend-dot" style="background: #10b981"></div>
          <span>Camera trực tuyến</span>
        </div>
        <div class="legend-item">
          <div class="legend-dot" style="background: #6b7280"></div>
          <span>Camera offline</span>
        </div>
        <div class="legend-item">
          <div class="legend-dot blink" style="background: #f59e0b"></div>
          <span>Cảnh báo chú ý</span>
        </div>
        <div class="legend-item">
          <div class="legend-dot blink-fast" style="background: #ef4444"></div>
          <span>Báo động cướp</span>
        </div>
      </div>

      <!-- Camera list -->
      <div class="legend-cameras">
        <div
          v-for="cam in cameras"
          :key="cam.id"
          class="legend-camera-item"
          :class="getCameraAlertClass(cam)"
          @click="flyToCamera(cam)"
        >
          <div class="lci-dot" :class="getCameraDotClass(cam)"></div>
          <div class="lci-info">
            <div class="lci-name">{{ cam.name }}</div>
            <div class="lci-loc">{{ cam.location }}</div>
          </div>
          <span v-if="cam.active_alerts > 0" class="badge badge-robbery" style="font-size:10px">
            {{ cam.active_alerts }}
          </span>
        </div>
      </div>
    </div>

    <!-- Camera popup card -->
    <div v-if="selectedCamera" class="camera-popup-card">
      <div class="cpc-header">
        <div class="cpc-title">{{ selectedCamera.name }}</div>
        <button class="btn btn-icon btn-ghost btn-xs" @click="selectedCamera = null">✕</button>
      </div>
      <div class="cpc-location text-sm text-muted">📍 {{ selectedCamera.location }}</div>
      <div class="cpc-coords mono text-xs text-muted">
        {{ selectedCamera.lat.toFixed(4) }}, {{ selectedCamera.lon.toFixed(4) }}
      </div>
      <div class="cpc-status">
        <span class="badge" :class="selectedCamera.is_online ? 'badge-normal' : 'badge-muted'">
          {{ selectedCamera.is_online ? '● Online' : '○ Offline' }}
        </span>
        <span v-if="selectedCamera.active_alerts > 0" class="badge badge-robbery">
          {{ selectedCamera.active_alerts }} cảnh báo
        </span>
      </div>
      <div v-if="selectedCamera.stream_api_url" class="cpc-actions">
        <a
          :href="`${selectedCamera.stream_api_url}/api/stream/public`"
          target="_blank"
          class="btn btn-primary btn-sm"
        >
          📡 Xem Live Stream
        </a>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, watch } from 'vue'
import { api } from '../api.js'

const props = defineProps(['alertState'])

const mapContainer = ref(null)
const cameras = ref([])
const selectedCamera = ref(null)
let map = null
let markers = {}

const MAP_STYLE = 'https://maptiles.ndamaps.vn/styles/day-v1/style.json?apikey=anonymous-apikey'

async function loadCameras() {
  try {
    const data = await api.getCameras()
    cameras.value = data.cameras || []
    updateMarkers()
  } catch (e) {
    console.error('Load cameras error:', e)
  }
}

function getCameraAlertClass(cam) {
  const alertInfo = props.alertState?.cameras?.[cam.id]
  if (!alertInfo) return ''
  return alertInfo.level === 'robbery' ? 'lci-robbery' : 'lci-attention'
}

function getCameraDotClass(cam) {
  const alertInfo = props.alertState?.cameras?.[cam.id]
  if (alertInfo?.level === 'robbery') return 'dot-robbery'
  if (alertInfo?.level === 'attention') return 'dot-attention'
  return cam.is_online ? 'dot-online' : 'dot-offline'
}

function createMarkerEl(cam) {
  const alertInfo = props.alertState?.cameras?.[cam.id]
  const level = alertInfo?.level
  const isOnline = cam.is_online

  const el = document.createElement('div')
  el.className = 'map-marker'
  el.style.cssText = `
    width: 36px;
    height: 36px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    position: relative;
    transition: transform 0.2s ease;
  `

  // Color based on status
  let bgColor, borderColor, icon
  if (level === 'robbery') {
    bgColor = 'rgba(239,68,68,0.25)'
    borderColor = '#ef4444'
    icon = '🚨'
    el.style.animation = 'blink-map 0.8s ease-in-out infinite'
  } else if (level === 'attention') {
    bgColor = 'rgba(245,158,11,0.2)'
    borderColor = '#f59e0b'
    icon = '⚠️'
    el.style.animation = 'blink-map 1.5s ease-in-out infinite'
  } else if (isOnline) {
    bgColor = 'rgba(16,185,129,0.15)'
    borderColor = '#10b981'
    icon = '📡'
  } else {
    bgColor = 'rgba(100,100,100,0.15)'
    borderColor = '#6b7280'
    icon = '📷'
  }

  el.style.background = bgColor
  el.style.border = `2px solid ${borderColor}`
  el.style.boxShadow = level === 'robbery'
    ? '0 0 20px rgba(239,68,68,0.5)'
    : level === 'attention'
    ? '0 0 15px rgba(245,158,11,0.4)'
    : '0 2px 8px rgba(0,0,0,0.4)'

  el.innerHTML = `
    <span style="font-size: 18px">${icon}</span>
    <div style="
      position: absolute;
      bottom: -22px;
      left: 50%;
      transform: translateX(-50%);
      background: rgba(0,0,0,0.85);
      color: white;
      padding: 2px 7px;
      border-radius: 4px;
      font-size: 10px;
      white-space: nowrap;
      font-family: Inter, sans-serif;
      font-weight: 500;
    ">${cam.name}</div>
  `

  el.addEventListener('mouseenter', () => el.style.transform = 'scale(1.15)')
  el.addEventListener('mouseleave', () => el.style.transform = 'scale(1)')
  el.addEventListener('click', () => {
    selectedCamera.value = cam
  })

  return el
}

function updateMarkers() {
  if (!map) return

  cameras.value.forEach(cam => {
    const existingMarker = markers[cam.id]
    if (existingMarker) {
      // Remove old marker, redraw
      existingMarker.remove()
    }

    const el = createMarkerEl(cam)
    const { maplibregl } = window

    if (maplibregl) {
      const marker = new maplibregl.Marker({ element: el })
        .setLngLat([cam.lon, cam.lat])
        .addTo(map)
      markers[cam.id] = marker
    }
  })
}

function flyToCamera(cam) {
  selectedCamera.value = cam
  if (map) {
    map.flyTo({
      center: [cam.lon, cam.lat],
      zoom: 15,
      duration: 1000,
    })
  }
}

async function initMap() {
  try {
    const maplibregl = await import('maplibre-gl')
    window.maplibregl = maplibregl.default || maplibregl

    map = new window.maplibregl.Map({
      container: mapContainer.value,
      style: MAP_STYLE,
      center: [106.7009, 10.7769], // Ho Chi Minh City
      zoom: 12,
      attributionControl: false,
    })

    map.addControl(new window.maplibregl.NavigationControl(), 'top-right')

    map.on('load', () => {
      updateMarkers()
    })
  } catch (e) {
    console.error('Map init error:', e)
  }
}

// Watch for alert state changes to update markers
watch(
  () => props.alertState?.cameras,
  () => updateMarkers(),
  { deep: true }
)

let refreshInterval = null

onMounted(async () => {
  await initMap()
  await loadCameras()
  refreshInterval = setInterval(loadCameras, 15000)
})

onUnmounted(() => {
  clearInterval(refreshInterval)
  map?.remove()
  map = null
})
</script>

<style scoped>
.map-view {
  position: relative;
  height: 100%;
  margin: -24px;
  overflow: hidden;
}

.map-container {
  width: 100%;
  height: 100%;
}

/* Legend Panel */
.map-legend {
  position: absolute;
  top: 16px;
  left: 16px;
  width: 260px;
  background: rgba(11, 15, 26, 0.92);
  backdrop-filter: blur(10px);
  border: 1px solid var(--border-color);
  border-radius: 12px;
  overflow: hidden;
  z-index: 10;
  max-height: calc(100vh - 120px);
  overflow-y: auto;
}

.legend-title {
  padding: 12px 14px;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-muted);
  border-bottom: 1px solid var(--border-color);
}

.legend-items {
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 7px;
  border-bottom: 1px solid var(--border-color);
}
.legend-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--text-secondary);
}
.legend-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  flex-shrink: 0;
}
.legend-dot.blink { animation: pulse-badge 1.5s infinite; }
.legend-dot.blink-fast { animation: blink-map 0.8s infinite; }

.legend-cameras {
  display: flex;
  flex-direction: column;
}
.legend-camera-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 14px;
  cursor: pointer;
  transition: background var(--t-fast);
  border-bottom: 1px solid rgba(28, 38, 64, 0.3);
}
.legend-camera-item:hover { background: var(--bg-card-hover); }
.legend-camera-item.lci-robbery { background: rgba(239,68,68,0.07); }
.legend-camera-item.lci-attention { background: rgba(245,158,11,0.06); }

.lci-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.dot-online { background: var(--color-normal); animation: pulse-badge 2s infinite; }
.dot-offline { background: var(--text-muted); }
.dot-robbery { background: var(--color-robbery); animation: blink-map 0.8s infinite; }
.dot-attention { background: var(--color-attention); animation: blink-map 1.5s infinite; }

.lci-info { flex: 1; overflow: hidden; }
.lci-name { font-size: 12px; font-weight: 500; color: var(--text-primary); }
.lci-loc { font-size: 10px; color: var(--text-muted); margin-top: 1px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

/* Camera Popup Card */
.camera-popup-card {
  position: absolute;
  bottom: 24px;
  right: 16px;
  width: 280px;
  background: rgba(11, 15, 26, 0.95);
  backdrop-filter: blur(12px);
  border: 1px solid var(--border-color);
  border-radius: 12px;
  padding: 16px;
  z-index: 10;
  animation: fade-in 0.2s ease;
}

.cpc-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.cpc-title { font-size: 15px; font-weight: 600; }
.cpc-location { margin-bottom: 4px; }
.cpc-coords { margin-bottom: 10px; }
.cpc-status { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 10px; }
.cpc-actions {}

:deep(.badge-muted) {
  background: rgba(100,100,100,0.15);
  color: #888;
  border: 1px solid #333;
}

/* Global keyframes for markers */
:global(.map-marker) { transition: transform 0.2s ease; }

@keyframes blink-map {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.5; transform: scale(1.3); }
}
</style>
