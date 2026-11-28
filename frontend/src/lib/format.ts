const _brl = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })

export const brl = (minor: number) => _brl.format(minor / 100)

// Compact for >= R$ 1 mi: "R$ 2,14 mi" / "R$ 1,02 bi"; full value stays in tooltips.
export const brlCompact = (minor: number) => {
  const v = minor / 100
  if (Math.abs(v) >= 1_000_000_000)
    return `R$ ${(v / 1e9).toLocaleString('pt-BR', { maximumFractionDigits: 2 })} bi`
  if (Math.abs(v) >= 1_000_000)
    return `R$ ${(v / 1e6).toLocaleString('pt-BR', { maximumFractionDigits: 2 })} mi`
  return _brl.format(v)
}

export const shortId = (id: string, n = 10) => (id.length > n ? `${id.slice(0, n)}…` : id)

export const fmtDate = (iso: string) => iso.slice(0, 10)

export const fmtDateTime = (iso: string) => iso.slice(0, 19).replace('T', ' ')

export const severityColor = (sev: string) =>
  sev === 'high' ? 'text-red' : sev === 'medium' ? 'text-ink' : 'text-blue'

export const severityDot = (sev: string) =>
  sev === 'high' ? 'bg-red' : sev === 'medium' ? 'bg-yellow' : 'bg-blue'

// Pill badge: light tint bg + solid border. Medium uses black text on yellow.
export const severityPill = (sev: string) =>
  sev === 'high'
    ? 'text-red border-red/40 bg-red-tint'
    : sev === 'medium'
      ? 'text-ink border-yellow bg-yellow-tint'
      : 'text-blue border-blue/40 bg-blue-tint'

export const verdictPill = (v: string) =>
  v === 'escalate'
    ? 'text-red border-red/40 bg-red-tint'
    : v === 'inconclusive'
      ? 'text-ink border-yellow bg-yellow-tint'
      : 'text-ink border-ink/40 bg-white' // dismiss = neutral black outline

export const patternTitle = (p: string) => p.replace(/_/g, ' ')

export const verdictLabel = (v: string) =>
  ({ escalate: 'escalar', dismiss: 'descartar', inconclusive: 'inconclusivo' })[v] ?? v

export const severityLabel = (s: string) =>
  ({ high: 'alta', medium: 'média', low: 'baixa' })[s] ?? s
