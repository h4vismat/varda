import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { createInvestigation, getInvestigations, type Investigation } from '../api'
import Mascot from '../components/Mascot'
import { ErrorState, Skeleton } from '../components/States'
import {
  fmtDateTime,
  invStatusLabel,
  invStatusPill,
  shortId,
  triggerLabel,
  verdictLabel,
  verdictPill,
} from '../lib/format'

const input =
  'bg-surface border border-edge rounded-lg px-3 py-1.5 text-sm text-ink focus:outline-none focus:border-blue/60'

export default function Investigations() {
  const [invs, setInvs] = useState<Investigation[] | null>(null)
  const [error, setError] = useState('')
  const [subject, setSubject] = useState('')
  const [accounts, setAccounts] = useState('')
  const [alertId, setAlertId] = useState('')
  const [busy, setBusy] = useState(false)
  const [tick, setTick] = useState(0)
  const navigate = useNavigate()

  useEffect(() => {
    getInvestigations()
      .then(setInvs)
      .catch((e) => setError(`Não foi possível carregar as investigações — a API está no ar em :8000? (${e})`))
    const t = setInterval(() => setTick((x) => x + 1), 4000)
    return () => clearInterval(t)
  }, [tick])

  const submit = async () => {
    if (busy) return
    const account_ids = accounts
      .split(/[\s,;]+/)
      .map((s) => s.trim())
      .filter(Boolean)
    if (!subject.trim() && !account_ids.length && !alertId.trim()) return
    setBusy(true)
    try {
      const { investigation_id } = await createInvestigation({
        subject: subject.trim() || undefined,
        account_ids: account_ids.length ? account_ids : undefined,
        alert_id: alertId.trim() || undefined,
      })
      navigate(`/investigations/${investigation_id}`)
    } finally {
      setBusy(false)
    }
  }

  if (error) return <ErrorState error={error} retry={() => setTick((t) => t + 1)} />
  if (!invs) return <Skeleton rows={6} />

  return (
    <div className="max-w-6xl mx-auto px-8 py-7 space-y-5">
      <header className="flex items-end justify-between">
        <div>
          <h1 className="font-serif text-2xl font-light text-ink">Investigações</h1>
          <p className="text-sm text-muted mt-1">
            {invs.length} investigações · o agente formula e testa hipóteses sobre contas e movimentações
          </p>
        </div>
      </header>

      <div className="bg-white border border-edge rounded-xl p-4 space-y-3">
        <div className="text-[11px] uppercase tracking-wider text-muted font-medium">
          Nova investigação
        </div>
        <textarea
          className={`${input} w-full h-20 resize-y`}
          placeholder="Descreva o pedido — ex.: investigue a conta a_… por possível lavagem de dinheiro"
          value={subject}
          onChange={(e) => setSubject(e.target.value)}
        />
        <div className="flex flex-wrap gap-2 items-center">
          <input
            className={`${input} font-mono w-72`}
            placeholder="contas (separadas por vírgula)…"
            value={accounts}
            onChange={(e) => setAccounts(e.target.value)}
          />
          <input
            className={`${input} font-mono w-52`}
            placeholder="alerta al_… (opcional)"
            value={alertId}
            onChange={(e) => setAlertId(e.target.value)}
          />
          <button
            onClick={submit}
            disabled={busy}
            className="text-xs bg-yellow text-ink font-semibold rounded-lg px-4 py-2 hover:brightness-95 transition-colors disabled:opacity-40"
          >
            {busy ? 'Iniciando…' : 'Iniciar investigação'}
          </button>
        </div>
      </div>

      <div className="bg-white border border-edge rounded-xl overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-[10px] uppercase tracking-wider text-muted border-b border-edge">
              <th className="text-left px-4 py-2.5 font-medium">Status</th>
              <th className="text-left px-4 py-2.5 font-medium">Investigação</th>
              <th className="text-left px-4 py-2.5 font-medium">Origem</th>
              <th className="text-right px-4 py-2.5 font-medium">Contas</th>
              <th className="text-left px-4 py-2.5 font-medium">Veredito</th>
              <th className="text-left px-4 py-2.5 font-medium">Criada</th>
            </tr>
          </thead>
          <tbody>
            {invs.map((i) => (
              <tr
                key={i.investigation_id}
                onClick={() => navigate(`/investigations/${i.investigation_id}`)}
                className="border-b border-edge/50 hover:bg-surface cursor-pointer transition-colors"
              >
                <td className="px-4 py-2.5">
                  <span className={`text-[10px] font-semibold uppercase tracking-wider border rounded-full px-2 py-0.5 ${invStatusPill(i.status)}`}>
                    {invStatusLabel(i.status)}
                  </span>
                </td>
                <td className="px-4 py-2.5">
                  <div className="text-ink">{i.title}</div>
                  <div className="font-mono text-[11px] text-blue">{shortId(i.investigation_id, 20)}</div>
                </td>
                <td className="px-4 py-2.5 text-xs text-muted">{triggerLabel(i.trigger_source)}</td>
                <td className="px-4 py-2.5 text-right font-mono text-xs text-muted">
                  {i.accounts?.length ?? 0}
                </td>
                <td className="px-4 py-2.5">
                  {i.verdict ? (
                    <span className={`text-[10px] font-semibold uppercase tracking-wider border rounded px-1.5 py-0.5 ${verdictPill(i.verdict)}`}>
                      {verdictLabel(i.verdict)}
                    </span>
                  ) : (
                    <span className="text-muted text-xs">—</span>
                  )}
                </td>
                <td className="px-4 py-2.5 text-xs text-muted font-mono">{fmtDateTime(i.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {invs.length === 0 && (
          <div className="p-8 text-center text-sm text-muted flex flex-col items-center gap-2">
            <Mascot size={56} />
            Nenhuma investigação ainda — inicie uma acima ou mencione @Varda no Slack/Teams.{' '}
            <Link to="/settings" className="text-blue hover:underline">
              Configurar integrações
            </Link>
          </div>
        )}
      </div>
    </div>
  )
}
