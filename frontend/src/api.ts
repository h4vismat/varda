export interface Stats {
  parties: number
  accounts: number
  movements: number
  alerts: number
  volume_minor: number
  first_settled_at: string
  last_settled_at: string
  patterns: PatternStat[]
  severity: Record<string, number>
}

export interface PatternStat {
  pattern: string
  description: string
  typology: string | null
  alerts: number
  n_high: number
  total_minor: number
}

export type Verdict = 'escalate' | 'dismiss' | 'inconclusive'

export interface Alert {
  alert_id: string
  pattern: string
  severity: 'high' | 'medium' | 'low'
  typology: string | null
  primary_account_id: string | null
  window_start: string | null
  window_end: string | null
  score: number | null
  n_movements: number
  n_accounts: number
  total_amount_minor: number
  summary: string | null
  latest_verdict: Verdict | null
  assessed_at: string | null
}

export interface Movement {
  movement_id: string
  source_account_id: string
  destination_account_id: string
  amount_minor: number
  currency: string
  settled_at: string
}

export interface InvolvedAccount {
  account_id: string
  account_type: string
  party_id: string
  tax_number_type: string
  tax_number: string
}

export interface Assessment {
  assessment_id: string
  alert_id: string
  verdict: Verdict
  typology: string | null
  rationale: string | null
  report_md: string | null
  model: string | null
  created_at: string
}

export interface Note {
  note_id: string
  alert_id: string
  author: string | null
  body: string
  created_at: string
}

export interface AlertDetail {
  alert: Alert
  movements: Movement[]
  accounts: InvolvedAccount[]
  assessments: Assessment[]
  notes: Note[]
}

export interface AccountDetail {
  account_id: string
  party_id: string
  account_type: string
  tax_number_type: string
  tax_number: string
  sent_count: number
  sent_total_minor: number
  received_count: number
  received_total_minor: number
  top_counterparties: { counterparty: string; n: number; total_minor: number }[]
  recent_movements: Movement[]
}

export interface EvalReport {
  summary: {
    alerts_total: number
    alerts_matched: number
    alerts_unlabeled: number
    planted_cases_detected: number
    planted_cases_total: number
    control_cases_flagged: number
    control_cases_total: number
  }
  per_pattern: Record<
    string,
    { precision: number; recall: number; tp: number; fp: number; fn: number }
  >
  per_case: {
    case_id: string
    pattern: string
    scenario_class: string
    movements: number
    covered: number
    recall: number
    detected: boolean
  }[]
}

export interface EgoNode {
  account_id: string
  account_type: string
  party_id: string
  depth: number
  in_minor: number
  out_minor: number
  in_alert: boolean
}

export interface EgoEdge {
  src: string
  dst: string
  n_movements: number
  total_minor: number
  first_at: string
  last_at: string
}

export interface Ego {
  center: string
  nodes: EgoNode[]
  edges: EgoEdge[]
}

export type ChatEvent =
  | { type: 'tool_call'; name: string; args: Record<string, unknown> }
  | { type: 'tool_result'; name: string; args: Record<string, unknown>; result: string }
  | { type: 'text'; text: string }
  | { type: 'error'; text: string }
  | { type: 'done' }

async function get<T>(path: string): Promise<T> {
  const res = await fetch(path)
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`)
  return res.json()
}

export const getStats = () => get<Stats>('/api/stats')

export const getAlerts = (params: {
  pattern?: string
  severity?: string
  account?: string
  verdict?: string
}) => {
  const q = new URLSearchParams()
  if (params.pattern) q.set('pattern', params.pattern)
  if (params.severity) q.set('severity', params.severity)
  if (params.account) q.set('account', params.account)
  if (params.verdict) q.set('verdict', params.verdict)
  return get<Alert[]>(`/api/alerts?${q}`)
}

export const getAlert = (id: string) => get<AlertDetail>(`/api/alerts/${id}`)

export const addNote = (alertId: string, body: string, author?: string) =>
  fetch(`/api/alerts/${alertId}/notes`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ body, author: author || null }),
  }).then((r) => {
    if (!r.ok) throw new Error(`${r.status}`)
    return r.json() as Promise<{ note_id: string }>
  })

export const getAccount = (id: string) => get<AccountDetail>(`/api/accounts/${id}`)

export const addAssessment = (alertId: string, verdict: Verdict, rationale?: string) =>
  fetch(`/api/alerts/${alertId}/assessments`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ verdict, rationale: rationale || null }),
  }).then((r) => {
    if (!r.ok) throw new Error(`${r.status}`)
    return r.json() as Promise<{ assessment_id: string }>
  })

export const getEval = () => get<EvalReport>('/api/eval')

export const getEgo = (account: string, depth = 2, direction = 'both') =>
  get<Ego>(`/api/ego?account=${encodeURIComponent(account)}&depth=${depth}&direction=${direction}`)

export async function* chat(
  messages: { role: string; content: string }[],
  opts: { alertId?: string; sar?: boolean } = {},
): AsyncGenerator<ChatEvent> {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ messages, alert_id: opts.alertId ?? null, sar: opts.sar ?? false }),
  })
  if (!res.ok || !res.body) {
    yield { type: 'error', text: `${res.status} ${await res.text()}` }
    return
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split('\n\n')
    buffer = parts.pop() ?? ''
    for (const part of parts) {
      const line = part.trim()
      if (!line.startsWith('data:')) continue
      const payload = line.slice(5).trim()
      if (payload) yield JSON.parse(payload) as ChatEvent
    }
  }
}
