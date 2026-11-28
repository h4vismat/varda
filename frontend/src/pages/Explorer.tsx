import { useEffect, useMemo, useRef, useState } from 'react'
import ForceGraph2D from 'react-force-graph-2d'
import { getAlerts, getEgo, type Alert, type Ego } from '../api'
import Money from '../components/Money'
import { brl, brlCompact, fmtDateTime, patternTitle, shortId } from '../lib/format'

const NODE_COLORS = {
  center: '#FCBF49',
  alert: '#D62828',
  sameParty: '#2563EB',
  individual: '#0A0A0A',
  merchant: '#6B6B6B',
}

export default function Explorer() {
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [center, setCenter] = useState('')
  const [manual, setManual] = useState('')
  const [depth, setDepth] = useState(2)
  const [direction, setDirection] = useState<'both' | 'out' | 'in'>('both')
  const [ego, setEgo] = useState<Ego | null>(null)
  const [error, setError] = useState('')
  const graphRef = useRef<HTMLDivElement>(null)
  const [graphSize, setGraphSize] = useState({ w: 700, h: 480 })

  useEffect(() => {
    getAlerts({}).then(setAlerts).catch(() => {})
  }, [])

  useEffect(() => {
    const el = graphRef.current
    if (!el) return
    const ro = new ResizeObserver(([e]) =>
      setGraphSize({ w: e.contentRect.width, h: 480 }),
    )
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  useEffect(() => {
    if (!center) return
    setError('')
    getEgo(center, depth, direction)
      .then(setEgo)
      .catch((e) => {
        setEgo(null)
        setError(String(e))
      })
  }, [center, depth, direction])

  const centerParty = ego?.nodes.find((n) => n.account_id === ego.center)?.party_id

  const { graphData, maxTotal, maxVol } = useMemo(() => {
    const nodes = (ego?.nodes ?? []).map((n) => ({
      id: n.account_id,
      party: n.party_id,
      center: n.account_id === ego?.center,
      inAlert: n.in_alert,
      sameParty: !!centerParty && n.party_id === centerParty && n.account_id !== ego?.center,
      merchant: n.account_type === 'merchant',
      vol: n.in_minor + n.out_minor,
      label: `${n.account_id}\n${n.party_id} · ${n.account_type}\nin ${brl(n.in_minor)} · out ${brl(n.out_minor)}`,
    }))
    const links = (ego?.edges ?? []).map((e) => ({
      source: e.src,
      target: e.dst,
      total: e.total_minor,
      amt: `${brlCompact(e.total_minor)}${e.n_movements > 1 ? ` ×${e.n_movements}` : ''}`,
      label: `${e.n_movements} movimentações — ${brl(e.total_minor)}\n${fmtDateTime(e.first_at)} → ${fmtDateTime(e.last_at)}`,
    }))
    return {
      graphData: { nodes, links },
      maxTotal: Math.max(1, ...links.map((l) => l.total)),
      maxVol: Math.max(1, ...nodes.map((n) => n.vol)),
    }
  }, [ego, centerParty])

  const nodeColor = (n: any) =>
    n.center ? NODE_COLORS.center
    : n.inAlert ? NODE_COLORS.alert
    : n.sameParty ? NODE_COLORS.sameParty
    : n.merchant ? NODE_COLORS.merchant
    : NODE_COLORS.individual

  return (
    <div className="max-w-6xl mx-auto px-8 py-7 space-y-5">
      <header>
        <h1 className="font-serif text-2xl font-light text-ink">Explorador de rede</h1>
        <p className="text-xs text-muted mt-1">
          Rede ego ao redor de uma conta — clique num nó para recentralizar.
        </p>
      </header>

      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-muted">Hub do alerta</span>
          <select
            className="bg-white border border-edge rounded-lg px-3 py-2 text-sm text-ink min-w-72"
            value=""
            onChange={(e) => e.target.value && setCenter(e.target.value)}
          >
            <option value="">ir para o hub…</option>
            {alerts.map((a) => (
              <option key={a.alert_id} value={a.primary_account_id ?? ''}>
                {patternTitle(a.pattern)} · {shortId(a.primary_account_id ?? '', 14)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-muted">ou conta</span>
          <input
            className="bg-white border border-edge rounded-lg px-3 py-2 text-sm font-mono text-ink w-64"
            placeholder="a_…"
            value={manual}
            onChange={(e) => setManual(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && manual.trim() && setCenter(manual.trim())}
          />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-muted">Profundidade</span>
          <select
            className="bg-white border border-edge rounded-lg px-3 py-2 text-sm text-ink"
            value={depth}
            onChange={(e) => setDepth(Number(e.target.value))}
          >
            {[1, 2, 3].map((d) => <option key={d} value={d}>{d}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-muted">Direção</span>
          <select
            className="bg-white border border-edge rounded-lg px-3 py-2 text-sm text-ink"
            value={direction}
            onChange={(e) => setDirection(e.target.value as typeof direction)}
          >
            {(['both', 'out', 'in'] as const).map((d) => (
              <option key={d} value={d}>{{ both: 'ambos', out: 'saída', in: 'entrada' }[d]}</option>
            ))}
          </select>
        </label>
        {ego && (
          <div className="ml-auto flex gap-2">
            {[
              ['nós', ego.nodes.length],
              ['arestas', ego.edges.length],
            ].map(([k, v]) => (
              <div key={k} className="bg-white border border-edge rounded-lg px-3 py-2 text-right">
                <div className="text-[10px] uppercase tracking-wider text-muted">{k}</div>
                <div className="text-sm font-semibold text-ink">{v}</div>
              </div>
            ))}
          </div>
        )}
      </div>

      {error && <div className="text-red text-sm">{error}</div>}

      {!center && (
        <div className="bg-white border border-edge rounded-xl p-8 text-muted text-sm flex flex-col items-center gap-3">
          <img src="/logo.png" alt="Varda" className="w-20 h-20 rounded-xl" />
          Escolha o hub de um alerta ou cole um ID de conta para explorar a rede.
        </div>
      )}

      {center && ego && (
        <>
          <div ref={graphRef} className="bg-white border border-edge rounded-xl overflow-hidden">
            <ForceGraph2D
              width={graphSize.w}
              height={graphSize.h}
              graphData={graphData}
              backgroundColor="#FFFFFF"
              nodeVal={(n: any) => 2 + 10 * Math.sqrt(n.vol / maxVol)}
              nodeLabel={(n: any) => n.label}
              nodeCanvasObject={(node: any, ctx, scale) => {
                const r = 3 + 5 * Math.sqrt(node.vol / maxVol)
                ctx.beginPath()
                if (node.merchant) {
                  ctx.moveTo(node.x, node.y - r)
                  ctx.lineTo(node.x + r, node.y)
                  ctx.lineTo(node.x, node.y + r)
                  ctx.lineTo(node.x - r, node.y)
                  ctx.closePath()
                } else {
                  ctx.arc(node.x, node.y, r, 0, 2 * Math.PI)
                }
                ctx.fillStyle = nodeColor(node)
                ctx.fill()
                if (node.center) {
                  ctx.strokeStyle = '#0A0A0A'
                  ctx.lineWidth = 1.5
                  ctx.stroke()
                }
                const fs = Math.max(3, 8 / scale)
                ctx.font = `${fs}px Sans-Serif`
                ctx.textAlign = 'center'
                ctx.fillStyle = '#0A0A0A'
                ctx.fillText(shortId(node.id, 10), node.x, node.y + r + fs + 1)
                ctx.fillStyle = '#6B6B6B'
                ctx.fillText(shortId(node.party, 10), node.x, node.y + r + 2 * fs + 2)
              }}
              onNodeClick={(n: any) => setCenter(n.id)}
              linkLabel={(l: any) => l.label}
              linkWidth={(l: any) => 1 + 5 * (l.total / maxTotal)}
              linkCanvasObject={(link: any, ctx, scale) => {
                const s = link.source, t = link.target
                if (typeof s !== 'object' || typeof t !== 'object') return
                const fs = Math.max(3, 7 / scale)
                ctx.font = `${fs}px Sans-Serif`
                ctx.fillStyle = '#6B6B6B'
                ctx.textAlign = 'center'
                ctx.fillText(link.amt, (s.x + t.x) / 2, (s.y + t.y) / 2)
              }}
              linkCanvasObjectMode={() => 'after'}
              linkDirectionalArrowLength={5}
              linkDirectionalArrowRelPos={1}
              linkColor={() => '#C9CDD4'}
            />
            <div className="px-4 py-2 text-[11px] text-muted border-t border-edge">
              amarelo = centro · vermelho = em alerta · azul = mesma parte · preto = pessoa ·
              cinza = comerciante · tamanho ~ volume · espessura ~ valor · clique para recentralizar
            </div>
          </div>

          <div className="bg-white border border-edge rounded-xl overflow-hidden">
            <div className="px-4 py-2.5 text-[11px] uppercase tracking-wider text-muted border-b border-edge">
              corredores mais pesados
            </div>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-[10px] uppercase tracking-wider text-muted border-b border-edge">
                  <th className="px-4 py-2 font-medium">de</th>
                  <th className="px-4 py-2 font-medium">para</th>
                  <th className="px-4 py-2 font-medium text-right">movimentações</th>
                  <th className="px-4 py-2 font-medium text-right">total</th>
                  <th className="px-4 py-2 font-medium">janela</th>
                </tr>
              </thead>
              <tbody className="font-mono text-xs">
                {ego.edges.slice(0, 15).map((e, i) => (
                  <tr key={i} className="border-b border-edge/50 last:border-0 text-ink">
                    <td className="px-4 py-2 text-blue">{shortId(e.src, 14)}</td>
                    <td className="px-4 py-2 text-blue">{shortId(e.dst, 14)}</td>
                    <td className="px-4 py-2 text-right">{e.n_movements}</td>
                    <td className="px-4 py-2 text-right text-ink"><Money minor={e.total_minor} /></td>
                    <td className="px-4 py-2 text-muted">{fmtDateTime(e.first_at)} → {fmtDateTime(e.last_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}
