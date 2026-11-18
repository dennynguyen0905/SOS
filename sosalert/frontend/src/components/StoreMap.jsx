import { useEffect, useRef } from 'react'
import maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { useNavigate } from 'react-router-dom'

const STATUS_COLOR = { alarm: '#DC2626', fault: '#D97706', ok: '#16A34A' }

// Bản đồ thật (MapLibre) thay cho hình SVG minh hoạ tĩnh trong file thiết kế
// (README §3). Dùng style demo công khai của MapLibre — không cần API key,
// đủ cho việc vẽ điểm; đổi sang style có bản quyền khi hệ thống đi vào thật.
const STYLE_URL = 'https://demotiles.maplibre.org/style.json'

export default function StoreMap({ stores = [] }) {
  const containerRef = useRef(null)
  const mapRef = useRef(null)
  const navigate = useNavigate()

  const geoStores = stores.filter((s) => typeof s.lat === 'number' && typeof s.lon === 'number')

  useEffect(() => {
    if (!containerRef.current || geoStores.length === 0) return

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: STYLE_URL,
      center: [geoStores[0].lon, geoStores[0].lat],
      zoom: 11,
      attributionControl: false,
    })
    mapRef.current = map

    const markers = geoStores.map((s) => {
      const el = document.createElement('div')
      const color = STATUS_COLOR[s.status] || STATUS_COLOR.ok
      const size = s.status === 'alarm' ? 34 : 22
      el.style.cssText = `width:${size}px;height:${size}px;border-radius:999px;background:${color};
        border:3px solid #FFFFFF;box-shadow:0 0 0 ${s.status === 'alarm' ? 6 : 0}px rgba(220,38,38,0.2);
        display:flex;align-items:center;justify-content:center;color:#fff;font-weight:700;font-size:13px;cursor:pointer`
      if (s.open_alerts > 0) el.textContent = String(s.open_alerts)
      el.addEventListener('click', () => navigate(`/stores/${s.id}`))
      return new maplibregl.Marker({ element: el }).setLngLat([s.lon, s.lat]).addTo(map)
    })

    return () => {
      markers.forEach((m) => m.remove())
      map.remove()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(geoStores.map((s) => [s.id, s.lat, s.lon, s.status, s.open_alerts]))])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14, height: '100%' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Bản đồ cửa hàng</h2>
      </div>
      <div style={{ position: 'relative', flex: 1, minHeight: 260, borderRadius: 14, overflow: 'hidden', background: '#E6EDF6' }}>
        {geoStores.length === 0 ? (
          <div style={{
            position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center',
            flexDirection: 'column', gap: 6, color: 'var(--text-secondary)', fontSize: 13, textAlign: 'center', padding: 16,
          }}>
            <span>Chưa có toạ độ cho cửa hàng nào.</span>
            <span>Thêm lat/lon ở trang Cửa hàng để hiện trên bản đồ.</span>
          </div>
        ) : (
          <div ref={containerRef} style={{ position: 'absolute', inset: 0 }} />
        )}
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 16px', fontSize: 13, color: '#334155' }}>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <span style={{ width: 10, height: 10, borderRadius: 999, background: STATUS_COLOR.alarm }} />Có báo động
        </span>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <span style={{ width: 10, height: 10, borderRadius: 999, background: STATUS_COLOR.fault }} />Camera lỗi
        </span>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <span style={{ width: 10, height: 10, borderRadius: 999, background: STATUS_COLOR.ok }} />Bình thường
        </span>
      </div>
    </div>
  )
}
