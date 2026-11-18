import { Link } from 'react-router-dom'

export default function CameraTile({ camera, aspect = '16/10' }) {
  const hasAlert = (camera.open_alerts || 0) > 0
  const offline = !camera.online && camera.online !== undefined ? true : !camera.is_online
  const label = hasAlert
    ? `${camera.open_alerts} báo động`
    : offline ? 'NGOẠI TUYẾN' : 'TRỰC TIẾP'
  const badgeBg = hasAlert ? 'var(--danger-button)' : offline ? 'var(--offline-bg)' : 'var(--action)'

  return (
    <Link
      to={`/cameras/${camera.id}`}
      className="tile"
      style={{
        position: 'relative', display: 'block', aspectRatio: aspect, borderRadius: 14,
        overflow: 'hidden', background: `linear-gradient(160deg, var(--tile-grad-start), var(--tile-grad-end))`,
        boxShadow: hasAlert ? '0 0 0 2px var(--danger-button)' : 'none',
        opacity: offline ? 0.75 : 1,
      }}
    >
      {camera.thumbnail_url ? (
        <img
          src={camera.thumbnail_url}
          alt=""
          style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover' }}
          onError={(e) => { e.currentTarget.style.display = 'none' }}
        />
      ) : null}
      <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="#64748B" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="2" y="6" width="14" height="12" rx="3" /><path d="M16 10l6-3v10l-6-3" />
        </svg>
      </div>
      <span style={{
        position: 'absolute', top: 10, left: 10, fontSize: 11, fontWeight: 700, borderRadius: 6,
        padding: '3px 8px', color: '#FFFFFF', background: badgeBg,
      }}>{label}</span>
      <div style={{
        position: 'absolute', left: 0, right: 0, bottom: 0, padding: '10px 12px',
        background: 'linear-gradient(0deg, rgba(2,6,23,0.85), rgba(2,6,23,0))',
        display: 'flex', flexDirection: 'column', gap: 1,
      }}>
        <span style={{ fontSize: 13, fontWeight: 600, color: '#FFFFFF' }}>{camera.name}</span>
        <span style={{ fontSize: 12, color: '#CBD5E1' }}>
          {camera.store_name || camera.location || ''}
        </span>
      </div>
    </Link>
  )
}
