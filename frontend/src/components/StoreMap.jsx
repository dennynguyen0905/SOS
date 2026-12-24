/**
 * Bản đồ cửa hàng (MapLibre GL): mỗi cửa hàng là một điểm màu theo trạng thái
 * (báo động / lỗi camera / bình thường), bấm để xem thông tin.
 */
import { useEffect, useRef } from 'react'
import maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { useNavigate } from 'react-router-dom'

// Đỏ = có báo động, cam = camera lỗi, xanh lá = bình thường.
const STATUS_COLOR = { alarm: '#cadc26', fault: '#F97316', ok: '#3516a3' }

// Bản đồ thật (MapLibre) với nền OpenStreetMap (raster) — không cần API key.
// Không dùng style demo của MapLibre: nó chỉ có dữ liệu cấp quốc gia nên zoom
// vào thành phố vẫn chỉ thấy biên giới nước. Tile OSM dùng miễn phí cho tải nhẹ
// (xem tile usage policy); nếu lưu lượng lớn hãy đổi sang nhà cung cấp tile riêng.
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

// Giới hạn zoom: 1 cửa hàng nhìn rõ con đường (tối đa 16), không kéo ra quá xa
// (tối thiểu 12); bản đồ tổng nhiều cửa hàng thì fitBounds, tối đa 13.
const ZOOM_SINGLE = { min: 12, max: 16 }
const ZOOM_OVERVIEW_MAX = 13

// Toạ độ hợp lệ: số hữu hạn, trong biên, và không phải (0,0) (giá trị "chưa có").
export function hasValidCoords(s) {
  return !!s
    && Number.isFinite(s.lat) && Number.isFinite(s.lon)
    && Math.abs(s.lat) <= 90 && Math.abs(s.lon) <= 180
    && !(s.lat === 0 && s.lon === 0)
}

// `single`: chế độ một cửa hàng (trang chi tiết) — phóng to vào điểm, bấm marker
// chỉ mở popup. Chế độ danh sách (Tổng quan): popup có thêm nút "Xem chi tiết".
const STATUS_LABEL = { alarm: 'Có báo động', fault: 'Camera lỗi', ok: 'Bình thường' }

// Popup dựng bằng DOM + textContent (tên cửa hàng là dữ liệu người dùng nhập,
// không nhét vào innerHTML).
function buildPopup(s, navigate) {
  const box = document.createElement('div')
  box.style.cssText = "font:500 13px 'Inter', system-ui, sans-serif;display:flex;flex-direction:column;gap:4px;color:#0F172A"
  const name = document.createElement('strong')
  name.textContent = s.name || s.id
  const alerts = document.createElement('span')
  alerts.textContent = `${s.open_alerts || 0} cảnh báo đang mở · ${STATUS_LABEL[s.status] || STATUS_LABEL.ok}`
  box.append(name, alerts)
  if (navigate) {
    const btn = document.createElement('button')
    btn.type = 'button'
    btn.textContent = 'Xem chi tiết'
    btn.style.cssText = 'align-self:flex-start;border:0;background:transparent;color:#2563EB;font-weight:600;cursor:pointer;padding:0'
    btn.addEventListener('click', () => navigate(`/stores/${s.id}`))
    box.append(btn)
  }
  return box
}

// Khởi tạo bản đồ, đặt điểm cho các cửa hàng và tự căn khung nhìn.
export default function StoreMap({ stores = [], single = false, minHeight = 260 }) {
  const containerRef = useRef(null)
  const mapRef = useRef(null)
  const navigate = useNavigate()

  const geoStores = stores.filter(hasValidCoords)

  useEffect(() => {
    if (!containerRef.current || geoStores.length === 0) return

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: MAP_STYLE,
      center: [geoStores[0].lon, geoStores[0].lat],
      zoom: single ? ZOOM_SINGLE.max : ZOOM_OVERVIEW_MAX,
      minZoom: single ? ZOOM_SINGLE.min : undefined,
      attributionControl: false,
    })
    map.addControl(new maplibregl.AttributionControl({ compact: true }), 'bottom-right')
    mapRef.current = map

    // Ôm trọn mọi điểm; 1 điểm thì bounds suy biến và zoom dừng ở maxZoom.
    const bounds = new maplibregl.LngLatBounds()
    geoStores.forEach((s) => bounds.extend([s.lon, s.lat]))
    map.fitBounds(bounds, {
      padding: single ? 70 : 50,
      maxZoom: single ? ZOOM_SINGLE.max : ZOOM_OVERVIEW_MAX,
      duration: 0,
    })

    const markers = geoStores.map((s) => {
      // Vùng bấm 44px (đủ cho cảm ứng); chấm tròn viền trắng nằm giữa. Phần tử
      // gốc do MapLibre dùng transform để định vị nên hiệu ứng pulse đặt ở con.
      const el = document.createElement('div')
      const color = STATUS_COLOR[s.status] || STATUS_COLOR.ok
      const alarm = s.status === 'alarm'
      el.style.cssText = 'width:44px;height:44px;display:flex;align-items:center;justify-content:center;cursor:pointer'
      if (alarm) {
        const pulse = document.createElement('span')
        pulse.className = 'map-pulse'
        pulse.style.background = color
        el.append(pulse)
      }
      const dot = document.createElement('span')
      const size = alarm ? 32 : 26
      dot.style.cssText = `position:relative;width:${size}px;height:${size}px;border-radius:999px;background:${color};
        border:3px solid #FFFFFF;box-shadow:0 1px 4px rgba(15,23,42,0.45);box-sizing:border-box;
        display:flex;align-items:center;justify-content:center;color:#fff;font:700 12px 'Inter',system-ui,sans-serif`
      if (s.open_alerts > 0) dot.textContent = String(s.open_alerts)
      el.append(dot)
      return new maplibregl.Marker({ element: el })
        .setLngLat([s.lon, s.lat])
        .setPopup(new maplibregl.Popup({ offset: 20, closeButton: false }).setDOMContent(buildPopup(s, single ? null : navigate)))
        .addTo(map)
    })

    return () => {
      markers.forEach((m) => m.remove())
      map.remove()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [single, JSON.stringify(geoStores.map((s) => [s.id, s.name, s.lat, s.lon, s.status, s.open_alerts]))])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14, height: '100%' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Bản đồ cửa hàng</h2>
      </div>
      <div style={{ position: 'relative', flex: 1, minHeight, borderRadius: 14, overflow: 'hidden', background: '#E6EDF6' }}>
        {geoStores.length === 0 ? (
          <div style={{
            position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center',
            flexDirection: 'column', gap: 6, color: 'var(--text-secondary)', fontSize: 13, textAlign: 'center', padding: 16,
          }}>
            <span>{single ? 'Chưa có toạ độ.' : 'Chưa có toạ độ cho cửa hàng nào.'}</span>
            <span>{single ? 'Cửa hàng và camera chưa có lat/lon hợp lệ.' : 'Thêm lat/lon ở trang Cửa hàng để hiện trên bản đồ.'}</span>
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
