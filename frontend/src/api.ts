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

// --- investigations ---

export type InvStatus = 'queued' | 'running' | 'completed' | 'failed'
export type HypStatus = 'proposed' | 'supported' | 'refuted' | 'inconclusive'
export type Channel = 'slack' | 'teams' | 'gmail' | 'resend' | 'simulated'

export interface Investigation {
  investigation_id: string
  title: string
  subject: string | null
  status: InvStatus
  trigger_source: 'manual' | 'slack' | 'teams' | 'api' | 'simulated'
  requester: Record<string, unknown> | null
  alert_id: string | null
  schedule_id: string | null
  verdict: Verdict | null
  summary: string | null
  error: string | null
  created_at: string
  updated_at: string
  accounts?: string[]
}

export interface Hypothesis {
  hypothesis_id: string
  seq: number
  statement: string
  status: HypStatus
  evidence: string | null
  created_at: string
  updated_at: string
}

export interface InvStep {
  step_id: string
  seq: number
  kind: 'tool_call' | 'tool_result' | 'hypothesis' | 'verdict' | 'note' | 'error' | string
  name: string | null
  payload: string | null
  created_at: string
}

export interface Report {
  report_id: string
  investigation_id: string
  kind: 'summary' | 'sar'
  body_md: string
  created_at: string
}

export interface Delivery {
  delivery_id: string
  report_id: string | null
  investigation_id: string | null
  channel: Channel
  target: string | null
  status: 'sent' | 'simulated' | 'failed'
  detail: string | null
  created_at: string
}

export interface InvestigationDetail {
  investigation: Investigation
  accounts: string[]
  hypotheses: Hypothesis[]
  steps: InvStep[]
  reports: Report[]
  deliveries: Delivery[]
}

export interface SettingView {
  set: boolean
  secret: boolean
  value: string
  /** managed by environment variables — not editable via the API/UI */
  env?: boolean
}

export interface SlackInstallation {
  team_id: string
  team_name: string | null
  bot_user_id: string | null
  default_channel: string | null
  installer_user_id: string | null
  created_at: string
  updated_at: string
}

export interface IntegrationSettings {
  settings: Record<string, SettingView>
  slack_installations?: SlackInstallation[]
  runtime: {
    socket_mode_running: boolean
    socket_mode_error?: string | null
    scheduler_running?: boolean
  }
  urls?: { base: string; slack_hook: string; slack_manifest: string }
}

