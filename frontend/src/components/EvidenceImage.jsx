import { useEffect, useState } from 'react'
import { fetchEvidenceImage } from '../api'

// Ảnh bằng chứng của một hành vi + khung bbox vẽ ĐÈ bằng SVG (toạ độ pixel của
// khung gốc, viewBox = kích thước khung) nên co giãn không bị méo. Ảnh trả về từ
// backend là khung GỐC, không "burn" bbox.

const COLOR_BEHAVIOR = '#F97316' // cam: hành vi
const COLOR_WEAPON = '#DC2626'   // đỏ: vũ khí
const COLOR_ACTOR = '#DC2626'    // đỏ: tác nhân (người thực hiện)

// Danh sách khung cần vẽ của một hành vi: vùng hành vi + (nếu có) người thực hiện.
export function evidenceBoxes(b) {
  const ev = b.evidence
  if (!ev) return []
  const boxes = []
  const sameBox = ev.bbox && ev.actor_bbox && ev.bbox.join() === ev.actor_bbox.join()
  if (ev.actor_bbox) boxes.push({ box: ev.actor_bbox, color: COLOR_ACTOR, label: 'Tác nhân', width: 3 })
  if (ev.bbox && !sameBox) {
    boxes.push({ box: ev.bbox, color: b.behavior === 'weapon' ? COLOR_WEAPON : COLOR_BEHAVIOR, label: b.label || b.behavior, width: 2.5 })
  }
  return boxes
}

// Ô xám khi chưa có ảnh bằng chứng.
function Placeholder({ title = 'Chưa có ảnh bằng chứng' }) {
  return (
    <div title={title} style={{
      width: '100%', height: '100%', minHeight: 40, background: '#EEF2F7', color: '#94A3B8',
      display: 'flex', alignItems: 'center', justifyContent: 'center', borderRadius: 8,
    }}>
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <rect x="3" y="4" width="18" height="16" rx="2" /><circle cx="9" cy="10" r="1.8" /><path d="M21 16l-5-5-8 8" />
      </svg>
    </div>
  )
}

// Ảnh + overlay bbox. `labels`: hiện nhãn cạnh khung (bản phóng to).
export function EvidenceFrame({ b, size = 'thumb', labels = false }) {
  const ev = b.evidence
  const [src, setSrc] = useState(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let alive = true
    setFailed(false)
    if (!ev?.url) { setSrc(null); return undefined }
    fetchEvidenceImage(ev.url, size).then((u) => { if (!alive) return; if (u) setSrc(u); else setFailed(true) })
    return () => { alive = false }
    // Chỉ tải lại khi khung mới (v trong url đổi); giữ ảnh cũ trong lúc chờ để không nhấp nháy.
  }, [ev?.url, size])

  if (!ev || failed) return <Placeholder title={failed ? 'Không tải được ảnh' : undefined} />
  const { frame_w: fw, frame_h: fh } = ev
  const boxes = evidenceBoxes(b)

  return (
    <div style={{ position: 'relative', width: '100%', aspectRatio: `${fw} / ${fh}`, background: '#E2E8F0', borderRadius: 8, overflow: 'hidden' }}>
      {src && <img src={src} alt={`Ảnh bằng chứng: ${b.label || b.behavior}`} draggable={false} style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', display: 'block' }} />}
      <svg viewBox={`0 0 ${fw} ${fh}`} preserveAspectRatio="none" aria-hidden="true" style={{ position: 'absolute', inset: 0, width: '100%', height: '100%' }}>
        {boxes.map((bx, i) => (
          <rect key={i} x={bx.box[0]} y={bx.box[1]} width={Math.max(1, bx.box[2] - bx.box[0])} height={Math.max(1, bx.box[3] - bx.box[1])}
            fill="none" stroke={bx.color} strokeWidth={bx.width} vectorEffect="non-scaling-stroke" />
        ))}
      </svg>
      {labels && boxes.map((bx, i) => {
        const top = (bx.box[1] / fh) * 100
        return (
          <span key={i} style={{
            position: 'absolute', left: `${(bx.box[0] / fw) * 100}%`, top: `${top}%`,
            transform: top < 8 ? 'translateY(2px)' : 'translateY(-100%)',
            background: bx.color, color: '#fff', fontSize: 12, fontWeight: 600, padding: '1px 6px', borderRadius: 4, whiteSpace: 'nowrap', maxWidth: '90%', overflow: 'hidden', textOverflow: 'ellipsis',
          }}>{bx.label}</span>
        )
      })}
    </div>
  )
}

