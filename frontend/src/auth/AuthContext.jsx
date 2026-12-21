import { createContext, useContext, useState, useCallback } from 'react'
import { api, getToken, getUser, setSession, clearSession } from '../api'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(getUser())
  const [token, setToken] = useState(getToken())

  const login = useCallback(async (username, password) => {
    const res = await api.login(username, password)
    setSession(res.access_token, res.user)
    setToken(res.access_token)
    setUser(res.user)
    return res.user
  }, [])

  const logout = useCallback(() => {
    clearSession()
    setToken(null)
    setUser(null)
  }, [])

  const hasPermission = useCallback(
    (perm) => !!user && (user.permissions?.includes('*') || user.permissions?.includes(perm)),
    [user],
  )

  return (
    <AuthContext.Provider value={{ user, token, login, logout, hasPermission }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth phải dùng trong AuthProvider')
  return ctx
}
