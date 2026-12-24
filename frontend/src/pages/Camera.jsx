/**
 * Trang xem trực tiếp một camera: phát luồng HLS bằng hls.js (xin token xem luồng trước),
 * bảng điểm rủi ro và các hành vi đang phát hiện (cập nhật qua WebSocket /ws/cameras/:id),
 * ảnh bằng chứng, nút báo động khẩn và nút xử lý cảnh báo đang mở của camera.
 */
import { useEffect, useRef, useState, useCallback } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import Hls from 'hls.js'
import { api, openCameraSocket, fetchThumbnail, getToken } from '../api'
import { Breadcrumb, ScoreMeter } from '../components/Common'
import { SeverityBadge } from '../components/StatusBadge'
import { EvidenceThumb, EvidenceLightbox, fmtTime } from '../components/EvidenceImage'

// Tải thông tin camera, mở WebSocket trạng thái và gắn trình phát HLS.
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
  // Trạng thái luồng video: connecting | playing | offline | error
  const [phase, setPhase] = useState('connecting')
  const [streamError, setStreamError] = useState(null)
  const [retryKey, setRetryKey] = useState(0)
  const [thumb, setThumb] = useState(null)
  const [zoomBehavior, setZoomBehavior] = useState(null)

  const loadActiveAlert = useCallback(() => {
    api.alerts({ camera_id: id, status: 'open', limit: 1 })
      .then((r) => setActiveAlert(r.alerts[0] || null))
      .catch(() => {})
  }, [id])

  useEffect(() => {
    setCamera(null)
    setPhase('connecting')
    setStreamError(null)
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

  // Luồng HLS — màn này là nơi DUY NHẤT mở HLS. Camera ngoại tuyến thì không
  // gọi stream, báo ngay "ngoại tuyến"; online thì xin token qua /stream rồi
  // phát bằng hls.js, có timeout + báo lỗi cụ thể thay vì treo "đang kết nối".
  // `online` đổi qua WebSocket camera_status → effect tự dựng/huỷ luồng.
  const online = camera ? !!camera.is_online : null
  useEffect(() => {
    if (online === null) return undefined
    if (!online) {
      setPhase('offline')
      return undefined
    }

    const video = videoRef.current
    let cancelled = false
    let timer = null
    setPhase('connecting')
    setStreamError(null)

    const fail = (msg) => {
      if (cancelled) return
      clearTimeout(timer)
      hlsRef.current?.destroy()
      hlsRef.current = null
      setStreamError(msg)
      setPhase('error')
    }
    const onPlaying = () => {
      if (cancelled) return
      clearTimeout(timer)
      setPhase('playing')
    }
    timer = setTimeout(
      () => fail('Không nhận được luồng video sau 15 giây. Camera có thể đang khởi động hoặc mất kết nối.'),
      15000,
    )
    video?.addEventListener('playing', onPlaying)

    async function attach() {
      try {
        const { token } = await api.cameraStreamToken(id)
        if (cancelled || !video) return
        const src = api.hlsPlaylistUrl(id, token)
        if (Hls.isSupported()) {
          const hls = new Hls({
            manifestLoadingMaxRetry: 2,
            manifestLoadingRetryDelay: 1000,
            // Segment .ts là đường dẫn tương đối (không mang ?token=) → gắn JWT vào header.
            xhrSetup: (xhr) => {
              const jwt = getToken()
              if (jwt) xhr.setRequestHeader('Authorization', `Bearer ${jwt}`)
            },
          })
          hlsRef.current = hls
          hls.on(Hls.Events.ERROR, (_e, data) => {
            if (!data.fatal) return
            if (data.type === Hls.ErrorTypes.NETWORK_ERROR) fail(`Không tải được luồng video (${data.details}). Luồng chưa sẵn sàng hoặc mất kết nối tới máy chủ.`)
            else if (data.type === Hls.ErrorTypes.MEDIA_ERROR) fail(`Lỗi giải mã video (${data.details}).`)
            else fail(`Lỗi phát video (${data.details}).`)
          })
          hls.loadSource(src)
          hls.attachMedia(video)
        } else if (video.canPlayType('application/vnd.apple.mpegurl')) {
          video.onerror = () => fail('Trình duyệt không phát được luồng video.')
          video.src = src
        } else {
          fail('Trình duyệt không hỗ trợ phát HLS.')
        }
      } catch (e) {
        fail(`Không xin được quyền xem luồng: ${e.message}`)
      }
    }
    attach()

    return () => {
      cancelled = true
      clearTimeout(timer)
      video?.removeEventListener('playing', onPlaying)
      hlsRef.current?.destroy()
      hlsRef.current = null
      if (video) {
        video.onerror = null
        video.removeAttribute('src')
        video.load()
      }
    }
  }, [id, online, retryKey])

  // Ngoại tuyến / lỗi luồng: lấy ảnh cuối cùng làm nền cho khung.
  useEffect(() => {
    if (phase !== 'offline' && phase !== 'error') return undefined
    let alive = true
    let url = null
    fetchThumbnail(id).then((t) => {
      if (!alive) { if (t) URL.revokeObjectURL(t.url); return }
      if (t) { url = t.url; setThumb(t) }
    })
    return () => {
      alive = false
      if (url) URL.revokeObjectURL(url)
      setThumb(null)
    }
  }, [phase, id])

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
            {phase === 'playing' && (
              <span style={{ position: 'absolute', top: 16, left: 16, zIndex: 2, background: 'var(--action)', color: '#FFFFFF', fontSize: 12, fontWeight: 700, borderRadius: 8, padding: '5px 10px', letterSpacing: '0.04em' }}>TRỰC TIẾP</span>
            )}
            <video ref={videoRef} autoPlay muted playsInline style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover', visibility: phase === 'playing' ? 'visible' : 'hidden' }} />
            {thumb && (phase === 'offline' || phase === 'error') && (
              <img src={thumb.url} alt="Ảnh cuối cùng của camera" style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover', opacity: 0.35 }} />
            )}
            {phase === 'connecting' && <ConnectingOverlay />}
            {phase === 'offline' && (
              <StatusOverlay
                title="Camera ngoại tuyến"
                detail={thumb ? 'Đang hiển thị ảnh cuối cùng. Luồng sẽ tự kết nối lại khi camera trực tuyến.' : 'Chưa nhận được tín hiệu. Luồng sẽ tự kết nối lại khi camera trực tuyến.'}
              />
            )}
            {phase === 'error' && (
              <StatusOverlay title="Không phát được video" detail={streamError} onRetry={() => setRetryKey((k) => k + 1)} />
            )}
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
              <div style={{ maxHeight: 380, overflowY: 'auto', display: 'flex', flexDirection: 'column' }}>
                {behaviors.map((b, i) => (
                  <div key={`${b.behavior}_${b.source}`} style={{ display: 'flex', gap: 12, alignItems: 'flex-start', fontSize: 14, padding: '10px 0', borderTop: i ? '1px solid #EEF2F7' : 'none' }}>
                    <EvidenceThumb b={b} onOpen={setZoomBehavior} />
                    <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 2 }}>
                      <span style={{ fontWeight: 600 }}>{b.label || b.behavior}</span>
                      <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                        {b.source === 'audio' ? 'Âm thanh' : 'Hình ảnh'}
                        {b.confidence != null && ` · ${Math.round(b.confidence * 100)}%`}
                        {b.evidence?.time && ` · ${fmtTime(b.evidence.time)}`}
                      </span>
                    </div>
                    <span style={{ fontWeight: 600 }}>+{b.score}</span>
                  </div>
                ))}
              </div>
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
      {/* Giữ nguyên bản đã bấm (không tự đổi khung khi status cập nhật) để xem ổn định. */}
      {zoomBehavior && <EvidenceLightbox b={zoomBehavior} onClose={() => setZoomBehavior(null)} />}
    </div>
  )
}

