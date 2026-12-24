/**
 * Huy hiệu màu cho trạng thái (online/offline, mở/đã xử lý...) và mức nghiêm trọng 1-3.
 */
const PRESETS = {
  alarm: { bg: 'var(--danger-bg)', color: 'var(--danger-text)', label: 'Có báo động' },
  fault: { bg: 'var(--warn-bg)', color: 'var(--warn-text)', label: 'Camera lỗi' },
  ok: { bg: 'var(--ok-bg)', color: 'var(--ok-text)', label: 'Bình thường' },
  offline: { bg: '#F1F5F9', color: '#475569', label: 'Ngoại tuyến' },
  active: { bg: 'var(--danger-bg)', color: 'var(--danger-text)', label: 'Đang hoạt động' },
  resolved: { bg: 'var(--ok-bg)', color: 'var(--ok-text)', label: 'Đã xử lý' },
}

// Huy hiệu trạng thái.
export default function StatusBadge({ status, children }) {
  const preset = PRESETS[status] || { bg: '#F1F5F9', color: '#475569', label: children }
  return (
    <span style={{
      fontSize: 12, fontWeight: 600, borderRadius: 999, padding: '4px 12px',
      whiteSpace: 'nowrap', background: preset.bg, color: preset.color,
      display: 'inline-flex', alignItems: 'center',
    }}>
      {children ?? preset.label}
    </span>
  )
}

// Nhãn + màu theo severity 1/2/3 — severity 3 (vũ khí/súng/nút bấm) tô đậm
// hơn severity 2 để phân biệt rõ, vì bản thiết kế HTML gốc chỉ có một kiểu đỏ
// (xem README §7 "Chưa có trong bản thiết kế").
const SEVERITY_PRESETS = {
  1: { bg: 'var(--warn-bg)', color: 'var(--warn-text)', dot: 'var(--warn-dot)' },
  2: { bg: 'var(--danger-bg)', color: 'var(--danger-text)', dot: 'var(--danger-button)' },
  3: { bg: '#7F1D1D', color: '#FFFFFF', dot: '#FCA5A5' },
}

// Huy hiệu mức nghiêm trọng (1 chú ý, 2 báo động, 3 nguy cấp).
export function SeverityBadge({ severity, label }) {
  const preset = SEVERITY_PRESETS[severity] || SEVERITY_PRESETS[1]
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 700,
      borderRadius: 999, padding: '4px 12px', whiteSpace: 'nowrap',
      background: preset.bg, color: preset.color,
    }}>
      <span style={{ width: 7, height: 7, borderRadius: 999, background: preset.dot }} />
      {label}
    </span>
  )
}
