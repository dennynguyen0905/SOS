import React, { useState, useEffect, useRef, useCallback, createContext, useContext } from 'react'
import Hls from 'hls.js'
import { Routes, Route, Navigate, NavLink, useNavigate, useLocation } from 'react-router-dom'
import { api, WS_URL } from './api.js'

// ── Context ───────────────────────────────────────────────────────────────────
export const AppContext = createContext(null)
export function useApp() { return useContext(AppContext) }

// ── Helpers ───────────────────────────────────────────────────────────────────
function behaviorIcon(b) {
  const m = { physical_button: '🆘', weapon: '🔫', mask_backpack: '🎭', hands_up: '🙌', fear_crouch: '😱', threat_fight: '👊', person: '👤', gunshot: '💥', glass_break: '💢', screaming: '📣' }
  return m[b] || '⚠️'
}
function formatTime(ts) {
  if (!ts) return ''
  return new Date(ts * 1000).toLocaleString('vi-VN')
}
function playAlarm() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)()
    for (let i = 0; i < 3; i++) {
      const osc = ctx.createOscillator(); const gain = ctx.createGain()
      osc.connect(gain); gain.connect(ctx.destination)
      osc.type = 'sawtooth'; osc.frequency.value = 880
      gain.gain.setValueAtTime(0.2, ctx.currentTime + i * 0.4)
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.4 + 0.35)
      osc.start(ctx.currentTime + i * 0.4); osc.stop(ctx.currentTime + i * 0.4 + 0.35)
    }
  } catch (_) {}
}

// ── Auth Guard ────────────────────────────────────────────────────────────────
function PrivateRoute({ children }) {
  const token = localStorage.getItem('sos_token')
  return token ? children : <Navigate to="/login" replace />
}

// ── HLS Player (used inside RobberyModal for live stream) ───────────────────
export function AlertHlsPlayer({ hlsUrl, fallbackUrl, expiresAt }) {
  const videoRef = useRef(null)
  const [mode, setMode]     = useState('hls')
  const [ready, setReady]   = useState(false)
  const [error, setError]   = useState(null)
  const [isMuted, setIsMuted] = useState(false)  // Monitor: audio ON by default

  useEffect(() => {
    if (!hlsUrl || mode !== 'hls') return
    const video = videoRef.current
    let hls

    if (Hls.isSupported()) {
      hls = new Hls({ maxLiveSyncPlaybackRate: 2 })
      hls.loadSource(hlsUrl)
      hls.attachMedia(video)
      hls.on(Hls.Events.MANIFEST_PARSED, () => {
        setReady(true)
        video.play().catch(e => {
          console.warn('Auto-play bị chặn, vui lòng bật lại bằng tay', e)
          setIsMuted(true) // Trình duyệt bắt buộc mute để autoplay
          video.play().catch(()=>{})
        })
      })
      hls.on(Hls.Events.ERROR, (e, data) => {
        if (data.fatal) {
          setMode('fallback')
          setError('HLS lỗi, dùng snapshot fallback')
        }
      })
    } else if (video.canPlayType('application/vnd.apple.mpegurl')) {
      video.src = hlsUrl
      video.addEventListener('loadedmetadata', () => {
        setReady(true)
        video.play().catch(()=>{})
      })
      video.addEventListener('error', () => { setMode('fallback'); setError('HLS lỗi') })
    }

    return () => {
      if (hls) hls.destroy()
    }
  }, [hlsUrl, mode])

  const expireLabel = expiresAt ? `Token hợp lệ đến ${new Date(expiresAt * 1000).toLocaleTimeString('vi-VN')}` : ''

  return (
    <div className="rfm-stream">
      <div className="rfm-stream-label" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <span>
          📺 Live Stream · <span className="mono" style={{ fontSize: 11, color: 'rgba(255,255,255,0.6)' }}>{expireLabel}</span>
          {mode === 'hls' && <span className="ctrl-badge-hls" style={{ marginLeft: 8, background: '#10b981' }}>HLS-LIVE</span>}
        </span>
        <button
          onClick={() => setIsMuted(m => !m)}
          title={isMuted ? 'Bật âm thanh camera' : 'Tắt âm thanh'}
          style={{
            background: isMuted ? 'rgba(239,68,68,0.25)' : 'rgba(16,185,129,0.25)',
            border: `1px solid ${isMuted ? '#ef4444' : '#10b981'}`,
            borderRadius: 6,
            color: isMuted ? '#fca5a5' : '#6ee7b7',
            fontSize: 12,
            padding: '3px 10px',
            cursor: 'pointer',
            display: 'flex',
            alignItems: 'center',
            gap: 4,
          }}
        >
          {isMuted ? '🔇 Bật âm' : '🔊 Đang nghe'}
        </button>
      </div>
      {mode === 'hls' ? (
        <div style={{ position: 'relative', background: '#000', borderRadius: 6, overflow: 'hidden' }}>
          <video
            ref={videoRef}
            className="rfm-stream-video"
            autoPlay
            playsInline
            muted={isMuted}
            style={{ display: 'block', width: '100%' }}
          />
          {!ready && (
            <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', flexDirection: 'column', gap: 8, background: 'rgba(0,0,0,0.7)', color: '#fff', fontSize: 13 }}>
              <div className="buffering-spinner" style={{ width: 32, height: 32, borderWidth: 2 }} />
              Đang kết nối luồng HLS…
            </div>
          )}
        </div>
      ) : (
        <img
          src={fallbackUrl}
          className="rfm-stream-video"
          alt="Live stream Snapshot"
          onError={e => { e.target.style.display = 'none' }}
        />
      )}
      {error && <div style={{ fontSize: 11, color: '#f59e0b', marginTop: 4 }}>{error}</div>}
    </div>
  )
}

