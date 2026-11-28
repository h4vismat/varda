import { useEffect, useState } from 'react'
import { getEval, type EvalReport } from '../api'
import { patternTitle } from '../lib/format'

const pct = (v: number) => `${(v * 100).toFixed(1)}%`

function Stat({ label, value, cls = 'text-ink' }: { label: string; value: string; cls?: string }) {
  return (
    <div className="bg-white border border-edge rounded-xl px-4 py-3">
      <div className="text-[11px] uppercase tracking-wider text-muted">{label}</div>
      <div className={`text-2xl font-semibold mt-0.5 ${cls}`}>{value}</div>
    </div>
  )
}

export default function Evaluation() {
  const [report, setReport] = useState<EvalReport | null>(null)
  const [missing, setMissing] = useState(false)

  useEffect(() => {
    getEval()
      .then(setReport)
      .catch(() => setMissing(true))
  }, [])

  if (missing) {
    return (
      <div className="max-w-6xl mx-auto px-8 py-16 text-center">
        <h1 className="font-serif text-2xl font-light text-ink mb-2">Avaliação</h1>
        <p className="text-sm text-muted">
          Sem relatório de avaliação — rode <code className="font-mono text-blue">python -m app.evaluate</code> após ingest+detect.
        </p>
      </div>
    )
  }
  if (!report) return <div className="p-8 text-muted">Carregando…</div>

  const s = report.summary
  const detected = report.per_case.filter((c) => c.detected && c.scenario_class === 'planted_alert').length
  const controls = report.per_case.filter((c) => c.scenario_class === 'benign_control')

  return (
    <div className="max-w-6xl mx-auto px-8 py-7 space-y-6">
      <header>
        <h1 className="font-serif text-2xl font-light text-ink">Avaliação dos detectores</h1>
        <p className="text-sm text-muted mt-1">
          Alertas vs. gabarito plantado · Jaccard ≥ 0,5 conta como correspondência
        </p>
      </header>

      <section className="grid grid-cols-4 gap-3">
        <Stat label="Casos detectados" value={`${s.planted_cases_detected}/${s.planted_cases_total}`} cls="text-blue" />
        <Stat label="Alertas correspondidos" value={`${s.alerts_matched}/${s.alerts_total}`} />
        <Stat label="Alertas sem rótulo" value={String(s.alerts_unlabeled)} cls="text-ink" />
        <Stat label="Controles sinalizados" value={`${s.control_cases_flagged}/${s.control_cases_total}`} cls="text-blue" />
      </section>

      <section className="bg-white border border-edge rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-edge text-sm font-semibold text-ink">
          Desempenho por padrão
        </div>
        <table className="w-full text-sm">
          <thead>
            <tr className="text-[10px] uppercase tracking-wider text-muted border-b border-edge">
              <th className="text-left px-4 py-2.5 font-medium">Padrão</th>
              <th className="text-right px-4 py-2.5 font-medium">Precisão</th>
              <th className="text-right px-4 py-2.5 font-medium">Revocação</th>
              <th className="text-right px-4 py-2.5 font-medium">TP</th>
              <th className="text-right px-4 py-2.5 font-medium">FP</th>
              <th className="text-right px-4 py-2.5 font-medium">FN</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(report.per_pattern).map(([p, m]) => (
              <tr key={p} className="border-b border-edge/50">
                <td className="px-4 py-2.5 text-ink">{patternTitle(p)}</td>
                <td className={`px-4 py-2.5 text-right font-mono ${m.precision === 1 ? 'text-blue' : m.precision >= 0.8 ? 'text-ink' : 'text-red'}`}>
                  {pct(m.precision)}
                </td>
                <td className={`px-4 py-2.5 text-right font-mono ${m.recall === 1 ? 'text-blue' : 'text-ink'}`}>
                  {pct(m.recall)}
                </td>
                <td className="px-4 py-2.5 text-right font-mono text-muted">{m.tp}</td>
                <td className="px-4 py-2.5 text-right font-mono text-muted">{m.fp}</td>
                <td className="px-4 py-2.5 text-right font-mono text-muted">{m.fn}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="grid grid-cols-2 gap-3">
        <div className="bg-white border border-edge rounded-xl p-4">
          <h3 className="text-sm font-semibold text-ink mb-3">
            Casos plantados <span className="text-muted font-normal">({detected}/{s.planted_cases_total} detectados)</span>
          </h3>
          <div className="space-y-1 max-h-64 overflow-y-auto">
            {report.per_case
              .filter((c) => c.scenario_class === 'planted_alert')
              .map((c) => (
                <div key={c.case_id} className="flex items-center justify-between text-xs font-mono py-1 border-b border-edge/40">
                  <span className="text-blue">{c.case_id.slice(0, 16)}</span>
                  <span className="text-muted">{c.pattern}</span>
                  <span className={c.detected ? 'text-blue' : 'text-red'}>
                    {c.detected ? `✓ ${c.covered}/${c.movements}` : '✗ não detectado'}
                  </span>
                </div>
              ))}
          </div>
        </div>

        <div className="bg-white border border-edge rounded-xl p-4">
          <h3 className="text-sm font-semibold text-ink mb-3">
            Controles benignos <span className="text-muted font-normal">(FPs intencionais — material de triagem)</span>
          </h3>
          <div className="space-y-1 max-h-64 overflow-y-auto">
            {controls.map((c) => (
              <div key={c.case_id} className="flex items-center justify-between text-xs font-mono py-1 border-b border-edge/40">
                <span className="text-blue">{c.case_id.slice(0, 16)}</span>
                <span className="text-muted">{c.pattern}</span>
                <span className="text-ink">{c.covered}/{c.movements} cobertas</span>
              </div>
            ))}
          </div>
        </div>
      </section>
    </div>
  )
}
