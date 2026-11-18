import React, { useState, useEffect, useCallback, useRef } from 'react'
import { api } from '../api.js'
import { AlertHlsPlayer } from '../App.jsx'

const LIMIT = 20

function formatTime(ts) { return new Date(ts * 1000).toLocaleString('vi-VN') }
function behaviorIcon(b) {
  const m = { physical_button: '🆘', weapon: '🔫', mask_backpack: '🎭', hands_up: '🙌', fear_crouch: '😱', threat_fight: '👊', person: '👤', gunshot: '💥', glass_break: '💢', screaming: '📣' }
  return m[b] || '⚠️'
}

export default function AlertsView() {
  const [alerts, setAlerts] = useState([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [offset, setOffset] = useState(0)
  const [filterLevel, setFilterLevel] = useState('')
  const [filterAck, setFilterAck] = useState('')
  const [filterCamera, setFilterCamera] = useState('')
  const [selectedAlert, setSelectedAlert] = useState(null)
  const [fullSnapshotUrl, setFullSnapshotUrl] = useState(null)
  const debounceRef = useRef(null)

  // Single source-of-truth loader — all params explicit, no stale closures
  const loadAlerts = useCallback(async (off) => {
    setLoading(true)
    try {
      const params = { limit: LIMIT, offset: off ?? 0 }
      if (filterLevel)   params.level = filterLevel
      if (filterAck !== '') params.acknowledged = filterAck
      if (filterCamera)  params.camera_id = filterCamera
      const data = await api.getAlerts(params)
      setAlerts(data.alerts || [])
      setTotal(data.total || 0)
    } catch (e) { console.error(e) }
    finally { setLoading(false) }
  }, [filterLevel, filterAck, filterCamera])
  // NOTE: offset is NOT in deps — we pass it explicitly to avoid stale closure

  // Initial load + re-load when filters change (reset to page 0)
  useEffect(() => {
    setOffset(0)
    loadAlerts(0)
  }, [filterLevel, filterAck, filterCamera])
  // eslint-disable-line react-hooks/exhaustive-deps — filterCamera is included above

  // Load new page when offset changes (but only if offset > 0 to avoid double-load on filter reset)
  useEffect(() => {
    if (offset > 0) loadAlerts(offset)
  }, [offset, loadAlerts])

  function debouncedLoad() {
    clearTimeout(debounceRef.current)
    debounceRef.current = setTimeout(() => { loadAlerts(0); setOffset(0) }, 400)
  }

  async function viewAlert(alert) {
    try { setSelectedAlert(await api.getAlert(alert.id)) }
    catch (_) { setSelectedAlert(alert) }
  }

  async function acknowledgeAlert(alert) {
    try { await api.acknowledgeAlert(alert.id); await loadAlerts(offset) } catch (_) {}
  }

  async function acknowledgeFromModal() {
    if (!selectedAlert) return
    try {
      await api.acknowledgeAlert(selectedAlert.id)
      setSelectedAlert(s => ({ ...s, is_acknowledged: true }))
      await loadAlerts(offset)
    } catch (_) {}
  }

  return (
    <div className="alerts-view">
      {/* Filters */}
      <div className="filters-bar">
        <div className="filters-left">
          <select className="form-select filter-select" value={filterLevel} onChange={e => setFilterLevel(e.target.value)}>
            <option value="">Tất cả mức độ</option>
            <option value="robbery">🚨 Báo động cướp</option>
            <option value="attention">⚠️ Cảnh báo chú ý</option>
          </select>
          <select className="form-select filter-select" value={filterAck} onChange={e => setFilterAck(e.target.value)}>
            <option value="">Tất cả trạng thái</option>
            <option value="false">Chưa xử lý</option>
            <option value="true">Đã xử lý</option>
          </select>
          <input
            className="form-input filter-search"
            placeholder="Tìm theo camera ID..."
            value={filterCamera}
            onChange={e => { setFilterCamera(e.target.value); debouncedLoad() }}
          />
        </div>
        <div className="filters-right">
          <span className="text-sm text-muted">{total} cảnh báo</span>
          <button className="btn btn-ghost btn-sm" onClick={() => loadAlerts()}>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M23 4v6h-6"/><path d="M1 20v-6h6"/>
              <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>
            </svg>
            Tải lại
          </button>
        </div>
      </div>

      {/* Table */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div className="table-wrapper">
          <table className="data-table">
            <thead>
              <tr>
                <th>Mức độ</th><th>Camera</th><th>Điểm</th>
                <th>Hành vi phát hiện</th><th>Thời gian</th>
                <th>Trạng thái</th><th>Hành động</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan="7" style={{ textAlign: 'center', padding: 32, color: 'var(--text-muted)' }}>Đang tải...</td></tr>
              ) : alerts.length === 0 ? (
                <tr><td colSpan="7" style={{ textAlign: 'center', padding: 32, color: 'var(--text-muted)' }}>✅ Không có cảnh báo nào</td></tr>
              ) : alerts.map(alert => (
                <tr key={alert.id}>
                  <td><span className={`badge badge-${alert.level}`}>{alert.level === 'robbery' ? '🚨 Cướp' : '⚠ Chú ý'}</span></td>
                  <td className="cell-primary mono">{alert.camera_id}</td>
                  <td><span className={`score-chip mono score-${alert.level}`}>{alert.score}pt</span></td>
                  <td>
                    <div className="behaviors-cell">
                      {(alert.behaviors || []).slice(0, 3).map((b, i) => (
                        <span key={`${b.behavior}-${i}`} className="behavior-tag">{behaviorIcon(b.behavior)} {b.label}</span>
                      ))}
                      {(alert.behaviors || []).length > 3 && <span className="text-muted text-xs">+{alert.behaviors.length - 3} khác</span>}
                    </div>
                  </td>
                  <td className="mono text-xs text-muted" style={{ whiteSpace: 'nowrap' }}>{formatTime(alert.timestamp)}</td>
                  <td>
                    {alert.is_acknowledged
                      ? <span className="badge badge-normal">✓ Đã xử lý</span>
                      : <span className="badge badge-robbery" style={{ animation: 'pulse-badge 1.2s infinite' }}>● Hoạt động</span>
                    }
                  </td>
                  <td>
                    <div className="action-btns">
                      <button className="btn btn-xs btn-ghost" onClick={() => viewAlert(alert)}>👁 Xem</button>
                      {!alert.is_acknowledged && (
                        <button className="btn btn-xs btn-success" onClick={() => acknowledgeAlert(alert)}>✓ Xử lý</button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {total > LIMIT && (
          <div className="pagination">
            <button className="btn btn-ghost btn-sm" disabled={offset === 0} onClick={() => setOffset(o => Math.max(0, o - LIMIT))}>← Trước</button>
            <span className="text-sm text-muted">{offset + 1} – {Math.min(offset + LIMIT, total)} / {total}</span>
            <button className="btn btn-ghost btn-sm" disabled={offset + LIMIT >= total} onClick={() => setOffset(o => o + LIMIT)}>Sau →</button>
          </div>
        )}
      </div>

      {/* Alert Detail Modal */}
      {selectedAlert && (
        <div className="modal-overlay" onClick={e => e.target === e.currentTarget && setSelectedAlert(null)}>
          <div className="modal-box alert-detail-modal">
            <div className="modal-header">
              <div>
                <h3 className="modal-title">Chi tiết cảnh báo</h3>
                <div className="modal-subtitle mono text-sm text-muted">{selectedAlert.id}</div>
              </div>
              <button className="btn btn-icon btn-ghost" onClick={() => setSelectedAlert(null)}>✕</button>
            </div>
            <div className="modal-body">
              <div className="detail-row">
                <span className={`badge badge-${selectedAlert.level}`}>
                  {selectedAlert.level === 'robbery' ? '🚨 Báo động cướp' : '⚠ Cảnh báo chú ý'}
                </span>
                <span className={`score-chip mono score-${selectedAlert.level}`}>{selectedAlert.score} điểm</span>
                <span className="text-sm text-muted mono">{formatTime(selectedAlert.timestamp)}</span>
              </div>
              <div className="detail-section">
                <h4 className="detail-label">Hành vi phát hiện</h4>
                <div className="detail-behaviors">
                  {(selectedAlert.behaviors || []).map((b, i) => (
                    <div key={`${b.behavior}-${i}`} className="detail-behavior">
                      <span className="db-icon">{behaviorIcon(b.behavior)}</span>
                      <div className="db-info">
                        <div>{b.label}</div>
                        <div className="text-xs text-muted">
                          {b.source === 'image' ? '🎥 Hình ảnh' : '🔊 Âm thanh'} · Độ tin cậy: {Math.round(b.confidence * 100)}%
                        </div>
                      </div>
                      <span className="db-score mono">+{b.score}</span>
                    </div>
                  ))}
                </div>
              </div>
              {selectedAlert.snapshots?.length > 0 && (
                <div className="detail-section">
                  <h4 className="detail-label">Hình ảnh lúc cảnh báo ({selectedAlert.snapshots.length})</h4>
                  <div className="snapshots-grid">
                    {selectedAlert.snapshots.map((snap, i) => (
                      <img key={i} src={snap} className="snapshot-img" alt="Snapshot" onClick={() => setFullSnapshotUrl(snap)} />
                    ))}
                  </div>
                </div>
              )}
              {(selectedAlert.hls_url || selectedAlert.stream_url) && (
                <div className="detail-section">
                  <h4 className="detail-label" style={{ marginBottom: 8 }}>
                    📡 Live Stream <span className="text-xs text-muted">(hết hạn: {formatTime(selectedAlert.stream_expires_at)})</span>
                  </h4>
                  <div className="ap-stream" style={{ padding: 0 }}>
                    <AlertHlsPlayer
                      hlsUrl={selectedAlert.hls_url || selectedAlert.stream_url}
                      fallbackUrl={selectedAlert.snapshot_url}
                      expiresAt={selectedAlert.stream_expires_at}
                    />
                  </div>
                </div>
              )}
            </div>
            <div className="modal-footer">
              <button className="btn btn-ghost" onClick={() => setSelectedAlert(null)}>Đóng</button>
              {!selectedAlert.is_acknowledged && (
                <button className="btn btn-success" onClick={acknowledgeFromModal}>✅ Xác nhận đã xử lý</button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Snapshot viewer */}
      {fullSnapshotUrl && (
        <div className="modal-overlay" style={{ zIndex: 9999 }} onClick={() => setFullSnapshotUrl(null)}>
          <img src={fullSnapshotUrl} style={{ maxWidth: '90vw', maxHeight: '90vh', borderRadius: 8 }} alt="Snapshot full" />
        </div>
      )}
    </div>
  )
}
