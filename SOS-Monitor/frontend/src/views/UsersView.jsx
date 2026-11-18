import React, { useState, useEffect } from 'react'
import { api } from '../api.js'

const LIMIT = 20

const defaultForm = () => ({ username: '', password: '', full_name: '', email: '', role: 'viewer', is_active: true })
const ROLE_LABELS = { super_admin: 'Quản trị cao cấp', admin: 'Quản trị viên', operator: 'Vận hành viên', viewer: 'Người xem' }
function formatTime(ts) { return new Date(ts * 1000).toLocaleString('vi-VN') }

export default function UsersView() {
  const [users, setUsers] = useState([])
  const [roles, setRoles] = useState([])
  const [showModal, setShowModal] = useState(false)
  const [editMode, setEditMode] = useState(false)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState('')
  const [deletingUser, setDeletingUser] = useState(null)
  const [showPw, setShowPw] = useState(false)
  const [form, setForm] = useState(defaultForm())

  // Pagination state
  const [total, setTotal] = useState(0)
  const [offset, setOffset] = useState(0)
  const [loading, setLoading] = useState(false)

  async function loadData(off) {
    setLoading(true)
    try {
      const [ud, rd] = await Promise.all([api.getUsers({ limit: LIMIT, offset: off ?? 0 }), api.getRoles()])
      setUsers(ud.users || [])
      setTotal(ud.total || 0)
      setRoles(rd.roles || [])
    } catch (e) { console.error(e) }
    finally { setLoading(false) }
  }

  useEffect(() => { loadData(0) }, [])

  useEffect(() => {
    if (offset > 0) loadData(offset)
  }, [offset])

  function setField(k, v) { setForm(f => ({ ...f, [k]: v })) }
  function openAddModal() { setForm(defaultForm()); setEditMode(false); setFormError(''); setShowModal(true) }
  function editUser(user) { setForm({ ...user, password: '', is_active: user.is_active ?? true }); setEditMode(true); setFormError(''); setShowModal(true) }
  function closeModal() { setShowModal(false); setFormError('') }

  async function saveUser(e) {
    e.preventDefault(); setSaving(true); setFormError('')
    try {
      if (editMode) {
        const data = { full_name: form.full_name, email: form.email, role: form.role, is_active: form.is_active }
        if (form.password) data.password = form.password
        await api.updateUser(form.id, data)
      } else { await api.createUser(form) }
      closeModal(); await loadData()
    } catch (err) { setFormError(err.message) }
    finally { setSaving(false) }
  }

  async function deleteUser() {
    if (!deletingUser) return
    try { await api.deleteUser(deletingUser.id); setDeletingUser(null); await loadData() }
    catch (e) { console.error(e) }
  }

  return (
    <div className="users-view">
      <div className="view-header">
        <div className="view-header-left"><span className="text-sm text-muted">{total} tài khoản</span></div>
        <button className="btn btn-primary" onClick={openAddModal}>+ Thêm tài khoản</button>
      </div>

      {/* Users Table */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div className="table-wrapper">
          <table className="data-table">
            <thead>
              <tr><th>Tên đầy đủ</th><th>Tên đăng nhập</th><th>Email</th><th>Vai trò</th><th>Trạng thái</th><th>Đăng nhập cuối</th><th>Hành động</th></tr>
            </thead>
            <tbody>
              {users.length === 0 ? (
                <tr><td colSpan="7" style={{ textAlign: 'center', padding: 32, color: 'var(--text-muted)' }}>Chưa có tài khoản nào</td></tr>
              ) : users.map(user => (
                <tr key={user.id}>
                  <td>
                    <div className="user-cell">
                      <div className="user-avatar-sm">{user.full_name?.charAt(0)}</div>
                      <span className="cell-primary">{user.full_name}</span>
                    </div>
                  </td>
                  <td className="mono text-sm">{user.username}</td>
                  <td className="text-sm text-muted">{user.email || '—'}</td>
                  <td><span className={`role-badge role-${user.role}`}>{ROLE_LABELS[user.role] || user.role}</span></td>
                  <td>
                    <span className={`badge ${user.is_active ? 'badge-normal' : ''}`} style={!user.is_active ? { background: 'rgba(100,100,100,0.15)', color: '#666', border: '1px solid #333' } : {}}>
                      {user.is_active ? 'Hoạt động' : 'Vô hiệu'}
                    </span>
                  </td>
                  <td className="text-xs text-muted mono">{user.last_login ? formatTime(user.last_login) : 'Chưa đăng nhập'}</td>
                  <td>
                    <div className="action-btns">
                      <button className="btn btn-xs btn-ghost" onClick={() => editUser(user)}>✏️ Sửa</button>
                      <button className="btn btn-xs btn-danger" onClick={() => setDeletingUser(user)} disabled={user.role === 'super_admin'}>🗑 Xóa</button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {total > LIMIT && (
          <div className="pagination" style={{ display: 'flex', justifyContent: 'center', marginTop: 24, marginBottom: 24, gap: 16, alignItems: 'center' }}>
            <button className="btn btn-ghost btn-sm" disabled={offset === 0} onClick={() => setOffset(o => Math.max(0, o - LIMIT))}>← Trước</button>
            <span className="text-sm text-muted">{offset + 1} – {Math.min(offset + LIMIT, total)} / {total}</span>
            <button className="btn btn-ghost btn-sm" disabled={offset + LIMIT >= total} onClick={() => setOffset(o => o + LIMIT)}>Sau →</button>
          </div>
        )}
      </div>

      {/* Roles info */}
      <div className="card roles-info">
        <h3 className="card-section-title">Phân quyền vai trò</h3>
        <div className="roles-grid">
          {roles.map(role => (
            <div key={role.id} className="role-card">
              <div className="role-card-header">
                <span className={`role-badge role-${role.id}`}>{role.label}</span>
                <span className="mono text-xs text-muted">{role.id}</span>
              </div>
              <div className="role-permissions">
                {role.permissions.includes('*')
                  ? <span className="perm-tag perm-all">✦ Toàn quyền</span>
                  : role.permissions.map(p => <span key={p} className="perm-tag">{p}</span>)
                }
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Add/Edit Modal */}
      {showModal && (
        <div className="modal-overlay" onClick={e => e.target === e.currentTarget && closeModal()}>
          <div className="modal-box" style={{ maxWidth: 460 }}>
            <div className="modal-header">
              <h3 className="modal-title">{editMode ? 'Sửa tài khoản' : 'Thêm tài khoản mới'}</h3>
              <button className="btn btn-icon btn-ghost" onClick={closeModal}>✕</button>
            </div>
            <form onSubmit={saveUser} className="modal-form">
              <div className="form-stack">
                <div className="form-group">
                  <label className="form-label">Tên đầy đủ *</label>
                  <input className="form-input" value={form.full_name} onChange={e => setField('full_name', e.target.value)} placeholder="Nguyễn Văn A" required />
                </div>
                {!editMode && (
                  <div className="form-group">
                    <label className="form-label">Tên đăng nhập *</label>
                    <input className="form-input" value={form.username} onChange={e => setField('username', e.target.value)} placeholder="nguyenvana" required />
                  </div>
                )}
                <div className="form-group">
                  <label className="form-label">Email</label>
                  <input className="form-input" type="email" value={form.email} onChange={e => setField('email', e.target.value)} placeholder="email@example.com" />
                </div>
                <div className="form-group">
                  <label className="form-label">{editMode ? 'Mật khẩu mới (để trống nếu không đổi)' : 'Mật khẩu *'}</label>
                  <input className="form-input" type={showPw ? 'text' : 'password'} value={form.password} onChange={e => setField('password', e.target.value)} placeholder={editMode ? '••••••••' : 'Nhập mật khẩu'} required={!editMode} />
                </div>
                <div className="form-group">
                  <label className="form-label">Vai trò *</label>
                  <select className="form-select" value={form.role} onChange={e => setField('role', e.target.value)} required>
                    {roles.map(r => <option key={r.id} value={r.id}>{r.label}</option>)}
                  </select>
                </div>
                {editMode && (
                  <div className="form-group">
                    <label className="form-label">Trạng thái</label>
                    <select className="form-select" value={form.is_active} onChange={e => setField('is_active', e.target.value === 'true')}>
                      <option value="true">Hoạt động</option>
                      <option value="false">Vô hiệu hóa</option>
                    </select>
                  </div>
                )}
              </div>
              {formError && <div className="form-error">{formError}</div>}
              <div className="modal-footer">
                <button type="button" className="btn btn-ghost" onClick={closeModal}>Hủy</button>
                <button type="submit" className="btn btn-primary" disabled={saving}>{saving ? 'Đang lưu...' : editMode ? 'Cập nhật' : 'Tạo tài khoản'}</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Delete Confirm */}
      {deletingUser && (
        <div className="modal-overlay" onClick={e => e.target === e.currentTarget && setDeletingUser(null)}>
          <div className="modal-box" style={{ maxWidth: 360, padding: 28 }}>
            <h3 style={{ marginBottom: 12 }}>Xác nhận xóa tài khoản?</h3>
            <p className="text-sm text-muted">Xóa tài khoản <strong>{deletingUser.username}</strong>? Hành động này không thể hoàn tác.</p>
            <div style={{ display: 'flex', gap: 10, marginTop: 20, justifyContent: 'flex-end' }}>
              <button className="btn btn-ghost" onClick={() => setDeletingUser(null)}>Hủy</button>
              <button className="btn btn-danger" onClick={deleteUser}>Xóa</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
