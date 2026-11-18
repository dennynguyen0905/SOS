import React, { useState, useEffect, useRef, useCallback } from 'react'
import { useApp } from '../App.jsx'
import { api } from '../api.js'
import 'maplibre-gl/dist/maplibre-gl.css'

const MAP_STYLE = 'https://maptiles.ndamaps.vn/styles/day-v1/style.json?apikey=anonymous-apikey'

/* ─── Marker element factory ─────────────────────────────────────────────────
   Wrapper does NOT scale on hover — only the inner dot does.
   This prevents the "jump" caused by scaling an element that contains
   absolutely-positioned children.
   Anchor: 'top' + offset [0,-18] so dot center aligns with the lat/lon point.
────────────────────────────────────────────────────────────────────────────── */
function buildMarkerEl(cam, alertInfo) {
  const level = alertInfo?.level

  let bg, border, shadow, icon, anim
  if (level === 'robbery') {
    bg = 'rgba(239,68,68,0.25)'; border = '#ef4444'
    shadow = '0 0 20px rgba(239,68,68,0.5)'
    icon = '🚨'; anim = 'blink-map 0.8s ease-in-out infinite'
  } else if (level === 'attention') {
    bg = 'rgba(245,158,11,0.2)'; border = '#f59e0b'
    shadow = '0 0 15px rgba(245,158,11,0.4)'
    icon = '⚠️'; anim = 'blink-map 1.5s ease-in-out infinite'
  } else if (cam.is_online) {
    bg = 'rgba(16,185,129,0.15)'; border = '#10b981'
    shadow = '0 2px 8px rgba(0,0,0,0.4)'
    icon = cam.type === 'tiem_vang' ? '🏪' : '🏦'; anim = ''
  } else {
    bg = 'rgba(100,100,100,0.15)'; border = '#6b7280'
    shadow = '0 2px 8px rgba(0,0,0,0.3)'
    icon = cam.type === 'tiem_vang' ? '🏪' : '🏦'; anim = ''
  }

  // Wrapper: layout only, does NOT scale
  const wrapper = document.createElement('div')
  wrapper.style.cssText = [
    'position:relative',
    'display:flex',
    'flex-direction:column',
    'align-items:center',
    'cursor:pointer',
    'user-select:none',
  ].join(';')

  // Dot: the element that scales on hover
  const dot = document.createElement('div')
  dot.style.cssText = [
    'width:36px', 'height:36px',
    'border-radius:50%',
    'display:flex', 'align-items:center', 'justify-content:center',
    `background:${bg}`,
    `border:2px solid ${border}`,
    `box-shadow:${shadow}`,
    'transition:transform 0.18s ease, box-shadow 0.18s ease',
    anim ? `animation:${anim}` : '',
  ].join(';')
  dot.innerHTML = `<span style="font-size:18px;line-height:1">${icon}</span>`

  // Label: sits below dot, does NOT participate in the transform
  const label = document.createElement('div')
  label.style.cssText = [
    'margin-top:4px',
    'background:rgba(0,0,0,0.82)',
    'color:#fff',
    'padding:2px 7px',
    'border-radius:4px',
    'font-size:10px',
    'white-space:nowrap',
    'font-family:Inter,sans-serif',
    'font-weight:500',
    'pointer-events:none',
  ].join(';')
  label.textContent = cam.name

  // Only scale the dot on hover — wrapper stays fixed
  dot.addEventListener('mouseenter', () => {
    dot.style.transform = 'scale(1.18)'
    dot.style.boxShadow = shadow.replace('0.5)', '0.8)').replace('0.4)', '0.7)')
  })
  dot.addEventListener('mouseleave', () => {
    dot.style.transform = 'scale(1)'
    dot.style.boxShadow = shadow
  })

  wrapper.appendChild(dot)
  wrapper.appendChild(label)
  return { wrapper, dot }
}

