import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { getAlerts, type Alert, type Verdict } from '../api'
import { MessageSquare } from 'lucide-react'
import { useChat } from '../chat/ChatContext'
import Money from '../components/Money'
import { ErrorState, Skeleton } from '../components/States'
import { fmtDateTime, patternTitle, severityLabel, severityPill, shortId, verdictLabel, verdictPill } from '../lib/format'

const PATTERNS = [
  'fan_in',
  'fan_out',
  'circular_flow',
  'rapid_pass_through',
  'scatter_gather',
  'multi_hop_chain',
  'self_transfer',
]

function VerdictBadge({ verdict }: { verdict: Verdict | null }) {
  if (!verdict) return <span className="text-muted text-xs">—</span>
  return (
    <span className={`text-[10px] font-semibold uppercase tracking-wider border rounded px-1.5 py-0.5 ${verdictPill(verdict)}`}>
      {verdictLabel(verdict)}
    </span>
  )
}

const select =
  'bg-surface border border-edge rounded-lg px-3 py-1.5 text-sm text-ink focus:outline-none focus:border-blue/60'

export default function Alerts() {
  const [params, setParams] = useSearchParams()
  const [alerts, setAlerts] = useState<Alert[] | null>(null)
  const [error, setError] = useState('')
  const [tick, setTick] = useState(0)
  const navigate = useNavigate()
  const { setScope } = useChat()

  const pattern = params.get('pattern') ?? ''
  const severity = params.get('severity') ?? ''
  const verdict = params.get('verdict') ?? ''
  const account = params.get('account') ?? ''

  useEffect(() => {
    const t = setTimeout(() => {
      setError('')
      getAlerts({ pattern, severity, account, verdict })
        .then(setAlerts)
        .catch((e) => setError(`Não foi possível carregar os alertas — a API está no ar em :8000? (${e})`))
    }, 150)
    return () => clearTimeout(t)
  }, [pattern, severity, account, verdict, tick])

  if (error) return <ErrorState error={error} retry={() => setTick((t) => t + 1)} />
  if (!alerts) return <Skeleton rows={6} />

  const setParam = (k: string, v: string) => {
    if (v) params.set(k, v)
    else params.delete(k)
    setParams(params, { replace: true })
  }

  const unassessed = alerts?.filter((a) => !a.latest_verdict).length ?? 0

  return (
    <div className="max-w-6xl mx-auto px-8 py-7">
      <header className="flex items-end justify-between mb-5">
        <div>
          <h1 className="font-serif text-2xl font-light text-ink">Fila de alertas</h1>
          <p className="text-sm text-muted mt-1">
            {alerts ? `${alerts.length} alertas` : 'Carregando…'} · ordenados por score
            {alerts && verdict === '' && (
              <button
                onClick={() => setParam('verdict', 'unassessed')}
                className="ml-2 text-[11px] border border-yellow text-ink bg-yellow-tint rounded px-1.5 py-0.5 hover:brightness-95"
              >
                {unassessed} não avaliados
              </button>
            )}
          </p>
        </div>
        <div className="flex gap-2">
          <select className={select} value={pattern} onChange={(e) => setParam('pattern', e.target.value)}>
            <option value="">Todos os padrões</option>
            {PATTERNS.map((p) => (
              <option key={p} value={p}>{patternTitle(p)}</option>
            ))}
          </select>
          <select className={select} value={severity} onChange={(e) => setParam('severity', e.target.value)}>
            <option value="">Todas as severidades</option>
            <option value="high">Alta</option>
            <option value="medium">Média</option>
            <option value="low">Baixa</option>
          </select>
          <select className={select} value={verdict} onChange={(e) => setParam('verdict', e.target.value)}>
            <option value="">Todos os vereditos</option>
            <option value="unassessed">Não avaliado</option>
            <option value="escalate">Escalar</option>
            <option value="dismiss">Descartar</option>
            <option value="inconclusive">Inconclusivo</option>
          </select>
          <input
            className={`${select} font-mono w-48`}
            placeholder="id da conta…"
            value={account}
            onChange={(e) => setParam('account', e.target.value)}
          />
        </div>
      </header>

      <div className="bg-white border border-edge rounded-xl overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-[10px] uppercase tracking-wider text-muted border-b border-edge">
              <th className="text-left px-4 py-2.5 font-medium">Severidade</th>
              <th className="text-left px-4 py-2.5 font-medium">Padrão</th>
              <th className="text-left px-4 py-2.5 font-medium">Alerta</th>
              <th className="text-right px-4 py-2.5 font-medium">Score</th>
              <th className="text-right px-4 py-2.5 font-medium">Evidências</th>
              <th className="text-right px-4 py-2.5 font-medium">Volume</th>
              <th className="text-left px-4 py-2.5 font-medium">Janela</th>
              <th className="text-left px-4 py-2.5 font-medium">Veredito</th>
              <th className="w-10" />
            </tr>
          </thead>
          <tbody>
            {(alerts ?? []).map((a) => (
              <tr
                key={a.alert_id}
                onClick={() => navigate(`/alerts/${a.alert_id}`)}
                className="group border-b border-edge/50 hover:bg-surface cursor-pointer transition-colors"
              >
                <td className="px-4 py-2.5">
                  <span className={`text-[10px] font-semibold uppercase tracking-wider border rounded-full px-2 py-0.5 ${severityPill(a.severity)}`}>
                    {severityLabel(a.severity)}
                  </span>
                </td>
                <td className="px-4 py-2.5 text-ink">{patternTitle(a.pattern)}</td>
                <td className="px-4 py-2.5 font-mono text-xs text-blue">{shortId(a.alert_id, 16)}</td>
                <td className="px-4 py-2.5 text-right font-mono text-xs text-muted">
                  {a.score?.toFixed(2) ?? '—'}
                </td>
                <td className="px-4 py-2.5 text-right font-mono text-xs text-muted">{a.n_movements}</td>
                <td className="px-4 py-2.5 text-right text-ink"><Money minor={a.total_amount_minor} /></td>
                <td className="px-4 py-2.5 text-xs text-muted font-mono">
                  {fmtDateTime(a.window_start ?? '')}
                </td>
                <td className="px-4 py-2.5"><VerdictBadge verdict={a.latest_verdict} /></td>
                <td className="pr-3 text-right">
                  <button
                    title="Perguntar sobre este alerta no chat"
                    onClick={(e) => {
                      e.stopPropagation()
                      setScope(a.alert_id)
                    }}
                    className="opacity-0 group-hover:opacity-100 text-muted hover:text-blue transition-opacity"
                  >
                    <MessageSquare size={15} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {alerts?.length === 0 && (
          <div className="p-8 text-center text-sm text-muted flex flex-col items-center gap-2">
            <img src="/logo.png" alt="Varda" className="w-16 h-16 rounded-xl" />
            Nenhum alerta corresponde aos filtros.
          </div>
        )}
      </div>
    </div>
  )
}
