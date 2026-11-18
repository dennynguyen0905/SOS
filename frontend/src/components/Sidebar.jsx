import { NavLink } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'

const NAV_ICONS = {
  overview: (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="3" y="3" width="7" height="9" rx="2" /><rect x="14" y="3" width="7" height="5" rx="2" />
      <rect x="14" y="12" width="7" height="9" rx="2" /><rect x="3" y="16" width="7" height="5" rx="2" />
    </svg>
  ),
  stores: (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M3 21h18M5 21V8l7-4 7 4v13M9 21v-6h6v6" />
    </svg>
  ),
  camera: (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="2" y="6" width="14" height="12" rx="3" /><path d="M16 10l6-3v10l-6-3" />
    </svg>
  ),
  alerts: (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M6 8a6 6 0 1112 0c0 7 3 8 3 8H3s3-1 3-8z" /><path d="M10 20a2 2 0 004 0" />
    </svg>
  ),
  map: (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M9 4L3 6.5v13L9 17l6 3 6-2.5v-13L15 7 9 4z" /><path d="M9 4v13M15 7v13" />
    </svg>
  ),
  reports: (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M7 3h8l4 4v14H7zM15 3v4h4M10 12h6M10 16h6" />
    </svg>
  ),
  settings: (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="3" /><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1" />
    </svg>
  ),
}

const navStyle = (active) => ({
  display: 'flex', alignItems: 'center', gap: 12, padding: '12px 14px',
  borderRadius: 12, fontSize: 14, fontWeight: active ? 600 : 500,
  background: active ? 'var(--sidebar-active)' : 'transparent',
  color: active ? '#FFFFFF' : 'var(--sidebar-text)',
})

function ComingSoonLink({ icon, label, badge }) {
  return (
    <a
      href="#"
      className="snav"
      style={navStyle(false)}
      onClick={(e) => { e.preventDefault(); window.alert(`${label}: sắp có trong bản tiếp theo.`) }}
    >
      {icon}{label}
      {badge > 0 && (
        <span style={{
          marginLeft: 'auto', background: 'var(--danger-button)', color: '#FFFFFF',
          fontSize: 12, fontWeight: 700, borderRadius: 999, padding: '2px 8px',
        }}>{badge}</span>
      )}
    </a>
  )
}

export default function Sidebar({ openAlertCount = 0 }) {
  const { user } = useAuth()
  const initials = (user?.full_name || user?.username || '??').slice(0, 2).toUpperCase()

  return (
    <aside style={{
      flex: '0 0 248px', boxSizing: 'border-box', background: 'var(--sidebar-bg)',
      padding: '24px 16px', display: 'flex', flexDirection: 'column', gap: 28, minHeight: '100vh',
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '0 8px' }}>
        <div style={{ width: 40, height: 40, borderRadius: 12, background: 'var(--danger-button)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6l8-3z" /><path d="M12 8v5M12 16v.01" />
          </svg>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', lineHeight: 1.2 }}>
          <span style={{ fontSize: 17, fontWeight: 700, color: '#FFFFFF' }}>SOS Monitor</span>
          <span style={{ fontSize: 12, color: 'var(--sidebar-text-muted)' }}>Trung tâm chỉ huy</span>
        </div>
      </div>

      <nav style={{ display: 'flex', flexDirection: 'column', gap: 4 }} aria-label="Điều hướng chính">
        <NavLink to="/" end style={({ isActive }) => navStyle(isActive)} aria-current={undefined}>
          {NAV_ICONS.overview}Tổng quan
        </NavLink>
        <NavLink to="/stores" style={({ isActive }) => navStyle(isActive)}>
          {NAV_ICONS.stores}Cửa hàng
        </NavLink>
        {/* Chưa có trang danh sách camera riêng (route chỉ có /cameras/:id) —
            trỏ về /stores, nơi thật sự dẫn vào từng camera qua chi tiết cửa hàng. */}
        <NavLink to="/stores" style={({ isActive }) => navStyle(isActive)}>
          {NAV_ICONS.camera}Camera
        </NavLink>
        <ComingSoonLink icon={NAV_ICONS.alerts} label="Cảnh báo" badge={openAlertCount} />
        <ComingSoonLink icon={NAV_ICONS.map} label="Bản đồ" />
        <ComingSoonLink icon={NAV_ICONS.reports} label="Báo cáo" />
        <ComingSoonLink icon={NAV_ICONS.settings} label="Cài đặt" />
      </nav>

      <div style={{
        marginTop: 'auto', display: 'flex', alignItems: 'center', gap: 12, padding: 12,
        borderRadius: 12, background: 'rgba(255,255,255,0.08)',
      }}>
        <div style={{
          width: 36, height: 36, borderRadius: 999, background: '#DBE6F7', display: 'flex',
          alignItems: 'center', justifyContent: 'center', fontWeight: 700, fontSize: 14, color: 'var(--sidebar-bg)',
        }}>{initials}</div>
        <div style={{ display: 'flex', flexDirection: 'column', lineHeight: 1.3, minWidth: 0 }}>
          <span style={{ fontSize: 13, fontWeight: 600, color: '#FFFFFF', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
            {user?.full_name || user?.username}
          </span>
          <span style={{ fontSize: 12, color: 'var(--sidebar-text-muted)' }}>{user?.role_label}</span>
        </div>
      </div>
    </aside>
  )
}
