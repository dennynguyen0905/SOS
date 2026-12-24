/**
 * Trang 'Tổng quan': các chỉ số chính (camera online, cảnh báo hôm nay, đang mở), biểu đồ
 * cảnh báo theo ngày và theo mức, lọc theo khu vực và khoảng thời gian; tự tải lại khi có cảnh báo mới.
 */
import { useEffect, useState, useCallback } from 'react'
import { api, openAlertsSocket } from '../api'
import { KpiCard, AlertBanner } from '../components/Common'
import CameraTile from '../components/CameraTile'
import AlertRow from '../components/AlertRow'
import StoreMap from '../components/StoreMap'
import { LineChart, DonutChart } from '../components/Charts'
import { Link } from 'react-router-dom'

const RANGE_OPTIONS = [
  { value: 'today', label: 'Hôm nay' },
  { value: '7d', label: '7 ngày qua' },
  { value: '30d', label: '30 ngày qua' },
]

// Tải số liệu /dashboard/overview và nghe WebSocket để làm mới.
export default function Overview() {
  const [data, setData] = useState(null)
  const [areas, setAreas] = useState([])
  const [area, setArea] = useState('')
  const [range, setRange] = useState('today')
  const [error, setError] = useState(null)

  const load = useCallback(() => {
    api.overview({ area: area || undefined, range })
      .then(setData)
      .catch((e) => setError(e.message))
  }, [area, range])

  useEffect(() => { load() }, [load])
  useEffect(() => {
    api.stores({ limit: 1 }).then((res) => setAreas(res.areas || [])).catch(() => {})
  }, [])
  useEffect(() => {
    const ws = openAlertsSocket(() => load())
    return () => ws.close()
  }, [load])

  if (error) return <ErrorBox message={error} />
  if (!data) return <LoadingBox />

  return (
    <>
      <header style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 16 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <h1 style={{ margin: 0, fontSize: 28, fontWeight: 700, letterSpacing: '-0.01em' }}>Tổng quan</h1>
          <span style={{ fontSize: 14, color: 'var(--text-secondary)' }}>
            {new Date().toLocaleDateString('vi-VN', { weekday: 'long', day: '2-digit', month: '2-digit', year: 'numeric' })} · Cập nhật theo thời gian thực
          </span>
        </div>
        <span style={{
          display: 'inline-flex', alignItems: 'center', gap: 8, background: '#FFFFFF', border: '1px solid var(--border-field)',
          borderRadius: 999, padding: '10px 16px', fontSize: 14, fontWeight: 600, color: 'var(--ok-text-dark)',
        }}>
          <span style={{ width: 8, height: 8, borderRadius: 999, background: 'var(--ok-dot)' }} />Trực tuyến
        </span>
      </header>

      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 12 }}>
        <label className="sr-only" htmlFor="f-area">Khu vực</label>
        <select id="f-area" className="field" value={area} onChange={(e) => setArea(e.target.value)}>
          <option value="">Tất cả khu vực</option>
          {areas.map((a) => <option key={a.area} value={a.area}>{a.area}</option>)}
        </select>
        <label className="sr-only" htmlFor="f-range">Khoảng thời gian</label>
        <select id="f-range" className="field" value={range} onChange={(e) => setRange(e.target.value)}>
          {RANGE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      </div>

      <AlertBanner openCount={data.banner.open_count} latest={data.banner.latest} />

      <section aria-label="Số liệu nhanh" style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0,1fr))', gap: 16 }}>
        <KpiCard
          icon={<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6l8-3zM12 8v5M12 16v.01" /></svg>}
          iconBg="var(--danger-bg)" iconColor="var(--danger-button)"
          label="Báo động cướp" value={data.kpi.open_robbery} note="chưa xử lý"
        />
        <KpiCard
          icon={<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M10.3 3.9L1.8 18a2 2 0 001.7 3h17a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0zM12 9v4M12 17v.01" /></svg>}
          iconBg="var(--warn-bg)" iconColor="var(--warn-text-dark)"
          label="Cảnh báo chú ý" value={data.kpi.open_attention} note="chưa xử lý"
        />
        <KpiCard
          icon={<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M2 8a3 3 0 013-3h8a3 3 0 013 3v8a3 3 0 01-3 3H5a3 3 0 01-3-3V8zM16 10l6-3v10l-6-3" /></svg>}
          iconBg="var(--ok-bg)" iconColor="var(--ok-text-dark)"
          label="Camera trực tuyến" value={data.kpi.cameras_online} note={`/ ${data.kpi.cameras_total} tổng`}
        />
        <KpiCard
          icon={<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 21h18M5 21V8l7-4 7 4v13M9 21v-6h6v6" /></svg>}
          iconBg="var(--action-bg)" iconColor="var(--action-dark)"
          label="Cửa hàng" value={data.kpi.stores_total} note={`${areas.length} khu vực`}
        />
      </section>

      <section style={{ display: 'flex', flexWrap: 'wrap', gap: 20, alignItems: 'stretch' }}>
        <div className="card" style={{ flex: '1.2 1 360px', minWidth: 0, padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Camera trực tiếp</h2>
            <Link to="/stores" style={{ fontSize: 14, fontWeight: 600, color: 'var(--action-dark)', padding: '8px 4px' }}>Xem cửa hàng</Link>
          </div>
          <div style={{ flex: 1, display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0,1fr))', gridAutoRows: 'minmax(150px,1fr)', gap: 12 }}>
            {data.live_cameras.length === 0 && <EmptyNote text="Chưa có camera." />}
            {data.live_cameras.map((c) => <CameraTile key={c.id} camera={c} aspect="auto" />)}
          </div>
        </div>

        <div className="card" style={{ flex: '1.1 1 340px', minWidth: 0, padding: '20px 0 8px', display: 'flex', flexDirection: 'column' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '0 20px 8px' }}>
            <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700, whiteSpace: 'nowrap' }}>Cảnh báo mới nhất</h2>
          </div>
          {data.recent_alerts.length === 0 && <EmptyNote text="Chưa có cảnh báo." padded />}
          {data.recent_alerts.map((a) => <AlertRow key={a.id} alert={a} />)}
        </div>

        <div className="card" style={{ flex: '0.9 1 280px', minWidth: 0, padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
          <StoreMap stores={data.stores_map} />
        </div>
      </section>

      <section style={{ display: 'flex', flexWrap: 'wrap', gap: 20, alignItems: 'stretch' }}>
        <div className="card" style={{ flex: '1.6 1 480px', minWidth: 0, padding: 20, display: 'flex', flexDirection: 'column', gap: 12 }}>
          <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Cảnh báo theo ngày</h2>
          <LineChart data={data.alerts_by_day} />
        </div>
        <div className="card" style={{ flex: '1 1 300px', minWidth: 0, padding: 20, display: 'flex', flexDirection: 'column', gap: 12 }}>
          <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Cảnh báo theo loại</h2>
          <DonutChart data={data.alerts_by_behavior} />
        </div>
      </section>
    </>
  )
}

// Dòng chữ khi không có dữ liệu.
function EmptyNote({ text, padded }) {
  return <div style={{ padding: padded ? '24px 20px' : 0, color: 'var(--text-secondary)', fontSize: 13 }}>{text}</div>
}

// Khung 'đang tải'.
function LoadingBox() {
  return <div style={{ padding: 40, color: 'var(--text-secondary)' }}>Đang tải…</div>
}

// Khung báo lỗi.
function ErrorBox({ message }) {
  return <div style={{ padding: 40, color: 'var(--danger-text)' }}>Lỗi tải dữ liệu: {message}</div>
}
