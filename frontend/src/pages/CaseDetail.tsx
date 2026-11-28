import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import ForceGraph2D from 'react-force-graph-2d'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Scatter, ScatterChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { addNote, chat, getAlert, type AlertDetail } from '../api'
import { brl, fmtDateTime, patternTitle, shortId } from '../lib/format'

const TABS = ['Network', 'Evidence', 'Parties', 'Timeline', 'Assessments', 'Notes'] as const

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
      {sev}
    </span>
  )
}

export default function CaseDetail() {
  const { id } = useParams<{ id: string }>()
  const [detail, setDetail] = useState<AlertDetail | null>(null)
  const [tab, setTab] = useState<(typeof TABS)[number]>('Network')
  const [sar, setSar] = useState('')
  const [sarSteps, setSarSteps] = useState<string[]>([])
  const [sarRunning, setSarRunning] = useState(false)
  const [noteText, setNoteText] = useState('')
  const [noteAuthor, setNoteAuthor] = useState('')
  const [noteSaving, setNoteSaving] = useState(false)
  const graphRef = useRef<HTMLDivElement>(null)
  const [graphSize, setGraphSize] = useState({ w: 700, h: 420 })

  const load = () => id && getAlert(id).then(setDetail)
  useEffect(() => {
    setSar('')
    setSarSteps([])
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])

  useEffect(() => {
    const el = graphRef.current
    if (!el) return
    const ro = new ResizeObserver(() => setGraphSize({ w: el.clientWidth, h: 420 }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const graphData = useMemo(() => {
    if (!detail) return { nodes: [], links: [] }
    const degree: Record<string, number> = {}
    for (const m of detail.movements) {
      degree[m.source_account_id] = (degree[m.source_account_id] ?? 0) + 1
      degree[m.destination_account_id] = (degree[m.destination_account_id] ?? 0) + 1
    }
    const hub = Object.entries(degree).sort((a, b) => b[1] - a[1])[0]?.[0]
    const nodes = Object.keys(degree).map((a) => ({
      id: a,
      hub: a === hub || a === detail.alert.primary_account_id,
    }))
    const links = detail.movements.map((m) => ({
      source: m.source_account_id,
      target: m.destination_account_id,
      label: brl(m.amount_minor),
    }))
    return { nodes, links }
  }, [detail])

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
      setTab('Notes')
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
      [{ role: 'user', content: `Generate a SAR report for alert ${id}.` }],
      { alertId: id, sar: true },
    )) {
      if (ev.type === 'tool_call') setSarSteps((s) => [...s, `◈ ${ev.name}`])
      else if (ev.type === 'text') setSar((s) => s + ev.text)
      else if (ev.type === 'error') setSarSteps((s) => [...s, `⚠ ${ev.text}`])
    }
    setSarRunning(false)
    load() // assessment was persisted — refresh
  }

  if (!detail) return <div className="p-8 text-slate-500">Loading…</div>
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
        <Link to="/alerts" className="hover:text-accent">← Alerts</Link>
      </div>

      <header className="flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-xl font-bold text-slate-100">{patternTitle(alert.pattern)}</h1>
            <SeverityBadge sev={alert.severity} />
            {alert.latest_verdict && (
              <span className="text-xs text-slate-400">
                {VERDICT_ICON[alert.latest_verdict]} assessed {fmtDateTime(alert.assessed_at ?? '')}
              </span>
            )}
          </div>
          <div className="font-mono text-xs text-teal mt-1">{alert.alert_id}</div>
          {alert.typology && (
            <div className="text-[11px] font-mono uppercase tracking-wider text-slate-500 mt-1">
              {alert.typology}
            </div>
          )}
        </div>
        <div className="grid grid-cols-4 gap-2 text-right shrink-0">
          {[
            ['Score', alert.score?.toFixed(2) ?? '—'],
            ['Evidence', String(alert.n_movements)],
            ['Volume', brl(alert.total_amount_minor)],
            ['Accounts', String(alert.n_accounts)],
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
        window {fmtDateTime(alert.window_start ?? '')} → {fmtDateTime(alert.window_end ?? '')}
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
            {t === 'Assessments' && detail.assessments.length > 0 && (
              <span className="ml-1.5 text-[10px] text-slate-400">({detail.assessments.length})</span>
            )}
            {t === 'Notes' && detail.notes.length > 0 && (
              <span className="ml-1.5 text-[10px] text-slate-400">({detail.notes.length})</span>
            )}
          </button>
        ))}
      </div>

      {tab === 'Network' && (
        <div ref={graphRef} className="bg-panel border border-edge rounded-xl overflow-hidden">
          <ForceGraph2D
            width={graphSize.w}
            height={graphSize.h}
            graphData={graphData}
            backgroundColor="#0e141c"
            nodeColor={(n: any) => (n.hub ? '#e5484d' : '#4cc9c0')}
            nodeVal={(n: any) => (n.hub ? 8 : 3)}
            nodeLabel={(n: any) => n.id}
            linkLabel={(l: any) => l.label}
            linkDirectionalArrowLength={5}
            linkDirectionalArrowRelPos={1}
            linkColor={() => '#2a3a4f'}
            linkWidth={1.2}
          />
          <div className="px-4 py-2 text-[11px] text-slate-500 border-t border-edge">
            Red node = suspected hub · hover for ids/amounts
          </div>
        </div>
      )}

      {tab === 'Evidence' && (
        <div className="bg-panel border border-edge rounded-xl overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-[10px] uppercase tracking-wider text-slate-500 border-b border-edge">
                <th className="text-left px-4 py-2.5 font-medium">Movement</th>
                <th className="text-left px-4 py-2.5 font-medium">Source</th>
                <th className="text-left px-4 py-2.5 font-medium">Destination</th>
                <th className="text-right px-4 py-2.5 font-medium">Amount</th>
                <th className="text-left px-4 py-2.5 font-medium">Settled</th>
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

      {tab === 'Parties' && (
        <div className="bg-panel border border-edge rounded-xl overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-[10px] uppercase tracking-wider text-slate-500 border-b border-edge">
                <th className="text-left px-4 py-2.5 font-medium">Account</th>
                <th className="text-left px-4 py-2.5 font-medium">Type</th>
                <th className="text-left px-4 py-2.5 font-medium">Party</th>
                <th className="text-left px-4 py-2.5 font-medium">Tax ID</th>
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

      {tab === 'Timeline' && (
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

      {tab === 'Assessments' && (
        <div className="space-y-3">
          {detail.assessments.length === 0 && (
            <div className="text-sm text-slate-500 bg-panel border border-edge rounded-xl p-6 text-center">
              No assessments yet — ask the investigator in the sidebar or generate a SAR report.
            </div>
          )}
          {detail.assessments.map((a) => (
            <div key={a.assessment_id} className="bg-panel border border-edge rounded-xl p-4">
              <div className="flex items-center gap-2">
                <span>{VERDICT_ICON[a.verdict]}</span>
                <span className="font-semibold text-slate-100 capitalize">{a.verdict}</span>
                {a.typology && <span className="text-[11px] font-mono text-teal">{a.typology}</span>}
                <span className="ml-auto text-[11px] text-slate-500 font-mono">{fmtDateTime(a.created_at)}</span>
              </div>
              {a.rationale && <p className="text-sm text-slate-300 mt-2">{a.rationale}</p>}
              {a.report_md && (
                <details className="mt-2">
                  <summary className="text-xs text-accent cursor-pointer">SAR report</summary>
                  <div className="prose-sm prose-invert max-w-none mt-2 text-sm text-slate-300">
                    <Markdown remarkPlugins={[remarkGfm]}>{a.report_md}</Markdown>
                  </div>
                </details>
              )}
            </div>
          ))}
        </div>
      )}

      {tab === 'Notes' && (
        <div className="space-y-3">
          {detail.notes.length === 0 && (
            <div className="text-sm text-slate-500 bg-panel border border-edge rounded-xl p-6 text-center">
              No notes yet — add the first one below.
            </div>
          )}
          {detail.notes.map((n) => (
            <div key={n.note_id} className="bg-panel border border-edge rounded-xl px-4 py-3">
              <p className="text-sm text-slate-200 whitespace-pre-wrap">{n.body}</p>
              <div className="text-[11px] text-slate-500 font-mono mt-2">
                {n.author || 'analyst'} · {fmtDateTime(n.created_at)}
              </div>
            </div>
          ))}
          <div className="bg-panel border border-edge rounded-xl p-4 space-y-2">
            <textarea
              value={noteText}
              onChange={(e) => setNoteText(e.target.value)}
              rows={3}
              placeholder="Add an analyst note…"
              className="w-full bg-panel-2 border border-edge rounded-lg px-3 py-2 text-sm text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-accent/60 resize-y"
            />
            <div className="flex gap-2">
              <input
                value={noteAuthor}
                onChange={(e) => setNoteAuthor(e.target.value)}
                placeholder="author (optional)"
                className="flex-1 bg-panel-2 border border-edge rounded-lg px-3 py-1.5 text-sm text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-accent/60"
              />
              <button
                onClick={submitNote}
                disabled={noteSaving || !noteText.trim()}
                className="bg-accent text-ink font-semibold text-sm rounded-lg px-4 py-1.5 disabled:opacity-40 hover:bg-amber-300 transition-colors"
              >
                {noteSaving ? 'Saving…' : 'Add note'}
              </button>
            </div>
          </div>
        </div>
      )}

      <section className="bg-panel border border-edge rounded-xl p-4">
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-sm font-semibold text-slate-200">SAR report</h3>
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
              {sarRunning ? 'Investigating…' : 'Generate SAR report'}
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
            Generates a SAR-style narrative (typology, parties, timeline, amounts, action) and
            persists it as an assessment on this alert.
          </p>
        )}
      </section>
    </div>
  )
}