export default function MapView() {
  const { alertState } = useApp()
  const mapContainerRef = useRef(null)
  const mapRef          = useRef(null)
  const markersRef      = useRef({})   // camId → { marker, level }
  const camerasRef      = useRef([])   // latest cameras list (for syncMarkers)
  const [cameras, setCameras] = useState([])
  const [selectedCamera, setSelectedCamera] = useState(null)
  const [mapReady, setMapReady] = useState(false)

  // ─── helpers ──────────────────────────────────────────────────────────────
  function getCameraAlertClass(cam) {
    const info = alertState?.cameras?.[cam.id]
    if (!info) return ''
    return info.level === 'robbery' ? 'lci-robbery' : 'lci-attention'
  }
  function getCameraDotClass(cam) {
    const info = alertState?.cameras?.[cam.id]
    if (info?.level === 'robbery') return 'dot-robbery'
    if (info?.level === 'attention') return 'dot-attention'
    return cam.is_online ? 'dot-online' : 'dot-offline'
  }

  // ─── marker sync ──────────────────────────────────────────────────────────
  // Stable ref so we can call it without stale closure issues
  const syncMarkers = useCallback(() => {
    if (!mapRef.current || !window._maplibregl) return
    const ml = window._maplibregl
    const cams = camerasRef.current
    const alerts = alertState?.cameras ?? {}

    cams.forEach(cam => {
      const alertInfo = alerts[cam.id]
      const existing  = markersRef.current[cam.id]
      const newLevel  = alertInfo?.level ?? null

      if (existing) {
        if (existing.level === newLevel) return  // unchanged — no DOM work
        // Alert level changed → rebuild marker element
        existing.marker.remove()
        delete markersRef.current[cam.id]
      }

      const { wrapper, dot } = buildMarkerEl(cam, alertInfo)
      dot.addEventListener('click',     () => setSelectedCamera(cam))
      wrapper.addEventListener('click', () => setSelectedCamera(cam))

      const marker = new ml.Marker({
        element: wrapper,
        anchor:  'top',
        offset:  [0, -18],
      })
        .setLngLat([cam.lon, cam.lat])
        .addTo(mapRef.current)

      markersRef.current[cam.id] = { marker, level: newLevel }
    })

    // Remove stale markers (camera deleted)
    Object.keys(markersRef.current).forEach(id => {
      if (!cams.find(c => c.id === id)) {
        markersRef.current[id].marker.remove()
        delete markersRef.current[id]
      }
    })
  }, [alertState])

  async function loadCameras() {
    try {
      const data = await api.getCameras()
      const list = data.cameras || []
      camerasRef.current = list   // always update ref first
      setCameras(list)
      return list
    } catch (e) {
      console.error('Load cameras error:', e)
      return []
    }
  }

  function flyToCamera(cam) {
    setSelectedCamera(cam)
    mapRef.current?.flyTo({ center: [cam.lon, cam.lat], zoom: 15, duration: 900 })
  }

  // ─── map init (once) ──────────────────────────────────────────────────────
  useEffect(() => {
    let destroyed = false

    async function init() {
      const ml = await import('maplibre-gl')
      if (destroyed) return
      window._maplibregl = ml.default || ml

      const map = new window._maplibregl.Map({
        container: mapContainerRef.current,
        style: MAP_STYLE,
        center: [106.7009, 10.7769],
        zoom: 12,
        attributionControl: false,
      })
      map.addControl(new window._maplibregl.NavigationControl(), 'top-right')
      mapRef.current = map

      map.on('load', () => {
        if (destroyed) return
        setMapReady(true)   // triggers the syncMarkers effect below
      })

      // Load cameras
      await loadCameras()
    }

    init()
    return () => {
      destroyed = true
      Object.values(markersRef.current).forEach(m => m.marker.remove())
      markersRef.current = {}
      mapRef.current?.remove()
      mapRef.current = null
      setMapReady(false)
    }
  }, [])

  // Sync markers whenever: map becomes ready, cameras change, or alertState changes
  useEffect(() => {
    if (mapReady) syncMarkers()
  }, [mapReady, cameras, syncMarkers])

  // ─── render ───────────────────────────────────────────────────────────────
  const selAlertInfo = selectedCamera ? alertState?.cameras?.[selectedCamera.id] : null

  return (
    <div className="map-view">
      <div ref={mapContainerRef} className="map-container" />

      {/* Legend panel */}
      <div className="map-legend">
        <div className="legend-title">Trạng thái Camera</div>
        <div className="legend-items">
          <div className="legend-item"><div className="legend-dot" style={{ background: '#10b981' }} /><span>Trực tuyến</span></div>
          <div className="legend-item"><div className="legend-dot" style={{ background: '#6b7280' }} /><span>Offline</span></div>
          <div className="legend-item"><div className="legend-dot blink" style={{ background: '#f59e0b' }} /><span>Cảnh báo</span></div>
          <div className="legend-item"><div className="legend-dot blink-fast" style={{ background: '#ef4444' }} /><span>Báo động cướp</span></div>
        </div>
        <div className="legend-cameras">
          {cameras.map(cam => (
            <div key={cam.id} className={`legend-camera-item ${getCameraAlertClass(cam)}`} onClick={() => flyToCamera(cam)}>
              <div className={`lci-dot ${getCameraDotClass(cam)}`} />
              <div className="lci-info">
                <div className="lci-name">{cam.type === 'tiem_vang' ? '🏪 ' : '🏦 '}{cam.name}</div>
                <div className="lci-loc">{cam.location}</div>
              </div>
              {cam.active_alerts > 0 && <span className="badge badge-robbery" style={{ fontSize: 10 }}>{cam.active_alerts}</span>}
            </div>
          ))}
        </div>
      </div>

      {/* Camera info popup — static info only, no live stream */}
      {selectedCamera && (
        <div className="camera-popup-card">
          <div className="cpc-header">
            <div className="cpc-title">{selectedCamera.name}</div>
            <button className="btn btn-icon btn-ghost btn-xs" onClick={() => setSelectedCamera(null)}>✕</button>
          </div>
          <div className="cpc-location text-sm text-muted">📍 {selectedCamera.location}</div>
          <div className="cpc-coords mono text-xs text-muted">
            {selectedCamera.lat?.toFixed(6)}, {selectedCamera.lon?.toFixed(6)}
          </div>

          <div className="cpc-status" style={{ marginTop: 8 }}>
            <span
              className={`badge ${selectedCamera.is_online ? 'badge-normal' : ''}`}
              style={!selectedCamera.is_online ? { background: 'rgba(100,100,100,0.15)', color: '#888', border: '1px solid #333' } : {}}
            >
              {selectedCamera.is_online ? '● Online' : '○ Offline'}
            </span>
            {selAlertInfo?.level === 'robbery' && (
              <span className="badge badge-robbery">🚨 Báo động cướp</span>
            )}
            {selAlertInfo?.level === 'attention' && (
              <span className="badge badge-attention">⚠️ Cảnh báo chú ý</span>
            )}
          </div>

          {/* Alert note — live view only available in RobberyModal */}
          {selAlertInfo && (
            <div className="cpc-alert-note">
              📺 Live stream sẽ hiển thị tự động trong cửa sổ cảnh báo khi có sự kiện.
            </div>
          )}
        </div>
      )}
    </div>
  )
}
