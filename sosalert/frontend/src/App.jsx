import { Routes, Route } from 'react-router-dom'
import AppLayout from './layout/AppLayout'
import Login from './pages/Login'
import Overview from './pages/Overview'
import Stores from './pages/Stores'
import StoreDetail from './pages/StoreDetail'
import CameraPage from './pages/Camera'

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<AppLayout />}>
        <Route path="/" element={<Overview />} />
        <Route path="/stores" element={<Stores />} />
        <Route path="/stores/:id" element={<StoreDetail />} />
        <Route path="/cameras/:id" element={<CameraPage />} />
      </Route>
    </Routes>
  )
}
