<template>
  <div class="login-page">
    <div class="login-bg"></div>
    <div class="login-card">
      <!-- Logo -->
      <div class="login-logo">
        <svg width="48" height="48" viewBox="0 0 48 48" fill="none">
          <circle cx="24" cy="24" r="22" stroke="#ef4444" stroke-width="3"/>
          <path d="M24 12v12l8 5" stroke="#ef4444" stroke-width="3" stroke-linecap="round"/>
          <circle cx="24" cy="24" r="4" fill="#ef4444"/>
        </svg>
        <div class="login-logo-text">
          <h1>SOS Monitor</h1>
          <p>Trung Tâm Chỉ Huy Ngân Hàng</p>
        </div>
      </div>

      <!-- Form -->
      <form class="login-form" @submit.prevent="handleLogin">
        <div class="form-group">
          <label class="form-label">Tên đăng nhập</label>
          <input
            class="form-input"
            type="text"
            v-model="username"
            placeholder="admin"
            autocomplete="username"
            required
          />
        </div>
        <div class="form-group">
          <label class="form-label">Mật khẩu</label>
          <div class="password-wrapper">
            <input
              class="form-input"
              :type="showPassword ? 'text' : 'password'"
              v-model="password"
              placeholder="••••••••"
              autocomplete="current-password"
              required
            />
            <button type="button" class="pw-toggle" @click="showPassword = !showPassword">
              {{ showPassword ? '🙈' : '👁️' }}
            </button>
          </div>
        </div>

        <div v-if="errorMsg" class="login-error">
          ⚠️ {{ errorMsg }}
        </div>

        <button class="btn btn-primary login-btn" type="submit" :disabled="loading">
          <span v-if="loading" class="spinner"></span>
          {{ loading ? 'Đang đăng nhập...' : 'Đăng nhập' }}
        </button>
      </form>

      <div class="login-hint">
        <span>Tài khoản mặc định:</span>
        <code>admin / Admin@SOS2024</code>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api.js'

const router = useRouter()
const username = ref('admin')
const password = ref('')
const showPassword = ref(false)
const loading = ref(false)
const errorMsg = ref('')

async function handleLogin() {
  loading.value = true
  errorMsg.value = ''
  try {
    const data = await api.login(username.value, password.value)
    localStorage.setItem('sos_token', data.access_token)
    localStorage.setItem('sos_user', JSON.stringify(data.user))
    router.push('/dashboard')
  } catch (e) {
    errorMsg.value = e.message || 'Đăng nhập thất bại'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  position: relative;
  overflow: hidden;
  background: var(--bg-primary);
}

.login-bg {
  position: absolute;
  inset: 0;
  background:
    radial-gradient(circle at 20% 50%, rgba(59, 130, 246, 0.08) 0%, transparent 50%),
    radial-gradient(circle at 80% 50%, rgba(239, 68, 68, 0.06) 0%, transparent 50%);
  pointer-events: none;
}

.login-card {
  width: 100%;
  max-width: 400px;
  background: var(--bg-card);
  border: 1px solid var(--border-color);
  border-radius: 20px;
  padding: 40px;
  position: relative;
  animation: fade-in 0.4s ease;
}

.login-logo {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-bottom: 32px;
}
.login-logo-text h1 {
  font-size: 22px;
  font-weight: 800;
  color: var(--text-primary);
}
.login-logo-text p {
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 2px;
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.password-wrapper { position: relative; }
.pw-toggle {
  position: absolute;
  right: 10px;
  top: 50%;
  transform: translateY(-50%);
  background: none;
  border: none;
  cursor: pointer;
  font-size: 16px;
  padding: 2px;
}

.login-error {
  background: rgba(239, 68, 68, 0.1);
  border: 1px solid rgba(239, 68, 68, 0.3);
  border-radius: 8px;
  padding: 10px 14px;
  font-size: 13px;
  color: var(--color-robbery);
}

.login-btn {
  width: 100%;
  padding: 12px;
  font-size: 15px;
  margin-top: 4px;
}

.spinner {
  width: 14px;
  height: 14px;
  border: 2px solid rgba(255,255,255,0.3);
  border-top-color: white;
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

.login-hint {
  margin-top: 20px;
  text-align: center;
  font-size: 12px;
  color: var(--text-muted);
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.login-hint code {
  background: var(--bg-secondary);
  padding: 4px 10px;
  border-radius: 6px;
  font-family: var(--font-mono);
  color: var(--text-secondary);
  font-size: 12px;
}
</style>
