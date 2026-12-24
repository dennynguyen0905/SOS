/**
 * Một dòng cảnh báo trong danh sách (camera, mức, thời gian, trạng thái), bấm để mở trang camera đó.
 */
import { Link } from 'react-router-dom'
import StatusBadge from './StatusBadge'

const LEVEL_LABEL = { robbery: 'Báo động cướp', attention: 'Cảnh báo chú ý' }

// Hiển thị tóm tắt một cảnh báo.
export default function AlertRow({ alert }) {
  const label = LEVEL_LABEL[alert.level] || alert.level
  const time = new Date(alert.timestamp * 1000).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' })
  const place = [alert.camera_name, alert.area || alert.store_name].filter(Boolean).join(' · ')

  return (
    <Link to={`/cameras/${alert.camera_id}`} className="row-link" style={{
      display: 'flex', alignItems: 'center', gap: 12, padding: '12px 20px',
      borderTop: '1px solid #EEF2F7',
    }}>
      <div style={{
        width: 36, height: 36, borderRadius: 999, flex: '0 0 auto', display: 'flex',
        alignItems: 'center', justifyContent: 'center', background: 'var(--danger-bg)', color: 'var(--danger-text)',
      }}>
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6l8-3z" />
        </svg>
      </div>
      <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 2 }}>
        <span style={{ fontSize: 14, fontWeight: 600, whiteSpace: 'nowrap' }}>{label}</span>
        <span style={{ fontSize: 13, color: 'var(--text-secondary)', whiteSpace: 'nowrap' }}>{place || '—'}</span>
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 4 }}>
        <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>{time}</span>
        <StatusBadge status={alert.is_open ? 'active' : 'resolved'} />
      </div>
    </Link>
  )
}
