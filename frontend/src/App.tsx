import { Route, Routes, useLocation } from 'react-router-dom'
import ChatSidebar from './components/ChatSidebar'
import NavRail from './components/NavRail'
import { ChatProvider } from './chat/ChatContext'
import Dashboard from './pages/Dashboard'
import Alerts from './pages/Alerts'
import CaseDetail from './pages/CaseDetail'
import Evaluation from './pages/Evaluation'

export default function App() {
  const { pathname } = useLocation()
  const match = pathname.match(/^\/alerts\/(.+)/)
  const scope = match ? match[1] : 'global'

  return (
    <ChatProvider scope={scope}>
      <div className="flex h-screen bg-ink text-slate-200 overflow-hidden">
        <NavRail />
        <main className="flex-1 overflow-y-auto">
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/alerts" element={<Alerts />} />
            <Route path="/alerts/:id" element={<CaseDetail />} />
            <Route path="/evaluation" element={<Evaluation />} />
          </Routes>
        </main>
        <ChatSidebar scope={scope} />
      </div>
    </ChatProvider>
  )
}
