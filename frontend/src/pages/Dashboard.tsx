import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { getAlerts, getStats, type Alert, type Stats } from '../api'
import Money from '../components/Money'
import { ErrorState, Skeleton } from '../components/States'
import { fmtDate, fmtDateTime, patternTitle, severityLabel, severityPill, shortId } from '../lib/format'

const SEV = [
  { key: 'high', label: 'Alta', cls: 'text-red', bar: 'bg-red' },
  { key: 'medium', label: 'Média', cls: 'text-ink', bar: 'bg-yellow' },
  { key: 'low', label: 'Baixa', cls: 'text-blue', bar: 'bg-blue' },
]

function StatCard({ label, value, sub, accent = false }: { label: string; value: React.ReactNode; sub?: string; accent?: boolean }) {
  return (
    <div className={`bg-white border border-edge rounded-xl px-4 py-3 ${accent ? 'border-l-4 border-l-yellow' : ''}`}>
      <div className="text-[11px] uppercase tracking-wider text-muted">{label}</div>
      <div className="font-semibold text-ink mt-0.5" style={{ fontSize: 'clamp(1.25rem, 2vw, 1.75rem)', whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>{value}</div>
      {sub && <div className="text-[11px] text-muted mt-0.5">{sub}</div>}
    </div>
  )
}

export default function Dashboard() {
  const [stats, setStats] = useState<Stats | null>(null)
  const [recent, setRecent] = useState<Alert[]>([])
  const [error, setError] = useState('')

  const load = () => {
    setError('')
    getStats().then(setStats).catch((e) => setError(`Não foi possível carregar as estatísticas — a API está no ar em :8000? (${e})`))
    getAlerts({})
      .then((a) =>
        setRecent(
          [...a]
            .sort((x, y) => (y.window_end ?? '').localeCompare(x.window_end ?? ''))
            .slice(0, 3),
        ),
      )
      .catch(() => {})
  }
  useEffect(load, [])

  if (error) return <ErrorState error={error} retry={load} />
  if (!stats) return <Skeleton rows={4} />

  const totalAlerts = stats.alerts || 1

  return (
    <div className="max-w-6xl mx-auto px-8 py-7 space-y-8">
      <header>
        <h1 className="font-serif text-3xl font-light tracking-tight text-ink">
          Monitor de Padrões de Fraude
        </h1>
        <p className="text-sm text-muted mt-1">
          {fmtDate(stats.first_settled_at)} → {fmtDate(stats.last_settled_at)} · monitorando tipologias de mulas e lavagem de dinheiro
        </p>
      </header>

      <section className="grid grid-cols-5 gap-3">
        <StatCard label="Partes" value={stats.parties.toLocaleString()} />
        <StatCard label="Contas" value={stats.accounts.toLocaleString()} />
        <StatCard label="Movimentações" value={stats.movements.toLocaleString()} />
        <StatCard label="Volume" value={<Money minor={stats.volume_minor} />} />
        <StatCard label="Alertas abertos" value={String(stats.alerts)} sub="em todos os padrões" accent />
      </section>

      {recent.length > 0 && (
        <section>
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-muted">
              Últimos casos
            </h2>
            <Link to="/alerts" className="text-xs text-muted hover:text-blue transition-colors">
              ver fila completa →
            </Link>
          </div>
          <div className="bg-white border border-edge rounded-xl divide-y divide-edge/60 overflow-hidden">
            {recent.map((a) => (
              <Link
                key={a.alert_id}
                to={`/alerts/${a.alert_id}`}
                className="group flex items-center gap-3 px-4 py-2.5 hover:bg-surface transition-colors"
              >
                <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${severityPill(a.severity)}`}>
                  {severityLabel(a.severity)}
                </span>
                <span className="w-28 shrink-0 text-sm font-medium text-ink">
                  {patternTitle(a.pattern)}
                </span>
                <span className="flex-1 truncate text-xs text-muted">
                  {a.summary ?? shortId(a.alert_id, 18)}
                </span>
                <span className="shrink-0 font-mono text-[11px] text-muted">
                  {a.window_end ? fmtDateTime(a.window_end).slice(5, 16) : ''}
                </span>
                <ChevronRight size={14} className="shrink-0 text-muted group-hover:text-blue transition-colors" />
              </Link>
            ))}
          </div>
        </section>
      )}

      <section className="grid grid-cols-2 gap-3">
        <div className="bg-white border border-edge rounded-xl p-4">
          <h3 className="text-sm font-semibold text-ink mb-3">Alertas por severidade</h3>
          <div className="space-y-2.5">
            {SEV.map(({ key, label, cls, bar }) => {
              const n = stats.severity[key] ?? 0
              return (
                <div key={key} className="flex items-center gap-3">
                  <span className={`text-xs w-14 ${cls}`}>{label}</span>
                  <div className="flex-1 h-2 bg-surface rounded-full overflow-hidden">
                    <div
                      className={`h-full ${bar} rounded-full`}
                      style={{ width: `${(n / totalAlerts) * 100}%` }}
                    />
                  </div>
                  <span className="text-xs text-muted w-8 text-right font-mono">{n}</span>
                </div>
              )
            })}
          </div>
        </div>

        <div className="bg-white border border-edge rounded-xl p-4">
          <h3 className="text-sm font-semibold text-ink mb-3">Alertas por padrão</h3>
          <ResponsiveContainer width="100%" height={140}>
            <BarChart data={stats.patterns} margin={{ top: 0, right: 0, bottom: 0, left: -20 }}>
              <XAxis
                dataKey="pattern"
                tick={{ fontSize: 9, fill: '#6B6B6B' }}
                tickFormatter={(v: string) => patternTitle(v)}
                axisLine={false}
                tickLine={false}
              />
              <YAxis tick={{ fontSize: 10, fill: '#6B6B6B' }} axisLine={false} tickLine={false} />
              <Tooltip
                contentStyle={{ background: '#FFFFFF', border: '1px solid #E5E5E5', borderRadius: 8, fontSize: 12 }}
                labelStyle={{ color: '#2563EB' }}
                cursor={{ fill: '#FAFAFA' }}
              />
              <Bar dataKey="alerts" fill="#2563EB" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      <section>
        <h2 className="text-sm font-semibold uppercase tracking-wider text-muted mb-3">
          Padrões de fraude monitorados
        </h2>
        <div className="grid grid-cols-3 gap-3">
          {stats.patterns.map((p) => (
            <Link
              key={p.pattern}
              to={`/alerts?pattern=${p.pattern}`}
              className="group bg-white border border-edge rounded-xl p-4 hover:border-blue/50 hover:bg-surface transition-colors"
            >
              <div className="flex items-start justify-between">
                <div className="font-semibold text-ink group-hover:text-blue transition-colors">
                  {patternTitle(p.pattern)}
                </div>
                <span className={`rounded-full px-2.5 py-0.5 text-sm font-bold ${(p.n_high ?? 0) > 0 ? 'bg-red text-white' : 'bg-yellow text-ink'}`}>{p.alerts}</span>
              </div>
              {p.typology && (
                <div className="text-[10px] font-mono uppercase tracking-wider text-blue mt-1">
                  {p.typology}
                </div>
              )}
              <p className="text-xs text-muted mt-2 leading-relaxed">{p.description}</p>
              <div className="text-[11px] text-muted mt-3">
                Volume sinalizado <Money minor={p.total_minor} className="text-ink font-medium" />
              </div>
            </Link>
          ))}
        </div>
      </section>



          </div>
  )
}
