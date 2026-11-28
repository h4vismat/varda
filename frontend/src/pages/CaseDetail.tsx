import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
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
import Money from '../components/Money'
import { ErrorState, Skeleton } from '../components/States'
import { brl, brlCompact, fmtDateTime, patternTitle, severityLabel, severityPill, shortId, verdictLabel } from '../lib/format'

const TABS = ['Rede', 'Evidências', 'Envolvidos', 'Linha do tempo', 'Avaliações', 'Notas'] as const

const VERDICT_ICON: Record<string, string> = {
  escalate: '🚨',
  dismiss: '✅',
  inconclusive: '❓',
}

function SeverityBadge({ sev }: { sev: string }) {
  return (
    <span className={`text-[11px] font-semibold uppercase tracking-wider border rounded-full px-2 py-0.5 ${severityPill(sev)}`}>
      {severityLabel(sev)}
    </span>
  )
}

export default function CaseDetail() {
  const { id } = useParams<{ id: string }>()
  const [detail, setDetail] = useState<AlertDetail | null>(null)
  const [searchParams] = useSearchParams()
  const initialTab = TABS.find((t) => t.toLowerCase() === searchParams.get('tab')?.toLowerCase()) ?? 'Rede'
  const [tab, setTab] = useState<(typeof TABS)[number]>(initialTab)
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
  const fgRef = useRef<any>(null)
  const [graphSize, setGraphSize] = useState({ w: 700, h: 420 })
  const manualPos = useRef<Record<string, { fx: number; fy: number }>>({})
  const [animT, setAnimT] = useState(1)
  const animatedFor = useRef<string | null>(null)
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

  // entrance animation: staggered pop-in of nodes, then edges — once per alert
  useEffect(() => {
    const alertId = detail?.alert.alert_id
    if (!alertId || animatedFor.current === alertId) return
    manualPos.current = {}
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      animatedFor.current = alertId
      return
    }
    let raf = 0
    setAnimT(0)
    const start = performance.now()
    const step = () => {
      const t = Math.min(1, (performance.now() - start) / 900)
      setAnimT(t)
      if (t < 1) {
        raf = requestAnimationFrame(step)
      } else {
        animatedFor.current = alertId
      }
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
  }, [detail])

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

    // role-based colors: hub red, evidence accounts black, expanded-only blue
    const evidenceAccts = new Set(
      detail.movements.flatMap((m) => [m.source_account_id, m.destination_account_id]),
    )
    const partyOf: Record<string, string> = {}
    for (const a of detail.accounts) partyOf[a.account_id] = a.party_id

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
    for (const a of accounts) if (manualPos.current[a]) pos[a] = manualPos.current[a]

    const nodes = accounts.map((a, i) => ({
      i,
      id: a,
      party: partyOf[a] ?? '',
      hub: a === hub,
      color: a === hub ? '#D62828' : evidenceAccts.has(a) ? '#0A0A0A' : '#2563EB',
      ...(pos[a] ?? {}),
    }))
    const links = movements.map((m, i) => ({
      i,
      source: m.source_account_id,
      target: m.destination_account_id,
      label: `${brl(m.amount_minor)} · ${m.movement_id}`,
      amt: brlCompact(m.amount_minor),
      amount: m.amount_minor,
    }))
    return { nodes, links }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail, movements])

  // auto-fit: keep the whole graph visible — instant fit on load, smooth refit after entrance/expand
  useEffect(() => {
    if (!detail || tab !== 'Rede') return
    const fit = () => fgRef.current?.zoomToFit?.(350, 50)
    const t1 = setTimeout(fit, 60)
    const t2 = setTimeout(fit, 1000)
    return () => { clearTimeout(t1); clearTimeout(t2) }
  }, [detail, tab, graphData.nodes.length])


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
      <div className="text-xs text-muted">
        <button
          onClick={() => ((window.history.state?.idx ?? 0) > 0 ? navigate(-1) : navigate('/alerts'))}
          className="hover:text-blue transition-colors"
        >
          ← Voltar
        </button>
      </div>

      <header className="flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="font-serif text-2xl font-light text-ink">{patternTitle(alert.pattern)}</h1>
            <SeverityBadge sev={alert.severity} />
            {alert.latest_verdict && (
              <span className="text-xs text-muted">
                {VERDICT_ICON[alert.latest_verdict]} avaliado em {fmtDateTime(alert.assessed_at ?? '')}
              </span>
            )}
          </div>
          <div className="font-mono text-xs text-blue mt-1">{alert.alert_id}</div>
          {alert.typology && (
            <div className="text-[11px] font-mono uppercase tracking-wider text-muted mt-1">
              {alert.typology}
            </div>
          )}
          <div className="flex items-center gap-2 mt-3">
            <button
              onClick={() => chatSend('Avalie este alerta — escalar ou descartar?')}
              className="text-xs bg-yellow text-ink font-semibold rounded-lg px-3 py-1.5 hover:brightness-95 transition-colors"
            >
              Avaliar este alerta
            </button>
            <span className="text-[11px] text-muted">veredito manual:</span>
            {(['escalate', 'dismiss', 'inconclusive'] as const).map((v) => (
              <button
                key={v}
                onClick={() => setVerdict(v)}
                disabled={verdictBusy}
                className={`text-[11px] border rounded px-2 py-1 capitalize transition-colors disabled:opacity-40 ${
                  v === 'escalate'
                    ? 'border-red/40 text-red hover:bg-red-tint'
                    : v === 'dismiss'
                      ? 'border-ink/40 text-ink hover:bg-surface'
                      : 'border-yellow/40 text-ink hover:bg-yellow-tint'
                }`}
              >
                {VERDICT_ICON[v]} {verdictLabel(v)}
              </button>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-4 gap-2 text-right shrink-0">
          {([
            ['Score', alert.score?.toFixed(2) ?? '—'],
            ['Evidências', String(alert.n_movements)],
            ['Volume', <Money key="v" minor={alert.total_amount_minor} />],
            ['Contas', String(alert.n_accounts)],
          ] as [string, React.ReactNode][]).map(([k, v]) => (
            <div key={k} className="bg-white border border-edge rounded-lg px-3 py-2">
              <div className="text-[10px] uppercase tracking-wider text-muted">{k}</div>
              <div className="text-sm font-semibold text-ink" style={{ whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>{v}</div>
            </div>
          ))}
        </div>
      </header>

      {alert.summary && (
        <div className="bg-surface border border-edge rounded-xl px-4 py-3 text-sm text-ink">
          {alert.summary}
        </div>
      )}
      <div className="text-xs text-muted font-mono">
        janela {fmtDateTime(alert.window_start ?? '')} → {fmtDateTime(alert.window_end ?? '')}
        {alert.primary_account_id && <> · hub <span className="text-red">{shortId(alert.primary_account_id)}</span></>}
      </div>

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
            {t === 'Avaliações' && detail.assessments.length > 0 && (
              <span className="ml-1.5 text-[10px] text-muted">({detail.assessments.length})</span>
            )}
            {t === 'Notas' && detail.notes.length > 0 && (
              <span className="ml-1.5 text-[10px] text-muted">({detail.notes.length})</span>
            )}
          </button>
        ))}
      </div>

      {tab === 'Rede' && (
        <div ref={graphRef} className="relative bg-white border border-edge rounded-xl overflow-hidden">
          <ForceGraph2D
            ref={fgRef}
            width={graphSize.w}
            height={graphSize.h}
            graphData={graphData}
            backgroundColor="#FFFFFF"
            nodeVal={(n: any) => (n.hub ? 8 : 3)}
            nodeLabel={(n: any) => `${n.id}\n${n.party}`}
            nodeCanvasObject={(node: any, ctx, scale) => {
              const dim = neighborSet && !neighborSet.has(node.id)
              const enter = 1 - Math.pow(1 - Math.max(0, Math.min(1, (animT * 900 - (node.i ?? 0) * 50) / 250)), 3)
              const r = (node.hub ? 6 : 3.5) * (0.5 + 0.5 * enter)
              ctx.globalAlpha = (dim ? 0.25 : 1) * enter
              ctx.beginPath()
              ctx.arc(node.x, node.y, r, 0, 2 * Math.PI)
              ctx.fillStyle = node.color
              ctx.fill()
              if (enter > 0.5) {
                const fs = Math.max(3, 8 / scale)
                ctx.font = `${fs}px "JetBrains Mono", monospace`
                ctx.textAlign = 'center'
                ctx.fillStyle = '#0A0A0A'
                ctx.fillText(shortId(node.id, 10), node.x, node.y + r + fs + 1)
                ctx.fillStyle = '#6B6B6B'
                ctx.fillText(shortId(node.party, 10), node.x, node.y + r + 2 * fs + 2)
              }
              ctx.globalAlpha = 1
            }}
            linkLabel={(l: any) => l.label}
            linkCanvasObject={(link: any, ctx, scale) => {
              const s = link.source, t = link.target
              if (typeof s !== 'object' || typeof t !== 'object') return
              const enter = Math.max(0, Math.min(1, (animT * 900 - 400 - (link.i ?? 0) * 30) / 200))
              if (enter <= 0) return
              ctx.globalAlpha = enter
              const fs = Math.max(3, 7 / scale)
              ctx.font = `${fs}px Sans-Serif`
              ctx.fillStyle = '#6B6B6B'
              ctx.textAlign = 'center'
              ctx.fillText(link.amt, (s.x + t.x) / 2, (s.y + t.y) / 2)
              ctx.globalAlpha = 1
            }}
            linkCanvasObjectMode={() => 'after'}
            linkDirectionalArrowLength={5}
            linkDirectionalArrowRelPos={1}
            linkColor={(l: any) => {
              const enter = Math.max(0, Math.min(1, (animT * 900 - 400 - (l.i ?? 0) * 30) / 200))
              const a =
                neighborSet &&
                !neighborSet.has(l.source.id ?? l.source) &&
                !neighborSet.has(l.target.id ?? l.target)
                  ? 0.35
                  : 1
              return `rgba(201,205,212,${a * enter})`
            }}
            linkWidth={(l: any) => 0.6 + 3 * Math.sqrt(l.amount / maxAmount)}
            onNodeClick={onNodeClick}
            onNodeDragEnd={(node: any) => {
              node.fx = node.x
              node.fy = node.y
              manualPos.current[node.id] = { fx: node.x, fy: node.y }
            }}
            warmupTicks={80}
            cooldownTicks={1}
          />
          <div className="px-4 py-2 text-[11px] text-muted border-t border-edge">
            Vermelho = hub suspeito · azul = contas expandidas · nós mostram conta + parte ·
            arestas mostram valores · clique num nó para detalhes
          </div>

          {selectedAcct && (
            <div className="absolute top-0 right-0 h-full w-80 bg-surface/95 backdrop-blur border-l border-edge p-4 overflow-y-auto">
              <div className="flex items-start justify-between">
                <div className="font-mono text-xs text-blue break-all pr-2">{selectedAcct}</div>
                <button
                  onClick={() => {
                    setSelectedAcct(null)
                    setAcctDetail(null)
                  }}
                  className="text-muted hover:text-ink text-sm"
                >
                  ✕
                </button>
              </div>
              {!acctDetail ? (
                <div className="text-xs text-muted mt-4 pulse-dot">● carregando conta…</div>
              ) : (
                <div className="mt-3 space-y-3">
                  <div className="grid grid-cols-2 gap-2 text-center">
                    <div className="bg-white rounded-lg px-2 py-2">
                      <div className="text-[10px] uppercase text-muted">Enviado</div>
                      <div className="text-sm text-ink">{acctDetail.sent_count}×</div>
                      <div className="text-[11px] text-muted"><Money minor={acctDetail.sent_total_minor} /></div>
                    </div>
                    <div className="bg-white rounded-lg px-2 py-2">
                      <div className="text-[10px] uppercase text-muted">Recebido</div>
                      <div className="text-sm text-ink">{acctDetail.received_count}×</div>
                      <div className="text-[11px] text-muted"><Money minor={acctDetail.received_total_minor} /></div>
                    </div>
                  </div>
                  <div className="text-xs text-muted space-y-1">
                    <div>
                      parte <span className="font-mono text-ink">{shortId(acctDetail.party_id, 18)}</span>
                    </div>
                    <div>
                      {acctDetail.tax_number_type}{' '}
                      <span className="font-mono text-ink">{acctDetail.tax_number}</span> ·{' '}
                      {acctDetail.account_type}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] uppercase tracking-wider text-muted mb-1.5">
                      Principais contrapartes
                    </div>
                    <div className="space-y-1">
                      {acctDetail.top_counterparties.slice(0, 6).map((c) => (
                        <div key={c.counterparty} className="flex justify-between text-[11px] font-mono">
                          <span className="text-blue">{shortId(c.counterparty, 14)}</span>
                          <span className="text-muted">
                            {c.n}× · <Money minor={c.total_minor} />
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                  <div className="flex flex-col gap-2 pt-1">
                    <button
                      onClick={expandNode}
                      className="text-xs border border-blue/40 text-blue rounded-lg px-3 py-1.5 hover:bg-blue-tint transition-colors"
                    >
                      Expandir fluxos no grafo ({acctDetail.recent_movements.length} recentes)
                    </button>
                    <button
                      onClick={() => navigate(`/alerts?account=${selectedAcct}`)}
                      className="text-xs border border-edge text-ink rounded-lg px-3 py-1.5 hover:border-blue/60 transition-colors"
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
        <div className="bg-white border border-edge rounded-xl overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-[10px] uppercase tracking-wider text-muted border-b border-edge">
                <th className="text-left px-4 py-2.5 font-medium">Movimentação</th>
                <th className="text-left px-4 py-2.5 font-medium">Origem</th>
                <th className="text-left px-4 py-2.5 font-medium">Destino</th>
                <th className="text-right px-4 py-2.5 font-medium">Valor</th>
                <th className="text-left px-4 py-2.5 font-medium">Liquidada em</th>
              </tr>
            </thead>
            <tbody>
              {detail.movements.map((m) => (
                <tr key={m.movement_id} className="border-b border-edge/50 hover:bg-surface">
                  <td className="px-4 py-2 font-mono text-xs text-blue">{shortId(m.movement_id, 14)}</td>
                  <td className="px-4 py-2 font-mono text-xs text-ink">{shortId(m.source_account_id, 14)}</td>
                  <td className="px-4 py-2 font-mono text-xs text-ink">{shortId(m.destination_account_id, 14)}</td>
                  <td className="px-4 py-2 text-right text-ink"><Money minor={m.amount_minor} compact={false} /></td>
                  <td className="px-4 py-2 font-mono text-xs text-muted">{fmtDateTime(m.settled_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'Envolvidos' && (
        <div className="bg-white border border-edge rounded-xl overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-[10px] uppercase tracking-wider text-muted border-b border-edge">
                <th className="text-left px-4 py-2.5 font-medium">Conta</th>
                <th className="text-left px-4 py-2.5 font-medium">Tipo</th>
                <th className="text-left px-4 py-2.5 font-medium">Parte</th>
                <th className="text-left px-4 py-2.5 font-medium">CPF/CNPJ</th>
              </tr>
            </thead>
            <tbody>
              {detail.accounts.map((a) => (
                <tr key={a.account_id} className="border-b border-edge/50 hover:bg-surface">
                  <td className="px-4 py-2 font-mono text-xs text-blue">{shortId(a.account_id, 16)}</td>
                  <td className="px-4 py-2 text-xs text-ink">{a.account_type}</td>
                  <td className="px-4 py-2 font-mono text-xs text-ink">{shortId(a.party_id, 16)}</td>
                  <td className="px-4 py-2 font-mono text-xs text-muted">
                    {a.tax_number_type} {a.tax_number}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'Linha do tempo' && (
        <div className="bg-white border border-edge rounded-xl p-4">
          <ResponsiveContainer width="100%" height={300}>
            <ScatterChart margin={{ top: 10, right: 20, bottom: 10, left: 10 }}>
              <XAxis
                dataKey="t"
                type="number"
                domain={['dataMin', 'dataMax']}
                tick={{ fontSize: 10, fill: '#6B6B6B' }}
                tickFormatter={(t: number) => new Date(t).toLocaleDateString('pt-BR')}
                axisLine={false}
                tickLine={false}
              />
              <YAxis
                dataKey="amount"
                tick={{ fontSize: 10, fill: '#6B6B6B' }}
                tickFormatter={(v: number) => `R$${v.toLocaleString()}`}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip
                contentStyle={{ background: '#FFFFFF', border: '1px solid #E5E5E5', borderRadius: 8, fontSize: 12 }}
                formatter={(v, name) =>
                  name === 'amount' ? brl(Number(v) * 100) : fmtDateTime(new Date(Number(v)).toISOString())
                }
                labelFormatter={() => ''}
              />
              <Scatter data={timeline} fill="#2563EB" />
            </ScatterChart>
          </ResponsiveContainer>
        </div>
      )}

      {tab === 'Avaliações' && (
        <div className="space-y-3">
          {detail.assessments.length === 0 && (
            <div className="text-sm text-muted bg-white border border-edge rounded-xl p-6 text-center">
              Nenhuma avaliação ainda — pergunte ao investigador na barra lateral ou gere um relatório SAR.
            </div>
          )}
          {detail.assessments.map((a) => (
            <div key={a.assessment_id} className="bg-white border border-edge rounded-xl p-4">
              <div className="flex items-center gap-2">
                <span>{VERDICT_ICON[a.verdict]}</span>
                <span className="font-semibold text-ink capitalize">{verdictLabel(a.verdict)}</span>
                {a.typology && <span className="text-[11px] font-mono text-blue">{a.typology}</span>}
                <span className="ml-auto text-[11px] text-muted font-mono">{fmtDateTime(a.created_at)}</span>
              </div>
              {a.rationale && <p className="text-sm text-ink mt-2">{a.rationale}</p>}
              {a.report_md && (
                <details className="mt-2">
                  <summary className="text-xs text-blue cursor-pointer">Relatório SAR</summary>
                  <div className="prose-sm prose-invert max-w-none mt-2 text-sm text-ink">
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
            <div className="text-sm text-muted bg-white border border-edge rounded-xl p-6 text-center">
              Nenhuma nota ainda — adicione a primeira abaixo.
            </div>
          )}
          {detail.notes.map((n) => (
            <div key={n.note_id} className="bg-white border border-edge rounded-xl px-4 py-3">
              <p className="text-sm text-ink whitespace-pre-wrap">{n.body}</p>
              <div className="text-[11px] text-muted font-mono mt-2">
                {n.author || 'analista'} · {fmtDateTime(n.created_at)}
              </div>
            </div>
          ))}
          <div className="bg-white border border-edge rounded-xl p-4 space-y-2">
            <textarea
              value={noteText}
              onChange={(e) => setNoteText(e.target.value)}
              rows={3}
              placeholder="Escreva uma nota de analista…"
              className="w-full bg-surface border border-edge rounded-lg px-3 py-2 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-blue/60 resize-y"
            />
            <div className="flex gap-2">
              <input
                value={noteAuthor}
                onChange={(e) => setNoteAuthor(e.target.value)}
                placeholder="autor (opcional)"
                className="flex-1 bg-surface border border-edge rounded-lg px-3 py-1.5 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-blue/60"
              />
              <button
                onClick={submitNote}
                disabled={noteSaving || !noteText.trim()}
                className="bg-yellow text-ink font-semibold text-sm rounded-lg px-4 py-1.5 disabled:opacity-40 hover:brightness-95 transition-colors"
              >
                {noteSaving ? 'Salvando…' : 'Adicionar nota'}
              </button>
            </div>
          </div>
        </div>
      )}

      <section className="bg-white border border-edge rounded-xl p-4">
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-sm font-semibold text-ink">Relatório SAR</h3>
          <div className="flex gap-2">
            {sar && (
              <button
                onClick={downloadSar}
                className="text-xs border border-edge rounded-lg px-3 py-1.5 text-ink hover:border-blue/60"
              >
                Download .md
              </button>
            )}
            <button
              onClick={generateSar}
              disabled={sarRunning}
              className="text-xs bg-yellow text-ink font-semibold rounded-lg px-4 py-1.5 disabled:opacity-40 hover:brightness-95 transition-colors"
            >
              {sarRunning ? 'Investigando…' : 'Gerar relatório SAR'}
            </button>
          </div>
        </div>
        {sarSteps.length > 0 && (
          <div className="text-[11px] font-mono text-muted space-y-0.5 mb-3">
            {sarSteps.map((s, i) => (
              <div key={i}>{s}</div>
            ))}
          </div>
        )}
        {sar && (
          <div className="prose-sm prose-invert max-w-none text-sm text-ink [&_h1]:text-lg [&_h2]:text-base [&_code]:text-blue [&_code]:font-mono">
            <Markdown remarkPlugins={[remarkGfm]}>{sar}</Markdown>
          </div>
        )}
        {!sar && !sarRunning && (
          <p className="text-xs text-muted">
            Gera uma narrativa estilo SAR (tipologia, partes, linha do tempo, valores, ação) e a
            persiste como avaliação neste alerta.
          </p>
        )}
      </section>
    </div>
  )
}
