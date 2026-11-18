import { createApp } from 'vue'
import { createRouter, createWebHashHistory } from 'vue-router'
import App from './App.vue'
import './style.css'

// Views
import Dashboard from './views/Dashboard.vue'
import MapView from './views/MapView.vue'
import AlertsView from './views/AlertsView.vue'
import CamerasView from './views/CamerasView.vue'
import UsersView from './views/UsersView.vue'
import LoginView from './views/LoginView.vue'

// Auth guard
function authGuard(to, from, next) {
  const token = localStorage.getItem('sos_token')
  if (!token && to.name !== 'login') {
    next({ name: 'login' })
  } else if (token && to.name === 'login') {
    next({ name: 'dashboard' })
  } else {
    next()
  }
}

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/login', name: 'login', component: LoginView },
    { path: '/', redirect: '/dashboard' },
    { path: '/dashboard', name: 'dashboard', component: Dashboard, beforeEnter: authGuard },
    { path: '/map', name: 'map', component: MapView, beforeEnter: authGuard },
    { path: '/alerts', name: 'alerts', component: AlertsView, beforeEnter: authGuard },
    { path: '/cameras', name: 'cameras', component: CamerasView, beforeEnter: authGuard },
    { path: '/users', name: 'users', component: UsersView, beforeEnter: authGuard },
  ]
})

createApp(App).use(router).mount('#app')
