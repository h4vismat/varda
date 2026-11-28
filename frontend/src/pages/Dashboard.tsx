import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { getStats, type Stats } from '../api'
import { ErrorState, Skeleton } from '../components/States'
import { brl, fmtDate, patternTitle } from '../lib/format'

const SEV = [
  { key: 'high', label: 'Alta', cls: 'text-danger', bar: 'bg-danger' },
  { key: 'medium', label: 'Média', cls: 'text-warn', bar: 'bg-warn' },
  { key: 'low', label: 'Baixa', cls: 'text-ok', bar: 'bg-ok' },
]

function StatCard({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="bg-panel border border-edge rounded-xl px-4 py-3">
      <div className="text-[11px] uppercase tracking-wider text-slate-500">{label}</div>
      <div className="text-2xl font-semibold text-slate-100 mt-0.5">{value}</div>
      {sub && <div className="text-[11px] text-slate-500 mt-0.5">{sub}</div>}
    </div>
  )
}

export default function Dashboard() {
  const [stats, setStats] = useState<Stats | null>(null)
  const [error, setError] = useState('')

  const load = () => {
    setError('')
    getStats().then(setStats).catch((e) => setError(`Não foi possível carregar as estatísticas — a API está no ar em :8000? (${e})`))
  }
  useEffect(load, [])

  if (error) return <ErrorState error={error} retry={load} />
  if (!stats) return <Skeleton rows={4} />

  const totalAlerts = stats.alerts || 1

  return (
    <div className="max-w-6xl mx-auto px-8 py-7 space-y-8">
      <header>
        <h1 className="font-serif text-3xl font-light tracking-tight text-slate-100">
          Monitor de Padrões de Fraude
        </h1>
        <p className="text-sm text-slate-500 mt-1">
          {fmtDate(stats.first_settled_at)} → {fmtDate(stats.last_settled_at)} · monitorando tipologias de mulas e lavagem de dinheiro
        </p>
      </header>

      <section className="grid grid-cols-5 gap-3">
        <StatCard label="Partes" value={stats.parties.toLocaleString()} />
        <StatCard label="Contas" value={stats.accounts.toLocaleString()} />
        <StatCard label="Movimentações" value={stats.movements.toLocaleString()} />
        <StatCard label="Volume" value={brl(stats.volume_minor)} />
        <StatCard label="Alertas abertos" value={String(stats.alerts)} sub="em todos os padrões" />
      </section>

      <section className="grid grid-cols-2 gap-3">
        <div className="bg-panel border border-edge rounded-xl p-4">
          <h3 className="text-sm font-semibold text-slate-300 mb-3">Alertas por severidade</h3>
          <div className="space-y-2.5">
            {SEV.map(({ key, label, cls, bar }) => {
              const n = stats.severity[key] ?? 0
              return (
                <div key={key} className="flex items-center gap-3">
                  <span className={`text-xs w-14 ${cls}`}>{label}</span>
                  <div className="flex-1 h-2 bg-panel-2 rounded-full overflow-hidden">
                    <div
                      className={`h-full ${bar} rounded-full`}
                      style={{ width: `${(n / totalAlerts) * 100}%` }}
                    />
                  </div>
                  <span className="text-xs text-slate-400 w-8 text-right font-mono">{n}</span>
                </div>
              )
            })}
          </div>
        </div>

        <div className="bg-panel border border-edge rounded-xl p-4">
          <h3 className="text-sm font-semibold text-slate-300 mb-3">Alertas por padrão</h3>
          <ResponsiveContainer width="100%" height={140}>
            <BarChart data={stats.patterns} margin={{ top: 0, right: 0, bottom: 0, left: -20 }}>
              <XAxis
                dataKey="pattern"
                tick={{ fontSize: 9, fill: '#64748b' }}
                tickFormatter={(v: string) => patternTitle(v)}
                axisLine={false}
                tickLine={false}
              />
              <YAxis tick={{ fontSize: 10, fill: '#64748b' }} axisLine={false} tickLine={false} />
              <Tooltip
                contentStyle={{ background: '#131b26', border: '1px solid #1f2a3a', borderRadius: 8, fontSize: 12 }}
                labelStyle={{ color: '#f0b429' }}
                cursor={{ fill: '#131b26' }}
              />
              <Bar dataKey="alerts" fill="#f0b429" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      <section>
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400 mb-3">
          Padrões de fraude monitorados
        </h2>
        <div className="grid grid-cols-3 gap-3">
          {stats.patterns.map((p) => (
            <Link
              key={p.pattern}
              to={`/alerts?pattern=${p.pattern}`}
              className="group bg-panel border border-edge rounded-xl p-4 hover:border-accent/50 hover:bg-panel-2 transition-colors"
            >
              <div className="flex items-start justify-between">
                <div className="font-semibold text-slate-100 group-hover:text-accent transition-colors">
                  {patternTitle(p.pattern)}
                </div>
                <div className="text-xl font-bold text-accent">{p.alerts}</div>
              </div>
              {p.typology && (
                <div className="text-[10px] font-mono uppercase tracking-wider text-teal mt-1">
                  {p.typology}
                </div>
              )}
              <p className="text-xs text-slate-500 mt-2 leading-relaxed">{p.description}</p>
              <div className="text-[11px] text-slate-400 mt-3">
                Volume sinalizado <span className="text-slate-200 font-medium">{brl(p.total_minor)}</span>
              </div>
            </Link>
          ))}
        </div>
      </section>

          </div>
  )
}
