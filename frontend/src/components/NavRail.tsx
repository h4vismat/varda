import { Database, Gauge, LayoutDashboard, ListFilter, Network, Radar, Settings } from 'lucide-react'
import { NavLink } from 'react-router-dom'

const link =
  'relative flex flex-col items-center gap-1 py-3 rounded-lg text-[10px] tracking-wide transition-[color,background-color,transform] active:scale-95'

export default function NavRail() {
  return (
    <nav className="w-[72px] shrink-0 border-r border-edge bg-white flex flex-col">
      <div className="px-2 py-4 border-b border-edge text-center">
        <img src="/logo.png" alt="Varda" className="w-8 h-8 mx-auto rounded" />
        <div className="font-serif italic text-sm text-ink mt-1">Varda</div>
      </div>
      <div className="flex flex-col gap-1 p-2 mt-1">
        <NavLink
          to="/"
          end
          className={({ isActive }) =>
            `${link} ${isActive ? 'text-ink font-medium shadow-[inset_3px_0_0_#2563EB]' : 'text-muted hover:text-ink'}`
          }
        >
          <LayoutDashboard size={18} />
          Início
        </NavLink>
        <NavLink
          to="/alerts"
          className={({ isActive }) =>
            `${link} ${isActive ? 'text-ink font-medium shadow-[inset_3px_0_0_#2563EB]' : 'text-muted hover:text-ink'}`
          }
        >
          <ListFilter size={18} />
          Alertas
        </NavLink>
        <NavLink
          to="/investigations"
          className={({ isActive }) =>
            `${link} ${isActive ? 'text-ink font-medium shadow-[inset_3px_0_0_#2563EB]' : 'text-muted hover:text-ink'}`
          }
        >
          <Radar size={18} />
          Invest.
        </NavLink>
        <NavLink
          to="/evaluation"
          className={({ isActive }) =>
            `${link} ${isActive ? 'text-ink font-medium shadow-[inset_3px_0_0_#2563EB]' : 'text-muted hover:text-ink'}`
          }
        >
          <Gauge size={18} />
          Avaliação
        </NavLink>
        <NavLink
          to="/explorer"
          className={({ isActive }) =>
            `${link} ${isActive ? 'text-ink font-medium shadow-[inset_3px_0_0_#2563EB]' : 'text-muted hover:text-ink'}`
          }
        >
          <Network size={18} />
          Explorar
        </NavLink>
        <NavLink
          to="/datasets"
          className={({ isActive }) =>
            `${link} ${isActive ? 'text-ink font-medium shadow-[inset_3px_0_0_#2563EB]' : 'text-muted hover:text-ink'}`
          }
        >
          <Database size={18} />
          Dados
        </NavLink>
        <NavLink
          to="/settings"
          className={({ isActive }) =>
            `${link} ${isActive ? 'text-ink font-medium shadow-[inset_3px_0_0_#2563EB]' : 'text-muted hover:text-ink'}`
          }
        >
          <Settings size={18} />
          Config.
        </NavLink>
      </div>
      <div className="mt-auto px-2 py-3 text-center text-[9px] text-muted leading-tight">
        AML
        <br />
        monitor
      </div>
    </nav>
  )
}
