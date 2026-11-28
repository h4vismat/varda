import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import ForceGraph2D from 'react-force-graph-2d'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Scatter, ScatterChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import {
  addAssessment,
  addNote,
  chat,
  getAccount,
  getAlert,
  type AccountDetail,
  type AlertDetail,
  type Movement,
  type Verdict,
} from '../api'
import { useChat } from '../chat/ChatContext'
import { ErrorState, Skeleton } from '../components/States'
import { brl, fmtDateTime, patternTitle, severityLabel, shortId, verdictLabel } from '../lib/format'

const TABS = ['Rede', 'Evidências', 'Envolvidos', 'Linha do tempo', 'Avaliações', 'Notas'] as const

const VERDICT_ICON: Record<string, string> = {
  escalate: '🚨',
  dismiss: '✅',
  inconclusive: '❓',
}

function SeverityBadge({ sev }: { sev: string }) {
  const cls =
    sev === 'high'
      ? 'text-danger border-danger/40 bg-danger/10'
      : sev === 'medium'
        ? 'text-warn border-warn/40 bg-warn/10'
        : 'text-ok border-ok/40 bg-ok/10'
  return (
    <span className={`text-[11px] font-semibold uppercase tracking-wider border rounded px-2 py-0.5 ${cls}`}>
      {severityLabel(sev)}
    </span>
  )
}

