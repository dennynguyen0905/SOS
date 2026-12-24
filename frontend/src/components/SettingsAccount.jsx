/**
 * Thẻ 'Tài khoản' trong trang Cài đặt: thông tin người dùng và đổi mật khẩu.
 */
import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth/AuthContext'
import {
  SectionCard, Notice, Field, Badge, PERMISSION_LABELS, formatTime, primaryBtn, secondaryBtn,
} from './SettingsParts'

// Một dòng 'nhãn: giá trị'.
function InfoRow({ label, children }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 4, minWidth: 0 }}>
      <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', letterSpacing: '0.04em', textTransform: 'uppercase' }}>{label}</span>
      <span style={{ fontSize: 15, fontWeight: 500, overflowWrap: 'anywhere' }}>{children}</span>
    </div>
  )
}

// Tải thông tin tài khoản (/auth/me) và xử lý form đổi mật khẩu.
export default function SettingsAccount() {
  const { user, logout } = useAuth()
  const [me, setMe] = useState(null)
  const [meError, setMeError] = useState(null)

  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null) // { kind, text }

  useEffect(() => {
    let cancelled = false
    api.me().then((r) => { if (!cancelled) setMe(r) }).catch((e) => { if (!cancelled) setMeError(e.message) })
    return () => { cancelled = true }
  }, [])

  // Hiện ngay thông tin đã có trong phiên; me (nếu tải được) bổ sung last_login.
  const info = me || user
  if (!info) return null

  // Kiểm tra phía client trước khi gọi backend (backend vẫn kiểm tra lại).
  function validate() {
    if (!current) return 'Vui lòng nhập mật khẩu hiện tại.'
    if (next.length < 8) return 'Mật khẩu mới phải từ 8 ký tự.'
    if (next === current) return 'Mật khẩu mới phải khác mật khẩu hiện tại.'
    if (next !== again) return 'Ô nhập lại không khớp với mật khẩu mới.'
    return null
  }

  async function onSubmit(e) {
    e.preventDefault()
    const problem = validate()
    if (problem) { setResult({ kind: 'error', text: problem }); return }
    setBusy(true)
    setResult(null)
    try {
      await api.changePassword(current, next)
      setResult({ kind: 'success', text: 'Đã đổi mật khẩu thành công.' })
      setCurrent(''); setNext(''); setAgain('')
    } catch (err) {
      setResult({ kind: 'error', text: err.message })
    } finally {
      setBusy(false)
    }
  }

  const permissions = info.permissions || []

  return (
    <>
      <SectionCard
        title="Tài khoản của tôi"
        subtitle="Thông tin đăng nhập hiện tại"
        action={
          <button type="button" className="btn" style={secondaryBtn} onClick={logout}>Đăng xuất</button>
        }
      >
        {meError && <Notice kind="error">Không tải được thông tin mới nhất: {meError}</Notice>}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 20 }}>
          <InfoRow label="Họ tên">{info.full_name || '—'}</InfoRow>
          <InfoRow label="Tên đăng nhập">{info.username}</InfoRow>
          <InfoRow label="Email">{info.email || '—'}</InfoRow>
          <InfoRow label="Vai trò"><Badge tone="info">{info.role_label || info.role}</Badge></InfoRow>
          <InfoRow label="Đăng nhập gần nhất">{me ? formatTime(me.last_login) : 'Đang tải…'}</InfoRow>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', letterSpacing: '0.04em', textTransform: 'uppercase' }}>Quyền</span>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
            {permissions.length === 0 && <span style={{ fontSize: 14, color: 'var(--text-secondary)' }}>Không có quyền nào.</span>}
            {permissions.map((p) => (
              <span key={p} title={p}><Badge tone="neutral">{PERMISSION_LABELS[p] || p}</Badge></span>
            ))}
          </div>
        </div>
      </SectionCard>

      <SectionCard title="Đổi mật khẩu" subtitle="Mật khẩu mới tối thiểu 8 ký tự và phải khác mật khẩu hiện tại.">
        {info.must_change_password && (
          <Notice kind="error">Tài khoản này đang dùng mật khẩu mặc định. Hãy đổi mật khẩu ngay.</Notice>
        )}
        <form onSubmit={onSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14, maxWidth: 420 }}>
          <Field label="Mật khẩu hiện tại">
            <input className="field" type="password" autoComplete="current-password" value={current}
              onChange={(e) => setCurrent(e.target.value)} disabled={busy} required />
          </Field>
          <Field label="Mật khẩu mới">
            <input className="field" type="password" autoComplete="new-password" minLength={8} value={next}
              onChange={(e) => setNext(e.target.value)} disabled={busy} required />
          </Field>
          <Field label="Nhập lại mật khẩu mới">
            <input className="field" type="password" autoComplete="new-password" value={again}
              onChange={(e) => setAgain(e.target.value)} disabled={busy} required />
          </Field>
          {result && <Notice kind={result.kind} onClose={() => setResult(null)}>{result.text}</Notice>}
          <div>
            <button type="submit" className="btn" disabled={busy} style={{ ...primaryBtn, opacity: busy ? 0.7 : 1 }}>
              {busy ? 'Đang lưu…' : 'Đổi mật khẩu'}
            </button>
          </div>
        </form>
      </SectionCard>
    </>
  )
}
