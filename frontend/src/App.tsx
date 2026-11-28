import { useState, type ReactNode } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { MessageSquare } from 'lucide-react'
import ChatSidebar from './components/ChatSidebar'
import NavRail from './components/NavRail'
import { Splash } from './components/States'
import { ChatProvider } from './chat/ChatContext'
import { AuthProvider, useAuth } from './auth/AuthContext'
import Dashboard from './pages/Dashboard'
import Alerts from './pages/Alerts'
import Datasets from './pages/Datasets'
import CaseDetail from './pages/CaseDetail'
import Evaluation from './pages/Evaluation'
import Explorer from './pages/Explorer'
import Investigations from './pages/Investigations'
import InvestigationDetail from './pages/InvestigationDetail'
import Settings from './pages/Settings'
import Login from './pages/Login'
import Onboarding from './pages/Onboarding'

function RequireAuth({ children }: { children: ReactNode }) {
  const { me, loading } = useAuth()
  if (loading || !me) return <Splash />
  if (me.auth_enabled && !me.authenticated) return <Navigate to="/login" replace />
  if (me.authenticated && !me.onboarded) return <Navigate to="/onboarding" replace />
  return <>{children}</>
}

function Shell() {
  const { pathname } = useLocation()
  const match = pathname.match(/^\/alerts\/(.+)/)
  const scope = match ? match[1] : 'global'
  const [chatOpen, setChatOpen] = useState(() => localStorage.getItem('chatOpen') !== '0')
  const toggleChat = (v: boolean) => {
    setChatOpen(v)
    localStorage.setItem('chatOpen', v ? '1' : '0')
  }

  return (
    <ChatProvider scope={scope}>
      <div className="flex h-screen bg-bg text-ink overflow-hidden">
        <NavRail />
        <main className="flex-1 overflow-y-auto">
          <div key={pathname} className="page-enter h-full">
            <Routes>
              <Route path="/" element={<Dashboard />} />
              <Route path="/alerts" element={<Alerts />} />
              <Route path="/alerts/:id" element={<CaseDetail />} />
              <Route path="/investigations" element={<Investigations />} />
              <Route path="/investigations/:id" element={<InvestigationDetail />} />
              <Route path="/evaluation" element={<Evaluation />} />
              <Route path="/explorer" element={<Explorer />} />
              <Route path="/datasets" element={<Datasets />} />
              <Route path="/settings" element={<Settings />} />
            </Routes>
          </div>
        </main>
        {chatOpen ? (
          <ChatSidebar onClose={() => toggleChat(false)} />
        ) : (
          <button
            onClick={() => toggleChat(true)}
            title="Abrir investigador"
            className="w-11 shrink-0 border-l border-edge bg-surface flex flex-col items-center gap-2 pt-3 text-muted hover:text-blue transition-colors"
          >
            <MessageSquare size={16} />
            <span className="[writing-mode:vertical-rl] text-[10px] uppercase tracking-widest">Investigador</span>
          </button>
        )}
      </div>
    </ChatProvider>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/onboarding" element={<Onboarding />} />
        <Route
          path="*"
          element={
            <RequireAuth>
              <Shell />
            </RequireAuth>
          }
        />
      </Routes>
    </AuthProvider>
  )
}