// Lớp phủ 'đang kết nối' khi luồng video chưa phát.
function ConnectingOverlay() {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 16, color: '#CBD5E1' }}>
      <div style={{ width: 48, height: 48, borderRadius: 999, border: '4px solid #1E293B', borderTopColor: '#60A5FA', animation: 'spin 1s linear infinite' }} />
      <span style={{ fontSize: 15, fontWeight: 500 }}>Đang kết nối luồng video…</span>
    </div>
  )
}

// Lớp phủ báo lỗi luồng video kèm nút thử lại.
function StatusOverlay({ title, detail, onRetry }) {
  return (
    <div role="status" style={{ position: 'relative', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 10, color: '#E2E8F0', textAlign: 'center', padding: '0 24px', maxWidth: 480 }}>
      <span style={{ fontSize: 18, fontWeight: 700 }}>{title}</span>
      {detail && <span style={{ fontSize: 14, color: '#CBD5E1' }}>{detail}</span>}
      {onRetry && (
        <button type="button" onClick={onRetry} className="btn" style={{ marginTop: 6, minHeight: 40, padding: '0 20px', border: 0, background: 'var(--action)', color: '#FFFFFF' }}>
          Thử lại
        </button>
      )}
    </div>
  )
}

// Tổng điểm rủi ro so với ngưỡng chú ý / cướp và số hành vi.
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

// Một ô số liệu trong bảng rủi ro.
function RiskCell({ label, value, highlight }) {
  return (
    <div style={{ background: highlight ? 'var(--action-bg)' : 'var(--bg-page)', borderRadius: 12, padding: 12, display: 'flex', flexDirection: 'column', gap: 2 }}>
      <span style={{ fontSize: 12, color: highlight ? 'var(--action-dark)' : '#64748B' }}>{label}</span>
      <span style={{ fontSize: 20, fontWeight: 700, color: highlight ? 'var(--action-dark)' : 'inherit' }}>{value}</span>
    </div>
  )
}

// Nút thao tác có kiểu màu.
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
