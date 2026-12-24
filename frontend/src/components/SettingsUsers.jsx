/**
 * Thẻ 'Người dùng' trong trang Cài đặt (chỉ quản trị viên): xem, thêm, sửa vai trò,
 * đặt lại mật khẩu, khoá và xoá tài khoản.
 */
import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth/AuthContext'
import {
  SectionCard, Notice, Field, Badge, Modal, formatTime,
  primaryBtn, secondaryBtn, dangerBtn, smallBtn,
} from './SettingsParts'

const COLS = 'minmax(0,1.8fr) minmax(0,1.2fr) minmax(0,1.3fr) minmax(0,1fr) minmax(0,1.5fr) 250px'

// Lỗi 403 từ backend khi thao tác lên tài khoản quản trị cao cấp.
function explain(err) {
  const m = err.message || ''
  if (/quản trị cao cấp/i.test(m)) return `${m}. Chỉ quản trị viên cao cấp mới được thao tác lên tài khoản này.`
  if (/^Không có quyền/i.test(m)) return 'Bạn không có quyền quản lý người dùng.'
  return m
}

// Bảng người dùng + các nút thao tác.
export default function SettingsUsers() {
  const { user: me } = useAuth()
  const isSuper = me?.role === 'super_admin'

  const [users, setUsers] = useState(null)
  const [roles, setRoles] = useState([])
  const [loadError, setLoadError] = useState(null)
  const [flash, setFlash] = useState(null) // { kind, text }
  const [dialog, setDialog] = useState(null) // { type: 'create'|'edit'|'password'|'delete', user? }

  const load = useCallback(async () => {
    try {
      const [u, r] = await Promise.all([api.users({ limit: 200 }), api.roles()])
      setUsers(u)
      setRoles(r.roles || [])
      setLoadError(null)
    } catch (e) {
      setLoadError(explain(e))
    }
  }, [])

  useEffect(() => { load() }, [load])

  const roleLabel = (id) => roles.find((r) => r.id === id)?.label
  const close = useCallback(() => setDialog(null), [])
  const done = async (text) => {
    setDialog(null)
    setFlash({ kind: 'success', text })
    await load()
  }

  const locked = (u) => u.role === 'super_admin' && !isSuper // backend sẽ trả 403

  return (
    <SectionCard
      title="Quản lý người dùng"
      subtitle={users ? `${users.total} tài khoản` : undefined}
      action={
        <button type="button" className="btn" style={primaryBtn} onClick={() => setDialog({ type: 'create' })} disabled={!users}>
          Thêm người dùng
        </button>
      }
    >
      {flash && <Notice kind={flash.kind} onClose={() => setFlash(null)}>{flash.text}</Notice>}
      {loadError && (
        <Notice kind="error">
          Lỗi tải danh sách người dùng: {loadError}{' '}
          <button type="button" className="btn" style={{ ...smallBtn, marginLeft: 8 }} onClick={load}>Thử lại</button>
        </Notice>
      )}
      {!users && !loadError && <div style={{ padding: 24, color: 'var(--text-secondary)' }}>Đang tải…</div>}

      {users && (
        <div style={{ overflowX: 'auto', border: '1px solid var(--border-card)', borderRadius: 14 }}>
          <div style={{ minWidth: 980 }}>
            <div style={{
              display: 'grid', gridTemplateColumns: COLS, gap: 16, padding: '12px 20px', background: '#F8FAFC',
              fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', letterSpacing: '0.04em', textTransform: 'uppercase',
            }}>
              <span>Họ tên</span><span>Tên đăng nhập</span><span>Vai trò</span><span>Trạng thái</span><span>Đăng nhập gần nhất</span><span />
            </div>

            {users.users.length === 0 && (
              <div style={{ padding: '40px 24px', textAlign: 'center', borderTop: '1px solid #EEF2F7' }}>
                <div style={{ fontSize: 15, fontWeight: 600 }}>Chưa có người dùng nào</div>
              </div>
            )}

            {users.users.map((u) => {
              const self = u.id === me?.id
              const lock = locked(u)
              return (
                <div key={u.id} className="row-link" style={{
                  display: 'grid', gridTemplateColumns: COLS, gap: 16, alignItems: 'center',
                  padding: '14px 20px', borderTop: '1px solid #EEF2F7',
                }}>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 2, minWidth: 0 }}>
                    <span style={{ fontSize: 15, fontWeight: 600, overflowWrap: 'anywhere' }}>
                      {u.full_name || '—'}{self && <span style={{ marginLeft: 8, fontSize: 12, color: 'var(--action-dark)' }}>(bạn)</span>}
                    </span>
                    <span style={{ fontSize: 13, color: 'var(--text-secondary)', overflowWrap: 'anywhere' }}>{u.email || 'Chưa có email'}</span>
                  </div>
                  <span style={{ fontSize: 14, overflowWrap: 'anywhere' }}>{u.username}</span>
                  <span><Badge tone="info">{u.role_label || roleLabel(u.role) || u.role}</Badge></span>
                  <span style={{ display: 'flex', flexDirection: 'column', gap: 4, alignItems: 'flex-start' }}>
                    <Badge tone={u.is_active ? 'ok' : 'neutral'}>{u.is_active ? 'Hoạt động' : 'Đã khoá'}</Badge>
                    {u.must_change_password && <span style={{ fontSize: 12, color: 'var(--warn-text)' }}>Chưa đổi mật khẩu</span>}
                  </span>
                  <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>{formatTime(u.last_login)}</span>
                  <span style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
                    <button type="button" className="btn" style={smallBtn} disabled={lock}
                      title={lock ? 'Chỉ quản trị viên cao cấp được sửa tài khoản này' : undefined}
                      onClick={() => setDialog({ type: 'edit', user: u })}>Sửa</button>
                    <button type="button" className="btn" style={smallBtn} disabled={lock}
                      title={lock ? 'Chỉ quản trị viên cao cấp được đặt lại mật khẩu tài khoản này' : undefined}
                      onClick={() => setDialog({ type: 'password', user: u })}>Đặt lại mật khẩu</button>
                    <button type="button" className="btn"
                      style={{ ...smallBtn, color: 'var(--danger-text)', borderColor: 'var(--danger-border)' }}
                      disabled={self || lock}
                      title={self ? 'Không thể xoá tài khoản đang đăng nhập' : lock ? 'Chỉ quản trị viên cao cấp được xoá tài khoản này' : undefined}
                      onClick={() => setDialog({ type: 'delete', user: u })}>Xoá</button>
                  </span>
                </div>
              )
            })}
          </div>
        </div>
      )}

      {dialog?.type === 'create' && (
        <UserFormDialog mode="create" roles={roles} isSuper={isSuper} onClose={close}
          onDone={(u) => done(`Đã thêm người dùng ${u}.`)} />
      )}
      {dialog?.type === 'edit' && (
        <UserFormDialog mode="edit" user={dialog.user} self={dialog.user.id === me?.id} roles={roles} isSuper={isSuper}
          onClose={close} onDone={() => done(`Đã cập nhật ${dialog.user.username}.`)} />
      )}
      {dialog?.type === 'password' && (
        <ResetPasswordDialog user={dialog.user} onClose={close}
          onDone={() => done(`Đã đặt lại mật khẩu cho ${dialog.user.username}.`)} />
      )}
      {dialog?.type === 'delete' && (
        <DeleteDialog user={dialog.user} onClose={close}
          onDone={() => done(`Đã xoá người dùng ${dialog.user.username}.`)} />
      )}
    </SectionCard>
  )
}

