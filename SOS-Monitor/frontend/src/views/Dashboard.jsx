import React, { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { useApp } from '../App.jsx'

function formatTime(ts) {
  return new Date(ts * 1000).toLocaleString('vi-VN')
}

export default function Dashboard() {
  const [stats, setStats] = useState({})
  const [recentAlerts, setRecentAlerts] = useState([])
  const [cameras, setCameras] = useState([])
  const { subscribeRefresh } = useApp()

  async function loadData() {
    try {
      const [statsData, alertsData, camerasData] = await Promise.all([
        api.getStats(),
        api.getAlerts({ limit: 10 }),
        api.getCameras(),
      ])
      setStats(statsData)
      setRecentAlerts(alertsData.alerts || [])
      setCameras((camerasData.cameras || []).slice(0, 8))
    } catch (e) {
      console.error('Dashboard load error:', e)
    }
  }

  useEffect(() => {
    loadData()
    // Refresh when WS signals a new alert or acknowledgement — no polling interval needed
    const unsub = subscribeRefresh(() => loadData())
    return unsub
  }, [subscribeRefresh])

  return (
    <div className="dashboard">
      {/* Stat cards */}
      <div className="stats-grid">
        <div className="stat-card stat-robbery">
          <div className="stat-icon">🚨</div>
          <div className="stat-label">Báo động cướp</div>
          <div className="stat-value">{stats.alerts?.active_robbery || 0}</div>
          <div className="stat-sub">Chưa xử lý</div>
        </div>
        <div className="stat-card stat-attention">
          <div className="stat-icon">⚠️</div>
          <div className="stat-label">Cảnh báo chú ý</div>
          <div className="stat-value">{stats.alerts?.active_attention || 0}</div>
          <div className="stat-sub">Chưa xử lý</div>
        </div>
        <div className="stat-card stat-online">
          <div className="stat-icon">📡</div>
          <div className="stat-label">Camera trực tuyến</div>
          <div className="stat-value">{stats.cameras?.online || 0}</div>
          <div className="stat-sub">/ {stats.cameras?.total || 0} tổng</div>
        </div>
        <div className="stat-card stat-info">
          <div className="stat-icon">📋</div>
          <div className="stat-label">Cảnh báo hôm nay</div>
          <div className="stat-value">{stats.alerts?.today || 0}</div>
          <div className="stat-sub">{stats.alerts?.week || 0} tuần này</div>
        </div>
      </div>

      {/* Content grid */}
      <div className="content-grid">
        {/* Recent Alerts */}
        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Cảnh báo gần đây</h3>
            <Link to="/alerts" className="btn btn-ghost btn-sm">Xem tất cả →</Link>
          </div>
          {recentAlerts.length === 0 ? (
            <div className="empty-state"><p>✅ Không có cảnh báo gần đây</p></div>
          ) : (
            <div className="alerts-list">
              {recentAlerts.map(alert => (
                <div key={alert.id} className={`alert-row alert-row-${alert.level}`}>
                  <div className="alert-row-left">
                    <span className={`badge badge-${alert.level}`}>
                      {alert.level === 'robbery' ? '🚨 Cướp' : '⚠ Chú ý'}
                    </span>
                    <div className="alert-row-info">
                      <div className="alert-row-camera">{alert.camera_id}</div>
                      <div className="alert-row-time text-xs text-muted mono">{formatTime(alert.timestamp)}</div>
                    </div>
                  </div>
                  <div className="alert-row-right">
                    <span className="mono text-sm">{alert.score}pt</span>
                    {alert.is_acknowledged
                      ? <span className="badge badge-normal">✓ Đã xử lý</span>
                      : <span className="badge badge-robbery" style={{ fontSize: 10 }}>Đang hoạt động</span>
                    }
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Camera Status */}
        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Trạng thái Camera</h3>
            <Link to="/cameras" className="btn btn-ghost btn-sm">Quản lý →</Link>
          </div>
          <div className="camera-status-list">
            {cameras.map(cam => (
              <div key={cam.id} className="cam-status-item">
                <div className={`cam-status-dot ${cam.is_online ? 'online' : 'offline'}`}/>
                <div className="cam-status-info">
                  <div className="cam-status-name">{cam.name}</div>
                  <div className="cam-status-loc text-xs text-muted">{cam.location}</div>
                </div>
                <div className="cam-status-right">
                  {cam.active_alerts > 0
                    ? <span className="badge badge-robbery">{cam.active_alerts} báo động</span>
                    : cam.is_online
                    ? <span className="badge badge-normal">Online</span>
                    : <span className="badge" style={{ background: 'rgba(100,100,100,0.15)', color: '#666', border: '1px solid #333' }}>Offline</span>
                  }
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
