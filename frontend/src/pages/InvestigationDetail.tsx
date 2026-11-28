import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  deliverReport,
  getInvestigation,
  rerunInvestigation,
  type Channel,
  type InvStep,
  type InvestigationDetail,
} from '../api'
import { ErrorState, Skeleton } from '../components/States'
import {
  channelLabel,
  deliveryStatusLabel,
  deliveryStatusPill,
  fmtDateTime,
  hypStatusLabel,
  hypStatusPill,
  invStatusLabel,
  invStatusPill,
  triggerLabel,
  verdictLabel,
  verdictPill,
} from '../lib/format'

const TABS = ['Hipóteses', 'Passos', 'Relatório', 'Entregas'] as const

const KIND_ICON: Record<string, string> = {
  tool_call: '🔎',
  tool_result: '📄',
  hypothesis: '💡',
  verdict: '⚖️',
  note: '🗒',
  error: '⚠️',
}

function shortArgs(payload: string | null, limit = 160): string {
  if (!payload) return ''
  try {
    const obj = JSON.parse(payload)
    const text =
      typeof obj === 'string'
        ? obj
        : obj.args !== undefined
          ? JSON.stringify(obj.args)
          : JSON.stringify(obj)
    return text.length > limit ? `${text.slice(0, limit)}…` : text
  } catch {
    return payload.length > limit ? `${payload.slice(0, limit)}…` : payload
  }
}

function StepRow({ step }: { step: InvStep }) {
  const [open, setOpen] = useState(false)
  const payload = step.payload ?? ''
  const isError = step.kind === 'error'
  return (
    <div className="border-b border-edge/50 last:border-0">
      <button
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-start gap-3 px-4 py-2.5 text-left hover:bg-surface transition-colors"
      >
        <span className="text-sm leading-5">{KIND_ICON[step.kind] ?? '·'}</span>
        <span className="flex-1 min-w-0">
          <span className={`text-sm ${isError ? 'text-red' : 'text-ink'}`}>
            {step.name ?? step.kind}
          </span>
          <span className="block text-[11px] text-muted font-mono truncate">
            {shortArgs(payload)}
          </span>
        </span>
        <span className="text-[10px] text-muted font-mono shrink-0 pt-1">
          {fmtDateTime(step.created_at)}
        </span>
      </button>
      {open && payload && (
        <pre className="mx-4 mb-3 bg-surface border border-edge rounded-lg p-3 text-[11px] font-mono text-ink whitespace-pre-wrap break-all max-h-64 overflow-y-auto">
          {(() => {
            try {
              const obj = JSON.parse(payload)
              return typeof obj === 'string' ? obj : JSON.stringify(obj, null, 2)
            } catch {
              return payload
            }
          })()}
        </pre>
      )}
    </div>
  )
}