// ── Robbery Modal ─────────────────────────────────────────────────────────────
function RobberyModal({ alert, onAck, onDismiss }) {
  const [fullSnapshotUrl, setFullSnapshotUrl] = useState(null)
  if (!alert || alert.dismissed) return null
  return (
    <div className="robbery-fullscreen-overlay">
      <div className="robbery-fullscreen-modal">
        <div className="rfm-header">
          <div className="rfm-alarm-icon">🚨</div>
          <h1>BÁO ĐỘNG CƯỚP</h1>
          <p className="rfm-camera">{alert.camera_name} — {alert.camera_location}</p>
          <p className="rfm-time mono">{formatTime(alert.timestamp)}</p>
        </div>
        <div className="rfm-body">
          <div className="rfm-score-box">
            <span className="rfm-score-label">Điểm nguy cơ</span>
            <span className="rfm-score-value mono">{alert.score}</span>
          </div>
          <div className="rfm-behaviors">
            {(alert.behaviors || []).map((b, i) => (
              <div key={`${b.behavior}-${i}`} className="rfm-behavior">
                <span>{behaviorIcon(b.behavior)} {b.label}</span>
                <span className="mono">+{b.score}</span>
              </div>
            ))}
          </div>
          {alert.snapshots?.length > 0 && (
            <div className="rfm-snapshots">
              <div className="rfm-snapshots-grid">
                {alert.snapshots.slice(0, 3).map((snap, i) => (
                  <img key={i} src={snap} className="rfm-snapshot" alt="Snapshot" style={{ cursor: 'pointer' }} onClick={() => setFullSnapshotUrl(snap)} />
                ))}
              </div>
            </div>
          )}
          {/* HLS live stream (primary) — sent by SOS-Camera in webhook */}
          {(alert.hls_url || alert.stream_url) && (
            <AlertHlsPlayer
              hlsUrl={alert.hls_url || alert.stream_url}
              fallbackUrl={alert.snapshot_url}
              expiresAt={alert.stream_expires_at}
            />
          )}
        </div>
        <div className="rfm-actions">
          <button className="btn btn-success" style={{ flex: 1, padding: 14 }} onClick={onAck}>✅ Đã xử lý / Xác nhận</button>
          <button className="btn btn-ghost" style={{ padding: 14 }} onClick={onDismiss}>Ẩn tạm</button>
        </div>
      </div>
      {/* Snapshot viewer */}
      {fullSnapshotUrl && (
        <div className="modal-overlay" style={{ zIndex: 9999 }} onClick={() => setFullSnapshotUrl(null)}>
          <img src={fullSnapshotUrl} style={{ maxWidth: '90vw', maxHeight: '90vh', borderRadius: 8 }} alt="Snapshot full" />
        </div>
      )}
    </div>
  )
}

