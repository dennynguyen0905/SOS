/**
 * Trang 'Báo cáo': thống kê cảnh báo trong khoảng thời gian chọn (theo mức, trạng thái, cửa hàng,
 * camera) và xuất toàn bộ cảnh báo ra file CSV.
 */
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { KpiCard } from '../components/Common'
import StatusBadge, { SeverityBadge } from '../components/StatusBadge'
import { DonutChart } from '../components/Charts'

// Báo cáo cảnh báo (MVP): lọc theo khoảng thời gian + cửa hàng + camera ở phía
// backend (GET /api/alerts?from&to&store_id&camera_id), tải hết bằng phân trang
// offset, thống kê trên dữ liệu đã tải, xuất CSV đúng dữ liệu đang xem.

const PAGE_SIZE = 200 // trần limit của backend
const MAX_ALERTS = 5000 // trần an toàn số cảnh báo tải về
const ROWS_STEP = 100 // số dòng hiển thị mỗi lần (chỉ ảnh hưởng hiển thị, CSV xuất đủ)

const RANGE_OPTIONS = [
  { value: 'today', label: 'Hôm nay', days: 1 },
  { value: '7d', label: '7 ngày', days: 7 },
  { value: '30d', label: '30 ngày', days: 30 },
]

const LEVEL_LABELS = { attention: 'Chú ý', robbery: 'Báo động cướp' }
const LEVEL_ORDER = ['robbery', 'attention']
const LEVEL_COLORS = { robbery: 'var(--danger-button)', attention: 'var(--warn-dot)' }

// Nhãn trạng thái thống nhất với backend (config.py) và nút ở màn Camera.
const STATUS_LABELS = {
  new: 'Mới',
  reviewing: 'Đang xem xét',
  confirmed: 'Đã xác nhận',
  resolved: 'Đã xử lý',
  false_alarm: 'Báo nhầm',
  closed: 'Đã đóng',
  auto_closed: 'Tự đóng',
}
const STATUS_ORDER = ['new', 'reviewing', 'confirmed', 'resolved', 'false_alarm', 'closed', 'auto_closed']
// Dùng lại preset màu của StatusBadge: đỏ = chưa tiếp nhận, vàng = đang xử lý,
// xanh = đã xử lý, xám = đã đóng/báo nhầm.
const STATUS_BADGE = {
  new: 'active', reviewing: 'fault', confirmed: 'fault', resolved: 'resolved',
  false_alarm: 'offline', closed: 'offline', auto_closed: 'offline',
}

const SEVERITY_LABELS = { 1: 'Chú ý', 2: 'Báo động', 3: 'Nguy cấp' }
const SEVERITY_COLORS = { 1: 'var(--warn-dot)', 2: 'var(--danger-button)', 3: '#7F1D1D' }

const levelLabel = (v) => LEVEL_LABELS[v] || v || '—'
const statusLabel = (v) => STATUS_LABELS[v] || v || '—'

// ── Khoảng thời gian (giờ địa phương của trình duyệt) ────────────────────────
// Hôm nay = từ 00:00 hôm nay; 7/30 ngày = từ 00:00 của (n-1) ngày trước, tức n
// ngày lịch gồm cả hôm nay. Trả epoch giây.
function computeRange(rangeValue) {
  const days = (RANGE_OPTIONS.find((o) => o.value === rangeValue) || RANGE_OPTIONS[0]).days
  const now = new Date()
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (days - 1), 0, 0, 0, 0)
  return { from: Math.floor(start.getTime() / 1000), to: Math.ceil(now.getTime() / 1000) }
}

