/**
 * Thẻ 'Khoá camera' trong trang Cài đặt: danh sách camera và khoá webhook (thiết bị ngoài dùng
 * khoá này để gửi cảnh báo vào hệ thống); cho phép tạo khoá mới.
 */
import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import {
  SectionCard, Notice, Badge, Modal, primaryBtn, secondaryBtn, dangerBtn, smallBtn,
} from './SettingsParts'

const COLS = 'minmax(0,1.6fr) minmax(0,1.6fr) 110px minmax(0,1.8fr) 170px'

// Bảng camera kèm khoá webhook (đã che bớt).
export default function SettingsCameraKeys() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [confirming, setConfirming] = useState(null) // camera
  const [created, setCreated] = useState(null) // { camera, key }

  const load = useCallback(async () => {
    try {
      setData(await api.cameras({ limit: 200 }))
      setError(null)
    } catch (e) {
      setError(e.message)
    }
  }, [])

  useEffect(() => { load() }, [load])

  return (
    <SectionCard
      title="Khoá webhook camera"
      subtitle="Thiết bị gửi cảnh báo qua webhook dùng khoá này (header X-Webhook-Key). Khoá chỉ hiện đầy đủ một lần khi xoay."
    >
      {error && (
        <Notice kind="error">
          Lỗi tải danh sách camera: {error}{' '}
          <button type="button" className="btn" style={{ ...smallBtn, marginLeft: 8 }} onClick={load}>Thử lại</button>
        </Notice>
      )}
      {!data && !error && <div style={{ padding: 24, color: 'var(--text-secondary)' }}>Đang tải…</div>}

      {data && (
        <div style={{ overflowX: 'auto', border: '1px solid var(--border-card)', borderRadius: 14 }}>
          <div style={{ minWidth: 860 }}>
            <div style={{
              display: 'grid', gridTemplateColumns: COLS, gap: 16, padding: '12px 20px', background: '#F8FAFC',
              fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', letterSpacing: '0.04em', textTransform: 'uppercase',
            }}>
              <span>Camera</span><span>Cửa hàng</span><span>Trạng thái</span><span>Khoá hiện tại</span><span />
            </div>

            {data.cameras.length === 0 && (
              <div style={{ padding: '40px 24px', textAlign: 'center', borderTop: '1px solid #EEF2F7' }}>
                <div style={{ fontSize: 15, fontWeight: 600 }}>Chưa có camera nào</div>
              </div>
            )}

            {data.cameras.map((c) => (
              <div key={c.id} className="row-link" style={{
                display: 'grid', gridTemplateColumns: COLS, gap: 16, alignItems: 'center',
                padding: '14px 20px', borderTop: '1px solid #EEF2F7',
              }}>
                <span style={{ fontSize: 15, fontWeight: 600, overflowWrap: 'anywhere' }}>{c.name}</span>
                <span style={{ fontSize: 14, color: 'var(--text-secondary)', overflowWrap: 'anywhere' }}>{c.store_name || '—'}</span>
                <span><Badge tone={c.is_online ? 'ok' : 'neutral'}>{c.is_online ? 'Trực tuyến' : 'Ngoại tuyến'}</Badge></span>
                <code style={{ fontSize: 13, color: '#334155', overflowWrap: 'anywhere' }}>{c.webhook_key_masked || 'Chưa có khoá'}</code>
                <span style={{ display: 'flex', justifyContent: 'flex-end' }}>
                  <button type="button" className="btn" style={smallBtn} onClick={() => setConfirming(c)}>Xoay khoá webhook</button>
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {confirming && (
        <RotateDialog
          camera={confirming}
          onClose={() => setConfirming(null)}
          onDone={(key) => {
            setCreated({ camera: confirming, key })
            setConfirming(null)
            load()
          }}
        />
      )}
      {created && <NewKeyDialog camera={created.camera} keyValue={created.key} onClose={() => setCreated(null)} />}
    </SectionCard>
  )
}

// Hộp thoại xác nhận tạo khoá mới (khoá cũ hết hiệu lực ngay).
function RotateDialog({ camera, onClose, onDone }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function confirm() {
    setBusy(true)
    setError(null)
    try {
      const res = await api.regenerateCameraKey(camera.id)
      onDone(res.webhook_key)
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <Modal title="Xoay khoá webhook?" onClose={onClose} busy={busy}>
      <p style={{ margin: 0, fontSize: 14, lineHeight: 1.5 }}>
        Tạo khoá mới cho camera <strong>{camera.name}</strong>. Khoá cũ sẽ vô hiệu ngay lập tức.
      </p>
      <Notice kind="error">
        Thiết bị đang gửi webhook cho camera này sẽ ngừng hoạt động (bị từ chối 401) cho đến khi bạn cập nhật khoá mới vào cấu hình thiết bị.
      </Notice>
      {error && <Notice kind="error">{error}</Notice>}
      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
        <button type="button" className="btn" style={secondaryBtn} onClick={onClose} disabled={busy}>Huỷ</button>
        <button type="button" className="btn" style={{ ...dangerBtn, opacity: busy ? 0.7 : 1 }} onClick={confirm} disabled={busy}>
          {busy ? 'Đang tạo khoá…' : 'Xoay khoá'}
        </button>
      </div>
    </Modal>
  )
}

// Hiện khoá mới đúng một lần để người quản trị sao chép.
function NewKeyDialog({ camera, keyValue, onClose }) {
  const [copied, setCopied] = useState(null) // null | 'ok' | 'fail'

  async function copy() {
    try {
      await navigator.clipboard.writeText(keyValue)
      setCopied('ok')
    } catch {
      setCopied('fail') // không có clipboard API (http) — người dùng tự bôi đen và sao chép
    }
  }

  return (
    <Modal title="Khoá webhook mới" onClose={onClose} width={560}>
      <p style={{ margin: 0, fontSize: 14, lineHeight: 1.5 }}>
        Đã tạo khoá mới cho camera <strong>{camera.name}</strong>.
      </p>
      <Notice kind="error">
        Khoá này chỉ hiện MỘT lần. Hãy sao chép và lưu lại ngay, rồi cập nhật vào thiết bị. Sau khi đóng hộp thoại này sẽ không xem lại được khoá đầy đủ.
      </Notice>
      <div style={{ display: 'flex', gap: 10, alignItems: 'stretch' }}>
        <input
          className="field" readOnly value={keyValue} aria-label="Khoá webhook mới"
          onFocus={(e) => e.target.select()}
          style={{ flex: 1, minWidth: 0, fontFamily: 'ui-monospace, Consolas, monospace' }}
        />
        <button type="button" className="btn" style={primaryBtn} onClick={copy}>
          {copied === 'ok' ? 'Đã sao chép' : 'Sao chép'}
        </button>
      </div>
      {copied === 'fail' && <Notice kind="error">Trình duyệt không cho sao chép tự động. Hãy bôi đen khoá ở trên và sao chép thủ công.</Notice>}
      <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
        <button type="button" className="btn" style={secondaryBtn} onClick={onClose}>Tôi đã lưu khoá</button>
      </div>
    </Modal>
  )
}