// ── Attention Panel ───────────────────────────────────────────────────────────
function AttentionToast({ alert, onDismiss }) {
  if (!alert) return null
  return (
    <div className="attention-panel">
      <div className="ap-header">
        <div className="ap-icon">⚠️</div>
        <div className="ap-info">
          <div className="ap-title">Cảnh báo chú ý</div>
          <div className="ap-camera">{alert.camera_name} — {alert.camera_location}</div>
          <div className="ap-score mono">Điểm nguy cơ: <strong>{alert.score}</strong></div>
        </div>
        <button className="btn btn-xs btn-ghost" onClick={onDismiss} style={{ alignSelf: 'flex-start' }}>✕</button>
      </div>

      {/* Behaviors */}
      {(alert.behaviors || []).length > 0 && (
        <div className="ap-behaviors">
          {alert.behaviors.slice(0, 3).map((b, i) => (
            <span key={`${b.behavior}-${i}`} className="ap-behavior-chip">
              {behaviorIcon(b.behavior)} {b.label}
            </span>
          ))}
        </div>
      )}

      {/* HLS live stream */}
      {(alert.hls_url || alert.stream_url) && (
        <div className="ap-stream">
          <AlertHlsPlayer
            hlsUrl={alert.hls_url || alert.stream_url}
            fallbackUrl={alert.snapshot_url}
            expiresAt={alert.stream_expires_at}
          />
        </div>
      )}

      <div className="ap-actions">
        <button className="btn btn-sm btn-ghost" style={{ width: '100%' }} onClick={onDismiss}>
          Ẩn cảnh báo
        </button>
      </div>
    </div>
  )
}

// ── Sidebar ───────────────────────────────────────────────────────────────────
function Sidebar({ currentUser, robberyCount, attentionCount, onLogout }) {
  return (
    <aside className="sidebar">
      <div className="sidebar-logo">
        <svg width="32" height="32" viewBox="0 0 32 32" fill="none">
          <circle cx="16" cy="16" r="15" stroke="#ef4444" strokeWidth="2"/>
          <path d="M10 16h12M16 10l6 6-6 6" stroke="#ef4444" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
        </svg>
        <div>
          <div className="sidebar-logo-text">SOS Monitor</div>
          <div className="sidebar-logo-sub">Trung Tâm Chỉ Huy</div>
        </div>
      </div>

      <nav className="sidebar-nav">
        <NavLink className={({ isActive }) => `nav-item${isActive ? ' nav-active' : ''}`} to="/dashboard">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/>
            <rect x="3" y="14" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/>
          </svg>
          Dashboard
        </NavLink>

        <NavLink className={({ isActive }) => `nav-item${isActive ? ' nav-active' : ''}`} to="/map">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <polygon points="3,6 9,3 15,6 21,3 21,18 15,21 9,18 3,21"/>
            <line x1="9" y1="3" x2="9" y2="18"/><line x1="15" y1="6" x2="15" y2="21"/>
          </svg>
          Bản đồ
          {attentionCount > 0 && <span className="nav-badge attention">{attentionCount}</span>}
        </NavLink>

        <NavLink className={({ isActive }) => `nav-item${isActive ? ' nav-active' : ''}`} to="/alerts">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/>
            <path d="M13.73 21a2 2 0 0 1-3.46 0"/>
          </svg>
          Cảnh báo
          {robberyCount > 0 && <span className="nav-badge robbery">{robberyCount}</span>}
        </NavLink>

        <NavLink className={({ isActive }) => `nav-item${isActive ? ' nav-active' : ''}`} to="/cameras">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M23 7l-7 5 7 5V7z"/>
            <rect x="1" y="5" width="15" height="14" rx="2" ry="2"/>
          </svg>
          Camera
        </NavLink>

        {currentUser?.permissions?.includes('*') || currentUser?.permissions?.includes('manage_users') ? (
          <NavLink className={({ isActive }) => `nav-item${isActive ? ' nav-active' : ''}`} to="/users">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/>
              <circle cx="9" cy="7" r="4"/>
              <path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>
            </svg>
            Tài khoản
          </NavLink>
        ) : null}
      </nav>

      {currentUser && (
        <div className="sidebar-user">
          <div className="user-avatar">{currentUser.full_name?.charAt(0) || 'U'}</div>
          <div className="user-info">
            <div className="user-name truncate">{currentUser.full_name}</div>
            <div className="user-role">{currentUser.role_label}</div>
          </div>
          <button className="btn btn-icon btn-ghost" onClick={onLogout} title="Đăng xuất">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/>
              <polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/>
            </svg>
          </button>
        </div>
      )}
    </aside>
  )
}