const pad2 = (n) => String(n).padStart(2, '0')
function fmtDateTime(ts) {
  const d = new Date(ts * 1000)
  return `${pad2(d.getDate())}/${pad2(d.getMonth() + 1)}/${d.getFullYear()} ${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`
}
function fmtDate(ts) {
  const d = new Date(ts * 1000)
  return `${pad2(d.getDate())}/${pad2(d.getMonth() + 1)}/${d.getFullYear()}`
}
function fmtIsoLocal(ts) {
  const d = new Date(ts * 1000)
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`
}

// ── Tải toàn bộ theo phân trang offset ───────────────────────────────────────
async function fetchAllPages(fetchPage, key, { max, onProgress, isCancelled }) {
  const items = []
  const seen = new Set()
  let total = 0
  let offset = 0
  for (;;) {
    const res = await fetchPage(offset)
    if (isCancelled()) return null
    total = res.total || 0
    const page = res[key] || []
    for (const it of page) {
      if (it.id !== undefined && seen.has(it.id)) continue
      if (it.id !== undefined) seen.add(it.id)
      items.push(it)
    }
    offset += page.length
    onProgress?.(Math.min(items.length, total), total)
    if (page.length === 0 || offset >= total || items.length >= max) break
  }
  return { items: items.slice(0, max), total }
}

// ── CSV ──────────────────────────────────────────────────────────────────────
// Chống CSV injection: ô chuỗi bắt đầu bằng = + - @ (hoặc tab/CR) thì thêm dấu
// nháy đơn phía trước; ô có dấu phẩy/ngoặc kép/xuống dòng thì bọc "..." và nhân
// đôi ngoặc kép.
function csvCell(value) {
  if (value === null || value === undefined) return ''
  let s = String(value)
  if (typeof value !== 'number' && /^[=+\-@\t\r]/.test(s)) s = `'${s}`
  if (/[",\r\n]/.test(s)) s = `"${s.replace(/"/g, '""')}"`
  return s
}

const CSV_HEADERS = [
  'Thời gian', 'Mã cảnh báo', 'Camera', 'Cửa hàng', 'Khu vực', 'Mức', 'Severity',
  'Mức nghiêm trọng', 'Điểm', 'Trạng thái', 'Kết quả xử lý',
]

// Dựng nội dung CSV từ danh sách cảnh báo.
function buildCsv(alerts) {
  const lines = [CSV_HEADERS.map(csvCell).join(',')]
  for (const a of alerts) {
    lines.push([
      fmtIsoLocal(a.timestamp), a.id, a.camera_name || a.camera_id, a.store_name || '', a.area || '',
      levelLabel(a.level), a.severity, a.severity_label || SEVERITY_LABELS[a.severity] || '',
      a.score, statusLabel(a.status), a.resolution || '',
    ].map(csvCell).join(','))
  }
  return `﻿${lines.join('\r\n')}\r\n` // BOM để Excel đọc đúng tiếng Việt
}

// Tải file CSV về máy (thêm BOM để Excel đọc đúng tiếng Việt).
function downloadCsv(alerts, rangeValue) {
  const blob = new Blob([buildCsv(alerts)], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const now = new Date()
  const a = document.createElement('a')
  a.href = url
  a.download = `bao-cao-canh-bao-${rangeValue}-${now.getFullYear()}${pad2(now.getMonth() + 1)}${pad2(now.getDate())}-${pad2(now.getHours())}${pad2(now.getMinutes())}.csv`
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// ── Trang ────────────────────────────────────────────────────────────────────
export default function Reports() {
  const [range, setRange] = useState('today')
  const [storeId, setStoreId] = useState('')
  const [cameraId, setCameraId] = useState('')
  const [stores, setStores] = useState([])
  const [cameras, setCameras] = useState([])
  const [reloadKey, setReloadKey] = useState(0)

  const [result, setResult] = useState(null) // { alerts, total, from, to }
  const [loading, setLoading] = useState(true)
  const [progress, setProgress] = useState(null)
  const [error, setError] = useState(null)
  const [shown, setShown] = useState(ROWS_STEP)

  // Danh sách cửa hàng/camera cho bộ lọc (lỗi không chặn trang báo cáo).
  useEffect(() => {
    let cancelled = false
    fetchAllPages((offset) => api.stores({ limit: PAGE_SIZE, offset }), 'stores', { max: 1000, isCancelled: () => cancelled })
      .then((r) => { if (r && !cancelled) setStores(r.items) }).catch(() => {})
    fetchAllPages((offset) => api.cameras({ limit: PAGE_SIZE, offset }), 'cameras', { max: 2000, isCancelled: () => cancelled })
      .then((r) => { if (r && !cancelled) setCameras(r.items) }).catch(() => {})
    return () => { cancelled = true }
  }, [])

  const cameraOptions = useMemo(
    () => (storeId ? cameras.filter((c) => c.store_id === storeId) : cameras),
    [cameras, storeId],
  )

  const onStoreChange = (id) => {
    setStoreId(id)
    // Camera đang chọn không thuộc cửa hàng mới thì bỏ chọn.
    if (id && cameraId && !cameras.some((c) => c.id === cameraId && c.store_id === id)) setCameraId('')
  }

  useEffect(() => {
    let cancelled = false
    const { from, to } = computeRange(range)
    setLoading(true)
    setError(null)
    setProgress(null)
    setShown(ROWS_STEP)
    fetchAllPages(
      (offset) => api.alerts({
        from, to, limit: PAGE_SIZE, offset,
        store_id: storeId || undefined, camera_id: cameraId || undefined,
      }),
      'alerts',
      { max: MAX_ALERTS, onProgress: (n, t) => { if (!cancelled) setProgress({ n, t }) }, isCancelled: () => cancelled },
    )
      .then((r) => {
        if (!r || cancelled) return
        setResult({ alerts: r.items, total: r.total, from, to })
        setLoading(false)
      })
      .catch((e) => {
        if (cancelled) return
        setError(e.message || 'Không tải được dữ liệu')
        setLoading(false)
      })
    return () => { cancelled = true }
  }, [range, storeId, cameraId, reloadKey])

  const alerts = result?.alerts
  const stats = useMemo(() => {
    if (!alerts) return null
    const level = {}, status = {}, severity = {}
    for (const a of alerts) {
      level[a.level] = (level[a.level] || 0) + 1
      status[a.status] = (status[a.status] || 0) + 1
      severity[a.severity] = (severity[a.severity] || 0) + 1
    }
    return { level, status, severity }
  }, [alerts])

  const truncated = !!result && result.total > result.alerts.length

  return (
    <>
      <header style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 16 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <h1 style={{ margin: 0, fontSize: 28, fontWeight: 700, letterSpacing: '-0.01em' }}>Báo cáo</h1>
          <span style={{ fontSize: 14, color: 'var(--text-secondary)' }}>
            {result
              ? `Từ ${fmtDate(result.from)} đến ${fmtDate(result.to)} · giờ địa phương`
              : 'Thống kê cảnh báo theo khoảng thời gian'}
          </span>
        </div>
        <div style={{ display: 'flex', gap: 10 }}>
          <button
            type="button" className="btn" onClick={() => setReloadKey((k) => k + 1)} disabled={loading}
            style={{ minHeight: 44, padding: '0 18px', background: 'var(--bg-card)', border: '1px solid var(--border-field)', color: '#334155', opacity: loading ? 0.6 : 1 }}
          >Tải lại</button>
          <button
            type="button" className="btn" onClick={() => alerts && downloadCsv(alerts, range)}
            disabled={loading || !alerts || alerts.length === 0}
            title={alerts && alerts.length === 0 ? 'Không có dữ liệu để xuất' : 'Xuất đúng dữ liệu đang xem ra file CSV'}
            style={{
              minHeight: 44, padding: '0 20px', background: 'var(--action-dark)', color: '#FFFFFF', border: 0,
              opacity: loading || !alerts || alerts.length === 0 ? 0.5 : 1,
            }}
          >Xuất CSV</button>
        </div>
      </header>

      <section aria-label="Bộ lọc" className="card" style={{ padding: '16px 20px', display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
          <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-secondary)', marginRight: 4 }}>Khoảng thời gian</span>
          {RANGE_OPTIONS.map((o) => (
            <RangeChip key={o.value} active={range === o.value} onClick={() => setRange(o.value)}>{o.label}</RangeChip>
          ))}
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center' }}>
          <label className="sr-only" htmlFor="rp-store">Cửa hàng</label>
          <select id="rp-store" className="field" value={storeId} onChange={(e) => onStoreChange(e.target.value)} style={{ minWidth: 220 }}>
            <option value="">Tất cả cửa hàng</option>
            {stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <label className="sr-only" htmlFor="rp-camera">Camera</label>
          <select id="rp-camera" className="field" value={cameraId} onChange={(e) => setCameraId(e.target.value)} style={{ minWidth: 220 }}>
            <option value="">Tất cả camera</option>
            {cameraOptions.map((c) => (
              <option key={c.id} value={c.id}>{c.name}{!storeId && c.store_name ? ` — ${c.store_name}` : ''}</option>
            ))}
          </select>
        </div>
      </section>

      {loading && (
        <div role="status" style={{ padding: '12px 4px', color: 'var(--text-secondary)', fontSize: 14 }}>
          Đang tải cảnh báo…{progress && progress.t > 0 ? ` ${progress.n} / ${Math.min(progress.t, MAX_ALERTS)}` : ''}
        </div>
      )}

      {error && (
        <div role="alert" className="card" style={{ padding: '20px 24px', borderColor: 'var(--danger-border)', background: 'var(--danger-bg)', display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 16 }}>
          <span style={{ flex: '1 1 260px', color: 'var(--danger-text)', fontWeight: 600 }}>Lỗi tải dữ liệu: {error}</span>
          <button type="button" className="btn" onClick={() => setReloadKey((k) => k + 1)}
            style={{ minHeight: 44, padding: '0 18px', background: 'var(--danger-button)', color: '#FFFFFF', border: 0 }}>Thử lại</button>
        </div>
      )}

      {truncated && !loading && !error && (
        <div role="status" style={{ background: 'var(--warn-bg)', border: '1px solid var(--warn-border)', color: 'var(--warn-text)', borderRadius: 12, padding: '12px 16px', fontSize: 14 }}>
          Khoảng thời gian này có {result.total} cảnh báo, báo cáo chỉ gồm {result.alerts.length} cảnh báo mới nhất
          (giới hạn {MAX_ALERTS}). Số liệu thống kê và file CSV chỉ tính trên phần đã tải — hãy thu hẹp khoảng thời gian,
          chọn cửa hàng hoặc camera để xem đầy đủ.
        </div>
      )}

      {!error && result && stats && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 20, opacity: loading ? 0.5 : 1 }}>
          <section aria-label="Tổng hợp" style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0,1fr))', gap: 16 }}>
            <KpiCard
              icon={<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M6 8a6 6 0 0112 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.9 1.9 0 003.4 0" /></svg>}
              iconBg="var(--action-bg)" iconColor="var(--action-dark)"
              label="Tổng cảnh báo" value={result.alerts.length} note={truncated ? `/ ${result.total}` : undefined}
            />
            <KpiCard
              icon={<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6l8-3zM12 8v5M12 16v.01" /></svg>}
              iconBg="var(--danger-bg)" iconColor="var(--danger-button)"
              label="Báo động cướp" value={stats.level.robbery || 0}
            />
            <KpiCard
              icon={<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M10.3 3.9L1.8 18a2 2 0 001.7 3h17a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0zM12 9v4M12 17v.01" /></svg>}
              iconBg="var(--warn-bg)" iconColor="var(--warn-text-dark)"
              label="Cảnh báo chú ý" value={stats.level.attention || 0}
            />
          </section>

          <section style={{ display: 'flex', flexWrap: 'wrap', gap: 20, alignItems: 'stretch' }}>
            <div className="card" style={{ flex: '1 1 280px', minWidth: 0, padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
              <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Theo mức</h2>
              <BarList
                total={result.alerts.length}
                rows={orderedKeys(stats.level, LEVEL_ORDER).map((k) => ({ key: k, label: levelLabel(k), count: stats.level[k], color: LEVEL_COLORS[k] || '#94A3B8' }))}
              />
            </div>
            <div className="card" style={{ flex: '1 1 280px', minWidth: 0, padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
              <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Theo severity</h2>
              <BarList
                total={result.alerts.length}
                rows={[3, 2, 1].filter((k) => stats.severity[k]).concat(Object.keys(stats.severity).map(Number).filter((k) => ![1, 2, 3].includes(k)))
                  .map((k) => ({ key: k, label: `${k} · ${SEVERITY_LABELS[k] || 'Khác'}`, count: stats.severity[k], color: SEVERITY_COLORS[k] || '#94A3B8' }))}
              />
            </div>
            <div className="card" style={{ flex: '1.2 1 340px', minWidth: 0, padding: 20, display: 'flex', flexDirection: 'column', gap: 12 }}>
              <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Theo trạng thái</h2>
              <DonutChart
                data={orderedKeys(stats.status, STATUS_ORDER).map((k) => ({ behavior: k, label: statusLabel(k), count: stats.status[k] }))}
              />
            </div>
          </section>

          <section className="card" style={{ overflow: 'hidden' }} aria-label="Danh sách cảnh báo">
            <div style={{ overflowX: 'auto' }}>
              <div style={{ minWidth: 860 }}>
                <div style={{ ...ROW_GRID, padding: '14px 24px', background: '#F8FAFC', fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', letterSpacing: '0.04em', textTransform: 'uppercase' }}>
                  <span>Thời gian</span><span>Camera</span><span>Cửa hàng</span><span>Mức</span><span>Severity</span><span>Trạng thái</span><span />
                </div>

                {result.alerts.length === 0 && (
                  <div style={{ padding: '48px 24px', textAlign: 'center', borderTop: '1px solid #EEF2F7' }}>
                    <div style={{ fontSize: 15, fontWeight: 600 }}>Không có cảnh báo trong khoảng này</div>
                    <div style={{ fontSize: 14, color: 'var(--text-secondary)', marginTop: 6 }}>Thử chọn khoảng thời gian dài hơn hoặc bỏ bớt bộ lọc.</div>
                  </div>
                )}

                {result.alerts.slice(0, shown).map((a) => (
                  <Link key={a.id} to={`/alerts/${a.id}`} className="row-link" style={{ ...ROW_GRID, padding: '14px 24px', borderTop: '1px solid #EEF2F7' }}>
                    <span style={{ fontSize: 14, fontWeight: 600 }}>{fmtDateTime(a.timestamp)}</span>
                    <span style={ELLIPSIS} title={a.camera_name || a.camera_id}>{a.camera_name || a.camera_id}</span>
                    <span style={{ ...ELLIPSIS, color: a.store_name ? undefined : 'var(--text-secondary)' }} title={a.store_name || ''}>{a.store_name || '—'}</span>
                    <span style={{ fontSize: 14, fontWeight: 600, color: a.level === 'robbery' ? 'var(--danger-text)' : 'var(--warn-text)' }}>{levelLabel(a.level)}</span>
                    <span style={{ justifySelf: 'start' }}><SeverityBadge severity={a.severity} label={a.severity_label || SEVERITY_LABELS[a.severity] || a.severity} /></span>
                    <span style={{ justifySelf: 'start' }}><StatusBadge status={STATUS_BADGE[a.status]}>{statusLabel(a.status)}</StatusBadge></span>
                    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#94A3B8" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
                  </Link>
                ))}
              </div>
            </div>
            {result.alerts.length > shown && (
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 12, padding: 16, borderTop: '1px solid #EEF2F7', fontSize: 13, color: 'var(--text-secondary)' }}>
                <span>Hiển thị {shown} / {result.alerts.length}</span>
                <button type="button" className="btn" onClick={() => setShown((n) => n + ROWS_STEP)}
                  style={{ minHeight: 40, padding: '0 16px', background: 'var(--bg-card)', border: '1px solid var(--border-field)', color: '#334155' }}>Hiện thêm</button>
              </div>
            )}
          </section>
        </div>
      )}
    </>
  )
}

const ROW_GRID = {
  display: 'grid', gridTemplateColumns: 'minmax(0,1.5fr) minmax(0,1.4fr) minmax(0,1.4fr) minmax(0,1fr) minmax(0,1fr) minmax(0,1.1fr) 28px',
  gap: 16, alignItems: 'center',
}
const ELLIPSIS = { fontSize: 14, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }

// Khoá có trong dữ liệu, theo thứ tự ưu tiên rồi tới các khoá lạ.
function orderedKeys(counts, order) {
  const known = order.filter((k) => counts[k])
  const rest = Object.keys(counts).filter((k) => !order.includes(k))
  return known.concat(rest)
}

// Nút chọn khoảng thời gian.
function RangeChip({ active, onClick, children }) {
  return (
    <button
      type="button" aria-pressed={active} onClick={onClick} className="btn"
      style={{
        minHeight: 44, padding: '0 16px', borderRadius: 999,
        background: active ? 'var(--sidebar-active)' : 'var(--bg-card)',
        color: active ? '#FFFFFF' : '#334155',
        border: `1px solid ${active ? 'var(--sidebar-active)' : 'var(--border-field)'}`,
      }}
    >{children}</button>
  )
}

// Danh sách thanh ngang đơn giản (nhãn · thanh · số lượng + %).
function BarList({ rows, total }) {
  if (!rows.length || !total) {
    return <div style={{ color: 'var(--text-secondary)', fontSize: 13, padding: '24px 0', textAlign: 'center' }}>Chưa có dữ liệu</div>
  }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {rows.map((r) => {
        const pct = (r.count / total) * 100
        return (
          <div key={r.key} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, fontSize: 14 }}>
              <span style={{ fontWeight: 600 }}>{r.label}</span>
              <span><strong>{r.count}</strong> <span style={{ color: 'var(--text-secondary)' }}>({Math.round(pct)}%)</span></span>
            </div>
            <div style={{ height: 8, borderRadius: 999, background: '#EEF2F7', overflow: 'hidden' }}>
              <div style={{ width: `${pct}%`, height: '100%', borderRadius: 999, background: r.color }} />
            </div>
          </div>
        )
      })}
    </div>
  )
}