export default function InvestigationDetail() {
  const { id } = useParams<{ id: string }>()
  const [detail, setDetail] = useState<InvestigationDetail | null>(null)
  const [tab, setTab] = useState<(typeof TABS)[number]>('Hipóteses')
  const [error, setError] = useState('')
  const [deliverBusy, setDeliverBusy] = useState('')
  const [deliverMsg, setDeliverMsg] = useState('')
  const [rerunBusy, setRerunBusy] = useState(false)

  const load = () => {
    if (!id) return
    return getInvestigation(id)
      .then(setDetail)
      .catch(() => setError(`Não foi possível carregar a investigação ${id}.`))
  }

  useEffect(() => {
    setDetail(null)
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])

  // live-poll while the agent is working
  useEffect(() => {
    const st = detail?.investigation.status
    if (st !== 'queued' && st !== 'running') return
    const t = setInterval(load, 2500)
    return () => clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail?.investigation.status])

  if (error) return <ErrorState error={error} retry={() => { setError(''); load() }} />
  if (!detail) return <Skeleton rows={5} />
  const inv = detail.investigation
  const report = detail.reports[detail.reports.length - 1]

  const rerun = async () => {
    if (rerunBusy) return
    setRerunBusy(true)
    try {
      await rerunInvestigation(inv.investigation_id)
      await load()
    } finally {
      setRerunBusy(false)
    }
  }

  const deliver = async (channel: Channel) => {
    if (!report || deliverBusy) return
    setDeliverBusy(channel)
    setDeliverMsg('')
    try {
      const r = await deliverReport(report.report_id, channel)
      setDeliverMsg(`${channelLabel(channel)}: ${r.status === 'sent' ? 'enviado' : 'simulado'} ✓`)
      await load()
    } catch (e) {
      setDeliverMsg(`${channelLabel(channel)}: falhou — ${e}`)
    } finally {
      setDeliverBusy('')
    }
  }

  return (
    <div className="max-w-6xl mx-auto px-8 py-7 space-y-5">
      <div className="text-xs text-muted">
        <Link to="/investigations" className="hover:text-blue">← Investigações</Link>
      </div>

      <header className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex items-center gap-3 flex-wrap">
            <h1 className="font-serif text-2xl font-light text-ink">{inv.title}</h1>
            <span className={`text-[11px] font-semibold uppercase tracking-wider border rounded-full px-2 py-0.5 ${invStatusPill(inv.status)}`}>
              {invStatusLabel(inv.status)}
            </span>
            {inv.verdict && (
              <span className={`text-[10px] font-semibold uppercase tracking-wider border rounded px-1.5 py-0.5 ${verdictPill(inv.verdict)}`}>
                {verdictLabel(inv.verdict)}
              </span>
            )}
          </div>
          <div className="font-mono text-xs text-blue mt-1">{inv.investigation_id}</div>
          <div className="text-[11px] text-muted mt-1">
            origem: {triggerLabel(inv.trigger_source)}
            {inv.alert_id && <> · alerta <span className="font-mono text-ink">{inv.alert_id}</span></>}
            {' '}· criada {fmtDateTime(inv.created_at)}
          </div>
        </div>
        {inv.status !== 'running' && inv.status !== 'queued' && (
          <button
            onClick={rerun}
            disabled={rerunBusy}
            className="text-xs border border-edge rounded-lg px-3 py-1.5 text-ink hover:border-blue/60 shrink-0 disabled:opacity-40"
          >
            {rerunBusy ? 'Reiniciando…' : '↻ Rodar novamente'}
          </button>
        )}
      </header>

      {inv.subject && (
        <div className="bg-surface border border-edge rounded-xl px-4 py-3 text-sm text-ink">
          {inv.subject}
        </div>
      )}
      {inv.error && (
        <div className="bg-red-tint border border-red/40 rounded-xl px-4 py-3 text-sm text-red">
          {inv.error}
        </div>
      )}
      {inv.summary && (
        <div className="bg-white border border-edge rounded-xl px-4 py-3 text-sm text-ink">
          <span className="text-[10px] uppercase tracking-wider text-muted block mb-1">Conclusão</span>
          {inv.summary}
        </div>
      )}

      {detail.accounts.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {detail.accounts.map((a) => (
            <Link
              key={a}
              to={`/alerts?account=${a}`}
              title="ver alertas desta conta"
              className="font-mono text-[11px] text-blue border border-blue/40 bg-blue-tint rounded px-1.5 py-0.5 hover:brightness-95"
            >
              {a}
            </Link>
          ))}
        </div>
      )}

      <div className="flex gap-1 border-b border-edge">
        {TABS.map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`px-4 py-2 text-sm rounded-t-lg transition-colors ${
              tab === t ? 'bg-surface text-blue border-b-2 border-blue' : 'text-muted hover:text-ink'
            }`}
          >
            {t}
            {t === 'Hipóteses' && detail.hypotheses.length > 0 && (
              <span className="ml-1.5 text-[10px] text-muted">({detail.hypotheses.length})</span>
            )}
            {t === 'Passos' && detail.steps.length > 0 && (
              <span className="ml-1.5 text-[10px] text-muted">({detail.steps.length})</span>
            )}
            {t === 'Relatório' && detail.reports.length > 0 && (
              <span className="ml-1.5 text-[10px] text-muted">({detail.reports.length})</span>
            )}
            {t === 'Entregas' && detail.deliveries.length > 0 && (
              <span className="ml-1.5 text-[10px] text-muted">({detail.deliveries.length})</span>
            )}
          </button>
        ))}
      </div>

      {tab === 'Hipóteses' && (
        <div className="space-y-2">
          {detail.hypotheses.length === 0 && (
            <div className="text-sm text-muted p-4">
              {inv.status === 'running' ? 'O agente ainda está formulando hipóteses…' : 'Nenhuma hipótese registrada.'}
            </div>
          )}
          {detail.hypotheses.map((h) => (
            <div key={h.hypothesis_id} className="bg-white border border-edge rounded-xl px-4 py-3">
              <div className="flex items-start justify-between gap-3">
                <div className="text-sm text-ink">
                  <span className="text-muted font-mono text-xs mr-2">H{h.seq}</span>
                  {h.statement}
                </div>
                <span className={`text-[10px] font-semibold uppercase tracking-wider border rounded px-1.5 py-0.5 shrink-0 ${hypStatusPill(h.status)}`}>
                  {hypStatusLabel(h.status)}
                </span>
              </div>
              {h.evidence && (
                <div className="text-xs text-muted mt-2 border-t border-edge/50 pt-2">{h.evidence}</div>
              )}
            </div>
          ))}
        </div>
      )}

      {tab === 'Passos' && (
        <div className="bg-white border border-edge rounded-xl overflow-hidden">
          {detail.steps.length === 0 && (
            <div className="p-6 text-sm text-muted text-center">Nenhum passo registrado ainda.</div>
          )}
          {detail.steps.map((s) => (
            <StepRow key={s.step_id} step={s} />
          ))}
        </div>
      )}

      {tab === 'Relatório' && (
        <div className="space-y-3">
          {report ? (
            <>
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-[11px] text-muted mr-1">entregar via:</span>
                {(['slack', 'teams', 'gmail', 'resend', 'simulated'] as const).map((c) => (
                  <button
                    key={c}
                    onClick={() => deliver(c)}
                    disabled={!!deliverBusy}
                    className="text-xs border border-edge rounded-lg px-3 py-1.5 text-ink hover:border-blue/60 transition-colors disabled:opacity-40"
                  >
                    {deliverBusy === c ? 'Enviando…' : channelLabel(c)}
                  </button>
                ))}
                <button
                  onClick={() => {
                    const blob = new Blob([report.body_md], { type: 'text/markdown' })
                    const url = URL.createObjectURL(blob)
                    const a = document.createElement('a')
                    a.href = url
                    a.download = `${report.report_id}.md`
                    a.click()
                    URL.revokeObjectURL(url)
                  }}
                  className="text-xs text-muted hover:text-ink px-2 py-1.5"
                >
                  baixar .md
                </button>
                {deliverMsg && <span className="text-xs text-muted">{deliverMsg}</span>}
              </div>
              <div className="bg-white border border-edge rounded-xl px-6 py-5 text-sm text-ink max-w-none [&_h1]:text-lg [&_h1]:font-serif [&_h2]:text-base [&_h2]:font-serif [&_h3]:text-sm [&_h3]:font-semibold [&_code]:text-blue [&_code]:font-mono [&_table]:text-xs [&_th]:border-b [&_th]:border-edge [&_th]:px-2 [&_th]:py-1 [&_td]:px-2 [&_td]:py-1 [&_td]:border-b [&_td]:border-edge/40 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5 [&_p]:my-2 [&_li]:my-0.5">
                <Markdown remarkPlugins={[remarkGfm]}>{report.body_md}</Markdown>
              </div>
            </>
          ) : (
            <div className="text-sm text-muted p-4">
              {inv.status === 'running'
                ? 'O relatório será gerado quando a investigação concluir.'
                : 'Nenhum relatório gerado.'}
            </div>
          )}
        </div>
      )}

      {tab === 'Entregas' && (
        <div className="bg-white border border-edge rounded-xl overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-[10px] uppercase tracking-wider text-muted border-b border-edge">
                <th className="text-left px-4 py-2.5 font-medium">Canal</th>
                <th className="text-left px-4 py-2.5 font-medium">Destino</th>
                <th className="text-left px-4 py-2.5 font-medium">Status</th>
                <th className="text-left px-4 py-2.5 font-medium">Detalhe</th>
                <th className="text-left px-4 py-2.5 font-medium">Quando</th>
              </tr>
            </thead>
            <tbody>
              {detail.deliveries.map((d) => (
                <tr key={d.delivery_id} className="border-b border-edge/50">
                  <td className="px-4 py-2.5 text-ink">{channelLabel(d.channel)}</td>
                  <td className="px-4 py-2.5 font-mono text-xs text-muted">{d.target ?? '—'}</td>
                  <td className="px-4 py-2.5">
                    <span className={`text-[10px] font-semibold uppercase tracking-wider border rounded px-1.5 py-0.5 ${deliveryStatusPill(d.status)}`}>
                      {deliveryStatusLabel(d.status)}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 text-[11px] text-muted font-mono max-w-xs truncate" title={d.detail ?? ''}>
                    {d.detail ?? '—'}
                  </td>
                  <td className="px-4 py-2.5 text-xs text-muted font-mono">{fmtDateTime(d.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {detail.deliveries.length === 0 && (
            <div className="p-6 text-sm text-muted text-center">Nenhuma entrega registrada.</div>
          )}
        </div>
      )}
    </div>
  )
}
