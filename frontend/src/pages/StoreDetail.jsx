/**
 * Trang chi tiết cửa hàng: thông tin (sửa được nếu có quyền), bản đồ vị trí, lưới camera và
 * các cảnh báo gần đây của cửa hàng.
 */
import { useEffect, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth/AuthContext'
import { Breadcrumb } from '../components/Common'
import CameraTile from '../components/CameraTile'
import AlertRow from '../components/AlertRow'
import StoreMap, { hasValidCoords } from '../components/StoreMap'

const TABS = ['Camera', 'Cảnh báo', 'Thông tin']

// Tải cửa hàng và 10 cảnh báo mới nhất.
export default function StoreDetail() {
  const { id } = useParams()
  const [store, setStore] = useState(null)
  const [alerts, setAlerts] = useState(null)
  const [searchParams] = useSearchParams()
  const [tab, setTab] = useState(searchParams.get('edit') === '1' ? 'Thông tin' : 'Camera')
  const [error, setError] = useState(null)

  useEffect(() => {
    setStore(null)
    api.store(id).then(setStore).catch((e) => setError(e.message))
    api.alerts({ store_id: id, limit: 10 }).then((r) => setAlerts(r.alerts)).catch(() => {})
  }, [id])

  if (error) return <div style={{ padding: 40, color: 'var(--danger-text)' }}>Lỗi tải dữ liệu: {error}</div>
  if (!store) return <div style={{ padding: 40, color: 'var(--text-secondary)' }}>Đang tải…</div>

  const openAlerts = alerts ? alerts.filter((a) => a.is_open) : []

  return (
    <>
      <Breadcrumb items={[{ label: 'Cửa hàng', to: '/stores' }, { label: store.name }]} />

      <header style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 16 }}>
        <div style={{ width: 56, height: 56, borderRadius: 16, background: 'var(--action-bg)', color: 'var(--action-dark)', display: 'flex', alignItems: 'center', justifyContent: 'center', flex: '0 0 auto' }}>
          <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 21h18M5 21V8l7-4 7 4v13M9 21v-6h6v6" /></svg>
        </div>
        <div style={{ flex: '1 1 260px', display: 'flex', flexDirection: 'column', gap: 4 }}>
          <h1 style={{ margin: 0, fontSize: 28, fontWeight: 700, letterSpacing: '-0.01em' }}>{store.name}</h1>
          <span style={{ fontSize: 14, color: 'var(--text-secondary)' }}>
            Khu vực: {store.area || '—'} · {store.camera_total} camera · {store.camera_online} đang trực tuyến
          </span>
        </div>
        {store.open_alerts > 0 && (
          <span style={{
            display: 'inline-flex', alignItems: 'center', gap: 8, background: 'var(--danger-bg)', color: 'var(--danger-text)',
            border: '1px solid var(--danger-border)', borderRadius: 999, padding: '10px 16px', fontSize: 14, fontWeight: 700,
          }}>
            <span style={{ width: 8, height: 8, borderRadius: 999, background: 'var(--danger-button)' }} />
            {store.open_alerts} báo động chưa xử lý
          </span>
        )}
      </header>

      <div role="tablist" aria-label="Nội dung cửa hàng" style={{ display: 'flex', gap: 4, borderBottom: '1px solid var(--border-field)' }}>
        {TABS.map((t) => (
          <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)} style={{
            minHeight: 44, padding: '0 18px', border: 0, background: 'transparent', cursor: 'pointer', marginBottom: -1,
            borderBottom: `3px solid ${tab === t ? 'var(--sidebar-active)' : 'transparent'}`,
            color: tab === t ? 'var(--sidebar-active)' : '#475569',
            font: `${tab === t ? 700 : 600} 14px 'Inter', system-ui, sans-serif`,
          }}>
            {t === 'Camera' ? `Camera (${store.cameras.length})` : t === 'Cảnh báo' ? `Cảnh báo (${alerts?.length ?? '…'})` : t}
          </button>
        ))}
      </div>

      {tab === 'Camera' && (
        <section style={{ display: 'flex', flexWrap: 'wrap', gap: 20, alignItems: 'flex-start' }}>
          <div style={{ flex: '999 1 520px', minWidth: 0, display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0,1fr))', gap: 16 }}>
            {store.cameras.length === 0 && <span style={{ color: 'var(--text-secondary)' }}>Chưa có camera.</span>}
            {store.cameras.map((c) => <CameraTile key={c.id} camera={c} />)}
          </div>
          <SidePanel store={store} openAlerts={openAlerts} />
          <div className="card" style={{ flex: '1 1 100%', padding: 20, height: 380, boxSizing: 'border-box' }}>
            <StoreMap stores={mapPoints(store)} single minHeight={220} />
          </div>
        </section>
      )}

      {tab === 'Cảnh báo' && (
        <section className="card" style={{ padding: '8px 0' }}>
          {(alerts || []).length === 0 && <div style={{ padding: 24, color: 'var(--text-secondary)' }}>Chưa có cảnh báo.</div>}
          {(alerts || []).map((a) => <AlertRow key={a.id} alert={a} />)}
        </section>
      )}

      {tab === 'Thông tin' && (
        <StoreInfo store={store} onSaved={setStore} startEditing={searchParams.get('edit') === '1'} />
      )}
    </>
  )
}

