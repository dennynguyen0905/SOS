<template>
  <div class="users-view">
    <!-- Header -->
    <div class="view-header">
      <div class="view-header-left">
        <span class="text-sm text-muted">{{ users.length }} tài khoản</span>
      </div>
      <button class="btn btn-primary" @click="openAddModal">+ Thêm tài khoản</button>
    </div>

    <!-- Users Table -->
    <div class="card" style="padding: 0; overflow: hidden;">
      <div class="table-wrapper">
        <table class="data-table">
          <thead>
            <tr>
              <th>Tên đầy đủ</th>
              <th>Tên đăng nhập</th>
              <th>Email</th>
              <th>Vai trò</th>
              <th>Trạng thái</th>
              <th>Đăng nhập cuối</th>
              <th>Hành động</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="users.length === 0">
              <td colspan="7" style="text-align:center; padding: 32px; color: var(--text-muted)">
                Chưa có tài khoản nào
              </td>
            </tr>
            <tr v-for="user in users" :key="user.id">
              <td>
                <div class="user-cell">
                  <div class="user-avatar-sm">{{ user.full_name?.charAt(0) }}</div>
                  <span class="cell-primary">{{ user.full_name }}</span>
                </div>
              </td>
              <td class="mono text-sm">{{ user.username }}</td>
              <td class="text-sm text-muted">{{ user.email || '—' }}</td>
              <td>
                <span class="role-badge" :class="`role-${user.role}`">
                  {{ getRoleLabel(user.role) }}
                </span>
              </td>
              <td>
                <span class="badge" :class="user.is_active ? 'badge-normal' : 'badge-muted'">
                  {{ user.is_active ? 'Hoạt động' : 'Vô hiệu' }}
                </span>
              </td>
              <td class="text-xs text-muted mono">
                {{ user.last_login ? formatTime(user.last_login) : 'Chưa đăng nhập' }}
              </td>
              <td>
                <div class="action-btns">
                  <button class="btn btn-xs btn-ghost" @click="editUser(user)">✏️ Sửa</button>
                  <button
                    class="btn btn-xs btn-danger"
                    @click="confirmDelete(user)"
                    :disabled="user.role === 'super_admin'"
                  >
                    🗑 Xóa
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Roles info -->
    <div class="card roles-info">
      <h3 class="card-section-title">Phân quyền vai trò</h3>
      <div class="roles-grid">
        <div v-for="role in roles" :key="role.id" class="role-card">
          <div class="role-card-header">
            <span class="role-badge" :class="`role-${role.id}`">{{ role.label }}</span>
            <span class="mono text-xs text-muted">{{ role.id }}</span>
          </div>
          <div class="role-permissions">
            <span v-if="role.permissions.includes('*')" class="perm-tag perm-all">
              ✦ Toàn quyền
            </span>
            <span v-else v-for="p in role.permissions" :key="p" class="perm-tag">{{ p }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- Add/Edit User Modal -->
    <Transition name="fade">
      <div v-if="showModal" class="modal-overlay" @click.self="closeModal">
        <div class="modal-box" style="max-width: 460px">
          <div class="modal-header">
            <h3 class="modal-title">{{ editMode ? 'Sửa tài khoản' : 'Thêm tài khoản mới' }}</h3>
            <button class="btn btn-icon btn-ghost" @click="closeModal">✕</button>
          </div>
          <form @submit.prevent="saveUser" class="modal-form">
            <div class="form-stack">
              <div class="form-group">
                <label class="form-label">Tên đầy đủ *</label>
                <input class="form-input" v-model="form.full_name" placeholder="Nguyễn Văn A" required />
              </div>
              <div v-if="!editMode" class="form-group">
                <label class="form-label">Tên đăng nhập *</label>
                <input class="form-input" v-model="form.username" placeholder="nguyenvana" required />
              </div>
              <div class="form-group">
                <label class="form-label">Email</label>
                <input class="form-input" type="email" v-model="form.email" placeholder="email@example.com" />
              </div>
              <div class="form-group">
                <label class="form-label">{{ editMode ? 'Mật khẩu mới (để trống nếu không đổi)' : 'Mật khẩu *' }}</label>
                <input
                  class="form-input"
                  :type="showPw ? 'text' : 'password'"
                  v-model="form.password"
                  :placeholder="editMode ? '••••••••' : 'Nhập mật khẩu'"
                  :required="!editMode"
                />
              </div>
              <div class="form-group">
                <label class="form-label">Vai trò *</label>
                <select class="form-select" v-model="form.role" required>
                  <option v-for="r in roles" :key="r.id" :value="r.id">{{ r.label }}</option>
                </select>
              </div>
              <div v-if="editMode" class="form-group">
                <label class="form-label">Trạng thái</label>
                <select class="form-select" v-model="form.is_active">
                  <option :value="true">Hoạt động</option>
                  <option :value="false">Vô hiệu hóa</option>
                </select>
              </div>
            </div>

            <div v-if="formError" class="form-error">{{ formError }}</div>

            <div class="modal-footer">
              <button type="button" class="btn btn-ghost" @click="closeModal">Hủy</button>
              <button type="submit" class="btn btn-primary" :disabled="saving">
                {{ saving ? 'Đang lưu...' : (editMode ? 'Cập nhật' : 'Tạo tài khoản') }}
              </button>
            </div>
          </form>
        </div>
      </div>
    </Transition>

    <!-- Delete Confirm -->
    <Transition name="fade">
      <div v-if="deletingUser" class="modal-overlay" @click.self="deletingUser = null">
        <div class="modal-box" style="max-width: 360px; padding: 28px">
          <h3 style="margin-bottom: 12px">Xác nhận xóa tài khoản?</h3>
          <p class="text-sm text-muted">
            Xóa tài khoản <strong>{{ deletingUser.username }}</strong>?
            Hành động này không thể hoàn tác.
          </p>
          <div style="display: flex; gap: 10px; margin-top: 20px; justify-content: flex-end">
            <button class="btn btn-ghost" @click="deletingUser = null">Hủy</button>
            <button class="btn btn-danger" @click="deleteUser">Xóa</button>
          </div>
        </div>
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { api } from '../api.js'

const users = ref([])
const roles = ref([])
const showModal = ref(false)
const editMode = ref(false)
const saving = ref(false)
const formError = ref('')
const deletingUser = ref(null)
const showPw = ref(false)

const defaultForm = () => ({
  username: '', password: '', full_name: '',
  email: '', role: 'viewer', is_active: true
})
const form = ref(defaultForm())

const ROLE_LABELS = {
  super_admin: 'Quản trị cao cấp',
  admin: 'Quản trị viên',
  operator: 'Vận hành viên',
  viewer: 'Người xem',
}

function getRoleLabel(role) {
  return ROLE_LABELS[role] || role
}

function formatTime(ts) {
  return new Date(ts * 1000).toLocaleString('vi-VN')
}

async function loadData() {
  try {
    const [usersData, rolesData] = await Promise.all([
      api.getUsers(),
      api.getRoles(),
    ])
    users.value = usersData.users || []
    roles.value = rolesData.roles || []
  } catch (e) { console.error(e) }
}

function openAddModal() {
  form.value = defaultForm()
  editMode.value = false
  formError.value = ''
  showModal.value = true
}

function editUser(user) {
  form.value = {
    ...user,
    password: '',
    is_active: user.is_active ?? true,
  }
  editMode.value = true
  formError.value = ''
  showModal.value = true
}

function closeModal() {
  showModal.value = false
  formError.value = ''
}

async function saveUser() {
  saving.value = true
  formError.value = ''
  try {
    if (editMode.value) {
      const updateData = {
        full_name: form.value.full_name,
        email: form.value.email,
        role: form.value.role,
        is_active: form.value.is_active,
      }
      if (form.value.password) updateData.password = form.value.password
      await api.updateUser(form.value.id, updateData)
    } else {
      await api.createUser(form.value)
    }
    closeModal()
    await loadData()
  } catch (e) {
    formError.value = e.message
  } finally {
    saving.value = false
  }
}

function confirmDelete(user) {
  deletingUser.value = user
}

async function deleteUser() {
  if (!deletingUser.value) return
  try {
    await api.deleteUser(deletingUser.value.id)
    deletingUser.value = null
    await loadData()
  } catch (e) { console.error(e) }
}

onMounted(loadData)
</script>

<style scoped>
.users-view { display: flex; flex-direction: column; gap: 20px; }

.view-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.view-header-left { display: flex; align-items: center; gap: 12px; }

.user-cell { display: flex; align-items: center; gap: 10px; }
.user-avatar-sm {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: linear-gradient(135deg, #3b82f6, #8b5cf6);
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  font-size: 12px;
  flex-shrink: 0;
}

.role-badge {
  display: inline-block;
  padding: 3px 10px;
  border-radius: 100px;
  font-size: 11px;
  font-weight: 600;
}
.role-super_admin { background: rgba(239,68,68,0.15); color: var(--color-robbery); border: 1px solid rgba(239,68,68,0.3); }
.role-admin { background: rgba(139,92,246,0.15); color: #a78bfa; border: 1px solid rgba(139,92,246,0.3); }
.role-operator { background: rgba(59,130,246,0.15); color: var(--color-info); border: 1px solid rgba(59,130,246,0.3); }
.role-viewer { background: rgba(100,100,100,0.15); color: var(--text-secondary); border: 1px solid var(--border-color); }

.action-btns { display: flex; gap: 6px; }

/* Roles info */
.roles-info { padding: 20px; }
.card-section-title { font-size: 14px; font-weight: 600; margin-bottom: 16px; }
.roles-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 12px;
}
.role-card {
  background: var(--bg-secondary);
  border-radius: 10px;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.role-card-header { display: flex; justify-content: space-between; align-items: center; }
.role-permissions { display: flex; flex-wrap: wrap; gap: 5px; }
.perm-tag {
  font-size: 10px;
  padding: 2px 7px;
  background: var(--bg-card);
  border-radius: 4px;
  color: var(--text-muted);
  border: 1px solid var(--border-color);
}
.perm-all {
  background: rgba(59,130,246,0.1);
  color: var(--color-info);
  border-color: rgba(59,130,246,0.3);
}

/* Modal */
.modal-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 20px 24px;
  border-bottom: 1px solid var(--border-color);
}
.modal-title { font-size: 17px; font-weight: 700; }
.modal-form { padding: 20px 24px; }
.form-stack { display: flex; flex-direction: column; gap: 14px; }
.form-error {
  margin-top: 10px;
  padding: 10px 14px;
  background: rgba(239,68,68,0.1);
  border: 1px solid rgba(239,68,68,0.3);
  border-radius: 8px;
  font-size: 13px;
  color: var(--color-robbery);
}
.modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid var(--border-color);
}

.fade-enter-active, .fade-leave-active { transition: opacity 0.2s; }
.fade-enter-from, .fade-leave-to { opacity: 0; }

:deep(.badge-muted) {
  background: rgba(100,100,100,0.15);
  color: #666;
  border: 1px solid #333;
}
</style>
