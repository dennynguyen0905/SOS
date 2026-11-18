import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api.js'

export default function LoginView({ onLogin }) {
  const navigate = useNavigate()
  const [username, setUsername] = useState('admin')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [loading, setLoading] = useState(false)
  const [errorMsg, setErrorMsg] = useState('')

  async function handleLogin(e) {
    e.preventDefault()
    setLoading(true)
    setErrorMsg('')
    try {
      const data = await api.login(username, password)
      localStorage.setItem('sos_token', data.access_token)
      localStorage.setItem('sos_user', JSON.stringify(data.user))
      if (onLogin) onLogin()
      else navigate('/dashboard')
    } catch (err) {
      setErrorMsg(err.message || 'Đăng nhập thất bại')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="login-page">
      <div className="login-bg"/>
      <div className="login-card">
        <div className="login-logo">
          <svg width="48" height="48" viewBox="0 0 48 48" fill="none">
            <circle cx="24" cy="24" r="22" stroke="#ef4444" strokeWidth="3"/>
            <path d="M24 12v12l8 5" stroke="#ef4444" strokeWidth="3" strokeLinecap="round"/>
            <circle cx="24" cy="24" r="4" fill="#ef4444"/>
          </svg>
          <div className="login-logo-text">
            <h1>SOS Monitor</h1>
            <p>Trung Tâm Chỉ Huy Ngân Hàng</p>
          </div>
        </div>

        <form className="login-form" onSubmit={handleLogin}>
          <div className="form-group">
            <label className="form-label">Tên đăng nhập</label>
            <input
              className="form-input"
              type="text"
              value={username}
              onChange={e => setUsername(e.target.value)}
              placeholder="admin"
              autoComplete="username"
              required
            />
          </div>
          <div className="form-group">
            <label className="form-label">Mật khẩu</label>
            <div className="password-wrapper">
              <input
                className="form-input"
                type={showPassword ? 'text' : 'password'}
                value={password}
                onChange={e => setPassword(e.target.value)}
                placeholder="••••••••"
                autoComplete="current-password"
                required
              />
              <button type="button" className="pw-toggle" onClick={() => setShowPassword(s => !s)}>
                {showPassword ? '🙈' : '👁️'}
              </button>
            </div>
          </div>

          {errorMsg && (
            <div className="login-error">⚠️ {errorMsg}</div>
          )}

          <button className="btn btn-primary login-btn" type="submit" disabled={loading}>
            {loading && <span className="spinner"/>}
            {loading ? 'Đang đăng nhập...' : 'Đăng nhập'}
          </button>
        </form>

        <div className="login-hint">
          <span>Tài khoản mặc định:</span>
          <code>admin / Admin@SOS2024</code>
        </div>
      </div>
    </div>
  )
}
