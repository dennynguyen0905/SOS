import { Link } from 'react-router-dom'

// KpiCard, AlertBanner, FilterChip, Breadcrumb, ScoreMeter — nhóm chung vì
// mỗi component rất nhỏ (xem README §3).

export function KpiCard({ icon, iconBg, iconColor, label, value, note }) {
  return (
    <div className="card" style={{ padding: '18px 20px', display: 'flex', alignItems: 'center', gap: 14 }}>
      <div style={{
        width: 44, height: 44, borderRadius: 12, flex: '0 0 auto', display: 'flex',
        alignItems: 'center', justifyContent: 'center', background: iconBg,
      }}>
        <span style={{ color: iconColor, display: 'flex' }}>{icon}</span>
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 2, minWidth: 0 }}>
        <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>{label}</span>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 6 }}>
          <span style={{ fontSize: 28, fontWeight: 700, lineHeight: 1.1 }}>{value}</span>
          {note && <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>{note}</span>}
        </div>
      </div>
    </div>
  )
}

export function AlertBanner({ openCount, latest }) {
  if (!openCount || !latest) return null
  return (
    <section aria-label="Cảnh báo cần xử lý" style={{
      display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 20,
      background: 'var(--danger-bg)', border: '1px solid var(--danger-border)',
      borderRadius: 20, padding: '18px 24px',
    }}>
      <div style={{
        width: 48, height: 48, borderRadius: 14, background: 'var(--danger-button)',
        display: 'flex', alignItems: 'center', justifyContent: 'center', flex: '0 0 auto',
      }}>
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M10.3 3.9L1.8 18a2 2 0 001.7 3h17a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z" /><path d="M12 9v4M12 17v.01" />
        </svg>
      </div>
      <div style={{ flex: '1 1 280px', display: 'flex', flexDirection: 'column', gap: 2 }}>
        <span style={{ fontSize: 18, fontWeight: 700, color: 'var(--danger-text-dark)' }}>
          {openCount} báo động {openCount > 1 ? 'chưa xử lý' : 'chưa xử lý'}
        </span>
        <span style={{ fontSize: 14, color: '#7F1D1D' }}>
          {latest.store_name || 'Không rõ cửa hàng'} · Camera {latest.camera_name || latest.camera_id}
          {' · mới nhất '}{new Date(latest.timestamp * 1000).toLocaleTimeString('vi-VN')}
        </span>
      </div>
      <Link to={`/cameras/${latest.camera_id}`} className="btn" style={{
        display: 'inline-flex', alignItems: 'center', gap: 8, background: 'var(--danger-button)',
        color: '#FFFFFF', fontWeight: 600, fontSize: 15, padding: '14px 22px', borderRadius: 12,
      }}>
        Xem trực tiếp ngay
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M5 12h14M13 6l6 6-6 6" />
        </svg>
      </Link>
    </section>
  )
}

export function FilterChip({ active, onClick, children, count }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className="btn"
      style={{
        minHeight: 44, padding: '0 16px', borderRadius: 999, display: 'inline-flex',
        alignItems: 'center', gap: 8,
        background: active ? 'var(--sidebar-active)' : 'var(--bg-card)',
        color: active ? '#FFFFFF' : '#334155',
        border: `1px solid ${active ? 'var(--sidebar-active)' : 'var(--border-field)'}`,
      }}
    >
      {children}
      {count !== undefined && (
        <span style={{
          fontSize: 12, fontWeight: 700, borderRadius: 999, padding: '1px 8px',
          background: active ? 'rgba(255,255,255,0.22)' : '#EEF2F7',
          color: active ? '#FFFFFF' : '#334155',
        }}>{count}</span>
      )}
    </button>
  )
}

export function Breadcrumb({ items }) {
  return (
    <nav aria-label="Đường dẫn" style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 14, color: 'var(--text-secondary)' }}>
      {items.map((item, i) => (
        <span key={i} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          {item.to ? (
            <Link to={item.to} style={{ color: 'var(--action-dark)', fontWeight: 600, padding: '8px 0' }}>{item.label}</Link>
          ) : (
            <span aria-current="page">{item.label}</span>
          )}
          {i < items.length - 1 && (
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M9 6l6 6-6 6" />
            </svg>
          )}
        </span>
      ))}
    </nav>
  )
}

export function ScoreMeter({ score, attentionThreshold, robberyThreshold }) {
  const max = Math.max(robberyThreshold * 1.5, score, 1)
  const pct = Math.min(100, (score / max) * 100)
  const color = score >= robberyThreshold ? 'var(--danger-button)' : score >= attentionThreshold ? 'var(--warn-dot)' : 'var(--ok-dot)'
  return (
    <div className="card" style={{ padding: '20px 24px', display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <span style={{ fontSize: 15, fontWeight: 600 }}>Mức nguy cơ</span>
        <span style={{ fontSize: 14, color: '#64748B' }}>{score} / {robberyThreshold} điểm (ngưỡng báo động)</span>
      </div>
      <div style={{ height: 12, borderRadius: 999, background: '#E2E8F0', overflow: 'hidden' }}>
        <div style={{ width: `${pct}%`, height: '100%', background: color, borderRadius: 999, transition: 'width 0.3s' }} />
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, color: '#64748B' }}>
        <span>Bình thường</span><span>Chú ý ({attentionThreshold}+)</span><span>Nguy hiểm ({robberyThreshold}+)</span>
      </div>
    </div>
  )
}