// Điểm vẽ trên bản đồ của cửa hàng: ưu tiên toạ độ cửa hàng; nếu chưa có thì
// lấy trung bình toạ độ các camera hợp lệ; không có gì thì không vẽ (mảng rỗng).
function mapPoints(store) {
  let { lat, lon } = store
  if (!hasValidCoords({ lat, lon })) {
    const cams = (store.cameras || []).filter(hasValidCoords)
    if (cams.length === 0) return []
    lat = cams.reduce((a, c) => a + c.lat, 0) / cams.length
    lon = cams.reduce((a, c) => a + c.lon, 0) / cams.length
  }
  return [{ id: store.id, name: store.name, lat, lon, status: store.status, open_alerts: store.open_alerts }]
}

const LABEL_STYLE = { display: 'flex', flexDirection: 'column', gap: 6, fontSize: 13, fontWeight: 600, color: '#475569' }

// Khối "Thông tin" của cửa hàng: xem + (nếu có quyền manage_stores) sửa inline.
function StoreInfo({ store, onSaved, startEditing }) {
  const { hasPermission } = useAuth()
  const canEdit = hasPermission('manage_stores')
  const [editing, setEditing] = useState(startEditing && canEdit)
  const [form, setForm] = useState({ name: '', area: '', address: '', phone: '' })
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState(null)

  const startEdit = () => {
    setForm({ name: store.name || '', area: store.area || '', address: store.address || '', phone: store.phone || '' })
    setSaveError(null)
    setEditing(true)
  }

  // Mở sẵn chế độ sửa khi vào từ /stores/{id}?edit=1
  useEffect(() => {
    if (startEditing && canEdit) startEdit()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }))

  const save = async (e) => {
    e.preventDefault()
    const name = form.name.trim()
    if (!name) { setSaveError('Tên cửa hàng không được để trống'); return }
    setSaving(true)
    setSaveError(null)
    try {
      await api.updateStore(store.id, {
        name,
        area: form.area.trim() || null,
        address: form.address.trim() || null,
        phone: form.phone.trim() || null,
      })
      onSaved(await api.store(store.id))
      setEditing(false)
    } catch (err) {
      setSaveError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="card" style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 12, maxWidth: 460 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Thông tin</h2>
        {canEdit && !editing && (
          <button type="button" className="btn" onClick={startEdit} style={{
            minHeight: 36, padding: '0 16px', border: '1px solid var(--border-field)', background: 'var(--bg-card)', color: 'var(--text-primary)',
          }}>Sửa</button>
        )}
      </div>

      {!editing ? (
        <dl style={{ margin: 0, display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '10px 16px', fontSize: 14 }}>
          <dt style={{ color: 'var(--text-secondary)' }}>Tên</dt><dd style={{ margin: 0, fontWeight: 600 }}>{store.name}</dd>
          <dt style={{ color: 'var(--text-secondary)' }}>Khu vực</dt><dd style={{ margin: 0, fontWeight: 600 }}>{store.area || '—'}</dd>
          <dt style={{ color: 'var(--text-secondary)' }}>Địa chỉ</dt><dd style={{ margin: 0, fontWeight: 600 }}>{store.address || '—'}</dd>
          <dt style={{ color: 'var(--text-secondary)' }}>Liên hệ</dt><dd style={{ margin: 0, fontWeight: 600 }}>{store.phone || '—'}</dd>
        </dl>
      ) : (
        <form onSubmit={save} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <label style={LABEL_STYLE}>
            Tên cửa hàng
            <input className="field" value={form.name} onChange={set('name')} maxLength={200} autoFocus required />
          </label>
          <label style={LABEL_STYLE}>
            Khu vực
            <input className="field" value={form.area} onChange={set('area')} maxLength={100} />
          </label>
          <label style={LABEL_STYLE}>
            Địa chỉ
            <input className="field" value={form.address} onChange={set('address')} maxLength={500} />
          </label>
          <label style={LABEL_STYLE}>
            Số điện thoại
            <input className="field" type="tel" value={form.phone} onChange={set('phone')} maxLength={50} />
          </label>

          {saveError && <span style={{ color: 'var(--danger-text)', fontSize: 13 }}>{saveError}</span>}

          <div style={{ display: 'flex', gap: 8 }}>
            <button type="submit" disabled={saving} className="btn" style={{
              minHeight: 40, padding: '0 20px', border: 0, background: 'var(--action)', color: '#FFFFFF',
            }}>{saving ? 'Đang lưu…' : 'Lưu'}</button>
            <button type="button" disabled={saving} className="btn" onClick={() => setEditing(false)} style={{
              minHeight: 40, padding: '0 20px', border: '1px solid var(--border-field)', background: 'var(--bg-card)', color: 'var(--text-primary)',
            }}>Huỷ</button>
          </div>
        </form>
      )}
    </section>
  )
}

