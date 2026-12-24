/**
 * Trang 'Bản đồ': vị trí các camera trên bản đồ, màu theo trạng thái (có cảnh báo / offline /
 * bình thường), đổi màu ngay khi có cảnh báo mới hoặc camera đổi trạng thái (WebSocket).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { api, openAlertsSocket } from '../api'
import { FilterChip } from '../components/Common'
import { hasValidCoords } from '../components/StoreMap'

// Màu theo trạng thái camera: đỏ = có cảnh báo mở (ưu tiên cao nhất),
// xám = ngoại tuyến, xanh = bình thường.
const STATUS = {
  alarm: { color: '#DC2626', label: 'Có cảnh báo' },
  offline: { color: '#94A3B8', label: 'Ngoại tuyến' },
  ok: { color: '#16A34A', label: 'Bình thường' },
}
const STATUS_ORDER = { alarm: 0, offline: 1, ok: 2 }

const MAP_STYLE = {
  version: 8,
  sources: {
    osm: {
      type: 'raster',
      tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
      tileSize: 256,
      maxzoom: 19,
      attribution: '© OpenStreetMap contributors',
    },
  },
  layers: [{ id: 'osm', type: 'raster', source: 'osm' }],
}

const DEFAULT_CENTER = [106.7, 10.78] // TP.HCM; chỉ dùng khi chưa có điểm nào
const REFETCH_DEBOUNCE_MS = 600
const WS_EVENTS = new Set(['new_alert', 'alert_updated', 'alert_acknowledged', 'camera_status'])

// Trạng thái hiển thị của camera: alarm (có cảnh báo mở), offline hoặc ok.
function cameraStatus(c) {
  if ((c.open_alerts ?? c.active_alerts ?? 0) > 0) return 'alarm'
  if (!c.is_online) return 'offline'
  return 'ok'
}
const openCount = (c) => c.open_alerts ?? c.active_alerts ?? 0

// Popup dựng bằng DOM + textContent (tên camera/cửa hàng là dữ liệu người dùng nhập).
function buildPopup(c, navigate) {
  const box = document.createElement('div')
  box.style.cssText = "font:500 13px 'Inter', system-ui, sans-serif;display:flex;flex-direction:column;gap:4px;color:#0F172A;min-width:180px"
  const name = document.createElement('strong')
  name.style.fontSize = '14px'
  name.textContent = c.name || c.id
  const store = document.createElement('span')
  store.style.color = '#556277'
  store.textContent = `Cửa hàng: ${c.store_name || '—'}`
  const alerts = document.createElement('span')
  alerts.style.cssText = `font-weight:${openCount(c) > 0 ? 700 : 500};color:${openCount(c) > 0 ? '#B91C1C' : '#0F172A'}`
  alerts.textContent = `Cảnh báo đang mở: ${openCount(c)}`
  const online = document.createElement('span')
  online.style.cssText = 'display:inline-flex;align-items:center;gap:6px'
  const dot = document.createElement('span')
  dot.style.cssText = `width:8px;height:8px;border-radius:999px;background:${c.is_online ? STATUS.ok.color : STATUS.offline.color}`
  const onlineText = document.createElement('span')
  onlineText.textContent = c.is_online ? 'Trực tuyến' : 'Ngoại tuyến'
  online.append(dot, onlineText)
  const btn = document.createElement('button')
  btn.type = 'button'
  btn.textContent = 'Xem camera'
  btn.style.cssText = 'margin-top:4px;align-self:flex-start;border:0;border-radius:8px;background:#2563EB;color:#fff;font:600 13px inherit;cursor:pointer;padding:8px 14px;min-height:36px'
  btn.addEventListener('click', () => navigate(`/cameras/${c.id}`))
  box.append(name, store, alerts, online, btn)
  return box
}

// Marker: vùng bấm 44px, chấm tròn viền trắng ở giữa; đỏ có pulse + số cảnh báo.
function buildMarkerEl(c, status) {
  const el = document.createElement('div')
  const color = STATUS[status].color
  el.style.cssText = 'width:44px;height:44px;display:flex;align-items:center;justify-content:center;cursor:pointer'
  el.setAttribute('role', 'button')
  el.setAttribute('aria-label', `${c.name || c.id} — ${STATUS[status].label}`)
  if (status === 'alarm') {
    const pulse = document.createElement('span')
    pulse.className = 'map-pulse'
    pulse.style.background = color
    el.append(pulse)
  }
  const dot = document.createElement('span')
  const size = status === 'alarm' ? 32 : 24
  dot.style.cssText = `position:relative;width:${size}px;height:${size}px;border-radius:999px;background:${color};
    border:3px solid #FFFFFF;box-shadow:0 1px 4px rgba(15,23,42,0.45);box-sizing:border-box;
    display:flex;align-items:center;justify-content:center;color:#fff;font:700 12px 'Inter',system-ui,sans-serif`
  if (status === 'alarm') dot.textContent = String(openCount(c))
  el.append(dot)
  return el
}

// Chấm màu trong chú thích.
function Dot({ color, size = 10 }) {
  return <span style={{ width: size, height: size, borderRadius: 999, background: color, flex: '0 0 auto', display: 'inline-block' }} />
}

// Tải camera, vẽ bản đồ và nghe sự kiện thời gian thực.
export default function MapPage() {
  const navigate = useNavigate()
  const navigateRef = useRef(navigate)
  navigateRef.current = navigate

  const [cameras, setCameras] = useState(null)
  const [error, setError] = useState(null)
  const [filter, setFilter] = useState('all') // all | alarm | offline
  const [storeId, setStoreId] = useState('')

  const containerRef = useRef(null)
  const [map, setMap] = useState(null)
  const markersRef = useRef(new Map()) // id -> { marker, sig }
  const fitSigRef = useRef(null)

  // ── Tải dữ liệu ───────────────────────────────────────────────────────────
  const load = useCallback(() => {
    api.cameras({ limit: 200 })
      .then((res) => { setCameras(res.cameras || []); setError(null) })
      // Lỗi khi làm mới nền: giữ dữ liệu cũ, chỉ báo lỗi nếu chưa có gì để hiện.
      .catch((e) => setError(e.message))
  }, [])

  useEffect(() => { load() }, [load])

  // Realtime nhẹ: sự kiện liên quan → tải lại (debounce), không polling.
  useEffect(() => {
    let timer = null
    const ws = openAlertsSocket((msg) => {
      if (!msg || !WS_EVENTS.has(msg.type)) return
      clearTimeout(timer)
      timer = setTimeout(load, REFETCH_DEBOUNCE_MS)
    })
    return () => { clearTimeout(timer); ws.close() }
  }, [load])

  // ── Dữ liệu dẫn xuất ──────────────────────────────────────────────────────
  const enriched = useMemo(
    () => (cameras || []).map((c) => ({ ...c, _status: cameraStatus(c), _geo: hasValidCoords(c) })),
    [cameras],
  )

  const stores = useMemo(() => {
    const m = new Map()
    enriched.forEach((c) => { if (c.store_id) m.set(c.store_id, c.store_name || c.store_id) })
    return [...m.entries()].sort((a, b) => a[1].localeCompare(b[1], 'vi'))
  }, [enriched])

  // Đếm theo phạm vi cửa hàng đang chọn (chip không bị ảnh hưởng bởi chính nó).
  const scoped = useMemo(
    () => (storeId ? enriched.filter((c) => c.store_id === storeId) : enriched),
    [enriched, storeId],
  )
  const counts = useMemo(() => ({
    total: scoped.length,
    alarm: scoped.filter((c) => c._status === 'alarm').length,
    offline: scoped.filter((c) => !c.is_online).length,
    ok: scoped.filter((c) => c._status === 'ok').length,
  }), [scoped])

  const visible = useMemo(() => {
    const list = scoped.filter((c) => (
      filter === 'alarm' ? c._status === 'alarm' : filter === 'offline' ? !c.is_online : true
    ))
    return list.sort((a, b) => STATUS_ORDER[a._status] - STATUS_ORDER[b._status] || (a.name || '').localeCompare(b.name || '', 'vi'))
  }, [scoped, filter])

  const located = useMemo(() => visible.filter((c) => c._geo), [visible])
  const unlocated = useMemo(() => visible.filter((c) => !c._geo), [visible])

  // ── Khởi tạo bản đồ (một lần) ─────────────────────────────────────────────
  useEffect(() => {
    if (!containerRef.current) return undefined
    const m = new maplibregl.Map({
      container: containerRef.current,
      style: MAP_STYLE,
      center: DEFAULT_CENTER,
      zoom: 5,
      attributionControl: false,
    })
    m.addControl(new maplibregl.AttributionControl({ compact: true }), 'bottom-right')
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right')
    setMap(m)
    const markers = markersRef.current
    return () => {
      markers.forEach(({ marker }) => marker.remove())
      markers.clear()
      fitSigRef.current = null
      m.remove()
      setMap(null)
    }
  }, [])

  // ── Đồng bộ marker với danh sách đang hiển thị ────────────────────────────
  useEffect(() => {
    if (!map) return
    const markers = markersRef.current
    const wanted = new Set(located.map((c) => c.id))

    markers.forEach((entry, id) => {
      if (!wanted.has(id)) { entry.marker.getPopup()?.remove(); entry.marker.remove(); markers.delete(id) }
    })

    located.forEach((c) => {
      const sig = [c._status, openCount(c), c.is_online, c.name, c.store_name, c.lat, c.lon].join('|')
      const cur = markers.get(c.id)
      if (cur && cur.sig === sig) return // không đổi: giữ nguyên (popup đang mở không bị đóng)
      if (cur) { cur.marker.getPopup()?.remove(); cur.marker.remove() }
      const marker = new maplibregl.Marker({ element: buildMarkerEl(c, c._status) })
        .setLngLat([c.lon, c.lat])
        .setPopup(new maplibregl.Popup({ offset: 22, closeButton: false })
          .setDOMContent(buildPopup(c, (to) => navigateRef.current(to))))
        .addTo(map)
      markers.set(c.id, { marker, sig })
    })

    // Chỉ ôm khung lại khi bộ lọc đổi hoặc lần đầu có dữ liệu — không giật bản
    // đồ mỗi khi realtime làm mới.
    const fitSig = `${filter}|${storeId}`
    if (located.length > 0 && fitSigRef.current !== fitSig) {
      fitSigRef.current = fitSig
      const bounds = new maplibregl.LngLatBounds()
      located.forEach((c) => bounds.extend([c.lon, c.lat]))
      map.fitBounds(bounds, { padding: 70, maxZoom: 15, duration: 0 })
    }
  }, [map, located, filter, storeId])

  const focusCamera = (c) => {
    const entry = markersRef.current.get(c.id)
    if (!map || !entry) return
    map.flyTo({ center: [c.lon, c.lat], zoom: Math.max(map.getZoom(), 15), duration: 800 })
    const popup = entry.marker.getPopup()
    if (popup && !popup.isOpen()) entry.marker.togglePopup()
  }

  // ── Giao diện ─────────────────────────────────────────────────────────────
  const loading = cameras === null && !error
  const fatal = cameras === null && error
  const empty = cameras !== null && cameras.length === 0

  return (
    <>
      <header style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 16 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <h1 style={{ margin: 0, fontSize: 28, fontWeight: 700, letterSpacing: '-0.01em' }}>Bản đồ</h1>
          <span style={{ fontSize: 14, color: 'var(--text-secondary)' }}>
            {cameras === null
              ? 'Vị trí camera và trạng thái cảnh báo'
              : `${counts.total} camera · ${counts.alarm} có cảnh báo · ${counts.offline} ngoại tuyến${enriched.some((c) => !c._geo) ? ` · ${enriched.filter((c) => !c._geo).length} chưa có toạ độ` : ''}`}
          </span>
        </div>
        {error && cameras !== null && (
          <span role="alert" style={{ fontSize: 13, color: 'var(--danger-text)' }}>Không làm mới được dữ liệu: {error}</span>
        )}
      </header>

      <section aria-label="Bộ lọc bản đồ" className="card" style={{ padding: '14px 20px', display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center' }}>
        <FilterChip active={filter === 'all'} onClick={() => setFilter('all')} count={counts.total}>Tất cả</FilterChip>
        <FilterChip active={filter === 'alarm'} onClick={() => setFilter('alarm')} count={counts.alarm}>Có cảnh báo</FilterChip>
        <FilterChip active={filter === 'offline'} onClick={() => setFilter('offline')} count={counts.offline}>Ngoại tuyến</FilterChip>
        <label className="sr-only" htmlFor="map-store">Cửa hàng</label>
        <select id="map-store" className="field" value={storeId} onChange={(e) => setStoreId(e.target.value)} style={{ marginLeft: 'auto', minWidth: 200 }}>
          <option value="">Tất cả cửa hàng</option>
          {stores.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </section>

      <div style={{ display: 'flex', gap: 20, alignItems: 'stretch', height: 'calc(100vh - 290px)', minHeight: 480 }}>
        <section aria-label="Bản đồ camera" className="card" style={{ position: 'relative', flex: '1 1 auto', minWidth: 0, overflow: 'hidden', background: '#E6EDF6' }}>
          <div ref={containerRef} style={{ position: 'absolute', inset: 0 }} />

          {(loading || fatal || empty || (cameras !== null && located.length === 0)) && (
            <div style={{
              position: 'absolute', inset: 0, zIndex: 2, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center',
              gap: 8, padding: 24, textAlign: 'center', background: 'rgba(248,250,252,0.92)', color: 'var(--text-secondary)', fontSize: 14,
            }}>
              {loading && <span>Đang tải…</span>}
              {fatal && (
                <>
                  <span style={{ color: 'var(--danger-text)', fontWeight: 600 }}>Lỗi tải dữ liệu: {error}</span>
                  <button type="button" className="btn" onClick={load} style={{ minHeight: 44, padding: '0 18px', border: '1px solid var(--border-field)', background: 'var(--bg-card)' }}>Thử lại</button>
                </>
              )}
              {empty && !fatal && (
                <>
                  <span style={{ fontSize: 15, fontWeight: 600, color: 'var(--text-primary)' }}>Chưa có camera nào</span>
                  <span>Thêm camera để hiển thị trên bản đồ.</span>
                </>
              )}
              {!loading && !fatal && !empty && located.length === 0 && (
                <>
                  <span style={{ fontSize: 15, fontWeight: 600, color: 'var(--text-primary)' }}>
                    {visible.length === 0 ? 'Không có camera phù hợp bộ lọc' : 'Chưa có camera nào có toạ độ'}
                  </span>
                  <span>{visible.length === 0 ? 'Thử đổi bộ lọc hoặc chọn cửa hàng khác.' : 'Cập nhật lat/lon cho camera để hiện trên bản đồ.'}</span>
                </>
              )}
            </div>
          )}

          <div style={{
            position: 'absolute', left: 12, bottom: 12, zIndex: 1, display: 'flex', flexWrap: 'wrap', gap: '6px 14px',
            background: 'rgba(255,255,255,0.94)', borderRadius: 10, padding: '8px 12px', fontSize: 13, color: '#334155',
            boxShadow: '0 1px 4px rgba(15,23,42,0.2)',
          }}>
            {Object.entries(STATUS).map(([k, v]) => (
              <span key={k} style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}><Dot color={v.color} />{v.label}</span>
            ))}
          </div>
        </section>

        <aside aria-label="Danh sách camera" className="card" style={{ flex: '0 0 340px', display: 'flex', flexDirection: 'column', minHeight: 0, overflow: 'hidden' }}>
          <div style={{ padding: '14px 18px', borderBottom: '1px solid #EEF2F7', fontSize: 15, fontWeight: 700 }}>
            Camera <span style={{ fontWeight: 400, color: 'var(--text-secondary)' }}>({visible.length})</span>
          </div>
          <div style={{ overflowY: 'auto', flex: 1 }}>
            {located.map((c) => (
              <button
                key={c.id} type="button" onClick={() => focusCamera(c)}
                className="row-link"
                style={{
                  width: '100%', minHeight: 56, display: 'flex', alignItems: 'center', gap: 12, textAlign: 'left',
                  padding: '10px 18px', border: 0, borderTop: '1px solid #EEF2F7', background: 'transparent', cursor: 'pointer', color: 'inherit',
                }}
              >
                <Dot color={STATUS[c._status].color} size={12} />
                <span style={{ display: 'flex', flexDirection: 'column', minWidth: 0, flex: 1 }}>
                  <span style={{ fontSize: 14, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{c.name || c.id}</span>
                  <span style={{ fontSize: 12, color: 'var(--text-secondary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {c.store_name || '—'} · {STATUS[c._status].label}
                  </span>
                </span>
                {openCount(c) > 0 && (
                  <span style={{ fontSize: 12, fontWeight: 700, color: '#fff', background: STATUS.alarm.color, borderRadius: 999, padding: '2px 8px' }}>{openCount(c)}</span>
                )}
              </button>
            ))}

            {unlocated.length > 0 && (
              <div style={{ borderTop: '1px solid #EEF2F7', background: '#F8FAFC' }}>
                <div style={{ padding: '12px 18px 6px', fontSize: 12, fontWeight: 600, letterSpacing: '0.04em', textTransform: 'uppercase', color: 'var(--text-secondary)' }}>
                  Chưa có toạ độ ({unlocated.length})
                </div>
                {unlocated.map((c) => (
                  <Link key={c.id} to={`/cameras/${c.id}`} className="row-link" style={{ display: 'flex', alignItems: 'center', gap: 12, minHeight: 48, padding: '8px 18px' }}>
                    <Dot color={STATUS[c._status].color} size={12} />
                    <span style={{ display: 'flex', flexDirection: 'column', minWidth: 0, flex: 1 }}>
                      <span style={{ fontSize: 14, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{c.name || c.id}</span>
                      <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{c.store_name || '—'}</span>
                    </span>
                    {openCount(c) > 0 && (
                      <span style={{ fontSize: 12, fontWeight: 700, color: '#fff', background: STATUS.alarm.color, borderRadius: 999, padding: '2px 8px' }}>{openCount(c)}</span>
                    )}
                  </Link>
                ))}
              </div>
            )}

            {visible.length === 0 && cameras !== null && (
              <div style={{ padding: '32px 18px', textAlign: 'center', fontSize: 14, color: 'var(--text-secondary)' }}>
                {empty ? 'Chưa có camera.' : 'Không có camera phù hợp.'}
              </div>
            )}
          </div>
        </aside>
      </div>
    </>
  )
}
