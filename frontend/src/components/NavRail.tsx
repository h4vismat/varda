import { LayoutDashboard, ListFilter, Network, Sparkle } from 'lucide-react'
import { NavLink } from 'react-router-dom'

const link =
  'flex flex-col items-center gap-1 py-3 rounded-lg text-[10px] tracking-wide transition-colors'

export default function NavRail() {
  return (
    <nav className="w-[72px] shrink-0 border-r border-edge bg-panel flex flex-col">
      <div className="px-2 py-4 border-b border-edge text-center">
        <Sparkle className="mx-auto text-accent" size={20} />
        <div className="text-[11px] font-bold tracking-[0.2em] text-slate-100 mt-1">VARDA</div>
      </div>
      <div className="flex flex-col gap-1 p-2 mt-1">
        <NavLink
          to="/"
          end
          className={({ isActive }) =>
            `${link} ${isActive ? 'bg-panel-2 text-accent' : 'text-slate-500 hover:text-slate-300'}`
          }
        >
          <LayoutDashboard size={18} />
          Home
        </NavLink>
        <NavLink
          to="/alerts"
          className={({ isActive }) =>
            `${link} ${isActive ? 'bg-panel-2 text-accent' : 'text-slate-500 hover:text-slate-300'}`
          }
        >
          <ListFilter size={18} />
          Alerts
        </NavLink>
        <NavLink
          to="/explorer"
          className={({ isActive }) =>
            `${link} ${isActive ? 'bg-panel-2 text-accent' : 'text-slate-500 hover:text-slate-300'}`
          }
        >
          <Network size={18} />
          Explore
        </NavLink>
      </div>
      <div className="mt-auto px-2 py-3 text-center text-[9px] text-slate-600 leading-tight">
        AML
        <br />
        console
      </div>
    </nav>
  )
}
