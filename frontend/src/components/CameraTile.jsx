/**
 * Ô xem trước một camera trong lưới camera: ảnh thu nhỏ làm mới định kỳ, tên, trạng thái online
 * và số cảnh báo đang mở; bấm vào để mở trang xem trực tiếp.
 */
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { fetchThumbnail } from '../api'

const THUMB_POLL_MS = 8000

// Ảnh xem trước làm mới định kỳ (KHÔNG mở HLS ở lưới). Dừng khi tab ẩn / unmount.
// Khi 404 hoặc lỗi mà đã có ảnh trước đó thì giữ ảnh cũ; chưa có ảnh nào thì `failed`.
function useThumbnail(cameraId) {
  const [thumb, setThumb] = useState(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let alive = true
    let timer = null
    let current = null
    let ctrl = null

    async function load() {
      ctrl = new AbortController()
      const t = await fetchThumbnail(cameraId, { signal: ctrl.signal })
      if (!alive) { if (t) URL.revokeObjectURL(t.url); return }
      if (t) {
        const old = current
        current = t.url
        setThumb(t)
        setFailed(false)
        if (old) URL.revokeObjectURL(old)
      } else if (!current) {
        setFailed(true)
      }
    }
    async function tick() {
      if (!document.hidden) await load()
      if (alive) timer = setTimeout(tick, THUMB_POLL_MS)
    }
    function onVisibility() {
      if (!document.hidden) { clearTimeout(timer); tick() }
    }

    tick()
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      alive = false
      clearTimeout(timer)
      ctrl?.abort()
      document.removeEventListener('visibilitychange', onVisibility)
      if (current) URL.revokeObjectURL(current)
    }
  }, [cameraId])

  return { thumb, failed }
}

// Ô camera: ảnh xem trước + thông tin trạng thái.
export default function CameraTile({ camera, aspect = '16/10' }) {
  const { thumb, failed } = useThumbnail(camera.id)
  const hasAlert = (camera.open_alerts || 0) > 0
  const offline = !camera.online && camera.online !== undefined ? true : !camera.is_online
  const label = hasAlert
    ? `${camera.open_alerts} báo động`
    : offline ? 'NGOẠI TUYẾN' : 'TRỰC TIẾP'
  const badgeBg = hasAlert ? 'var(--danger-button)' : offline ? 'var(--offline-bg)' : 'var(--action)'

  return (
    <Link
      to={`/cameras/${camera.id}`}
      className="tile"
      style={{
        position: 'relative', display: 'block', aspectRatio: aspect, borderRadius: 14,
        overflow: 'hidden', background: `linear-gradient(160deg, var(--tile-grad-start), var(--tile-grad-end))`,
        boxShadow: hasAlert ? '0 0 0 2px var(--danger-button)' : 'none',
        opacity: offline ? 0.75 : 1,
      }}
    >
      {thumb && (
        <img
          src={thumb.url}
          alt={`Ảnh xem trước ${camera.name}`}
          style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover' }}
        />
      )}
      {!thumb && (
        <div style={{ position: 'absolute', inset: 0, display: 'flex', flexDirection: 'column', gap: 8, alignItems: 'center', justifyContent: 'center' }}>
          <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="#64748B" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <rect x="2" y="6" width="14" height="12" rx="3" /><path d="M16 10l6-3v10l-6-3" />
          </svg>
          {failed && <span style={{ fontSize: 12, color: '#94A3B8' }}>Chưa có ảnh xem trước</span>}
        </div>
      )}
      {thumb?.source === 'alert' && (
        <span style={{
          position: 'absolute', top: 10, right: 10, fontSize: 11, fontWeight: 600, borderRadius: 6,
          padding: '3px 8px', color: '#FFFFFF', background: 'rgba(2,6,23,0.7)',
        }}>Ảnh cảnh báo gần nhất</span>
      )}
      <span style={{
        position: 'absolute', top: 10, left: 10, fontSize: 11, fontWeight: 700, borderRadius: 6,
        padding: '3px 8px', color: '#FFFFFF', background: badgeBg,
      }}>{label}</span>
      <div style={{
        position: 'absolute', left: 0, right: 0, bottom: 0, padding: '10px 12px',
        background: 'linear-gradient(0deg, rgba(2,6,23,0.85), rgba(2,6,23,0))',
        display: 'flex', flexDirection: 'column', gap: 1,
      }}>
        <span style={{ fontSize: 13, fontWeight: 600, color: '#FFFFFF' }}>{camera.name}</span>
        <span style={{ fontSize: 12, color: '#CBD5E1' }}>
          {camera.store_name || camera.location || ''}
        </span>
      </div>
    </Link>
  )
}
