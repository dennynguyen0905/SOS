/**
 * Trang đăng nhập: gửi tên đăng nhập + mật khẩu, thành công thì vào trang Tổng quan.
 */
import { useState } from 'react'
import { useNavigate, useLocation } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'

// Form đăng nhập.
export default function Login() {
  const { login, user } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)

  if (user) {
    navigate(location.state?.from || '/', { replace: true })
    return null
  }

  async function onSubmit(e) {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const u = await login(username, password)
      navigate(u.must_change_password ? '/' : (location.state?.from || '/'), { replace: true })
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div style={{
      minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center',
      background: 'var(--sidebar-bg)',
    }}>
      <form onSubmit={onSubmit} className="card" style={{
        width: 380, padding: 32, display: 'flex', flexDirection: 'column', gap: 18,
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <img src="/logo.png" alt="Logo" width="52" height="52" style={{ flex: '0 0 auto', borderRadius: '50%' }} />
          <div>
            <h1 style={{ margin: 0, fontSize: 18, fontWeight: 700 }}>SOS Monitor</h1>
            <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>Trung tâm chỉ huy</span>
          </div>
        </div>

        <label style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 13, fontWeight: 600, color: '#475569' }}>
          Tên đăng nhập
          <input className="field" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus required />
        </label>
        <label style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 13, fontWeight: 600, color: '#475569' }}>
          Mật khẩu
          <input className="field" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </label>

        {error && <span style={{ color: 'var(--danger-text)', fontSize: 13 }}>{error}</span>}

        <button type="submit" disabled={loading} className="btn" style={{
          minHeight: 44, border: 0, background: 'var(--action)', color: '#FFFFFF', fontWeight: 600,
        }}>
          {loading ? 'Đang đăng nhập…' : 'Đăng nhập'}
        </button>
      </form>
    </div>
  )
}