export interface Schedule {
  schedule_id: string
  subject: string | null
  source: string
  account_ids: string[]
  alert_id: string | null
  interval_seconds: number
  channel: Channel
  target: string | null
  requester: Record<string, unknown> | null
  enabled: boolean
  next_run_at: string | null
  last_run_at: string | null
  last_investigation_id: string | null
  created_at: string
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(path)
  if (res.status === 401) {
    window.location.assign('/login')
    throw new Error('auth_required')
  }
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

async function post<T>(path: string, body: unknown, method = 'POST'): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (res.status === 401) {
    window.location.assign('/login')
    throw new Error('auth_required')
  }
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`)
  return res.json()
}

// --- datasets ---

export interface Dataset {
  name: string
  path: string
  source: string | null
  kind: 'builtin' | 'csv' | 'sql'
  refreshable: boolean
  dsn_masked: string | null
  n_parties: number
  n_accounts: number
  n_movements: number
  n_alerts: number
  active: number
  created_at: string
  exists: boolean
}

export interface ImportResult {
  name: string
  active: boolean
  schedules_disabled: number
  n_parties: number
  n_accounts: number
  n_movements: number
  n_alerts: number
}

export const getDatasets = () => get<{ datasets: Dataset[] }>('/api/datasets')

export async function importDataset(
  name: string,
  movements: File,
): Promise<ImportResult> {
  const fd = new FormData()
  fd.append('name', name)
  fd.append('movements', movements)
  const res = await fetch('/api/datasets/import', { method: 'POST', body: fd })
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    const errs = body?.detail?.errors
    throw new Error(Array.isArray(errs) ? errs.join('\n') : `${res.status} ${await res.text()}`)
  }
  return res.json()
}

export const importSqlDataset = (name: string, dsn: string, query: string) =>
  post<ImportResult>('/api/datasets/import-sql', { name, dsn, query })

export const testConnection = (dsn: string) =>
  post<{ ok: boolean }>('/api/datasets/test-connection', { dsn })

export const refreshDataset = (name: string) =>
  post<ImportResult & { refreshed: boolean }>(
    `/api/datasets/${encodeURIComponent(name)}/refresh`, {})

export const activateDataset = (name: string) =>
  post<{ name: string; active: boolean; schedules_disabled: number }>(
    `/api/datasets/${encodeURIComponent(name)}/activate`, {})

export const deleteDataset = (name: string) =>
  post<{ deleted: string }>(`/api/datasets/${encodeURIComponent(name)}`, {}, 'DELETE')

// --- investigations ---

export const getInvestigations = (status?: string) =>
  get<Investigation[]>(`/api/investigations${status ? `?status=${status}` : ''}`)

export const getInvestigation = (id: string) =>
  get<InvestigationDetail>(`/api/investigations/${id}`)

export const createInvestigation = (body: {
  subject?: string
  account_ids?: string[]
  alert_id?: string
  title?: string
}) => post<{ investigation_id: string }>('/api/investigations', body)

export const rerunInvestigation = (id: string) =>
  post<{ ok: boolean }>(`/api/investigations/${id}/run`, {})

export const deliverReport = (reportId: string, channel: Channel, target?: string) =>
  post<{ status: string } & Record<string, unknown>>(`/api/reports/${reportId}/deliver`, {
    channel,
    target: target ?? null,
  })

export const getDeliveries = (limit = 50) => get<Delivery[]>(`/api/deliveries?limit=${limit}`)

// --- schedules (recurring investigations) ---

export const getSchedules = () => get<Schedule[]>('/api/schedules')

export const cancelSchedule = (id: string) =>
  post<{ ok: boolean }>(`/api/schedules/${id}/cancel`, {})

export const runScheduleNow = (id: string) =>
  post<{ ok: boolean; launched: number }>(`/api/schedules/${id}/run`, {})

// --- integrations ---

export const getIntegrationSettings = () =>
  get<IntegrationSettings>('/api/settings/integrations')

export const updateIntegrationSettings = (updates: Record<string, string>) =>
  post<{ updated: string[]; settings: IntegrationSettings['settings'] }>(
    '/api/settings/integrations',
    updates,
    'PUT',
  )

export const testIntegration = (
  channel: Channel,
  opts: { team_id?: string; target?: string } = {},
) =>
  post<{ status: string; error?: string } & Record<string, unknown>>('/api/settings/test', {
    channel,
    team_id: opts.team_id ?? null,
    target: opts.target ?? null,
  })

// "Add to Slack" — plain link to the OAuth start (full-page redirect is intended)
export const SLACK_INSTALL_URL = '/api/oauth/slack/start'

export const slackInstallUrl = (next?: string) =>
  next ? `${SLACK_INSTALL_URL}?next=${encodeURIComponent(next)}` : SLACK_INSTALL_URL

// uninstall one workspace install
export const disconnectSlack = (teamId: string) =>
  post<{ ok: boolean }>('/api/settings/slack/disconnect', { team_id: teamId })

// clear the manual credentials under "advanced" (no team_id = legacy path)
export const disconnectIntegration = (channel: 'slack') =>
  post<{ ok: boolean }>(`/api/settings/${channel}/disconnect`, {})

export const simulateMention = (text: string, channel = 'slack', user?: string) =>
  post<{ reply: string; investigation_id: string }>('/api/simulate/mention', {
    text,
    channel,
    user: user ?? null,
  })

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

// --- auth + onboarding ---

export interface AuthProviderInfo {
  id: 'google' | 'github' | string
  label: string
}

export interface MeResponse {
  auth_enabled: boolean
  providers: AuthProviderInfo[]
  dev_login: boolean
  authenticated: boolean
  onboarded: boolean
  dataset: string | null
  slack: { configured: boolean; team: string | null }
  user: {
    name: string | null
    email: string | null
    avatar_url: string | null
    provider: string
  } | null
}

export const getMe = () => get<MeResponse>('/api/auth/me')

export const devLogin = () => post<{ ok: boolean }>('/api/auth/dev', {})

export const logout = () => post<{ ok: boolean }>('/api/auth/logout', {})

export const deleteAccount = () => post<{ ok: boolean }>('/api/auth/account', {}, 'DELETE')

export const authStartUrl = (provider: string) => `/api/auth/${provider}/start`

export type OnboardingBody =
  | { mode: 'sandbox' }
  | { mode: 'sql'; name: string; dsn: string; query: string }

export const completeOnboarding = (body: OnboardingBody) =>
  post<{ ok: boolean; dataset: string } & Partial<ImportResult>>('/api/onboarding', body)