// Cột bên: cảnh báo đang mở của cửa hàng.
function SidePanel({ store, openAlerts }) {
  return (
    <aside style={{ flex: '1 1 380px', maxWidth: 460, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div className="card" style={{ padding: '20px 0 8px' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '0 20px 8px' }}>
          <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700, whiteSpace: 'nowrap' }}>Cảnh báo cửa hàng</h2>
        </div>
        {openAlerts.length === 0 && <div style={{ padding: '12px 20px', color: 'var(--text-secondary)', fontSize: 13 }}>Không có báo động đang mở.</div>}
        {openAlerts.map((a) => <AlertRow key={a.id} alert={a} />)}
      </div>
      <div className="card" style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 12 }}>
        <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Thông tin</h2>
        <dl style={{ margin: 0, display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '10px 16px', fontSize: 14 }}>
          <dt style={{ color: 'var(--text-secondary)' }}>Khu vực</dt><dd style={{ margin: 0, fontWeight: 600 }}>{store.area || '—'}</dd>
          <dt style={{ color: 'var(--text-secondary)' }}>Địa chỉ</dt><dd style={{ margin: 0, fontWeight: 600 }}>{store.address || '—'}</dd>
          <dt style={{ color: 'var(--text-secondary)' }}>Liên hệ</dt><dd style={{ margin: 0, fontWeight: 600 }}>{store.phone || '—'}</dd>
        </dl>
      </div>
    </aside>
  )
}
