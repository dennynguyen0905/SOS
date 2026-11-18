import React, { useState, useEffect } from 'react'
import { api, CAMERA_API_DEFAULT } from '../api.js'

const LIMIT = 20

const defaultForm = () => ({
  id: '', name: '', location: '', type: 'ngan_hang',
  lat: 10.7769, lon: 106.7009,
  rtsp_url: '', stream_api_url: CAMERA_API_DEFAULT, notes: ''
})

export default function CamerasView() {
  const [cameras, setCameras] = useState([])
  const [showModal, setShowModal] = useState(false)
  const [editMode, setEditMode] = useState(false)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState('')
  const [deletingCamera, setDeletingCamera] = useState(null)
  const [form, setForm] = useState(defaultForm())

  // Webhook key modal state
  const [webhookResult, setWebhookResult] = useState(null) // { camera_id, camera_name, webhook_key }
  const [regeneratingId, setRegeneratingId] = useState(null)
  const [keyCopied, setKeyCopied] = useState(false)

  // Pagination state
  const [total, setTotal] = useState(0)
  const [offset, setOffset] = useState(0)
  const [loading, setLoading] = useState(false)

  async function loadCameras(off) {
    setLoading(true)
    try {
      const data = await api.getCameras({ limit: LIMIT, offset: off ?? 0 })
      setCameras(data.cameras || [])
      setTotal(data.total || 0)
    }
    catch (e) { console.error(e) }
    finally { setLoading(false) }
  }

  useEffect(() => { loadCameras(0) }, [])

  useEffect(() => {
    if (offset > 0) loadCameras(offset)
  }, [offset])

  function openAddModal() { setForm(defaultForm()); setEditMode(false); setFormError(''); setShowModal(true) }
  function editCamera(cam) { setForm({ ...cam }); setEditMode(true); setFormError(''); setShowModal(true) }
  function closeModal() { setShowModal(false); setFormError('') }
  function setField(k, v) { setForm(f => ({ ...f, [k]: v })) }

  async function saveCamera(e) {
    e.preventDefault(); setSaving(true); setFormError('')
    try {
      if (editMode) {
        const { id, ...data } = form
        await api.updateCamera(id, data)
        closeModal(); await loadCameras()
      } else {
        const res = await api.createCamera(form)
        closeModal()
        // Show the generated webhook key
        setWebhookResult({
          camera_id: res.camera_id,
          camera_name: form.name,
          webhook_key: res.webhook_key,
          is_new: true,
        })
        await loadCameras()
      }
    } catch (err) { setFormError(err.message) }
    finally { setSaving(false) }
  }

  async function deleteCamera() {
    if (!deletingCamera) return
    try { await api.deleteCamera(deletingCamera.id); setDeletingCamera(null); await loadCameras() }
    catch (e) { console.error(e) }
  }

  async function regenerateKey(cam) {
    setRegeneratingId(cam.id)
    try {
      const res = await api.regenerateWebhookKey(cam.id)
      setWebhookResult({
        camera_id: cam.id,
        camera_name: cam.name,
        webhook_key: res.webhook_key,
        is_new: false,
      })
      await loadCameras()
    } catch (e) { console.error(e) }
    finally { setRegeneratingId(null) }
  }

  function copyKey(key) {
    navigator.clipboard.writeText(key).then(() => {
      setKeyCopied(true)
      setTimeout(() => setKeyCopied(false), 2000)
    })
  }

  return (
    <div className="cameras-view">
      <div className="view-header">
        <div className="view-header-left"><span className="text-sm text-muted">{total} camera</span></div>
        <button className="btn btn-primary" onClick={openAddModal}>+ Thêm Camera</button>
      </div>

      <div className="cameras-grid">
        {cameras.map(cam => (
          <div key={cam.id} className={`camera-card${cam.active_alerts > 0 ? ' cam-robbery' : ''}${!cam.is_online ? ' cam-offline' : ''}`}>
            <div className="cam-card-status">
              <div className={`cam-status-dot-lg ${cam.is_online ? 'online' : 'offline'}`} />
              <span className="text-xs">{cam.is_online ? 'Online' : 'Offline'}</span>
              {cam.active_alerts > 0 && <span className="badge badge-robbery cam-alert-badge">🚨 {cam.active_alerts} báo động</span>}
            </div>
            <div className="cam-card-header">
              <div className="cam-card-icon">📡</div>
              <div className="cam-card-id mono">{cam.id}</div>
            </div>
            <h3 className="cam-card-name">{cam.name}</h3>
            <p className="cam-card-location text-sm text-muted">📍 {cam.location}</p>
            <div className="cam-card-coords mono text-xs text-muted">{cam.lat?.toFixed(4)}, {cam.lon?.toFixed(4)}</div>

            {/* Webhook key status */}
            {cam.has_webhook_key !== undefined && (
              <div className="cam-webhook-status">
                {cam.has_webhook_key
                  ? <span className="wh-badge wh-ok">🔑 {cam.webhook_key_masked}</span>
                  : <span className="wh-badge wh-none">⚠️ Chưa có webhook key</span>
                }
              </div>
            )}

            {cam.stream_api_url && (
              <div className="cam-card-stream">
                <a href={`${cam.stream_api_url}/api/stream/public`} target="_blank" rel="noreferrer" className="btn btn-ghost btn-xs">📹 Xem Live</a>
              </div>
            )}
            <div className="cam-card-actions">
              <button className="btn btn-ghost btn-xs" onClick={() => editCamera(cam)}>✏️ Sửa</button>
              <button
                className="btn btn-ghost btn-xs"
                onClick={() => regenerateKey(cam)}
                disabled={regeneratingId === cam.id}
                title="Tạo webhook key mới cho camera này"
              >
                {regeneratingId === cam.id ? '⏳' : '🔑'} {cam.has_webhook_key ? 'Cấp key mới' : 'Tạo key'}
              </button>
              <button className="btn btn-danger btn-xs" onClick={() => setDeletingCamera(cam)}>🗑 Xóa</button>
            </div>
          </div>
        ))}
        <div className="camera-card cam-add-card" onClick={openAddModal}>
          <div className="cam-add-icon">+</div>
          <div className="cam-add-text">Thêm Camera mới</div>
        </div>
      </div>

      {total > LIMIT && (
        <div className="pagination" style={{ display: 'flex', justifyContent: 'center', marginTop: 24, gap: 16, alignItems: 'center' }}>
          <button className="btn btn-ghost btn-sm" disabled={offset === 0} onClick={() => setOffset(o => Math.max(0, o - LIMIT))}>← Trước</button>
          <span className="text-sm text-muted">{offset + 1} – {Math.min(offset + LIMIT, total)} / {total}</span>
          <button className="btn btn-ghost btn-sm" disabled={offset + LIMIT >= total} onClick={() => setOffset(o => o + LIMIT)}>Sau →</button>
        </div>
      )}

      {/* Add/Edit Modal */}
      {showModal && (
        <div className="modal-overlay" onClick={e => e.target === e.currentTarget && closeModal()}>
          <div className="modal-box" style={{ maxWidth: 480 }}>
            <div className="modal-header">
              <h3 className="modal-title">{editMode ? 'Sửa Camera' : 'Thêm Camera mới'}</h3>
              <button className="btn btn-icon btn-ghost" onClick={closeModal}>✕</button>
            </div>
            <form onSubmit={saveCamera} className="modal-form">
              <div className="form-grid">
                <div className={`form-group${editMode ? ' col-span-2' : ''}`}>
                  <label className="form-label">Camera ID *</label>
                  <input className="form-input" value={form.id} onChange={e => setField('id', e.target.value)} placeholder="CAM-001" required disabled={editMode} />
                </div>
                <div className="form-group col-span-2">
                  <label className="form-label">Tên camera *</label>
                  <input className="form-input" value={form.name} onChange={e => setField('name', e.target.value)} placeholder="Camera Sảnh Chính" required />
                </div>
                <div className="form-group col-span-2">
                  <label className="form-label">Địa điểm *</label>
                  <input className="form-input" value={form.location} onChange={e => setField('location', e.target.value)} placeholder="Ngân hàng Chi nhánh Quận 1" required />
                </div>
                <div className="form-group col-span-2">
                  <label className="form-label">Loại Marker *</label>
                  <select className="form-input" value={form.type} onChange={e => setField('type', e.target.value)}>
                    <option value="ngan_hang">Ngân hàng</option>
                    <option value="tiem_vang">Tiệm vàng</option>
                  </select>
                </div>
                <div className="form-group">
                  <label className="form-label">Vĩ độ (Lat)</label>
                  <input className="form-input" type="number" step="any" value={form.lat} onChange={e => setField('lat', parseFloat(e.target.value))} placeholder="10.7769" required />
                </div>
                <div className="form-group">
                  <label className="form-label">Kinh độ (Lon)</label>
                  <input className="form-input" type="number" step="any" value={form.lon} onChange={e => setField('lon', parseFloat(e.target.value))} placeholder="106.7009" required />
                </div>
                <div className="form-group col-span-2">
                  <label className="form-label">SOS-Camera API URL</label>
                  <input className="form-input" value={form.stream_api_url} onChange={e => setField('stream_api_url', e.target.value)} placeholder={CAMERA_API_DEFAULT} />
                </div>
                <div className="form-group col-span-2">
                  <label className="form-label">RTSP URL</label>
                  <input className="form-input" value={form.rtsp_url} onChange={e => setField('rtsp_url', e.target.value)} placeholder="rtsp://..." />
                </div>
                <div className="form-group col-span-2">
                  <label className="form-label">Ghi chú</label>
                  <input className="form-input" value={form.notes} onChange={e => setField('notes', e.target.value)} placeholder="Ghi chú thêm..." />
                </div>
              </div>
              {!editMode && (
                <div className="webhook-create-note">
                  🔑 Webhook key sẽ được <strong>tự động tạo</strong> khi thêm camera. Key hiển thị một lần duy nhất — hãy sao chép ngay vào file <code>.env</code> của SOS-Camera.
                </div>
              )}
              {formError && <div className="form-error">{formError}</div>}
              <div className="modal-footer">
                <button type="button" className="btn btn-ghost" onClick={closeModal}>Hủy</button>
                <button type="submit" className="btn btn-primary" disabled={saving}>{saving ? 'Đang lưu...' : editMode ? 'Cập nhật' : 'Thêm Camera'}</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Webhook Key Display Modal */}
      {webhookResult && (
        <div className="modal-overlay" onClick={e => e.target === e.currentTarget && setWebhookResult(null)}>
          <div className="modal-box" style={{ maxWidth: 520 }}>
            <div className="modal-header">
              <div>
                <h3 className="modal-title">🔑 {webhookResult.is_new ? 'Webhook Key được tạo' : 'Webhook Key mới'}</h3>
                <p className="modal-subtitle text-sm text-muted">{webhookResult.camera_name} ({webhookResult.camera_id})</p>
              </div>
              <button className="btn btn-icon btn-ghost" onClick={() => setWebhookResult(null)}>✕</button>
            </div>
            <div style={{ padding: '20px 24px', display: 'flex', flexDirection: 'column', gap: 16 }}>
              <div className="webhook-key-warning">
                ⚠️ Key này chỉ hiển thị <strong>một lần duy nhất</strong>. Sao chép ngay bây giờ và lưu vào file <code>.env</code> của SOS-Camera tương ứng.
              </div>
              <div>
                <div className="form-label" style={{ marginBottom: 8 }}>Webhook Key</div>
                <div className="webhook-key-box">
                  <code className="webhook-key-text">{webhookResult.webhook_key}</code>
                  <button className={`btn btn-sm ${keyCopied ? 'btn-success' : 'btn-primary'}`} onClick={() => copyKey(webhookResult.webhook_key)}>
                    {keyCopied ? '✓ Đã sao chép' : '📋 Sao chép'}
                  </button>
                </div>
              </div>
              <div className="webhook-env-hint">
                <div className="form-label" style={{ marginBottom: 6 }}>Thêm vào <code>SOS-Camera/backend/.env</code></div>
                <code className="env-snippet">
                  MONITOR_WEBHOOK_KEY={webhookResult.webhook_key}
                </code>
              </div>
            </div>
            <div className="modal-footer">
              <button className="btn btn-primary" onClick={() => setWebhookResult(null)}>Đã lưu key</button>
            </div>
          </div>
        </div>
      )}

      {/* Delete Confirm */}
      {deletingCamera && (
        <div className="modal-overlay" onClick={e => e.target === e.currentTarget && setDeletingCamera(null)}>
          <div className="modal-box" style={{ maxWidth: 360, padding: 28 }}>
            <h3 style={{ marginBottom: 12 }}>Xác nhận xóa?</h3>
            <p className="text-sm text-muted">Xóa camera <strong>{deletingCamera.name}</strong> sẽ xóa toàn bộ lịch sử cảnh báo liên quan.</p>
            <div style={{ display: 'flex', gap: 10, marginTop: 20, justifyContent: 'flex-end' }}>
              <button className="btn btn-ghost" onClick={() => setDeletingCamera(null)}>Hủy</button>
              <button className="btn btn-danger" onClick={deleteCamera}>Xóa</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
