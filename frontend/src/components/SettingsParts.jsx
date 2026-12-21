import { useEffect, useRef } from 'react'

// Thành phần dùng chung cho trang Cài đặt: hộp thoại, thông báo, ô nhập, nút.

export const PERMISSION_LABELS = {
  '*': 'Toàn quyền hệ thống',
  view_dashboard: 'Xem tổng quan',
  view_map: 'Xem bản đồ',
  view_cameras: 'Xem camera',
  manage_cameras: 'Quản lý camera',
  view_stores: 'Xem cửa hàng',
  manage_stores: 'Quản lý cửa hàng',
  view_alerts: 'Xem cảnh báo',
  manage_alerts: 'Quản lý cảnh báo',
  acknowledge_alerts: 'Tiếp nhận cảnh báo',
  review_alerts: 'Duyệt cảnh báo',
  manage_users: 'Quản lý người dùng',
}

export function formatTime(ts) {
  if (!ts) return 'Chưa từng'
  return new Date(ts * 1000).toLocaleString('vi-VN')
}

export const primaryBtn = {
  minHeight: 44, padding: '0 20px', border: 0, background: 'var(--action)', color: '#FFFFFF',
}
export const secondaryBtn = {
  minHeight: 44, padding: '0 20px', background: 'var(--bg-card)', color: '#334155',
  border: '1px solid var(--border-field)',
}
export const dangerBtn = {
  minHeight: 44, padding: '0 20px', border: 0, background: 'var(--danger-button)', color: '#FFFFFF',
}
export const smallBtn = {
  minHeight: 36, padding: '0 12px', background: 'var(--bg-card)', color: '#334155',
  border: '1px solid var(--border-field)', fontSize: 13,
}

export function SectionCard({ title, subtitle, action, children }) {
  return (
    <section className="card" style={{ padding: '20px 24px', display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <h2 style={{ margin: 0, fontSize: 18, fontWeight: 700 }}>{title}</h2>
          {subtitle && <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>{subtitle}</span>}
        </div>
        {action}
      </div>
      {children}
    </section>
  )
}

export function Notice({ kind = 'error', children, onClose }) {
  if (!children) return null
  const ok = kind === 'success'
  return (
    <div role={ok ? 'status' : 'alert'} style={{
      display: 'flex', alignItems: 'flex-start', gap: 12, padding: '12px 16px', borderRadius: 12, fontSize: 14,
      background: ok ? 'var(--ok-bg)' : 'var(--danger-bg)',
      border: `1px solid ${ok ? 'var(--ok-border)' : 'var(--danger-border)'}`,
      color: ok ? 'var(--ok-text)' : 'var(--danger-text-dark)',
    }}>
      <span style={{ flex: 1 }}>{children}</span>
      {onClose && (
        <button type="button" onClick={onClose} aria-label="Đóng thông báo" style={{
          border: 0, background: 'transparent', cursor: 'pointer', color: 'inherit', fontSize: 18, lineHeight: 1, padding: 0,
        }}>×</button>
      )}
    </div>
  )
}

export function Field({ label, hint, children }) {
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 13, fontWeight: 600, color: '#475569' }}>
      {label}
      {children}
      {hint && <span style={{ fontSize: 12, fontWeight: 400, color: 'var(--text-secondary)' }}>{hint}</span>}
    </label>
  )
}

export function Badge({ tone = 'neutral', children }) {
  const tones = {
    ok: { bg: 'var(--ok-bg)', color: 'var(--ok-text)' },
    warn: { bg: 'var(--warn-bg)', color: 'var(--warn-text)' },
    danger: { bg: 'var(--danger-bg)', color: 'var(--danger-text)' },
    neutral: { bg: '#F1F5F9', color: '#475569' },
    info: { bg: 'var(--action-bg)', color: 'var(--action-dark)' },
  }
  const t = tones[tone] || tones.neutral
  return (
    <span style={{
      fontSize: 12, fontWeight: 600, borderRadius: 999, padding: '4px 12px', whiteSpace: 'nowrap',
      background: t.bg, color: t.color, display: 'inline-flex', alignItems: 'center',
    }}>{children}</span>
  )
}

// Hộp thoại: Esc để đóng, bấm nền để đóng (trừ khi `busy`), focus vào hộp khi mở.
export function Modal({ title, onClose, busy = false, width = 480, children }) {
  const ref = useRef(null)
  useEffect(() => {
    ref.current?.focus()
    const onKey = (e) => { if (e.key === 'Escape' && !busy) onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose, busy])

  return (
    <div onClick={() => { if (!busy) onClose() }} style={{
      position: 'fixed', inset: 0, zIndex: 50, background: 'rgba(15,23,42,0.55)',
      display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24,
    }}>
      <div
        ref={ref} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
        className="card"
        style={{ width, maxWidth: '100%', maxHeight: '90vh', overflowY: 'auto', padding: 24, display: 'flex', flexDirection: 'column', gap: 16, outline: 'none' }}
      >
        <h3 style={{ margin: 0, fontSize: 18, fontWeight: 700 }}>{title}</h3>
        {children}
      </div>
    </div>
  )
}