// Thumbnail 96px bấm được → mở phóng to.
export function EvidenceThumb({ b, onOpen }) {
  const has = !!b.evidence
  return (
    <button type="button" disabled={!has} onClick={() => onOpen(b)} aria-label={has ? `Xem ảnh bằng chứng: ${b.label || b.behavior}` : 'Chưa có ảnh bằng chứng'}
      style={{ flex: '0 0 96px', width: 96, padding: 0, border: 0, background: 'transparent', cursor: has ? 'zoom-in' : 'default', alignSelf: 'flex-start' }}>
      <EvidenceFrame b={b} size="thumb" />
    </button>
  )
}

const fmtTime = (t) => (t ? new Date(t * 1000).toLocaleTimeString('vi-VN', { hour12: false }) : '—')

// Lightbox: ảnh lớn giữ nguyên bbox + chú thích. Esc / bấm nền để đóng.
export function EvidenceLightbox({ b, onClose }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])
  if (!b) return null
  const ev = b.evidence
  const conf = Math.round((ev?.confidence ?? b.confidence ?? 0) * 100)

  return (
    <div role="dialog" aria-modal="true" aria-label={`Ảnh bằng chứng: ${b.label || b.behavior}`} onClick={onClose} style={{
      position: 'fixed', inset: 0, zIndex: 1000, background: 'rgba(15,23,42,0.78)', display: 'flex',
      alignItems: 'center', justifyContent: 'center', padding: 24,
    }}>
      <div onClick={(e) => e.stopPropagation()} style={{
        background: '#fff', borderRadius: 16, padding: 16, width: 'min(960px, 100%)', maxHeight: '100%', overflow: 'auto',
        display: 'flex', flexDirection: 'column', gap: 12,
      }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
          <h3 style={{ margin: 0, fontSize: 18, fontWeight: 700 }}>{b.label || b.behavior}</h3>
          <button type="button" onClick={onClose} aria-label="Đóng" className="btn" style={{ minHeight: 40, padding: '0 16px', border: '1px solid var(--border-field)', background: '#fff' }}>Đóng</button>
        </div>
        <EvidenceFrame b={b} size="full" labels />
        <dl style={{ margin: 0, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: '8px 16px', fontSize: 14 }}>
          <div><dt style={{ color: 'var(--text-secondary)', fontSize: 12 }}>Độ tin cậy</dt><dd style={{ margin: 0, fontWeight: 700 }}>{conf}%</dd></div>
          <div><dt style={{ color: 'var(--text-secondary)', fontSize: 12 }}>Thời điểm</dt><dd style={{ margin: 0, fontWeight: 700 }}>{fmtTime(ev?.time)}</dd></div>
          <div><dt style={{ color: 'var(--text-secondary)', fontSize: 12 }}>Điểm cộng</dt><dd style={{ margin: 0, fontWeight: 700 }}>+{b.score}</dd></div>
        </dl>
        <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', fontSize: 12, color: '#475569' }}>
          {evidenceBoxes(b).map((bx, i) => (
            <span key={i} style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <span style={{ width: 12, height: 12, border: `2px solid ${bx.color}`, borderRadius: 2 }} />{bx.label}
            </span>
          ))}
        </div>
      </div>
    </div>
  )
}

export { fmtTime }