// Form thêm/sửa người dùng (tên, email, vai trò, trạng thái).
function UserFormDialog({ mode, user, self = false, roles, isSuper, onClose, onDone }) {
  const creating = mode === 'create'
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [fullName, setFullName] = useState(user?.full_name || '')
  const [email, setEmail] = useState(user?.email || '')
  const [role, setRole] = useState(user?.role || 'viewer')
  const [active, setActive] = useState(user ? !!user.is_active : true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  // Quản trị viên thường không được gán vai trò quản trị cao cấp (trừ khi người này vốn là vậy).
  const roleOptions = roles.filter((r) => isSuper || r.id !== 'super_admin' || r.id === user?.role)
  const roleDesc = roles.find((r) => r.id === role)

  async function onSubmit(e) {
    e.preventDefault()
    setError(null)
    if (!fullName.trim()) return setError('Vui lòng nhập họ tên.')
    if (creating) {
      if (!username.trim()) return setError('Vui lòng nhập tên đăng nhập.')
      if (password.length < 8) return setError('Mật khẩu phải từ 8 ký tự.')
    }
    setBusy(true)
    try {
      if (creating) {
        await api.createUser({
          username: username.trim(), password, full_name: fullName.trim(),
          email: email.trim() || null, role,
        })
        onDone(username.trim())
      } else {
        const body = { full_name: fullName.trim(), email: email.trim(), role, is_active: active }
        await api.updateUser(user.id, body)
        onDone()
      }
    } catch (err) {
      setError(explain(err))
      setBusy(false)
    }
  }

  return (
    <Modal title={creating ? 'Thêm người dùng' : `Sửa người dùng ${user.username}`} onClose={onClose} busy={busy}>
      <form onSubmit={onSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        {creating && (
          <Field label="Tên đăng nhập">
            <input className="field" value={username} onChange={(e) => setUsername(e.target.value)}
              autoComplete="off" autoFocus disabled={busy} required />
          </Field>
        )}
        <Field label="Họ tên">
          <input className="field" value={fullName} onChange={(e) => setFullName(e.target.value)} disabled={busy} required />
        </Field>
        <Field label="Email (không bắt buộc)">
          <input className="field" type="email" value={email} onChange={(e) => setEmail(e.target.value)} disabled={busy} />
        </Field>
        {creating && (
          <Field label="Mật khẩu" hint="Tối thiểu 8 ký tự.">
            <input className="field" type="password" autoComplete="new-password" minLength={8}
              value={password} onChange={(e) => setPassword(e.target.value)} disabled={busy} required />
          </Field>
        )}
        <Field label="Vai trò" hint={self ? 'Bạn không thể đổi vai trò của chính mình.' : undefined}>
          <select className="field" value={role} onChange={(e) => setRole(e.target.value)} disabled={busy || self}>
            {roleOptions.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}
          </select>
        </Field>
        {roleDesc && roleDesc.permissions && (
          <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            Số quyền của vai trò này: {roleDesc.permissions.includes('*') ? 'toàn quyền' : roleDesc.permissions.length}
          </span>
        )}
        {!creating && (
          <label style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 14, fontWeight: 600, minHeight: 44 }}>
            <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)}
              disabled={busy || self} style={{ width: 18, height: 18 }} />
            Tài khoản đang hoạt động
            {self && <span style={{ fontSize: 12, fontWeight: 400, color: 'var(--text-secondary)' }}>(không thể tự khoá chính mình)</span>}
          </label>
        )}
        {error && <Notice kind="error">{error}</Notice>}
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
          <button type="button" className="btn" style={secondaryBtn} onClick={onClose} disabled={busy}>Huỷ</button>
          <button type="submit" className="btn" style={{ ...primaryBtn, opacity: busy ? 0.7 : 1 }} disabled={busy}>
            {busy ? 'Đang lưu…' : creating ? 'Thêm' : 'Lưu'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

// Đặt mật khẩu mới cho một người dùng.
function ResetPasswordDialog({ user, onClose, onDone }) {
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function onSubmit(e) {
    e.preventDefault()
    setError(null)
    if (password.length < 8) return setError('Mật khẩu phải từ 8 ký tự.')
    if (password !== again) return setError('Ô nhập lại không khớp với mật khẩu mới.')
    setBusy(true)
    try {
      await api.updateUser(user.id, { password })
      onDone()
    } catch (err) {
      setError(explain(err))
      setBusy(false)
    }
  }

  return (
    <Modal title={`Đặt lại mật khẩu cho ${user.username}`} onClose={onClose} busy={busy}>
      <form onSubmit={onSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <Field label="Mật khẩu mới" hint="Tối thiểu 8 ký tự. Hãy gửi mật khẩu này cho người dùng qua kênh an toàn.">
          <input className="field" type="password" autoComplete="new-password" minLength={8} autoFocus
            value={password} onChange={(e) => setPassword(e.target.value)} disabled={busy} required />
        </Field>
        <Field label="Nhập lại mật khẩu mới">
          <input className="field" type="password" autoComplete="new-password"
            value={again} onChange={(e) => setAgain(e.target.value)} disabled={busy} required />
        </Field>
        {error && <Notice kind="error">{error}</Notice>}
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
          <button type="button" className="btn" style={secondaryBtn} onClick={onClose} disabled={busy}>Huỷ</button>
          <button type="submit" className="btn" style={{ ...primaryBtn, opacity: busy ? 0.7 : 1 }} disabled={busy}>
            {busy ? 'Đang lưu…' : 'Đặt lại mật khẩu'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

// Xác nhận xoá người dùng.
function DeleteDialog({ user, onClose, onDone }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function confirm() {
    setBusy(true)
    setError(null)
    try {
      await api.deleteUser(user.id)
      onDone()
    } catch (err) {
      setError(explain(err))
      setBusy(false)
    }
  }

  return (
    <Modal title="Xoá người dùng" onClose={onClose} busy={busy}>
      <p style={{ margin: 0, fontSize: 14, lineHeight: 1.5 }}>
        Bạn chắc chắn muốn xoá tài khoản <strong>{user.username}</strong> ({user.full_name || 'không có tên'})?
        Thao tác này không thể hoàn tác. Nếu chỉ muốn ngăn đăng nhập, hãy chọn Sửa và tắt trạng thái hoạt động.
      </p>
      {error && <Notice kind="error">{error}</Notice>}
      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
        <button type="button" className="btn" style={secondaryBtn} onClick={onClose} disabled={busy}>Huỷ</button>
        <button type="button" className="btn" style={{ ...dangerBtn, opacity: busy ? 0.7 : 1 }} onClick={confirm} disabled={busy}>
          {busy ? 'Đang xoá…' : 'Xoá người dùng'}
        </button>
      </div>
    </Modal>
  )
}
