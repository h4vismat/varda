export const brl = (minor: number) =>
  `R$ ${(minor / 100).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

export const shortId = (id: string, n = 10) => (id.length > n ? `${id.slice(0, n)}…` : id)

export const fmtDate = (iso: string) => iso.slice(0, 10)

export const fmtDateTime = (iso: string) => iso.slice(0, 19).replace('T', ' ')

export const severityColor = (sev: string) =>
  sev === 'high' ? 'text-danger' : sev === 'medium' ? 'text-warn' : 'text-ok'

export const severityDot = (sev: string) =>
  sev === 'high' ? 'bg-danger' : sev === 'medium' ? 'bg-warn' : 'bg-ok'

export const patternTitle = (p: string) => p.replace(/_/g, ' ')

export const verdictLabel = (v: string) =>
  ({ escalate: 'escalar', dismiss: 'descartar', inconclusive: 'inconclusivo' })[v] ?? v

export const severityLabel = (s: string) =>
  ({ high: 'alta', medium: 'média', low: 'baixa' })[s] ?? s
