const DAY_LABELS_VI = ['CN', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7']
const DONUT_COLORS = ['#1D4ED8', '#60A5FA', '#F59E0B', '#B91C1C', '#94A3B8', '#16A34A', '#7C3AED']

// LineChart và DonutChart — vẽ bằng dữ liệu thật từ /api/dashboard/overview,
// thay cho SVG tĩnh dữ liệu mẫu trong file thiết kế (README §3, §6).

export function LineChart({ data = [] }) {
  if (data.length === 0) return <EmptyChart text="Chưa có dữ liệu" />

  const max = Math.max(1, ...data.map((d) => d.count))
  const W = 600, H = 220, padL = 40, padB = 30, padT = 20
  const stepX = (W - padL - 10) / Math.max(1, data.length - 1)
  const scaleY = (v) => padT + (H - padT - padB) * (1 - v / max)
  const points = data.map((d, i) => [padL + i * stepX, scaleY(d.count)])
  const linePath = points.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0]} ${p[1]}`).join(' ')
  const areaPath = `${linePath} L${points[points.length - 1][0]} ${H - padB} L${points[0][0]} ${H - padB} Z`

  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Biểu đồ số cảnh báo theo ngày" style={{ width: '100%', height: 'auto' }}>
      <defs>
        <linearGradient id="lineFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#2563EB" stopOpacity="0.22" />
          <stop offset="1" stopColor="#2563EB" stopOpacity="0" />
        </linearGradient>
      </defs>
      <g stroke="#E2E8F0" strokeWidth="1">
        {[0, 0.33, 0.66, 1].map((f) => (
          <line key={f} x1={padL} y1={padT + (H - padT - padB) * f} x2={W - 10} y2={padT + (H - padT - padB) * f} />
        ))}
      </g>
      <path d={areaPath} fill="url(#lineFill)" />
      <path d={linePath} fill="none" stroke="#2563EB" strokeWidth="3" strokeLinejoin="round" strokeLinecap="round" />
      {points.map(([x, y], i) => (
        <g key={i}>
          <circle cx={x} cy={y} r="4.5" fill="#FFFFFF" stroke="#2563EB" strokeWidth="2.5" />
          <text x={x} y={H - 10} textAnchor="middle" fontSize="12" fill="#556277" fontFamily="Inter,system-ui,sans-serif">
            {data[i].date ? DAY_LABELS_VI[new Date(data[i].date + 'T00:00:00').getDay()] : ''}
          </text>
        </g>
      ))}
    </svg>
  )
}

export function DonutChart({ data = [] }) {
  if (data.length === 0) return <EmptyChart text="Chưa có dữ liệu" />
  const total = data.reduce((s, d) => s + d.count, 0)
  if (total === 0) return <EmptyChart text="Chưa có hành vi được ghi nhận" />

  const r = 52, c = 2 * Math.PI * r
  let offset = 0
  const segments = data.map((d, i) => {
    const frac = d.count / total
    const seg = { ...d, color: DONUT_COLORS[i % DONUT_COLORS.length], dash: `${frac * c} ${c - frac * c}`, dashoffset: -offset }
    offset += frac * c
    return seg
  })

  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 16, justifyContent: 'center', flex: 1 }}>
      <svg width="150" height="150" viewBox="0 0 140 140" role="img" aria-label="Biểu đồ tròn cảnh báo theo loại">
        <circle cx="70" cy="70" r={r} fill="none" stroke="#EEF2F7" strokeWidth="18" />
        {segments.map((s) => (
          <circle key={s.behavior} cx="70" cy="70" r={r} fill="none" stroke={s.color} strokeWidth="18"
            strokeDasharray={s.dash} strokeDashoffset={s.dashoffset} transform="rotate(-90 70 70)" />
        ))}
        <text x="70" y="68" textAnchor="middle" fontSize="22" fontWeight="700" fill="#0F172A" fontFamily="Inter,system-ui,sans-serif">{total}</text>
        <text x="70" y="86" textAnchor="middle" fontSize="11" fill="#556277" fontFamily="Inter,system-ui,sans-serif">sự kiện</text>
      </svg>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: 13, minWidth: 140 }}>
        {segments.map((s) => (
          <div key={s.behavior} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ width: 10, height: 10, borderRadius: 3, background: s.color }} />
            <span style={{ flex: 1, color: '#334155' }}>{s.label}</span>
            <span style={{ fontWeight: 600 }}>{Math.round((s.count / total) * 100)}%</span>
          </div>
        ))}
      </div>
    </div>
  )
}

function EmptyChart({ text }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', flex: 1, minHeight: 150, color: 'var(--text-secondary)', fontSize: 13 }}>
      {text}
    </div>
  )
}
