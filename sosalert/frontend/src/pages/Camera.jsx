import { useEffect, useRef, useState, useCallback } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import Hls from 'hls.js'
import { api, openCameraSocket } from '../api'
import { Breadcrumb, ScoreMeter } from '../components/Common'
import { SeverityBadge } from '../components/StatusBadge'

export default function CameraPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const [camera, setCamera] = useState(null)
  const [config, setConfig] = useState(null)
  const [status, setStatus] = useState(null)
  const [activeAlert, setActiveAlert] = useState(null)
  const [error, setError] = useState(null)
  const [actionBusy, setActionBusy] = useState(false)
  const videoRef = useRef(null)
  const hlsRef = useRef(null)

  const loadActiveAlert = useCallback(() => {
    api.alerts({ camera_id: id, status: 'open', limit: 1 })
      .then((r) => setActiveAlert(r.alerts[0] || null))
      .catch(() => {})
  }, [id])

  useEffect(() => {
    setCamera(null)
    api.camera(id).then(setCamera).catch((e) => setError(e.message))
    api.cameraConfig(id).then(setConfig).catch(() => {})
    api.cameraStatus(id).then(setStatus).catch(() => {})
    loadActiveAlert()
  }, [id, loadActiveAlert])

  // Cập nhật trực tiếp qua WebSocket theo camera — điểm/hành vi/trạng thái.
  useEffect(() => {
    const ws = openCameraSocket(id, (msg) => {
      if (msg.type === 'status' || msg.type === 'score_update') setStatus((s) => ({ ...s, ...msg }))
      if (msg.type === 'camera_status') setCamera((c) => (c ? { ...c, is_online: msg.is_online } : c))
    })
    return () => ws.close()
  }, [id])

  // Kênh camera không phát new_alert — dùng polling nhẹ để activeAlert không
  // trễ quá lâu so với báo động thật.
  useEffect(() => {
    const t = setInterval(() => {
      api.cameraStatus(id).then(setStatus).catch(() => {})
      loadActiveAlert()
    }, 8000)
    return () => clearInterval(t)
  }, [id, loadActiveAlert])

  // HLS: mint stream token rồi gắn vào hls.js. Có thể endpoint /stream-token
  // hoặc /hls chưa tồn tại (agent khác đang làm song song) — xuống trạng thái
  // "đang kết nối" một cách yên lặng thay vì vỡ trang.
  useEffect(() => {
    let cancelled = false
    async function attach() {
      if (!videoRef.current) return
      try {
        const { token } = await api.cameraStreamToken(id)
        const src = api.hlsPlaylistUrl(id, token)
        if (cancelled) return
        if (Hls.isSupported()) {
          const hls = new Hls()
          hlsRef.current = hls
          hls.loadSource(src)
          hls.attachMedia(videoRef.current)
          hls.on(Hls.Events.ERROR, () => { /* giữ trạng thái "đang kết nối" — không có luồng thật chưa */ })
        } else if (videoRef.current.canPlayType('application/vnd.apple.mpegurl')) {
          videoRef.current.src = src
        }
      } catch {
        /* endpoint luồng chưa sẵn sàng — giữ khung "đang kết nối" */
      }
    }
    attach()
    return () => {
      cancelled = true
      hlsRef.current?.destroy()
      hlsRef.current = null
    }
  }, [id])

  async function runAction(fn) {
    setActionBusy(true)
    try {
      await fn()
      loadActiveAlert()
    } catch (e) {
      window.alert(e.message)
    } finally {
      setActionBusy(false)
    }
  }

  async function onPanic() {
    if (!window.confirm('Xác nhận kích hoạt báo động cướp từ nút bấm?')) return
    await runAction(() => api.cameraPanic(id))
  }

  if (error) return <div style={{ padding: 40, color: 'var(--danger-text)' }}>Lỗi tải dữ liệu: {error}</div>
  if (!camera) return <div style={{ padding: 40, color: 'var(--text-secondary)' }}>Đang tải…</div>

  const score = status?.current_score ?? status?.score ?? 0
  const thresholds = config?.thresholds || { attention: 8, robbery: 10 }
  const behaviors = status?.active_behaviors || status?.behaviors || []
  const wsConnected = status?.has_worker !== false
  const rtspOnline = camera.is_online

  return (
    <div style={{ display: 'flex', flexDirection: 'column' }}>
      <header style={{
        display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 16, padding: '16px 32px',
        background: '#FFFFFF', borderBottom: '1px solid var(--border-card)',
      }}>
        <button type="button" aria-label={`Quay lại ${camera.store_name || 'cửa hàng'}`} onClick={() => navigate(camera.store_id ? `/stores/${camera.store_id}` : '/stores')}
          style={{ width: 44, height: 44, borderRadius: 12, border: '1px solid var(--border-card)', background: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#334155', cursor: 'pointer' }}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M19 12H5M11 6l-6 6 6 6" /></svg>
        </button>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2, flex: '1 1 240px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700 }}>{camera.name}</h1>
            <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--action-dark)', background: 'var(--action-bg)', borderRadius: 8, padding: '3px 8px' }}>{camera.id}</span>
            <span style={{
              display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13, fontWeight: 600, color: rtspOnline ? 'var(--ok-text-dark)' : '#475569',
              background: rtspOnline ? 'var(--ok-bg)' : '#F1F5F9', borderRadius: 999, padding: '4px 10px',
            }}>
              <span style={{ width: 8, height: 8, borderRadius: 999, background: rtspOnline ? 'var(--ok-dot)' : 'var(--offline-dot)' }} />
              {rtspOnline ? 'Trực tuyến' : 'Ngoại tuyến'}
            </span>
          </div>
          {camera.store_name && (
            <button type="button" onClick={() => navigate(`/stores/${camera.store_id}`)} style={{ background: 'none', border: 0, padding: '4px 0', cursor: 'pointer', fontSize: 14, fontWeight: 600, color: 'var(--action-dark)', textAlign: 'left' }}>
              {camera.store_name}
            </button>
          )}
        </div>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 6, background: 'var(--ok-bg)', border: '1px solid var(--ok-border)', borderRadius: 14, padding: '8px 16px' }}>
          <span style={{ fontSize: 24, fontWeight: 700, color: 'var(--ok-text-dark)', lineHeight: 1 }}>{score}</span>
          <span style={{ fontSize: 13, color: 'var(--ok-text-dark)' }}>điểm</span>
        </div>
      </header>

      <div style={{ flex: 1, display: 'flex', flexWrap: 'wrap', gap: 24, padding: '24px 32px 40px', alignItems: 'flex-start' }}>
        <section style={{ flex: '999 1 560px', minWidth: 0, display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div style={{ position: 'relative', background: 'var(--video-frame)', borderRadius: 20, overflow: 'hidden', aspectRatio: '16/9', minHeight: 320, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <span style={{ position: 'absolute', top: 16, left: 16, background: 'var(--action)', color: '#FFFFFF', fontSize: 12, fontWeight: 700, borderRadius: 8, padding: '5px 10px', letterSpacing: '0.04em' }}>TRỰC TIẾP</span>
            <video ref={videoRef} autoPlay muted playsInline style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover' }} />
            <ConnectingOverlay />
          </div>

          <ScoreMeter score={score} attentionThreshold={thresholds.attention} robberyThreshold={thresholds.robbery} />
        </section>

        <aside style={{ flex: '1 1 360px', maxWidth: 460, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 16 }}>
          <RiskSummary score={score} thresholds={thresholds} behaviors={behaviors} />

          <div className="card" style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 12 }}>
            <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Hành vi phát hiện</h2>
            {behaviors.length === 0 ? (
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 6, padding: '20px 8px', background: '#F8FAFC', borderRadius: 14, textAlign: 'center' }}>
                <span style={{ fontSize: 14, fontWeight: 600, color: '#334155' }}>Chưa có hành vi nghi ngờ</span>
                <span style={{ fontSize: 13, color: '#64748B' }}>Các sự kiện được nhận diện sẽ hiện ở đây, kèm số điểm đóng góp.</span>
              </div>
            ) : (
              behaviors.map((b, i) => (
                <div key={i} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 14, padding: '8px 0', borderTop: i ? '1px solid #EEF2F7' : 'none' }}>
                  <span>{b.label || b.behavior}</span>
                  <span style={{ fontWeight: 600 }}>+{b.score}</span>
                </div>
              ))
            )}
          </div>

          {activeAlert && (
            <div className="card" style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Cảnh báo đang mở</h2>
                <SeverityBadge severity={activeAlert.severity} label={activeAlert.severity_label} />
              </div>
              <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                Trạng thái: {activeAlert.status} · {new Date(activeAlert.timestamp * 1000).toLocaleTimeString('vi-VN')}
              </span>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                {activeAlert.status === 'new' && (
                  <ActionButton onClick={() => runAction(() => api.reviewAlert(activeAlert.id))} disabled={actionBusy}>Nhận xử lý</ActionButton>
                )}
                {(activeAlert.status === 'new' || activeAlert.status === 'reviewing') && (
                  <ActionButton onClick={() => runAction(() => api.confirmAlert(activeAlert.id))} disabled={actionBusy}>Xác nhận</ActionButton>
                )}
                {(activeAlert.status === 'new' || activeAlert.status === 'reviewing') && (
                  <ActionButton variant="muted" onClick={() => runAction(() => api.falseAlarm(activeAlert.id))} disabled={actionBusy}>Báo nhầm</ActionButton>
                )}
                <ActionButton variant="ok" onClick={() => runAction(() => api.resolveAlert(activeAlert.id))} disabled={actionBusy}>Đã xử lý</ActionButton>
              </div>
            </div>
          )}

          <button type="button" onClick={onPanic} disabled={actionBusy} className="btn" style={{
            minHeight: 56, borderRadius: 16, border: 0, background: 'var(--danger-button)', color: '#FFFFFF',
            fontWeight: 700, fontSize: 16, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 10,
          }}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6l8-3zM12 8v5M12 16v.01" /></svg>
            Báo động cướp từ nút bấm
          </button>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px 20px', fontSize: 13, color: '#64748B', padding: '0 4px' }}>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <span style={{ width: 8, height: 8, borderRadius: 999, background: wsConnected ? 'var(--ok-dot)' : 'var(--offline-dot)' }} />
              WebSocket: {wsConnected ? 'đã kết nối' : 'mất kết nối'}
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <span style={{ width: 8, height: 8, borderRadius: 999, background: rtspOnline ? 'var(--ok-dot)' : 'var(--offline-dot)' }} />
              RTSP: {rtspOnline ? 'trực tuyến' : 'ngoại tuyến'}
            </span>
          </div>
        </aside>
      </div>
    </div>
  )
}