export default function CaseDetail() {
  const { id } = useParams<{ id: string }>()
  const [detail, setDetail] = useState<AlertDetail | null>(null)
  const [tab, setTab] = useState<(typeof TABS)[number]>('Rede')
  const [sar, setSar] = useState('')
  const [sarSteps, setSarSteps] = useState<string[]>([])
  const [sarRunning, setSarRunning] = useState(false)
  const [noteText, setNoteText] = useState('')
  const [noteAuthor, setNoteAuthor] = useState('')
  const [noteSaving, setNoteSaving] = useState(false)
  const [selectedAcct, setSelectedAcct] = useState<string | null>(null)
  const [acctDetail, setAcctDetail] = useState<AccountDetail | null>(null)
  const [extraMovs, setExtraMovs] = useState<Movement[]>([])
  const [verdictBusy, setVerdictBusy] = useState(false)
  const [error, setError] = useState('')
  const graphRef = useRef<HTMLDivElement>(null)
  const [graphSize, setGraphSize] = useState({ w: 700, h: 420 })
  const { send: chatSend } = useChat()
  const navigate = useNavigate()

  const load = () => {
    if (!id) return
    setError('')
    return getAlert(id)
      .then(setDetail)
      .catch(() => setError(`Não foi possível carregar o alerta ${id} — removido ou API fora do ar.`))
  }
  useEffect(() => {
    setSar('')
    setSarSteps([])
    setSelectedAcct(null)
    setAcctDetail(null)
    setExtraMovs([])
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setSelectedAcct(null)
        setAcctDetail(null)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  useEffect(() => {
    const el = graphRef.current
    if (!el) return
    const ro = new ResizeObserver(() => setGraphSize({ w: el.clientWidth, h: 420 }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const movements = useMemo(
    () => (detail ? [...detail.movements, ...extraMovs] : []),
    [detail, extraMovs],
  )

  const PARTY_COLORS = ['#4cc9c0', '#a78bfa', '#63d68a', '#f0a35e', '#7fb3ff', '#ff8fa3']

  const graphData = useMemo(() => {
    if (!detail) return { nodes: [] as any[], links: [] as any[] }
    const degree: Record<string, number> = {}
    const inDeg: Record<string, number> = {}
    for (const m of movements) {
      degree[m.source_account_id] = (degree[m.source_account_id] ?? 0) + 1
      degree[m.destination_account_id] = (degree[m.destination_account_id] ?? 0) + 1
      inDeg[m.destination_account_id] = (inDeg[m.destination_account_id] ?? 0) + 1
      inDeg[m.source_account_id] = inDeg[m.source_account_id] ?? 0
    }
    const hub =
      detail.alert.primary_account_id ??
      Object.entries(degree).sort((a, b) => b[1] - a[1])[0]?.[0]
    const accounts = Object.keys(degree)

    // account -> party color group (multi-account parties share a color)
    const partyOf: Record<string, string> = {}
    for (const a of detail.accounts) partyOf[a.account_id] = a.party_id
    const partyIdx = new Map<string, number>()
    const colorOf = (a: string) => {
      const p = partyOf[a] ?? a
      if (!partyIdx.has(p)) partyIdx.set(p, partyIdx.size % PARTY_COLORS.length)
      return PARTY_COLORS[partyIdx.get(p)!]
    }

    // --- pattern-aware deterministic layout via pinned fx/fy ---
    const pos: Record<string, { fx: number; fy: number }> = {}
    const pattern = detail.alert.pattern
    if (pattern === 'fan_in' || pattern === 'fan_out') {
      // radial: hub center, spokes on a circle
      const others = accounts.filter((a) => a !== hub)
      if (hub) pos[hub] = { fx: 0, fy: 0 }
      others.forEach((a, i) => {
        const ang = (2 * Math.PI * i) / Math.max(others.length, 1)
        pos[a] = { fx: 200 * Math.cos(ang), fy: 200 * Math.sin(ang) }
      })
    } else if (pattern === 'circular_flow') {
      // ring: order nodes by walking src->dst from the hub
      const next: Record<string, string> = {}
      for (const m of movements) if (!(m.source_account_id in next)) next[m.source_account_id] = m.destination_account_id
      const order: string[] = []
      let cur = hub ?? accounts[0]
      const seen = new Set<string>()
      while (cur && !seen.has(cur)) {
        seen.add(cur)
        order.push(cur)
        cur = next[cur]
      }
      for (const a of accounts) if (!seen.has(a)) order.push(a)
      order.forEach((a, i) => {
        const ang = (2 * Math.PI * i) / order.length - Math.PI / 2
        pos[a] = { fx: 190 * Math.cos(ang), fy: 190 * Math.sin(ang) }
      })
    } else if (['multi_hop_chain', 'rapid_pass_through', 'scatter_gather'].includes(pattern)) {
      // layered: BFS depth from in-degree-0 roots, left -> right
      const adj: Record<string, string[]> = {}
      for (const m of movements) (adj[m.source_account_id] ??= []).push(m.destination_account_id)
      const roots = accounts.filter((a) => (inDeg[a] ?? 0) === 0)
      const depth: Record<string, number> = {}
      const q = [...(roots.length ? roots : [hub ?? accounts[0]])]
      q.forEach((r) => (depth[r] = 0))
      while (q.length) {
        const cur = q.shift()!
        for (const nxt of adj[cur] ?? []) {
          if (!(nxt in depth)) {
            depth[nxt] = depth[cur] + 1
            q.push(nxt)
          }
        }
      }
      const maxD = Math.max(...Object.values(depth), 1)
      const perLayer: Record<number, number> = {}
      for (const a of accounts) {
        const d = depth[a] ?? maxD
        const i = (perLayer[d] = (perLayer[d] ?? 0) + 1) - 1
        const layerSize = accounts.filter((x) => (depth[x] ?? maxD) === d).length
        pos[a] = { fx: (d - maxD / 2) * 180, fy: (i - (layerSize - 1) / 2) * 90 }
      }
    }

    const nodes = accounts.map((a) => ({
      id: a,
      hub: a === hub,
      color: a === hub ? '#e5484d' : colorOf(a),
      ...(pos[a] ?? {}),
    }))
    const links = movements.map((m) => ({
      source: m.source_account_id,
      target: m.destination_account_id,
      label: `${brl(m.amount_minor)} · ${m.movement_id}`,
      amount: m.amount_minor,
    }))
    return { nodes, links }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail, movements])

  // neighborhood of the selected node (for dimming the rest)
  const neighborSet = useMemo(() => {
    if (!selectedAcct) return null
    const s = new Set([selectedAcct])
    for (const m of movements) {
      if (m.source_account_id === selectedAcct) s.add(m.destination_account_id)
      if (m.destination_account_id === selectedAcct) s.add(m.source_account_id)
    }
    return s
  }, [selectedAcct, movements])

  const maxAmount = useMemo(
    () => Math.max(...movements.map((m) => m.amount_minor), 1),
    [movements],
  )

  const onNodeClick = useCallback((node: any) => {
    setSelectedAcct(node.id)
    getAccount(node.id).then(setAcctDetail)
  }, [])

  const expandNode = () => {
    if (!acctDetail) return
    const known = new Set(movements.map((m) => m.movement_id))
    const fresh = acctDetail.recent_movements.filter((m) => !known.has(m.movement_id))
    if (fresh.length) setExtraMovs((e) => [...e, ...fresh])
  }

  const setVerdict = async (v: Verdict) => {
    if (!id || verdictBusy) return
    setVerdictBusy(true)
    try {
      await addAssessment(id, v, 'veredito manual via fila')
      await load()
    } finally {
      setVerdictBusy(false)
    }
  }

  const timeline = useMemo(
    () =>
      (detail?.movements ?? []).map((m) => ({
        t: new Date(m.settled_at).getTime(),
        amount: m.amount_minor / 100,
        id: m.movement_id,
      })),
    [detail],
  )

  const submitNote = async () => {
    const body = noteText.trim()
    if (!body || !id || noteSaving) return
    setNoteSaving(true)
    try {
      await addNote(id, body, noteAuthor.trim() || undefined)
      setNoteText('')
      await load()
      setTab('Notas')
    } finally {
      setNoteSaving(false)
    }
  }

  const generateSar = async () => {
    if (!id || sarRunning) return
    setSarRunning(true)
    setSar('')
    setSarSteps([])
    for await (const ev of chat(
      [{ role: 'user', content: `Gere um relatório SAR para o alerta ${id}.` }],
      { alertId: id, sar: true },
    )) {
      if (ev.type === 'tool_call') setSarSteps((s) => [...s, `◈ ${ev.name}`])
      else if (ev.type === 'text') setSar((s) => s + ev.text)
      else if (ev.type === 'error') setSarSteps((s) => [...s, `⚠ ${ev.text}`])
    }
    setSarRunning(false)
    load() // assessment was persisted — refresh
  }

  if (error) return <ErrorState error={error} retry={() => load()} />
  if (!detail) return <Skeleton rows={5} />
  const { alert } = detail

  const downloadSar = () => {
    const blob = new Blob([sar], { type: 'text/markdown' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `sar_${alert.alert_id}.md`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="max-w-6xl mx-auto px-8 py-7 space-y-5">
      <div className="text-xs text-slate-500">
        <Link to="/alerts" className="hover:text-accent">← Alertas</Link>
      </div>

      <header className="flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="font-serif text-2xl font-light text-slate-100">{patternTitle(alert.pattern)}</h1>
            <SeverityBadge sev={alert.severity} />
            {alert.latest_verdict && (
              <span className="text-xs text-slate-400">
                {VERDICT_ICON[alert.latest_verdict]} avaliado em {fmtDateTime(alert.assessed_at ?? '')}
              </span>
            )}
          </div>
          <div className="font-mono text-xs text-teal mt-1">{alert.alert_id}</div>
          {alert.typology && (
            <div className="text-[11px] font-mono uppercase tracking-wider text-slate-500 mt-1">
              {alert.typology}
            </div>
          )}
          <div className="flex items-center gap-2 mt-3">
            <button
              onClick={() => chatSend('Avalie este alerta — escalar ou descartar?')}
              className="text-xs bg-accent text-ink font-semibold rounded-lg px-3 py-1.5 hover:bg-amber-300 transition-colors"
            >
              Avaliar este alerta
            </button>
            <span className="text-[11px] text-slate-500">veredito manual:</span>
            {(['escalate', 'dismiss', 'inconclusive'] as const).map((v) => (
              <button
                key={v}
                onClick={() => setVerdict(v)}
                disabled={verdictBusy}
                className={`text-[11px] border rounded px-2 py-1 capitalize transition-colors disabled:opacity-40 ${
                  v === 'escalate'
                    ? 'border-danger/40 text-danger hover:bg-danger/10'
                    : v === 'dismiss'
                      ? 'border-ok/40 text-ok hover:bg-ok/10'
                      : 'border-warn/40 text-warn hover:bg-warn/10'
                }`}
              >
                {VERDICT_ICON[v]} {verdictLabel(v)}
              </button>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-4 gap-2 text-right shrink-0">
          {[
            ['Score', alert.score?.toFixed(2) ?? '—'],
            ['Evidências', String(alert.n_movements)],
            ['Volume', brl(alert.total_amount_minor)],
            ['Contas', String(alert.n_accounts)],
          ].map(([k, v]) => (
            <div key={k} className="bg-panel border border-edge rounded-lg px-3 py-2">
              <div className="text-[10px] uppercase tracking-wider text-slate-500">{k}</div>
              <div className="text-sm font-semibold text-slate-100">{v}</div>
            </div>
          ))}
        </div>
      </header>

      {alert.summary && (
        <div className="bg-panel-2 border border-edge rounded-xl px-4 py-3 text-sm text-slate-300">
          {alert.summary}
        </div>
      )}
      <div className="text-xs text-slate-500 font-mono">
        janela {fmtDateTime(alert.window_start ?? '')} → {fmtDateTime(alert.window_end ?? '')}
        {alert.primary_account_id && <> · hub <span className="text-danger">{shortId(alert.primary_account_id)}</span></>}
      </div>

      <div className="flex gap-1 border-b border-edge">
        {TABS.map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`px-4 py-2 text-sm rounded-t-lg transition-colors ${
              tab === t ? 'bg-panel-2 text-accent border-b-2 border-accent' : 'text-slate-500 hover:text-slate-300'
            }`}
          >
            {t}
            {t === 'Avaliações' && detail.assessments.length > 0 && (
              <span className="ml-1.5 text-[10px] text-slate-400">({detail.assessments.length})</span>
            )}
            {t === 'Notas' && detail.notes.length > 0 && (
              <span className="ml-1.5 text-[10px] text-slate-400">({detail.notes.length})</span>
            )}
          </button>
        ))}
      </div>

      {tab === 'Rede' && (
        <div ref={graphRef} className="relative bg-panel border border-edge rounded-xl overflow-hidden">
          <ForceGraph2D
            width={graphSize.w}
            height={graphSize.h}
            graphData={graphData}
            backgroundColor="#0e141c"
            nodeColor={(n: any) =>
              neighborSet && !neighborSet.has(n.id) ? 'rgba(90,110,135,0.25)' : n.color
            }
            nodeVal={(n: any) => (n.hub ? 8 : 3)}
            nodeLabel={(n: any) => n.id}
            linkLabel={(l: any) => l.label}
            linkDirectionalArrowLength={5}
            linkDirectionalArrowRelPos={1}
            linkColor={(l: any) =>
              neighborSet &&
              !neighborSet.has(l.source.id ?? l.source) &&
              !neighborSet.has(l.target.id ?? l.target)
                ? 'rgba(42,58,79,0.15)'
                : '#3a4c63'
            }
            linkWidth={(l: any) => 0.6 + 3 * Math.sqrt(l.amount / maxAmount)}
            onNodeClick={onNodeClick}
            cooldownTicks={120}
          />
          <div className="px-4 py-2 text-[11px] text-slate-500 border-t border-edge">
            Vermelho = hub suspeito · cores agrupam contas por parte · clique num nó para detalhes ·
            espessura da aresta ∝ valor
          </div>

          {selectedAcct && (
            <div className="absolute top-0 right-0 h-full w-80 bg-panel-2/95 backdrop-blur border-l border-edge p-4 overflow-y-auto">
              <div className="flex items-start justify-between">
                <div className="font-mono text-xs text-teal break-all pr-2">{selectedAcct}</div>
                <button
                  onClick={() => {
                    setSelectedAcct(null)
                    setAcctDetail(null)
                  }}
                  className="text-slate-500 hover:text-slate-200 text-sm"
                >
                  ✕
                </button>
              </div>
              {!acctDetail ? (
                <div className="text-xs text-slate-500 mt-4 pulse-dot">● carregando conta…</div>
              ) : (
                <div className="mt-3 space-y-3">
                  <div className="grid grid-cols-2 gap-2 text-center">
                    <div className="bg-panel rounded-lg px-2 py-2">
                      <div className="text-[10px] uppercase text-slate-500">Enviado</div>
                      <div className="text-sm text-slate-100">{acctDetail.sent_count}×</div>
                      <div className="text-[11px] text-slate-400">{brl(acctDetail.sent_total_minor)}</div>
                    </div>
                    <div className="bg-panel rounded-lg px-2 py-2">
                      <div className="text-[10px] uppercase text-slate-500">Recebido</div>
                      <div className="text-sm text-slate-100">{acctDetail.received_count}×</div>
                      <div className="text-[11px] text-slate-400">{brl(acctDetail.received_total_minor)}</div>
                    </div>
                  </div>
                  <div className="text-xs text-slate-400 space-y-1">
                    <div>
                      parte <span className="font-mono text-slate-300">{shortId(acctDetail.party_id, 18)}</span>
                    </div>
                    <div>
                      {acctDetail.tax_number_type}{' '}
                      <span className="font-mono text-slate-300">{acctDetail.tax_number}</span> ·{' '}
                      {acctDetail.account_type}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] uppercase tracking-wider text-slate-500 mb-1.5">
                      Principais contrapartes
                    </div>
                    <div className="space-y-1">
                      {acctDetail.top_counterparties.slice(0, 6).map((c) => (
                        <div key={c.counterparty} className="flex justify-between text-[11px] font-mono">
                          <span className="text-teal">{shortId(c.counterparty, 14)}</span>
                          <span className="text-slate-400">
                            {c.n}× · {brl(c.total_minor)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                  <div className="flex flex-col gap-2 pt-1">
                    <button
                      onClick={expandNode}
                      className="text-xs border border-teal/40 text-teal rounded-lg px-3 py-1.5 hover:bg-teal/10 transition-colors"
                    >
                      Expandir fluxos no grafo ({acctDetail.recent_movements.length} recentes)
                    </button>
                    <button
                      onClick={() => navigate(`/alerts?account=${selectedAcct}`)}
                      className="text-xs border border-edge text-slate-300 rounded-lg px-3 py-1.5 hover:border-accent/60 transition-colors"
                    >
                      Filtrar fila por esta conta →
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {tab === 'Evidências' && (
        <div className="bg-panel border border-edge rounded-xl overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-[10px] uppercase tracking-wider text-slate-500 border-b border-edge">
                <th className="text-left px-4 py-2.5 font-medium">Movimentação</th>
                <th className="text-left px-4 py-2.5 font-medium">Origem</th>
                <th className="text-left px-4 py-2.5 font-medium">Destino</th>
                <th className="text-right px-4 py-2.5 font-medium">Valor</th>
                <th className="text-left px-4 py-2.5 font-medium">Liquidada em</th>
              </tr>
            </thead>
            <tbody>
              {detail.movements.map((m) => (
                <tr key={m.movement_id} className="border-b border-edge/50 hover:bg-panel-2">
                  <td className="px-4 py-2 font-mono text-xs text-teal">{shortId(m.movement_id, 14)}</td>
                  <td className="px-4 py-2 font-mono text-xs text-slate-300">{shortId(m.source_account_id, 14)}</td>
                  <td className="px-4 py-2 font-mono text-xs text-slate-300">{shortId(m.destination_account_id, 14)}</td>
                  <td className="px-4 py-2 text-right text-slate-100">{brl(m.amount_minor)}</td>
                  <td className="px-4 py-2 font-mono text-xs text-slate-500">{fmtDateTime(m.settled_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'Envolvidos' && (
        <div className="bg-panel border border-edge rounded-xl overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-[10px] uppercase tracking-wider text-slate-500 border-b border-edge">
                <th className="text-left px-4 py-2.5 font-medium">Conta</th>
                <th className="text-left px-4 py-2.5 font-medium">Tipo</th>
                <th className="text-left px-4 py-2.5 font-medium">Parte</th>
                <th className="text-left px-4 py-2.5 font-medium">CPF/CNPJ</th>
              </tr>
            </thead>
            <tbody>
              {detail.accounts.map((a) => (
                <tr key={a.account_id} className="border-b border-edge/50 hover:bg-panel-2">
                  <td className="px-4 py-2 font-mono text-xs text-teal">{shortId(a.account_id, 16)}</td>
                  <td className="px-4 py-2 text-xs text-slate-300">{a.account_type}</td>
                  <td className="px-4 py-2 font-mono text-xs text-slate-300">{shortId(a.party_id, 16)}</td>
                  <td className="px-4 py-2 font-mono text-xs text-slate-500">
                    {a.tax_number_type} {a.tax_number}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'Linha do tempo' && (
        <div className="bg-panel border border-edge rounded-xl p-4">
          <ResponsiveContainer width="100%" height={300}>
            <ScatterChart margin={{ top: 10, right: 20, bottom: 10, left: 10 }}>
              <XAxis
                dataKey="t"
                type="number"
                domain={['dataMin', 'dataMax']}
                tick={{ fontSize: 10, fill: '#64748b' }}
                tickFormatter={(t: number) => new Date(t).toLocaleDateString('pt-BR')}
                axisLine={false}
                tickLine={false}
              />
              <YAxis
                dataKey="amount"
                tick={{ fontSize: 10, fill: '#64748b' }}
                tickFormatter={(v: number) => `R$${v.toLocaleString()}`}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip
                contentStyle={{ background: '#131b26', border: '1px solid #1f2a3a', borderRadius: 8, fontSize: 12 }}
                formatter={(v: number, name: string) => (name === 'amount' ? brl(v * 100) : fmtDateTime(new Date(v).toISOString()))}
                labelFormatter={() => ''}
              />
              <Scatter data={timeline} fill="#f0b429" />
            </ScatterChart>
          </ResponsiveContainer>
        </div>
      )}

      {tab === 'Avaliações' && (
        <div className="space-y-3">
          {detail.assessments.length === 0 && (
            <div className="text-sm text-slate-500 bg-panel border border-edge rounded-xl p-6 text-center">
              Nenhuma avaliação ainda — pergunte ao investigador na barra lateral ou gere um relatório SAR.
            </div>
          )}
          {detail.assessments.map((a) => (
            <div key={a.assessment_id} className="bg-panel border border-edge rounded-xl p-4">
              <div className="flex items-center gap-2">
                <span>{VERDICT_ICON[a.verdict]}</span>
                <span className="font-semibold text-slate-100 capitalize">{verdictLabel(a.verdict)}</span>
                {a.typology && <span className="text-[11px] font-mono text-teal">{a.typology}</span>}
                <span className="ml-auto text-[11px] text-slate-500 font-mono">{fmtDateTime(a.created_at)}</span>
              </div>
              {a.rationale && <p className="text-sm text-slate-300 mt-2">{a.rationale}</p>}
              {a.report_md && (
                <details className="mt-2">
                  <summary className="text-xs text-accent cursor-pointer">Relatório SAR</summary>
                  <div className="prose-sm prose-invert max-w-none mt-2 text-sm text-slate-300">
                    <Markdown remarkPlugins={[remarkGfm]}>{a.report_md}</Markdown>
                  </div>
                </details>
              )}
            </div>
          ))}
        </div>
      )}

      {tab === 'Notas' && (
        <div className="space-y-3">
          {detail.notes.length === 0 && (
            <div className="text-sm text-slate-500 bg-panel border border-edge rounded-xl p-6 text-center">
              Nenhuma nota ainda — adicione a primeira abaixo.
            </div>
          )}
          {detail.notes.map((n) => (
            <div key={n.note_id} className="bg-panel border border-edge rounded-xl px-4 py-3">
              <p className="text-sm text-slate-200 whitespace-pre-wrap">{n.body}</p>
              <div className="text-[11px] text-slate-500 font-mono mt-2">
                {n.author || 'analista'} · {fmtDateTime(n.created_at)}
              </div>
            </div>
          ))}
          <div className="bg-panel border border-edge rounded-xl p-4 space-y-2">
            <textarea
              value={noteText}
              onChange={(e) => setNoteText(e.target.value)}
              rows={3}
              placeholder="Escreva uma nota de analista…"
              className="w-full bg-panel-2 border border-edge rounded-lg px-3 py-2 text-sm text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-accent/60 resize-y"
            />
            <div className="flex gap-2">
              <input
                value={noteAuthor}
                onChange={(e) => setNoteAuthor(e.target.value)}
                placeholder="autor (opcional)"
                className="flex-1 bg-panel-2 border border-edge rounded-lg px-3 py-1.5 text-sm text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-accent/60"
              />
              <button
                onClick={submitNote}
                disabled={noteSaving || !noteText.trim()}
                className="bg-accent text-ink font-semibold text-sm rounded-lg px-4 py-1.5 disabled:opacity-40 hover:bg-amber-300 transition-colors"
              >
                {noteSaving ? 'Salvando…' : 'Adicionar nota'}
              </button>
            </div>
          </div>
        </div>
      )}

      <section className="bg-panel border border-edge rounded-xl p-4">
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-sm font-semibold text-slate-200">Relatório SAR</h3>
          <div className="flex gap-2">
            {sar && (
              <button
                onClick={downloadSar}
                className="text-xs border border-edge rounded-lg px-3 py-1.5 text-slate-300 hover:border-accent/60"
              >
                Download .md
              </button>
            )}
            <button
              onClick={generateSar}
              disabled={sarRunning}
              className="text-xs bg-accent text-ink font-semibold rounded-lg px-4 py-1.5 disabled:opacity-40 hover:bg-amber-300 transition-colors"
            >
              {sarRunning ? 'Investigando…' : 'Gerar relatório SAR'}
            </button>
          </div>
        </div>
        {sarSteps.length > 0 && (
          <div className="text-[11px] font-mono text-slate-500 space-y-0.5 mb-3">
            {sarSteps.map((s, i) => (
              <div key={i}>{s}</div>
            ))}
          </div>
        )}
        {sar && (
          <div className="prose-sm prose-invert max-w-none text-sm text-slate-200 [&_h1]:text-lg [&_h2]:text-base [&_code]:text-accent [&_code]:font-mono">
            <Markdown remarkPlugins={[remarkGfm]}>{sar}</Markdown>
          </div>
        )}
        {!sar && !sarRunning && (
          <p className="text-xs text-slate-500">
            Gera uma narrativa estilo SAR (tipologia, partes, linha do tempo, valores, ação) e a
            persiste como avaliação neste alerta.
          </p>
        )}
      </section>
    </div>
  )
}
