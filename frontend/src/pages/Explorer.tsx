import { useEffect, useMemo, useRef, useState } from 'react'
import ForceGraph2D from 'react-force-graph-2d'
import { getAlerts, getEgo, type Alert, type Ego } from '../api'
import { brl, fmtDateTime, patternTitle, shortId } from '../lib/format'

const NODE_COLORS = {
  center: '#ffd166',
  alert: '#e5484d',
  sameParty: '#f4a261',
  individual: '#4cc9c0',
  merchant: '#7c8db5',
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
      amt: `${brl(e.total_minor)}${e.n_movements > 1 ? ` ×${e.n_movements}` : ''}`,
      label: `${e.n_movements} movements — ${brl(e.total_minor)}\n${fmtDateTime(e.first_at)} → ${fmtDateTime(e.last_at)}`,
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
        <h1 className="text-xl font-bold text-slate-100">Network explorer</h1>
        <p className="text-xs text-slate-500 mt-1">
          Ego-network around an account — click a node to re-center.
        </p>
      </header>

      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-slate-500">Alert hub</span>
          <select
            className="bg-panel border border-edge rounded-lg px-3 py-2 text-sm text-slate-200 min-w-72"
            value=""
            onChange={(e) => e.target.value && setCenter(e.target.value)}
          >
            <option value="">jump to hub…</option>
            {alerts.map((a) => (
              <option key={a.alert_id} value={a.primary_account_id ?? ''}>
                {patternTitle(a.pattern)} · {shortId(a.primary_account_id ?? '', 14)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-slate-500">or account</span>
          <input
            className="bg-panel border border-edge rounded-lg px-3 py-2 text-sm font-mono text-slate-200 w-64"
            placeholder="a_…"
            value={manual}
            onChange={(e) => setManual(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && manual.trim() && setCenter(manual.trim())}
          />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-slate-500">Depth</span>
          <select
            className="bg-panel border border-edge rounded-lg px-3 py-2 text-sm text-slate-200"
            value={depth}
            onChange={(e) => setDepth(Number(e.target.value))}
          >
            {[1, 2, 3].map((d) => <option key={d} value={d}>{d}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-slate-500">Direction</span>
          <select
            className="bg-panel border border-edge rounded-lg px-3 py-2 text-sm text-slate-200"
            value={direction}
            onChange={(e) => setDirection(e.target.value as typeof direction)}
          >
            {['both', 'out', 'in'].map((d) => <option key={d} value={d}>{d}</option>)}
          </select>
        </label>
        {ego && (
          <div className="ml-auto flex gap-2">
            {[
              ['nodes', ego.nodes.length],
              ['edges', ego.edges.length],
            ].map(([k, v]) => (
              <div key={k} className="bg-panel border border-edge rounded-lg px-3 py-2 text-right">
                <div className="text-[10px] uppercase tracking-wider text-slate-500">{k}</div>
                <div className="text-sm font-semibold text-slate-100">{v}</div>
              </div>
            ))}
          </div>
        )}
      </div>

      {error && <div className="text-danger text-sm">{error}</div>}

      {!center && (
        <div className="bg-panel border border-edge rounded-xl p-8 text-slate-500 text-sm">
          Pick an alert hub or paste an account ID to explore its network.
        </div>
      )}

      {center && ego && (
        <>
          <div ref={graphRef} className="bg-panel border border-edge rounded-xl overflow-hidden">
            <ForceGraph2D
              width={graphSize.w}
              height={graphSize.h}
              graphData={graphData}
              backgroundColor="#0e141c"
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
                  ctx.strokeStyle = '#ffd166'
                  ctx.lineWidth = 1.5
                  ctx.stroke()
                }
                const fs = Math.max(3, 8 / scale)
                ctx.font = `${fs}px Sans-Serif`
                ctx.textAlign = 'center'
                ctx.fillStyle = '#cbd5e1'
                ctx.fillText(shortId(node.id, 10), node.x, node.y + r + fs + 1)
                ctx.fillStyle = '#8ea3b8'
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
                ctx.fillStyle = '#8ea3b8'
                ctx.textAlign = 'center'
                ctx.fillText(link.amt, (s.x + t.x) / 2, (s.y + t.y) / 2)
              }}
              linkCanvasObjectMode={() => 'after'}
              linkDirectionalArrowLength={5}
              linkDirectionalArrowRelPos={1}
              linkColor={() => '#2a3a4f'}
            />
            <div className="px-4 py-2 text-[11px] text-slate-500 border-t border-edge">
              gold = center · red = in an alert · orange = same party · teal = individual ·
              slate = merchant · size ~ volume · width ~ amount · click to re-center
            </div>
          </div>

          <div className="bg-panel border border-edge rounded-xl overflow-hidden">
            <div className="px-4 py-2.5 text-[11px] uppercase tracking-wider text-slate-500 border-b border-edge">
              heaviest corridors
            </div>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-[10px] uppercase tracking-wider text-slate-500 border-b border-edge">
                  <th className="px-4 py-2 font-medium">from</th>
                  <th className="px-4 py-2 font-medium">to</th>
                  <th className="px-4 py-2 font-medium text-right">movements</th>
                  <th className="px-4 py-2 font-medium text-right">total</th>
                  <th className="px-4 py-2 font-medium">window</th>
                </tr>
              </thead>
              <tbody className="font-mono text-xs">
                {ego.edges.slice(0, 15).map((e, i) => (
                  <tr key={i} className="border-b border-edge/50 last:border-0 text-slate-300">
                    <td className="px-4 py-2 text-teal">{shortId(e.src, 14)}</td>
                    <td className="px-4 py-2 text-teal">{shortId(e.dst, 14)}</td>
                    <td className="px-4 py-2 text-right">{e.n_movements}</td>
                    <td className="px-4 py-2 text-right text-slate-100">{brl(e.total_minor)}</td>
                    <td className="px-4 py-2 text-slate-500">{fmtDateTime(e.first_at)} → {fmtDateTime(e.last_at)}</td>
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