function ConnectingOverlay() {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 16, color: '#CBD5E1' }}>
      <div style={{ width: 48, height: 48, borderRadius: 999, border: '4px solid #1E293B', borderTopColor: '#60A5FA', animation: 'spin 1s linear infinite' }} />
      <span style={{ fontSize: 15, fontWeight: 500 }}>Đang kết nối luồng video…</span>
    </div>
  )
}

function RiskSummary({ score, thresholds, behaviors }) {
  const normal = score < thresholds.attention
  const imageScore = behaviors.filter((b) => b.source === 'image').reduce((s, b) => s + (b.score || 0), 0)
  const audioScore = behaviors.filter((b) => b.source === 'audio').reduce((s, b) => s + (b.score || 0), 0)
  return (
    <div className="card" style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
        <div style={{ width: 48, height: 48, borderRadius: 14, background: normal ? 'var(--ok-bg)' : 'var(--danger-bg)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          {normal ? (
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="var(--ok-text-dark)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
          ) : (
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="var(--danger-text)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 9v4M12 17v.01" /><circle cx="12" cy="12" r="9" /></svg>
          )}
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <span style={{ fontSize: 18, fontWeight: 700 }}>{normal ? 'Bình thường' : 'Có dấu hiệu bất thường'}</span>
          <span style={{ fontSize: 14, color: '#64748B' }}>
            {normal ? 'Chưa phát hiện dấu hiệu bất thường' : `Điểm hiện tại ${score}, ngưỡng chú ý ${thresholds.attention}`}
          </span>
        </div>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0,1fr))', gap: 10 }}>
        <RiskCell label="Hình ảnh" value={imageScore} />
        <RiskCell label="Âm thanh" value={audioScore} />
        <RiskCell label="Tổng" value={score} highlight />
      </div>
    </div>
  )
}

function RiskCell({ label, value, highlight }) {
  return (
    <div style={{ background: highlight ? 'var(--action-bg)' : 'var(--bg-page)', borderRadius: 12, padding: 12, display: 'flex', flexDirection: 'column', gap: 2 }}>
      <span style={{ fontSize: 12, color: highlight ? 'var(--action-dark)' : '#64748B' }}>{label}</span>
      <span style={{ fontSize: 20, fontWeight: 700, color: highlight ? 'var(--action-dark)' : 'inherit' }}>{value}</span>
    </div>
  )
}

function ActionButton({ children, onClick, disabled, variant }) {
  const styles = {
    default: { background: 'var(--action)', color: '#fff' },
    ok: { background: 'var(--ok-dot)', color: '#fff' },
    muted: { background: '#F1F5F9', color: '#334155' },
  }
  return (
    <button type="button" onClick={onClick} disabled={disabled} className="btn" style={{
      minHeight: 40, padding: '0 14px', border: 0, ...styles[variant || 'default'],
      opacity: disabled ? 0.6 : 1,
    }}>
      {children}
    </button>
  )
}
