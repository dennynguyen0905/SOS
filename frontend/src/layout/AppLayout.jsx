/**
 * Bố cục chung của các trang sau khi đăng nhập: thanh bên (Sidebar) + vùng nội dung.
 * Chưa đăng nhập thì chuyển về /login.
 */
import { Outlet, Navigate } from 'react-router-dom'
import { useEffect, useState } from 'react'
import Sidebar from '../components/Sidebar'
import { useAuth } from '../auth/AuthContext'
import { api, openAlertsSocket } from '../api'

// Đếm số cảnh báo đang mở để hiện huy hiệu trên thanh bên; nghe WebSocket /ws/alerts để
// cập nhật con số ngay khi có cảnh báo mới.
export default function AppLayout() {
  const { user } = useAuth()
  const [openAlertCount, setOpenAlertCount] = useState(0)

  useEffect(() => {
    let cancelled = false
    api.alerts({ status: 'open', limit: 1 }).then((res) => {
      if (!cancelled) setOpenAlertCount(res.total || 0)
    }).catch(() => {})

    const ws = openAlertsSocket((msg) => {
      if (msg.type === 'new_alert' || msg.type === 'alert_updated') {
        api.alerts({ status: 'open', limit: 1 }).then((res) => setOpenAlertCount(res.total || 0)).catch(() => {})
      }
    })
    return () => { cancelled = true; ws.close() }
  }, [])

  if (!user) return <Navigate to="/login" replace />

  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', minHeight: '100vh', background: 'var(--bg-page)' }}>
      <Sidebar openAlertCount={openAlertCount} />
      <main style={{
        flex: '999 1 560px', minWidth: 0, boxSizing: 'border-box',
        padding: '28px 32px 48px', display: 'flex', flexDirection: 'column', gap: 20,
      }}>
        <Outlet />
      </main>
    </div>
  )
}
