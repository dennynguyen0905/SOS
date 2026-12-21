import { Routes, Route, Navigate } from 'react-router-dom'
import AppLayout from './layout/AppLayout'
import DemoBanner from './components/DemoBanner'
import Login from './pages/Login'
import Overview from './pages/Overview'
import Stores from './pages/Stores'
import StoreDetail from './pages/StoreDetail'
import CameraPage from './pages/Camera'
import Alerts from './pages/Alerts'
import MapPage from './pages/MapPage'
import Reports from './pages/Reports'
import Settings from './pages/Settings'

export default function App() {
  return (
    <>
    <DemoBanner />
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<AppLayout />}>
        <Route path="/" element={<Overview />} />
        <Route path="/stores" element={<Stores />} />
        <Route path="/stores/:id" element={<StoreDetail />} />
        <Route path="/cameras/:id" element={<CameraPage />} />
        <Route path="/alerts" element={<Alerts />} />
        <Route path="/alerts/:id" element={<Alerts />} />
        <Route path="/map" element={<MapPage />} />
        <Route path="/reports" element={<Reports />} />
        <Route path="/settings" element={<Settings />} />
        {/* Link/bookmark cũ từ bản tách (/camera, /monitor) không khớp route
            nào ở app gộp này — không có fallback thì React Router render
            trống trơn, không lỗi gì cả. Về "/" thay vì trang trắng. */}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
    </>
  )
}
