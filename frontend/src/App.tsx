import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Spin } from 'antd'
import { useEffect } from 'react'
import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { api, type Me } from './api'
import DetailPage from './pages/DetailPage'
import ExclusionsPage from './pages/ExclusionsPage'
import LoginPage from './pages/LoginPage'
import MainPage from './pages/MainPage'
import MappingPage from './pages/MappingPage'

export default function App() {
  const qc = useQueryClient()
  const me = useQuery({ queryKey: ['me'], queryFn: () => api.get<Me>('/api/me') })

  useEffect(() => {
    const onUnauthorized = () => qc.setQueryData(['me'], null)
    window.addEventListener('sapo:unauthorized', onUnauthorized)
    return () => window.removeEventListener('sapo:unauthorized', onUnauthorized)
  }, [qc])

  if (me.isLoading) return <div className="login-wrap"><Spin /></div>
  if (!me.data) return <LoginPage />

  const logout = async () => {
    await api.post('/api/logout')
    qc.clear()
    qc.setQueryData(['me'], null)
  }

  return (
    <>
      <header className="app-header">
        <div className="row" style={{ alignItems: 'baseline', gap: 14 }}>
          <h1>Tạo đơn từ sao kê</h1>
          <span className="sub">bachoavanlieu → vanlieu165</span>
        </div>
        <nav>
          <NavLink to="/" end>Danh sách sao kê</NavLink>
          <NavLink to="/anh-xa">Bảng ánh xạ</NavLink>
          <NavLink to="/loai-tru">Loại trừ</NavLink>
          <span className="muted">{me.data.username}</span>
          <Button size="small" onClick={logout}>Đăng xuất</Button>
        </nav>
      </header>
      <Routes>
        <Route path="/" element={<MainPage />} />
        <Route path="/dong/:id" element={<DetailPage />} />
        <Route path="/anh-xa" element={<MappingPage />} />
        <Route path="/loai-tru" element={<ExclusionsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </>
  )
}
