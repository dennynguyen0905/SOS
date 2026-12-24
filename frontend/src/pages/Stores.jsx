/**
 * Trang 'Cửa hàng': danh sách cửa hàng với bộ lọc khu vực, trạng thái và tìm theo tên.
 */
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth/AuthContext'
import { FilterChip } from '../components/Common'
import StatusBadge from '../components/StatusBadge'

const STATUS_FILTERS = [
  { value: '', label: 'Tất cả' },
  { value: 'alarm', label: 'Có báo động' },
  { value: 'fault', label: 'Camera lỗi' },
  { value: 'ok', label: 'Bình thường' },
]

// Tải danh sách cửa hàng theo bộ lọc.
export default function Stores() {
  const navigate = useNavigate()
  const canEdit = useAuth().hasPermission('manage_stores')
  const [res, setRes] = useState(null)
  const [allAreas, setAllAreas] = useState([])
  const [area, setArea] = useState('')
  const [status, setStatus] = useState('')
  const [q, setQ] = useState('')
  const [error, setError] = useState(null)

  useEffect(() => {
    api.stores({ area: area || undefined, status: status || undefined, q: q || undefined })
      .then(setRes)
      .catch((e) => setError(e.message))
  }, [area, status, q])

  // Danh sách khu vực KHÔNG lọc theo `area` đang chọn — `res.areas` của API chỉ
  // đếm trong tập đã lọc, nên chip "Quận X" khác sẽ biến mất nếu lấy từ đó.
  useEffect(() => {
    api.stores({ limit: 1 }).then((r) => setAllAreas(r.areas || [])).catch(() => {})
  }, [])

  if (error) return <div style={{ padding: 40, color: 'var(--danger-text)' }}>Lỗi tải dữ liệu: {error}</div>
  if (!res) return <div style={{ padding: 40, color: 'var(--text-secondary)' }}>Đang tải…</div>

  const totalCameras = res.stores.reduce((s, x) => s + x.camera_total, 0)
  const onlineCameras = res.stores.reduce((s, x) => s + x.camera_online, 0)

  return (
    <>
      <header style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 16 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <h1 style={{ margin: 0, fontSize: 28, fontWeight: 700, letterSpacing: '-0.01em' }}>Cửa hàng</h1>
          <span style={{ fontSize: 14, color: 'var(--text-secondary)' }}>
            {res.total} cửa hàng · {totalCameras} camera · {onlineCameras} đang trực tuyến
          </span>
        </div>
      </header>

      <section aria-label="Bộ lọc" className="card" style={{ padding: '16px 20px', display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center' }}>
          <label className="sr-only" htmlFor="q">Tìm cửa hàng</label>
          <input
            id="q" className="field" type="search" placeholder="Tìm theo tên cửa hàng…"
            value={q} onChange={(e) => setQ(e.target.value)}
            style={{ flex: '1 1 260px', maxWidth: 420 }}
          />
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
          <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-secondary)', marginRight: 4 }}>Khu vực</span>
          <FilterChip active={area === ''} onClick={() => setArea('')} count={allAreas.reduce((s, a) => s + a.count, 0)}>Tất cả</FilterChip>
          {allAreas.map((a) => (
            <FilterChip key={a.area} active={area === a.area} onClick={() => setArea(a.area)} count={a.count}>{a.area}</FilterChip>
          ))}
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
          <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-secondary)', marginRight: 4 }}>Trạng thái</span>
          {STATUS_FILTERS.map((s) => (
            <FilterChip key={s.value} active={status === s.value} onClick={() => setStatus(s.value)}>{s.label}</FilterChip>
          ))}
        </div>
      </section>

      <section className="card" style={{ overflow: 'hidden' }}>
        <div style={{ overflowX: 'auto' }}>
          <div style={{ minWidth: 720 }}>
            <div style={{
              display: 'grid', gridTemplateColumns: 'minmax(0,2.4fr) minmax(0,1.4fr) minmax(0,1.2fr) minmax(0,1.2fr) 28px',
              gap: 16, padding: '14px 24px', background: '#F8FAFC', fontSize: 12, fontWeight: 600,
              color: 'var(--text-secondary)', letterSpacing: '0.04em', textTransform: 'uppercase',
            }}>
              <span>Cửa hàng</span><span>Camera</span><span>Chưa xử lý</span><span>Trạng thái</span><span />
            </div>

            {res.stores.length === 0 && (
              <div style={{ padding: '48px 24px', textAlign: 'center', borderTop: '1px solid #EEF2F7' }}>
                <div style={{ fontSize: 15, fontWeight: 600 }}>Không có cửa hàng phù hợp</div>
                <div style={{ fontSize: 14, color: 'var(--text-secondary)', marginTop: 6 }}>Thử bỏ bớt bộ lọc hoặc đổi từ khoá tìm kiếm.</div>
              </div>
            )}

            {res.stores.map((s) => (
              <Link key={s.id} to={`/stores/${s.id}`} className="row-link" style={{
                display: 'grid', gridTemplateColumns: 'minmax(0,2.4fr) minmax(0,1.4fr) minmax(0,1.2fr) minmax(0,1.2fr) 28px',
                gap: 16, alignItems: 'center', padding: '16px 24px', borderTop: '1px solid #EEF2F7',
              }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 14, minWidth: 0 }}>
                  <div style={{ width: 44, height: 44, borderRadius: 12, background: 'var(--action-bg)', color: 'var(--action-dark)', flex: '0 0 auto', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 21h18M5 21V8l7-4 7 4v13M9 21v-6h6v6" /></svg>
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 2, minWidth: 0 }}>
                    <span style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 15, fontWeight: 600 }}>
                      {s.name}
                      {canEdit && (
                        <button
                          type="button" aria-label={`Sửa ${s.name}`} title="Sửa thông tin"
                          onClick={(e) => { e.preventDefault(); e.stopPropagation(); navigate(`/stores/${s.id}?edit=1`) }}
                          style={{ border: 0, background: 'transparent', cursor: 'pointer', padding: 4, display: 'inline-flex', color: 'var(--text-secondary)' }}
                        >
                          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 013 3L7 19l-4 1 1-4 12.5-12.5z" /></svg>
                        </button>
                      )}
                    </span>
                    <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>Khu vực: {s.area || '—'}</span>
                  </div>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <span style={{ fontSize: 14, fontWeight: 600 }}>
                    {s.camera_online} / {s.camera_total} <span style={{ fontWeight: 400, color: 'var(--text-secondary)' }}>trực tuyến</span>
                  </span>
                  <div style={{ height: 6, borderRadius: 999, background: '#E2E8F0', overflow: 'hidden' }}>
                    <div style={{
                      height: '100%', borderRadius: 999,
                      width: s.camera_total ? `${(s.camera_online / s.camera_total) * 100}%` : '0%',
                      background: s.status === 'fault' ? 'var(--warn-dot)' : 'var(--ok-dot)',
                    }} />
                  </div>
                </div>
                <span style={{ fontSize: 14, fontWeight: s.open_alerts ? 700 : 400, color: s.open_alerts ? 'var(--danger-text)' : 'var(--text-secondary)' }}>
                  {s.open_alerts ? `${s.open_alerts} báo động` : 'Không có'}
                </span>
                <span style={{ justifySelf: 'start' }}><StatusBadge status={s.status} /></span>
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#94A3B8" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
              </Link>
            ))}
          </div>
        </div>
      </section>
    </>
  )
}
