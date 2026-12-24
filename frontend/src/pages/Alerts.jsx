/**
 * Trang 'Cảnh báo': danh sách cảnh báo có bộ lọc (trạng thái, mức, độ nghiêm trọng, cửa hàng,
 * ngày), cập nhật trực tiếp qua WebSocket; bên phải là chi tiết cảnh báo (ảnh bằng chứng,
 * hành vi, bản đồ) và các nút xử lý: Nhận xử lý / Xác nhận / Báo nhầm / Đã xử lý.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, openAlertsSocket } from '../api'
import { useAuth } from '../auth/AuthContext'
import { SeverityBadge } from '../components/StatusBadge'

const PAGE_SIZE = 20
const API_BASE = import.meta.env.VITE_API_BASE || ''

const LEVEL_LABEL = { robbery: 'Báo động cướp', attention: 'Cảnh báo chú ý' }

// Màu theo trạng thái vòng đời (config.py: OPEN_STATUSES = new/reviewing/confirmed).
const STATUS_META = {
  new: { label: 'Mới', bg: 'var(--danger-bg)', color: 'var(--danger-text)' },
  reviewing: { label: 'Đang xem xét', bg: 'var(--action-bg)', color: 'var(--action-dark)' },
  confirmed: { label: 'Đã xác nhận', bg: 'var(--warn-bg)', color: 'var(--warn-text)' },
  resolved: { label: 'Đã xử lý', bg: 'var(--ok-bg)', color: 'var(--ok-text)' },
  false_alarm: { label: 'Báo nhầm', bg: '#F1F5F9', color: '#475569' },
  closed: { label: 'Đã đóng', bg: '#F1F5F9', color: '#475569' },
  auto_closed: { label: 'Tự động đóng', bg: '#F1F5F9', color: '#475569' },
}

// `open` là giá trị đặc biệt của backend (is_acknowledged = false) — trùng với
// số trên huy hiệu ở thanh bên. `all` chỉ là nhãn phía giao diện = không gửi status.
const STATUS_OPTIONS = [
  { value: 'open', label: 'Đang mở (chưa tiếp nhận)' },
  { value: 'all', label: 'Mọi trạng thái' },
  { value: 'new', label: 'Mới' },
  { value: 'reviewing', label: 'Đang xem xét' },
  { value: 'confirmed', label: 'Đã xác nhận' },
  { value: 'resolved', label: 'Đã xử lý' },
  { value: 'false_alarm', label: 'Báo nhầm' },
  { value: 'closed', label: 'Đã đóng' },
  { value: 'auto_closed', label: 'Tự động đóng' },
]

// Chuyển trạng thái hợp lệ — khớp ALLOWED_TRANSITIONS (backend/config.py) với
// các endpoint hiện có. Mỗi nút kèm quyền cần có (backend/api/alerts.py).
const ACTIONS = [
  { key: 'review', label: 'Nhận xử lý', from: ['new'], perms: ['review_alerts', 'acknowledge_alerts'], variant: 'default', withNote: false },
  { key: 'confirm', label: 'Xác nhận sự cố', from: ['new', 'reviewing'], perms: ['review_alerts', 'acknowledge_alerts'], variant: 'default', withNote: true },
  { key: 'false', label: 'Báo nhầm', from: ['new', 'reviewing'], perms: ['review_alerts', 'acknowledge_alerts'], variant: 'muted', withNote: true },
  { key: 'resolve', label: 'Đã xử lý', from: ['new', 'reviewing', 'confirmed'], perms: ['acknowledge_alerts'], variant: 'ok', withNote: true },
]

// Gọi API tương ứng với nút xử lý cảnh báo.
function runAction(key, id, notes) {
  const n = notes && notes.trim() ? notes.trim() : undefined
  switch (key) {
    case 'review': return api.reviewAlert(id)
    case 'confirm': return api.confirmAlert(id, n)
    case 'false': return api.falseAlarm(id, n)
    case 'resolve': return api.resolveAlert(id, n)
    default: return Promise.reject(new Error('Thao tác không hợp lệ'))
  }
}

const fmtDateTime = (ts) => (ts
  ? new Date(ts * 1000).toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
  : '—')

// <input type="date"> trả 'YYYY-MM-DD' theo giờ địa phương → epoch giây.
function dayStart(s) { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d, 0, 0, 0, 0).getTime() / 1000 }
// Mốc 23:59:59 của một ngày để lọc 'đến ngày'.
function dayEnd(s) { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d, 23, 59, 59, 999).getTime() / 1000 }

// /snapshots/... là thư mục tĩnh công khai (không cần token) và là đường dẫn
// tương đối; data: URL (dữ liệu cũ) giữ nguyên.
function snapshotSrc(path) {
  if (!path) return null
  if (path.startsWith('data:') || /^https?:\/\//i.test(path)) return path
  return `${API_BASE}${path}`
}

// Trang cảnh báo: tải danh sách theo bộ lọc, nghe cảnh báo mới, mở chi tiết theo URL /alerts/:id.
export default function Alerts() {
  const { id: selectedId } = useParams()
  const location = useLocation()
  const navigate = useNavigate()
  const [sp, setSp] = useSearchParams()
  const { hasPermission } = useAuth()

  // ── Bộ lọc nằm trên URL (?status=&level=&...) để giữ khi mở/đóng chi tiết và khi tải lại.
  const status = sp.get('status') ?? 'open'
  const level = sp.get('level') || ''
  const severity = sp.get('severity') || ''
  const storeId = sp.get('store') || ''
  const from = sp.get('from') || ''
  const to = sp.get('to') || ''
  const page = Math.max(0, parseInt(sp.get('page') || '0', 10) || 0)

  const setFilter = useCallback((key, value) => {
    setSp((prev) => {
      const next = new URLSearchParams(prev)
      if (value === '' || value == null) next.delete(key)
      else next.set(key, value)
      if (key !== 'page') next.delete('page')
      return next
    }, { replace: true })
  }, [setSp])

  const query = useMemo(() => ({
    status: status === 'all' ? undefined : status,
    level: level || undefined,
    severity: severity || undefined,
    store_id: storeId || undefined,
    from: from ? dayStart(from) : undefined,
    to: to ? dayEnd(to) : undefined,
    limit: PAGE_SIZE,
    offset: page * PAGE_SIZE,
  }), [status, level, severity, storeId, from, to, page])

  // ── Danh sách
  const [res, setRes] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const listReq = useRef(0)

  const load = useCallback(async ({ silent = false } = {}) => {
    const reqId = ++listReq.current
    if (!silent) setLoading(true)
    try {
      const r = await api.alerts(query)
      if (reqId !== listReq.current) return // đã có yêu cầu mới hơn
      setRes(r)
      setError(null)
    } catch (e) {
      if (reqId !== listReq.current) return
      if (!silent) setError(e.message)
    } finally {
      if (reqId === listReq.current) setLoading(false)
    }
  }, [query])

  useEffect(() => { load() }, [load])

  // Xử lý xong cảnh báo cuối của trang cuối → lùi về trang cuối còn dữ liệu.
  useEffect(() => {
    if (res && res.alerts.length === 0 && res.total > 0 && page > 0) {
      setFilter('page', String(Math.max(0, Math.ceil(res.total / PAGE_SIZE) - 1)))
    }
  }, [res, page, setFilter])

  // ── Cửa hàng cho bộ lọc
  const [stores, setStores] = useState([])
  useEffect(() => {
    api.stores({ limit: 200 }).then((r) => setStores(r.stores || [])).catch(() => {})
  }, [])

  // ── Chi tiết (theo /alerts/:id)
  const [detail, setDetail] = useState(null)
  const [detailError, setDetailError] = useState(null)
  const [note, setNote] = useState('')
  const detailReq = useRef(0)

  const loadDetail = useCallback(async (alertId, { silent = false } = {}) => {
    const reqId = ++detailReq.current
    try {
      const d = await api.alert(alertId)
      if (reqId !== detailReq.current) return
      setDetail(d)
      setDetailError(null)
      // Điền sẵn ghi chú hiện có (backend chỉ có MỘT ô ghi chú, ghi mới sẽ thay thế).
      if (!silent) setNote(d.notes || '')
    } catch (e) {
      if (reqId !== detailReq.current) return
      if (!silent) setDetailError(e.message)
    }
  }, [])

  useEffect(() => {
    setDetail(null)
    setDetailError(null)
    setNote('')
    if (!selectedId) { detailReq.current++; return }
    loadDetail(selectedId)
  }, [selectedId, loadDetail])

  // ── Realtime: WebSocket mở một lần; mọi thứ cần giá trị mới nhất đọc qua ref
  // để handler không dính state cũ (stale closure).
  const selectedIdRef = useRef(selectedId)
  const loadRef = useRef(load)
  const loadDetailRef = useRef(loadDetail)
  useEffect(() => {
    selectedIdRef.current = selectedId
    loadRef.current = load
    loadDetailRef.current = loadDetail
  })

  useEffect(() => {
    let closed = false
    let ws = null
    let reloadTimer = null
    let retryTimer = null

    const scheduleReload = () => {
      clearTimeout(reloadTimer)
      reloadTimer = setTimeout(() => loadRef.current({ silent: true }), 300)
    }

    const onMessage = (msg) => {
      if (!msg || !['new_alert', 'alert_updated', 'alert_acknowledged'].includes(msg.type)) return
      const alertId = msg.alert?.id || msg.alert_id
      // Cập nhật tại chỗ ngay nếu dòng đang hiển thị.
      if (msg.alert && msg.type === 'alert_updated') {
        setRes((prev) => {
          if (!prev || !prev.alerts.some((x) => x.id === msg.alert.id)) return prev
          return { ...prev, alerts: prev.alerts.map((x) => (x.id === msg.alert.id ? { ...x, ...msg.alert } : x)) }
        })
      }
      if (alertId && alertId === selectedIdRef.current) loadDetailRef.current(alertId, { silent: true })
      // Đối chiếu lại với bộ lọc phía server (cảnh báo mới / đổi trạng thái có thể vào–ra khỏi danh sách).
      scheduleReload()
    }

    const connect = () => {
      ws = openAlertsSocket(onMessage)
      ws.onclose = () => {
        if (closed) return
        retryTimer = setTimeout(() => { if (!closed) { connect(); loadRef.current({ silent: true }) } }, 3000)
      }
    }
    connect()

    return () => {
      closed = true
      clearTimeout(reloadTimer)
      clearTimeout(retryTimer)
      if (ws) { ws.onclose = null; ws.close() }
    }
  }, [])

  // ── Thao tác vòng đời
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState(null)
  useEffect(() => { setActionError(null) }, [selectedId])

  async function onAction(act) {
    if (!detail) return
    setBusy(true)
    setActionError(null)
    try {
      await runAction(act.key, detail.id, act.withNote ? note : undefined)
      const d = await api.alert(detail.id)
      setDetail(d)
      setNote(d.notes || '')
      setRes((prev) => (prev ? { ...prev, alerts: prev.alerts.map((x) => (x.id === d.id ? { ...x, ...d, snapshots: [] } : x)) } : prev))
      load({ silent: true })
    } catch (e) {
      setActionError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const goDetail = (alertId) => navigate({ pathname: `/alerts/${alertId}`, search: location.search })
  const closeDetail = () => navigate({ pathname: '/alerts', search: location.search })

  const hasFilter = status !== 'open' || level || severity || storeId || from || to
  const total = res?.total ?? 0
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const dateInvalid = from && to && from > to

  return (
    <>
      <header style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 16 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <h1 style={{ margin: 0, fontSize: 28, fontWeight: 700, letterSpacing: '-0.01em' }}>Cảnh báo</h1>
          <span style={{ fontSize: 14, color: 'var(--text-secondary)' }}>
            {res ? `${total} cảnh báo phù hợp bộ lọc` : 'Đang tải…'} · Cập nhật theo thời gian thực
          </span>
        </div>
      </header>

      <section aria-label="Bộ lọc" className="card" style={{ padding: '16px 20px', display: 'flex', flexWrap: 'wrap', gap: 14, alignItems: 'flex-end' }}>
        <FilterField id="f-status" label="Trạng thái">
          <select id="f-status" className="field" value={status} onChange={(e) => setFilter('status', e.target.value)}>
            {STATUS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </FilterField>
        <FilterField id="f-level" label="Loại cảnh báo">
          <select id="f-level" className="field" value={level} onChange={(e) => setFilter('level', e.target.value)}>
            <option value="">Tất cả loại</option>
            <option value="robbery">Báo động cướp</option>
            <option value="attention">Cảnh báo chú ý</option>
          </select>
        </FilterField>
        <FilterField id="f-sev" label="Mức độ">
          <select id="f-sev" className="field" value={severity} onChange={(e) => setFilter('severity', e.target.value)}>
            <option value="">Mọi mức</option>
            <option value="1">Chú ý</option>
            <option value="2">Báo động</option>
            <option value="3">Nguy cấp</option>
          </select>
        </FilterField>
        <FilterField id="f-store" label="Cửa hàng">
          <select id="f-store" className="field" value={storeId} onChange={(e) => setFilter('store', e.target.value)} style={{ maxWidth: 240 }}>
            <option value="">Tất cả cửa hàng</option>
            {stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </FilterField>
        <FilterField id="f-from" label="Từ ngày">
          <input id="f-from" className="field" type="date" value={from} max={to || undefined} onChange={(e) => setFilter('from', e.target.value)} />
        </FilterField>
        <FilterField id="f-to" label="Đến ngày">
          <input id="f-to" className="field" type="date" value={to} min={from || undefined} onChange={(e) => setFilter('to', e.target.value)} />
        </FilterField>
        {hasFilter && (
          <button type="button" className="btn" onClick={() => setSp({}, { replace: true })}
            style={{ minHeight: 44, padding: '0 16px', border: '1px solid var(--border-field)', background: '#fff', color: '#334155' }}>
            Đặt lại bộ lọc
          </button>
        )}
        {dateInvalid && (
          <span role="alert" style={{ flexBasis: '100%', fontSize: 13, color: 'var(--danger-text)' }}>
            “Từ ngày” đang lớn hơn “Đến ngày” nên sẽ không có kết quả.
          </span>
        )}
      </section>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 20, alignItems: 'flex-start' }}>
        <section className="card" aria-label="Danh sách cảnh báo" style={{ flex: '1 1 560px', minWidth: 0, overflow: 'hidden' }}>
          <div style={{ overflowX: 'auto' }}>
            <div style={{ minWidth: 560 }}>
              <div style={{ ...ROW_GRID, padding: '14px 20px', background: '#F8FAFC', fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', letterSpacing: '0.04em', textTransform: 'uppercase' }}>
                <span>Mức</span><span>Camera / Cửa hàng</span><span>Thời gian</span><span>Trạng thái</span><span />
              </div>

              {error && !res && (
                <div role="alert" style={{ padding: '40px 24px', textAlign: 'center', borderTop: '1px solid #EEF2F7' }}>
                  <div style={{ fontSize: 15, fontWeight: 600, color: 'var(--danger-text)' }}>Lỗi tải dữ liệu: {error}</div>
                  <button type="button" className="btn" onClick={() => load()} style={{ ...BTN_BASE, marginTop: 12, background: 'var(--action)', color: '#fff' }}>Thử lại</button>
                </div>
              )}

              {!error && !res && (
                <div style={{ padding: '40px 24px', textAlign: 'center', color: 'var(--text-secondary)', borderTop: '1px solid #EEF2F7' }}>Đang tải…</div>
              )}

              {res && res.alerts.length === 0 && !loading && (
                <div style={{ padding: '48px 24px', textAlign: 'center', borderTop: '1px solid #EEF2F7' }}>
                  <div style={{ fontSize: 15, fontWeight: 600 }}>Không có cảnh báo phù hợp</div>
                  <div style={{ fontSize: 14, color: 'var(--text-secondary)', marginTop: 6 }}>
                    {status === 'open' && !hasFilterBesidesStatus({ level, severity, storeId, from, to })
                      ? 'Hiện không có cảnh báo nào chưa tiếp nhận.'
                      : 'Thử đổi hoặc bỏ bớt bộ lọc.'}
                  </div>
                  {status === 'open' && (
                    <button type="button" className="btn" onClick={() => setFilter('status', 'all')}
                      style={{ ...BTN_BASE, marginTop: 12, border: '1px solid var(--border-field)', background: '#fff', color: '#334155' }}>
                      Xem mọi trạng thái
                    </button>
                  )}
                </div>
              )}

              <div style={{ opacity: loading && res ? 0.55 : 1, transition: 'opacity .15s' }} aria-busy={loading}>
                {res?.alerts.map((a) => (
                  <AlertListRow key={a.id} alert={a} selected={a.id === selectedId} onOpen={() => goDetail(a.id)} />
                ))}
              </div>
            </div>
          </div>

          {res && total > 0 && (
            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12, padding: '12px 20px', borderTop: '1px solid #EEF2F7' }}>
              <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                {page * PAGE_SIZE + 1}–{Math.min(total, page * PAGE_SIZE + res.alerts.length)} / {total}
              </span>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <button type="button" className="btn" disabled={page <= 0 || loading} onClick={() => setFilter('page', String(page - 1))}
                  style={{ ...BTN_BASE, border: '1px solid var(--border-field)', background: '#fff', color: '#334155', opacity: page <= 0 ? 0.5 : 1 }}>Trang trước</button>
                <span style={{ fontSize: 13, fontWeight: 600, minWidth: 72, textAlign: 'center' }}>Trang {page + 1} / {pageCount}</span>
                <button type="button" className="btn" disabled={page + 1 >= pageCount || loading} onClick={() => setFilter('page', String(page + 1))}
                  style={{ ...BTN_BASE, border: '1px solid var(--border-field)', background: '#fff', color: '#334155', opacity: page + 1 >= pageCount ? 0.5 : 1 }}>Trang sau</button>
              </div>
            </div>
          )}
        </section>

        {selectedId && (
          <AlertDetailPanel
            detail={detail}
            error={detailError}
            note={note}
            onNote={setNote}
            busy={busy}
            actionError={actionError}
            canDo={(act) => act.perms.some((p) => hasPermission(p))}
            onAction={onAction}
            onClose={closeDetail}
            onRetry={() => loadDetail(selectedId)}
          />
        )}
      </div>
    </>
  )
}

const hasFilterBesidesStatus = ({ level, severity, storeId, from, to }) => !!(level || severity || storeId || from || to)

const ROW_GRID = {
  display: 'grid', gridTemplateColumns: 'minmax(0,1.3fr) minmax(0,1.8fr) minmax(0,1.3fr) minmax(0,1.2fr) 20px', gap: 14, alignItems: 'center',
}
const BTN_BASE = { minHeight: 40, padding: '0 16px', border: 0 }

// Ô lọc có nhãn.
function FilterField({ id, label, children }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
      <label htmlFor={id} style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)' }}>{label}</label>
      {children}
    </div>
  )
}

// Nhãn màu trạng thái xử lý.
function StatusPill({ status }) {
  const m = STATUS_META[status] || { label: status || '—', bg: '#F1F5F9', color: '#475569' }
  return (
    <span style={{ fontSize: 12, fontWeight: 600, borderRadius: 999, padding: '4px 12px', whiteSpace: 'nowrap', background: m.bg, color: m.color, display: 'inline-flex' }}>
      {m.label}
    </span>
  )
}

// Nhãn màu mức cảnh báo (chú ý / cướp).
function LevelPill({ level }) {
  const robbery = level === 'robbery'
  return (
    <span style={{
      fontSize: 12, fontWeight: 600, borderRadius: 8, padding: '3px 8px', whiteSpace: 'nowrap',
      background: robbery ? 'var(--danger-bg)' : 'var(--warn-bg)', color: robbery ? 'var(--danger-text)' : 'var(--warn-text)',
    }}>
      {LEVEL_LABEL[level] || level}
    </span>
  )
}

function AlertListRow({ alert: a, selected, onOpen }) {
  return (
    <button type="button" className="row-link" onClick={onOpen} aria-current={selected ? 'true' : undefined} style={{
      ...ROW_GRID, width: '100%', textAlign: 'left', font: 'inherit', color: 'inherit', cursor: 'pointer',
      padding: '14px 20px', border: 0, borderTop: '1px solid #EEF2F7',
      background: selected ? 'var(--action-bg)' : 'transparent',
    }}>
      <span style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 6 }}>
        <LevelPill level={a.level} />
        <SeverityBadge severity={a.severity} label={a.severity_label || `Mức ${a.severity}`} />
      </span>
      <span style={{ display: 'flex', flexDirection: 'column', gap: 2, minWidth: 0 }}>
        <span style={{ fontSize: 14, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{a.camera_name || a.camera_id}</span>
        <span style={{ fontSize: 13, color: 'var(--text-secondary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {[a.store_name, a.area].filter(Boolean).join(' · ') || '—'}
        </span>
      </span>
      <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>{fmtDateTime(a.timestamp)}</span>
      <span style={{ justifySelf: 'start' }}><StatusPill status={a.status} /></span>
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#94A3B8" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
    </button>
  )
}

function AlertDetailPanel({ detail, error, note, onNote, busy, actionError, canDo, onAction, onClose, onRetry }) {
  const [zoom, setZoom] = useState(null)

  return (
    <aside className="card" aria-label="Chi tiết cảnh báo" style={{ flex: '0 1 440px', minWidth: 320, padding: 20, display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <h2 style={{ margin: 0, fontSize: 18, fontWeight: 700 }}>Chi tiết cảnh báo</h2>
        <button type="button" className="btn" onClick={onClose} aria-label="Đóng chi tiết"
          style={{ ...BTN_BASE, border: '1px solid var(--border-field)', background: '#fff', color: '#334155' }}>Đóng</button>
      </div>

      {error && (
        <div role="alert" style={{ display: 'flex', flexDirection: 'column', gap: 10, color: 'var(--danger-text)', fontSize: 14 }}>
          <span>Lỗi tải chi tiết: {error}</span>
          <button type="button" className="btn" onClick={onRetry} style={{ ...BTN_BASE, alignSelf: 'flex-start', background: 'var(--action)', color: '#fff' }}>Thử lại</button>
        </div>
      )}
      {!error && !detail && <div style={{ color: 'var(--text-secondary)', fontSize: 14 }}>Đang tải…</div>}

      {detail && (
        <>
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
            <LevelPill level={detail.level} />
            <SeverityBadge severity={detail.severity} label={detail.severity_label || `Mức ${detail.severity}`} />
            <StatusPill status={detail.status} />
          </div>

          <dl style={{ margin: 0, display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0,1fr))', gap: '12px 16px', fontSize: 14 }}>
            <Info label="Cửa hàng">
              {detail.store_id ? <Link to={`/stores/${detail.store_id}`} style={LINK}>{detail.store_name || detail.store_id}</Link> : '—'}
            </Info>
            <Info label="Camera">
              <Link to={`/cameras/${detail.camera_id}`} style={LINK}>{detail.camera_name || detail.camera_id}</Link>
            </Info>
            <Info label="Khu vực">{detail.area || '—'}</Info>
            <Info label="Vị trí camera">{detail.camera_location || '—'}</Info>
            <Info label="Thời gian">{fmtDateTime(detail.timestamp)}</Info>
            <Info label="Điểm nguy cơ">{detail.score ?? '—'}</Info>
            {detail.reviewed_at && <Info label="Xử lý lúc">{fmtDateTime(detail.reviewed_at)}</Info>}
            {detail.resolution && <Info label="Kết luận">{detail.resolution === 'false_alarm' ? 'Báo nhầm' : detail.resolution === 'confirmed' ? 'Sự cố thật' : detail.resolution}</Info>}
          </dl>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <h3 style={{ margin: 0, fontSize: 14, fontWeight: 700 }}>Hành vi phát hiện</h3>
            {(!detail.behaviors || detail.behaviors.length === 0) ? (
              <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>Không có thông tin hành vi.</span>
            ) : (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                {detail.behaviors.map((b, i) => (
                  <span key={`${b.behavior || i}_${i}`} style={{ fontSize: 13, background: '#F1F5F9', color: '#334155', borderRadius: 8, padding: '4px 10px' }}>
                    {b.label || b.behavior || 'Hành vi'}{b.score != null && <strong> +{b.score}</strong>}
                  </span>
                ))}
              </div>
            )}
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <h3 style={{ margin: 0, fontSize: 14, fontWeight: 700 }}>Ảnh bằng chứng ({detail.snapshots?.length || 0})</h3>
            {(!detail.snapshots || detail.snapshots.length === 0) ? (
              <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>Cảnh báo này chưa có ảnh bằng chứng.</span>
            ) : (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(120px, 1fr))', gap: 8 }}>
                {detail.snapshots.map((s, i) => <SnapshotThumb key={`${detail.id}_${i}`} path={s} index={i} onOpen={setZoom} />)}
              </div>
            )}
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <label htmlFor="alert-note" style={{ fontSize: 14, fontWeight: 700 }}>Ghi chú</label>
            {detail.notes && (
              <div style={{ fontSize: 13, background: '#F8FAFC', borderRadius: 10, padding: '10px 12px', whiteSpace: 'pre-wrap' }}>{detail.notes}</div>
            )}
            <ActionArea
              detail={detail} note={note} onNote={onNote} busy={busy} canDo={canDo} onAction={onAction} actionError={actionError}
            />
          </div>
        </>
      )}
      {zoom && <SnapshotLightbox src={zoom.src} label={zoom.label} onClose={() => setZoom(null)} />}
    </aside>
  )
}

function ActionArea({ detail, note, onNote, busy, canDo, onAction, actionError }) {
  const available = ACTIONS.filter((a) => a.from.includes(detail.status) && canDo(a))
  const finished = !['new', 'reviewing', 'confirmed'].includes(detail.status)

  return (
    <>
      {!finished && available.length > 0 && (
        <>
          <textarea
            id="alert-note" value={note} onChange={(e) => onNote(e.target.value)} rows={3} maxLength={1000}
            placeholder="Ghi chú xử lý (tuỳ chọn) — gửi kèm khi xác nhận, báo nhầm hoặc đã xử lý. Ghi chú mới thay thế ghi chú cũ."
            style={{ font: '500 14px Inter, system-ui, sans-serif', border: '1px solid var(--border-field)', borderRadius: 12, padding: '10px 14px', resize: 'vertical', color: 'var(--text-primary)' }}
          />
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
            {available.map((a) => (
              <button key={a.key} type="button" className="btn" disabled={busy} onClick={() => onAction(a)}
                style={{ ...BTN_BASE, ...ACTION_STYLE[a.variant], opacity: busy ? 0.6 : 1 }}>
                {a.label}
              </button>
            ))}
          </div>
        </>
      )}
      {!finished && available.length === 0 && (
        <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>Bạn không có quyền xử lý cảnh báo này.</span>
      )}
      {finished && !detail.notes && (
        <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>Cảnh báo đã đóng, không có ghi chú.</span>
      )}
      {actionError && <div role="alert" style={{ fontSize: 13, color: 'var(--danger-text)' }}>{actionError}</div>}
    </>
  )
}

const ACTION_STYLE = {
  default: { background: 'var(--action)', color: '#fff' },
  ok: { background: 'var(--ok-dot)', color: '#fff' },
  muted: { background: '#F1F5F9', color: '#334155' },
}
const LINK = { color: 'var(--action-dark)', fontWeight: 600 }

function Info({ label, children }) {
  return (
    <div style={{ minWidth: 0 }}>
      <dt style={{ color: 'var(--text-secondary)', fontSize: 12 }}>{label}</dt>
      <dd style={{ margin: 0, fontWeight: 600, overflowWrap: 'anywhere' }}>{children}</dd>
    </div>
  )
}

function SnapshotThumb({ path, index, onOpen }) {
  const [failed, setFailed] = useState(false)
  const src = snapshotSrc(path)
  const label = `Ảnh bằng chứng ${index + 1}`
  if (failed) {
    return (
      <div title="Không tải được ảnh" style={{ aspectRatio: '16 / 10', background: '#EEF2F7', color: '#94A3B8', borderRadius: 8, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 12 }}>
        Lỗi ảnh
      </div>
    )
  }
  return (
    <button type="button" onClick={() => onOpen({ src, label })} aria-label={`Phóng to ${label.toLowerCase()}`}
      style={{ padding: 0, border: 0, background: '#E2E8F0', borderRadius: 8, overflow: 'hidden', cursor: 'zoom-in', aspectRatio: '16 / 10' }}>
      <img src={src} alt={label} loading="lazy" draggable={false} onError={() => setFailed(true)}
        style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }} />
    </button>
  )
}

function SnapshotLightbox({ src, label, onClose }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div role="dialog" aria-modal="true" aria-label={label} onClick={onClose} style={{
      position: 'fixed', inset: 0, zIndex: 1000, background: 'rgba(15,23,42,0.78)', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24,
    }}>
      <div onClick={(e) => e.stopPropagation()} style={{ background: '#fff', borderRadius: 16, padding: 16, width: 'min(960px, 100%)', maxHeight: '100%', overflow: 'auto', display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
          <h3 style={{ margin: 0, fontSize: 18, fontWeight: 700 }}>{label}</h3>
          <button type="button" onClick={onClose} className="btn" style={{ ...BTN_BASE, border: '1px solid var(--border-field)', background: '#fff' }}>Đóng</button>
        </div>
        <img src={src} alt={label} style={{ width: '100%', height: 'auto', borderRadius: 8, display: 'block' }} />
      </div>
    </div>
  )
}
