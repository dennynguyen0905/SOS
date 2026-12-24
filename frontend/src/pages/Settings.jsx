/**
 * Trang 'Cài đặt': gom các thẻ Tài khoản, Người dùng và Khoá camera (hiện theo quyền).
 */
import { useAuth } from '../auth/AuthContext'
import SettingsAccount from '../components/SettingsAccount'
import SettingsUsers from '../components/SettingsUsers'
import SettingsCameraKeys from '../components/SettingsCameraKeys'

// Bố cục trang cài đặt.
export default function Settings() {
  const { hasPermission } = useAuth()

  return (
    <>
      <header style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <h1 style={{ margin: 0, fontSize: 28, fontWeight: 700, letterSpacing: '-0.01em' }}>Cài đặt</h1>
        <span style={{ fontSize: 14, color: 'var(--text-secondary)' }}>
          Tài khoản của bạn{hasPermission('manage_users') ? ', người dùng' : ''}{hasPermission('manage_cameras') ? ' và khoá webhook camera' : ''}
        </span>
      </header>

      <SettingsAccount />
      {hasPermission('manage_users') && <SettingsUsers />}
      {hasPermission('manage_cameras') && <SettingsCameraKeys />}
    </>
  )
}