// ── Main App Shell ────────────────────────────────────────────────────────────
export default function App() {
  const navigate = useNavigate()
  const location = useLocation()

  const [currentUser, setCurrentUser] = useState(null)
  const [wsConnected, setWsConnected] = useState(false)
  const [activeAlerts, setActiveAlerts] = useState([])
  const [activeRobberyAlert, setActiveRobberyAlert] = useState(null)
  const [latestAttentionAlert, setLatestAttentionAlert] = useState(null)
  const [alertState, setAlertState] = useState({ cameras: {} })

  const wsRef  = useRef(null)
  const pingRef = useRef(null)
  // Registry for child views to react to WS events without polling
  const refreshCallbacksRef = useRef(new Set())

  const isLoginPage = location.pathname === '/login'

  const robberyCount = activeAlerts.filter(a => a.level === 'robbery').length
  const attentionCount = activeAlerts.filter(a => a.level === 'attention').length

  const pageTitles = { dashboard: 'Dashboard', map: 'Bản đồ Camera', alerts: 'Quản lý Cảnh báo', cameras: 'Danh sách Camera', users: 'Quản lý Tài khoản' }
  const routeName = location.pathname.replace('/', '')
  const pageTitle = pageTitles[routeName] || 'SOS Monitor'

  const handleWSMessage = useCallback((data) => {
    if (data.type === 'new_alert') {
      const alert = data.alert
      setActiveAlerts(prev => [alert, ...prev])
      setAlertState(s => ({ ...s, cameras: { ...s.cameras, [alert.camera_id]: { level: alert.level, alert_id: alert.id, timestamp: alert.timestamp } } }))

      if (alert.level === 'robbery' && !alert.has_active_robbery) {
        setActiveRobberyAlert({ ...alert, dismissed: false })
        playAlarm()
      } else if (alert.level === 'attention') {
        setLatestAttentionAlert(alert)
        setTimeout(() => setLatestAttentionAlert(a => a?.id === alert.id ? null : a), 10000)
      }
      // Notify subscribed views (Dashboard stats, etc.)
      refreshCallbacksRef.current.forEach(fn => fn('alert'))
    }
    if (data.type === 'alert_acknowledged') {
      setActiveAlerts(prev => prev.filter(a => a.id !== data.alert_id))
      setActiveRobberyAlert(r => r?.id === data.alert_id ? null : r)
      setAlertState(s => {
        const stillActive = Object.values(s.cameras).find(c => c.alert_id !== data.alert_id)
        if (!stillActive) {
          const next = { ...s.cameras }
          delete next[data.camera_id]
          return { ...s, cameras: next }
        }
        return s
      })
      refreshCallbacksRef.current.forEach(fn => fn('acknowledge'))
    }
  }, [])

  const connectWS = useCallback(() => {
    const token = localStorage.getItem('sos_token')
    if (!token) return
    if (wsRef.current) wsRef.current.close()
    const ws = new WebSocket(WS_URL)
    wsRef.current = ws
    ws.onopen = () => {
      setWsConnected(true)
      pingRef.current = setInterval(() => { if (ws.readyState === WebSocket.OPEN) ws.send('ping') }, 15000)
    }
    ws.onmessage = e => handleWSMessage(JSON.parse(e.data))
    ws.onclose = () => {
      if (wsRef.current !== ws) return
      setWsConnected(false)
      clearInterval(pingRef.current)
      setTimeout(connectWS, 3000)
    }
  }, [handleWSMessage])

  async function loadUser() {
    const token = localStorage.getItem('sos_token')
    if (!token) return
    try {
      const stored = localStorage.getItem('sos_user')
      if (stored) setCurrentUser(JSON.parse(stored))
      const user = await api.getMe()
      setCurrentUser(user)
      localStorage.setItem('sos_user', JSON.stringify(user))
    } catch (_) {
      localStorage.removeItem('sos_token')
      localStorage.removeItem('sos_user')
      setCurrentUser(null)
      navigate('/login')
    }
  }

  async function refresh() {
    try {
      const data = await api.getAlerts({ acknowledged: false, limit: 100 })
      setActiveAlerts(data.alerts || [])
    } catch (_) {}
  }

  useEffect(() => {
    loadUser().then(() => {
      if (localStorage.getItem('sos_token')) {
        connectWS()
        refresh()
      }
    })
    return () => {
      wsRef.current?.close()
      clearInterval(pingRef.current)
    }
  }, [])

  // Re-connect when navigating away from login
  useEffect(() => {
    if (location.pathname !== '/login' && localStorage.getItem('sos_token') && !wsRef.current?.readyState) {
      connectWS()
    }
  }, [location.pathname])

  function logout() {
    localStorage.removeItem('sos_token')
    localStorage.removeItem('sos_user')
    setCurrentUser(null)
    wsRef.current?.close()
    navigate('/login')
  }

  async function acknowledgeRobberyAlert() {
    if (!activeRobberyAlert) return
    try {
      await api.acknowledgeAlert(activeRobberyAlert.id, 'Đã xử lý qua Monitor')
      setActiveAlerts(prev => prev.filter(a => a.id !== activeRobberyAlert.id))
      setActiveRobberyAlert(null)
    } catch (_) {}
  }

  const contextValue = {
    alertState,
    currentUser,
    refresh,
    activeAlerts,
    // Subscribe to WS-driven events; returns cleanup fn
    subscribeRefresh: (fn) => {
      refreshCallbacksRef.current.add(fn)
      return () => refreshCallbacksRef.current.delete(fn)
    },
  }

  // Lazy-load views
  const LoginView = React.lazy(() => import('./views/LoginView.jsx'))
  const DashboardView = React.lazy(() => import('./views/Dashboard.jsx'))
  const MapView = React.lazy(() => import('./views/MapView.jsx'))
  const AlertsView = React.lazy(() => import('./views/AlertsView.jsx'))
  const CamerasView = React.lazy(() => import('./views/CamerasView.jsx'))
  const UsersView = React.lazy(() => import('./views/UsersView.jsx'))

  return (
    <AppContext.Provider value={contextValue}>
      <div className="app-shell">
        {isLoginPage ? (
          <React.Suspense fallback={<div style={{ color: '#fff', padding: 20 }}>Đang tải...</div>}>
            <Routes>
              <Route path="/login" element={<LoginView onLogin={() => { connectWS(); refresh(); navigate('/dashboard') }} />} />
              <Route path="*" element={<Navigate to="/login" replace />} />
            </Routes>
          </React.Suspense>
        ) : (
          <>
            <Sidebar
              currentUser={currentUser}
              robberyCount={robberyCount}
              attentionCount={attentionCount}
              onLogout={logout}
            />
            <div className="content-area">
              <header className="topbar">
                <div className="topbar-left">
                  <h1 className="page-title">{pageTitle}</h1>
                </div>
                <div className="topbar-right">
                  <div className={`live-status${wsConnected ? ' active' : ''}`}>
                    <span className="live-dot"/>
                    <span className="text-xs">{wsConnected ? 'Live' : 'Offline'}</span>
                  </div>
                  <div className="header-stats">
                    {robberyCount > 0 && <div className="header-stat danger">🚨 {robberyCount} Cướp</div>}
                    {attentionCount > 0 && <div className="header-stat warning">⚠️ {attentionCount} Chú ý</div>}
                  </div>
                </div>
              </header>
              <main className="page-content">
                <React.Suspense fallback={<div style={{ color: 'var(--text-muted)', padding: 32 }}>Đang tải...</div>}>
                  <Routes>
                    <Route path="/" element={<Navigate to="/dashboard" replace />} />
                    <Route path="/dashboard" element={<PrivateRoute><DashboardView /></PrivateRoute>} />
                    <Route path="/map" element={<PrivateRoute><MapView /></PrivateRoute>} />
                    <Route path="/alerts" element={<PrivateRoute><AlertsView /></PrivateRoute>} />
                    <Route path="/cameras" element={<PrivateRoute><CamerasView /></PrivateRoute>} />
                    <Route path="/users" element={<PrivateRoute><UsersView /></PrivateRoute>} />
                    <Route path="/login" element={<Navigate to="/dashboard" replace />} />
                  </Routes>
                </React.Suspense>
              </main>
            </div>
          </>
        )}

        <RobberyModal
          alert={activeRobberyAlert}
          onAck={acknowledgeRobberyAlert}
          onDismiss={() => setActiveRobberyAlert(r => r ? { ...r, dismissed: true } : null)}
        />
        <AttentionToast
          alert={latestAttentionAlert}
          onDismiss={() => setLatestAttentionAlert(null)}
        />
      </div>
    </AppContext.Provider>
  )
}
