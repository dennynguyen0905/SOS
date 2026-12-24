/**
 * Biểu đồ vẽ bằng SVG thuần (không thư viện): biểu đồ đường số cảnh báo theo ngày và biểu đồ
 * vòng tỉ lệ theo mức/trạng thái, có tooltip khi rê chuột.
 */
import { useEffect, useRef, useState } from 'react'

const DAY_LABELS_VI = ['CN', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7']
const DAY_FULL_VI = ['Chủ nhật', 'Thứ 2', 'Thứ 3', 'Thứ 4', 'Thứ 5', 'Thứ 6', 'Thứ 7']
const DONUT_COLORS = ['#1D4ED8', '#60A5FA', '#F59E0B', '#B91C1C', '#94A3B8', '#16A34A', '#7C3AED']
const FONT = 'Inter,system-ui,sans-serif'

// LineChart và DonutChart — vẽ bằng dữ liệu thật từ /api/dashboard/overview,
// thay cho SVG tĩnh dữ liệu mẫu trong file thiết kế (README §3, §6).
// SVG + React thuần, không thư viện chart (dự án không dùng thư viện nào).

// 'YYYY-MM-DD' → Date ở giờ địa phương (tránh lệch ngày do UTC).
function parseDay(str) {
  const [y, m, d] = String(str).split('-').map(Number)
  return new Date(y, (m || 1) - 1, d || 1)
}
const pad2 = (n) => String(n).padStart(2, '0')
const shortDate = (dt) => `${pad2(dt.getDate())}/${pad2(dt.getMonth() + 1)}`
const fullDate = (dt) => `${DAY_FULL_VI[dt.getDay()]}, ${shortDate(dt)}/${dt.getFullYear()}`

// Thang Y toàn số nguyên (đếm cảnh báo): bước 1/2/5/10… sao cho tối đa ~5 vạch.
function niceScale(maxVal) {
  if (maxVal <= 0) return { yMax: 4, ticks: [0, 1, 2, 3, 4] }
  const rough = maxVal / 4
  const pow = 10 ** Math.floor(Math.log10(rough))
  const step = [1, 2, 5, 10].map((m) => m * pow).find((st) => st >= rough) || 10 * pow
  const intStep = Math.max(1, Math.round(step))
  const yMax = Math.ceil(maxVal / intStep) * intStep
  const ticks = []
  for (let v = 0; v <= yMax; v += intStep) ticks.push(v)
  return { yMax, ticks }
}

// Biểu đồ đường: số cảnh báo theo ngày, rê chuột hiện số liệu từng ngày.
export function LineChart({ data = [] }) {
  const [active, setActive] = useState(null)
  const wrapRef = useRef(null)

  // Chạm (cảm ứng) ra ngoài biểu đồ thì ẩn tooltip — trên cảm ứng pointerleave
  // bắn ngay khi nhả tay nên không dùng nó để ẩn.
  useEffect(() => {
    const onDown = (e) => { if (wrapRef.current && !wrapRef.current.contains(e.target)) setActive(null) }
    document.addEventListener('pointerdown', onDown)
    return () => document.removeEventListener('pointerdown', onDown)
  }, [])
  useEffect(() => { setActive(null) }, [data])

  if (data.length === 0) return <EmptyChart text="Chưa có dữ liệu" />

  const n = data.length
  const counts = data.map((d) => Number(d.count) || 0)
  const total = counts.reduce((s, v) => s + v, 0)
  const { yMax, ticks } = niceScale(Math.max(...counts))
  const W = 600, H = 240, padL = 44, padR = 16, padT = 16, padB = 40
  const plotW = W - padL - padR, plotH = H - padT - padB
  const x = (i) => (n === 1 ? padL + plotW / 2 : padL + (i * plotW) / (n - 1))
  const y = (v) => padT + plotH * (1 - v / yMax)
  const points = counts.map((c, i) => [x(i), y(c)])
  const baseY = padT + plotH
  const linePath = points.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0]} ${p[1]}`).join(' ')
  const areaPath = `${linePath} L${points[n - 1][0]} ${baseY} L${points[0][0]} ${baseY} Z`

  // Nhãn trục X: tối đa ~7 nhãn; mốc neo ở ngày cuối để luôn có nhãn ngày mới nhất.
  const labelEvery = n <= 7 ? 1 : n <= 14 ? 2 : 5
  const showLabel = (i) => (n - 1 - i) % labelEvery === 0
  const compact = n > 7 // nhiều ngày: chỉ "dd/MM"; ít ngày: thứ + dd/MM

  const pick = (clientX, rect) => {
    const vx = ((clientX - rect.left) / rect.width) * W
    let best = 0
    for (let i = 1; i < n; i += 1) if (Math.abs(x(i) - vx) < Math.abs(x(best) - vx)) best = i
    setActive(best)
  }
  const onPointer = (e) => pick(e.clientX, e.currentTarget.getBoundingClientRect())
  const onKey = (e) => {
    if (e.key === 'ArrowRight') { e.preventDefault(); setActive((v) => (v === null ? 0 : Math.min(n - 1, v + 1))) }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); setActive((v) => (v === null ? n - 1 : Math.max(0, v - 1))) }
    else if (e.key === 'Escape') setActive(null)
  }

  const a = active !== null && active < n ? active : null
  const tipLeftPct = a === null ? 0 : (points[a][0] / W) * 100
  const tipTopPct = a === null ? 0 : (points[a][1] / H) * 100
  const tipShift = tipLeftPct < 22 ? '0%' : tipLeftPct > 78 ? '-100%' : '-50%'

  return (
    <div ref={wrapRef} style={{ position: 'relative' }}>
      <svg
        viewBox={`0 0 ${W} ${H}`} role="img" tabIndex={0}
        aria-label={`Biểu đồ số cảnh báo theo ngày, ${n} ngày, tổng ${total} cảnh báo. Dùng phím mũi tên để xem từng ngày.`}
        style={{ width: '100%', height: 'auto', display: 'block', touchAction: 'pan-y', outlineOffset: 2 }}
        onPointerMove={onPointer} onPointerDown={onPointer}
        onPointerLeave={(e) => { if (e.pointerType !== 'touch') setActive(null) }}
        onKeyDown={onKey} onBlur={() => setActive(null)}
      >
        <defs>
          <linearGradient id="lineFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#2563EB" stopOpacity="0.22" />
            <stop offset="1" stopColor="#2563EB" stopOpacity="0" />
          </linearGradient>
        </defs>

        {/* Lưới ngang + thang giá trị trục Y */}
        {ticks.map((t) => (
          <g key={t}>
            <line x1={padL} y1={y(t)} x2={W - padR} y2={y(t)} stroke="#E2E8F0" strokeWidth="1" />
            <text x={padL - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="#556277" fontFamily={FONT}>{t}</text>
          </g>
        ))}

        <path d={areaPath} fill="url(#lineFill)" />
        {n > 1 && <path d={linePath} fill="none" stroke="#2563EB" strokeWidth="3" strokeLinejoin="round" strokeLinecap="round" />}

        {/* Đường gióng dọc tới trục X cho điểm đang chọn */}
        {a !== null && (
          <line x1={points[a][0]} y1={points[a][1]} x2={points[a][0]} y2={baseY} stroke="#2563EB" strokeWidth="1.5" strokeDasharray="4 3" opacity="0.7" />
        )}

        {points.map(([px, py], i) => (
          <circle key={i} cx={px} cy={py} r={i === a ? 7 : n > 14 ? 3 : 4.5} fill="#FFFFFF" stroke="#2563EB" strokeWidth={i === a ? 3 : 2.5} />
        ))}

        {/* Nhãn trục X */}
        {data.map((d, i) => {
          if (!showLabel(i) || !d.date) return null
          const dt = parseDay(d.date)
          return (
            <text key={d.date} x={x(i)} y={baseY + 16} textAnchor="middle" fontSize="11.5" fill={i === a ? '#1D4ED8' : '#556277'} fontWeight={i === a ? 700 : 400} fontFamily={FONT}>
              {compact ? shortDate(dt) : (
                <>
                  <tspan>{DAY_LABELS_VI[dt.getDay()]}</tspan>
                  <tspan x={x(i)} dy="14" fontSize="10.5">{shortDate(dt)}</tspan>
                </>
              )}
            </text>
          )
        })}

        {total === 0 && (
          <text x={padL + plotW / 2} y={padT + plotH / 2 - 8} textAnchor="middle" fontSize="13" fill="#64748B" fontFamily={FONT}>
            Không có cảnh báo trong kỳ này
          </text>
        )}
      </svg>

      {a !== null && (
        <div role="status" style={{
          position: 'absolute', left: `${tipLeftPct}%`, top: `${tipTopPct}%`,
          transform: `translate(${tipShift}, calc(-100% - 14px))`, pointerEvents: 'none',
          background: '#0F172A', color: '#FFFFFF', borderRadius: 10, padding: '8px 12px',
          fontSize: 13, lineHeight: 1.35, whiteSpace: 'nowrap', boxShadow: '0 6px 16px rgba(15,23,42,0.25)',
        }}>
          <div style={{ color: '#CBD5E1', fontSize: 12 }}>{data[a].date ? fullDate(parseDay(data[a].date)) : ''}</div>
          <div><strong style={{ fontSize: 16 }}>{counts[a]}</strong> cảnh báo</div>
        </div>
      )}
    </div>
  )
}

// Biểu đồ vòng: tỉ lệ từng nhóm kèm chú thích.
export function DonutChart({ data = [] }) {
  const [hover, setHover] = useState(null)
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
  const h = hover !== null ? segments[hover] : null

  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 16, justifyContent: 'center', flex: 1 }}>
      <svg width="150" height="150" viewBox="0 0 140 140" role="img" aria-label="Biểu đồ tròn cảnh báo theo loại">
        <circle cx="70" cy="70" r={r} fill="none" stroke="#EEF2F7" strokeWidth="18" />
        {segments.map((s, i) => (
          <circle key={s.behavior} cx="70" cy="70" r={r} fill="none" stroke={s.color}
            strokeWidth={hover === i ? 24 : 18} opacity={hover === null || hover === i ? 1 : 0.45}
            strokeDasharray={s.dash} strokeDashoffset={s.dashoffset} transform="rotate(-90 70 70)"
            style={{ cursor: 'pointer', transition: 'stroke-width .12s, opacity .12s' }}
            onPointerEnter={() => setHover(i)} onPointerDown={() => setHover(i)} onPointerLeave={(e) => { if (e.pointerType !== 'touch') setHover(null) }}>
            <title>{`${s.label}: ${s.count} (${Math.round((s.count / total) * 100)}%)`}</title>
          </circle>
        ))}
        <text x="70" y="68" textAnchor="middle" fontSize="22" fontWeight="700" fill="#0F172A" fontFamily={FONT}>{h ? h.count : total}</text>
        <text x="70" y="86" textAnchor="middle" fontSize="11" fill="#556277" fontFamily={FONT}>{h ? `${Math.round((h.count / total) * 100)}%` : 'sự kiện'}</text>
      </svg>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: 13, minWidth: 140 }}>
        {segments.map((s, i) => (
          <div key={s.behavior} onPointerEnter={() => setHover(i)} onPointerLeave={(e) => { if (e.pointerType !== 'touch') setHover(null) }}
            style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: hover === i ? 700 : 400 }}>
            <span style={{ width: 10, height: 10, borderRadius: 3, background: s.color }} />
            <span style={{ flex: 1, color: '#334155' }}>{s.label}</span>
            <span style={{ fontWeight: 600 }}>{Math.round((s.count / total) * 100)}%</span>
          </div>
        ))}
      </div>
    </div>
  )
}

// Khung thay thế khi chưa có dữ liệu.
function EmptyChart({ text }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', flex: 1, minHeight: 150, color: 'var(--text-secondary)', fontSize: 13 }}>
      {text}
    </div>
  )
}
