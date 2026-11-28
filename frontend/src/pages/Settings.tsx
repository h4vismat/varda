import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  disconnectIntegration,
  getDeliveries,
  getIntegrationSettings,
  simulateMention,
  testIntegration,
  updateIntegrationSettings,
  SLACK_INSTALL_URL,
  type Channel,
  type Delivery,
  type IntegrationSettings,
} from '../api'
import { ErrorState, Skeleton } from '../components/States'
import { channelLabel, deliveryStatusLabel, deliveryStatusPill, fmtDateTime } from '../lib/format'

const input =
  'bg-surface border border-edge rounded-lg px-3 py-1.5 text-sm text-ink focus:outline-none focus:border-blue/60 w-full'

interface FieldDef {
  key: string
  label: string
  secret?: boolean
  placeholder?: string
  hint?: string
}

const SECTIONS: { id: string; title: string; channel?: Channel; desc: string; fields: FieldDef[] }[] = [
  {
    id: 'auth',
    title: 'Acesso (sign-in)',
    desc: 'Login OAuth do console — configure Google e/ou GitHub com callback <BASE_URL>/api/auth/{provider}/callback. Com um provedor configurado, login passa a ser exigido e cada usuário ganha um workspace próprio (datasets, investigações e monitoramentos).',
    fields: [
      { key: 'google_client_id', label: 'Google Client ID' },
      { key: 'google_client_secret', label: 'Google Client secret', secret: true },
      { key: 'github_client_id', label: 'GitHub Client ID' },
      { key: 'github_client_secret', label: 'GitHub Client secret', secret: true },
      {
        key: 'auth_required',
        label: 'Exigir login (1/0)',
        hint: "'1' exige sign-in mesmo sem provedor configurado.",
      },
      {
        key: 'dev_login',
        label: 'Botão "continuar sem login" (1/0)',
        hint: "Bypass de dev — implícito em localhost; '0' desliga.",
      },
    ],
  },
  {
    id: 'slack',
    title: 'Slack',
    channel: 'slack',
    desc: 'Menções a @Varda chegam via Socket Mode (funciona em localhost, sem URL pública) ou pelo endpoint HTTP /api/hooks/slack. Relatórios voltam via chat.postMessage.',
    fields: [
      { key: 'slack_enabled', label: 'Ativado' },
      { key: 'slack_client_id', label: 'Client ID', placeholder: 'do app em api.slack.com' },
      { key: 'slack_client_secret', label: 'Client secret', secret: true },
      { key: 'slack_bot_token', label: 'Bot token (xoxb-…)', secret: true },
      { key: 'slack_app_token', label: 'App token (xapp-…, socket mode)', secret: true },
      { key: 'slack_signing_secret', label: 'Signing secret (endpoint HTTP)', secret: true },
      { key: 'slack_channel', label: 'Canal padrão p/ relatórios', placeholder: '#aml ou C0123…' },
    ],
  },
  {
    id: 'resend',
    title: 'Resend',
    channel: 'resend',
    desc: 'Envio de relatórios por e-mail via API do Resend — só precisa da API key (re_…), sem senha de app. Domínio de teste onboarding@resend.dev funciona de cara.',
    fields: [
      { key: 'resend_api_key', label: 'API key (re_…)', secret: true },
      { key: 'resend_from', label: 'Remetente', placeholder: 'Varda <onboarding@resend.dev>' },
      { key: 'resend_to', label: 'Destinatário padrão', placeholder: 'voce@exemplo.com' },
    ],
  },
  {
    id: 'geral',
    title: 'Comportamento',
    desc: 'Como o agente responde após concluir uma investigação.',
    fields: [
      {
        key: 'auto_deliver',
        label: 'Entregar relatório automaticamente na origem',
        hint: 'Ao terminar uma investigação vinda do Slack, posta o relatório de volta no canal.',
      },
      {
        key: 'base_url',
        label: 'URL pública da API',
        placeholder: 'https://varda-aml.fly.dev',
        hint: 'Usada nos redirects OAuth e nos endpoints de webhook.',
      },
    ],
  },
]

export default function Settings() {
  const [cfg, setCfg] = useState<IntegrationSettings | null>(null)
  const [deliveries, setDeliveries] = useState<Delivery[]>([])
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [touched, setTouched] = useState<Record<string, boolean>>({})
  const [saving, setSaving] = useState('')
  const [msg, setMsg] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  const [simText, setSimText] = useState('')
  const [simChannel, setSimChannel] = useState('slack')
  const [simResult, setSimResult] = useState<{ reply: string; investigation_id: string } | null>(null)
  const [simBusy, setSimBusy] = useState(false)
  const [banner, setBanner] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)
  const [searchParams, setSearchParams] = useSearchParams()

  const load = () =>
    Promise.all([getIntegrationSettings(), getDeliveries()])
      .then(([c, d]) => {
        setCfg(c)
        setDeliveries(d)
      })
      .catch((e) => setError(`Não foi possível carregar as configurações — a API está no ar? (${e})`))

  useEffect(() => {
    load()
    const installed = searchParams.get('installed')
    const installError = searchParams.get('error')
    if (installed === 'slack') {
      setBanner({ kind: 'ok', text: 'Slack conectado — @Varda já responde no workspace.' })
    } else if (installError) {
      setBanner({ kind: 'err', text: `Instalação falhou — ${installError}` })
    }
    if (installed || installError) setSearchParams({}, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const disconnect = async (channel: 'slack') => {
    try {
      await disconnectIntegration(channel)
      setCfg(await getIntegrationSettings())
      setMsg((m) => ({ ...m, [`test_${channel}`]: 'desconectado' }))
    } catch (e) {
      setMsg((m) => ({ ...m, [`test_${channel}`]: `falhou: ${e}` }))
    }
  }

  if (error) return <ErrorState error={error} retry={() => { setError(''); load() }} />
  if (!cfg) return <Skeleton rows={4} />

  const fieldValue = (f: FieldDef) =>
    draft[f.key] ?? (f.secret ? '' : (cfg.settings[f.key]?.value ?? ''))

  const setField = (key: string, v: string) => {
    setDraft((d) => ({ ...d, [key]: v }))
    setTouched((t) => ({ ...t, [key]: true }))
  }

  const save = async (fields: FieldDef[]) => {
    if (saving) return
    setSaving(fields[0].key)
    const updates: Record<string, string> = {}
    for (const f of fields) {
      if (f.secret) {
        if (touched[f.key]) updates[f.key] = draft[f.key] ?? '' // touched+empty clears
      } else {
        updates[f.key] = draft[f.key] ?? cfg.settings[f.key]?.value ?? ''
      }
    }
    try {
      const r = await updateIntegrationSettings(updates)
      setCfg((c) => c && { ...c, settings: r.settings })
      setDraft((d) => {
        const nd = { ...d }
        for (const f of fields) delete nd[f.key]
        return nd
      })
      setTouched({})
      setMsg((m) => ({ ...m, [fields[0].key]: 'salvo ✓' }))
      const c = await getIntegrationSettings()
      setCfg(c)
    } catch (e) {
      setMsg((m) => ({ ...m, [fields[0].key]: `falhou: ${e}` }))
    } finally {
      setSaving('')
    }
  }

  const test = async (channel: Channel) => {
    setMsg((m) => ({ ...m, [`test_${channel}`]: 'enviando…' }))
    try {
      const r = await testIntegration(channel)
      setMsg((m) => ({
        ...m,
        [`test_${channel}`]: r.status === 'failed' ? `falhou: ${r.error}` : `${r.status} ✓`,
      }))
      getDeliveries().then(setDeliveries)
    } catch (e) {
      setMsg((m) => ({ ...m, [`test_${channel}`]: `falhou: ${e}` }))
    }
  }

  const simulate = async () => {
    if (!simText.trim() || simBusy) return
    setSimBusy(true)
    setSimResult(null)
    try {
      setSimResult(await simulateMention(simText.trim(), simChannel))
      getDeliveries().then(setDeliveries)
    } catch (e) {
      setSimResult({ reply: `falhou: ${e}`, investigation_id: '' })
    } finally {
      setSimBusy(false)
    }
  }

  return (
    <div className="max-w-4xl mx-auto px-8 py-7 space-y-5">
      <header>
        <h1 className="font-serif text-2xl font-light text-ink">Configurações</h1>
        <p className="text-sm text-muted mt-1">
          Integrações do agente Varda — menções entram por Slack, relatórios saem por Slack ou Resend.
        </p>
      </header>

      {banner && (
        <div
          className={`text-sm rounded-lg border px-4 py-2.5 ${
            banner.kind === 'ok' ? 'border-ink/20 bg-white text-ink' : 'border-red-300 bg-red-50 text-red-700'
          }`}
        >
          {banner.text}
        </div>
      )}

      {SECTIONS.map((sec) => (
        <section key={sec.id} className="bg-white border border-edge rounded-xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="font-serif text-lg font-light text-ink">{sec.title}</h2>
            <div className="flex items-center gap-3">
              {sec.id === 'slack' && (
                <span className={`text-[10px] font-mono ${cfg.runtime.socket_mode_running ? 'text-ink' : 'text-muted'}`}>
                  ● socket mode {cfg.runtime.socket_mode_running ? 'ativo' : 'inativo'}
                </span>
              )}
              {sec.id === 'slack' &&
                (cfg.settings.slack_team_name?.set ? (
                  <>
                    <span className="text-[11px] text-muted">
                      conectado a <span className="text-ink">{cfg.settings.slack_team_name.value}</span>
                    </span>
                    <button
                      onClick={() => disconnect('slack')}
                      className="text-xs border border-edge rounded-lg px-3 py-1.5 text-muted hover:border-red-300 hover:text-red-600"
                    >
                      Desconectar
                    </button>
                  </>
                ) : (
                  <a href={SLACK_INSTALL_URL}>
                    <img
                      alt="Add to Slack"
                      height="32"
                      width="111"
                      src="https://platform.slack-edge.com/img/add_to_slack.png"
                      srcSet="https://platform.slack-edge.com/img/add_to_slack.png 1x, https://platform.slack-edge.com/img/add_to_slack@2x.png 2x"
                    />
                  </a>
                ))}
              {sec.channel && (
                <button
                  onClick={() => test(sec.channel!)}
                  className="text-xs border border-edge rounded-lg px-3 py-1.5 text-ink hover:border-blue/60"
                >
                  Testar
                </button>
              )}
              <button
                onClick={() => save(sec.fields)}
                disabled={!!saving}
                className="text-xs bg-yellow text-ink font-semibold rounded-lg px-4 py-1.5 hover:brightness-95 disabled:opacity-40"
              >
                {saving === sec.fields[0].key ? 'Salvando…' : 'Salvar'}
              </button>
            </div>
          </div>
          <p className="text-xs text-muted">{sec.desc}</p>
          {sec.id === 'slack' && (
            <p className="text-[11px] font-mono text-muted">
              endpoint HTTP: POST {cfg.urls?.slack_hook ?? '/api/hooks/slack'}
            </p>
          )}
          {sec.id === 'slack' && !cfg.settings.slack_client_id?.set && !cfg.settings.slack_team_name?.set && (
            <p className="text-[11px] text-muted">
              O botão "Add to Slack" precisa de um app Slack: baixe o{' '}
              <a className="text-blue hover:underline" href="/api/slack/manifest.json" download="varda-slack-manifest.json">
                manifest pronto
              </a>
              , crie o app em api.slack.com → "From a manifest" e informe o Client ID/secret abaixo (ou via
              SLACK_CLIENT_ID/SLACK_CLIENT_SECRET no .env).
            </p>
          )}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {sec.fields.map((f) => {
              const isToggle = f.key.endsWith('_enabled') || f.key === 'auto_deliver'
              const cur = cfg.settings[f.key]
              if (isToggle) {
                const on = (draft[f.key] ?? cur?.value) === '1'
                return (
                  <label key={f.key} className="flex items-center gap-2 text-sm text-ink md:col-span-2">
                    <input
                      type="checkbox"
                      checked={on}
                      onChange={(e) => setField(f.key, e.target.checked ? '1' : '0')}
                      className="accent-blue"
                    />
                    {f.label}
                    {f.hint && <span className="text-[11px] text-muted">{f.hint}</span>}
                  </label>
                )
              }
              return (
                <label key={f.key} className="block">
                  <span className="text-[11px] uppercase tracking-wider text-muted">{f.label}</span>
                  <input
                    className={`${input} mt-1 ${f.secret ? 'font-mono' : ''}`}
                    type={f.secret ? 'password' : 'text'}
                    placeholder={
                      f.secret
                        ? cur?.set
                          ? cur.value // masked preview like ••••abcd
                          : f.placeholder ?? 'não configurado'
                        : f.placeholder
                    }
                    value={fieldValue(f)}
                    onChange={(e) => setField(f.key, e.target.value)}
                  />
                  {f.secret && cur?.set && !touched[f.key] && (
                    <span className="text-[10px] text-muted">em branco = manter atual</span>
                  )}
                </label>
              )
            })}
          </div>
          <div className="flex gap-4 text-[11px]">
            {msg[sec.fields[0].key] && <span className="text-muted">{msg[sec.fields[0].key]}</span>}
            {sec.channel && msg[`test_${sec.channel}`] && (
              <span className="text-muted">teste: {msg[`test_${sec.channel}`]}</span>
            )}
          </div>
        </section>
      ))}

      <section className="bg-white border border-edge rounded-xl p-5 space-y-3">
        <h2 className="font-serif text-lg font-light text-ink">Simular menção</h2>
        <p className="text-xs text-muted">
          Roda o mesmo fluxo de uma menção real (@Varda …) sem credenciais — cria a investigação,
          executa o agente e registra a entrega como simulada.
        </p>
        <div className="flex flex-wrap gap-2 items-center">
          <select className={`${input} w-32`} value={simChannel} onChange={(e) => setSimChannel(e.target.value)}>
            <option value="slack">Slack</option>
            <option value="simulated">Simulado</option>
          </select>
          <input
            className={`${input} flex-1 min-w-64`}
            placeholder="investigue a conta a_… por lavagem de dinheiro"
            value={simText}
            onChange={(e) => setSimText(e.target.value)}
          />
          <button
            onClick={simulate}
            disabled={simBusy}
            className="text-xs bg-yellow text-ink font-semibold rounded-lg px-4 py-2 hover:brightness-95 disabled:opacity-40"
          >
            {simBusy ? 'Enviando…' : 'Simular'}
          </button>
        </div>
        {simResult && (
          <div className="text-sm text-ink bg-surface border border-edge rounded-lg px-3 py-2">
            {simResult.reply}{' '}
            {simResult.investigation_id && (
              <Link to={`/investigations/${simResult.investigation_id}`} className="text-blue hover:underline">
                acompanhar →
              </Link>
            )}
          </div>
        )}
      </section>

      <section className="bg-white border border-edge rounded-xl overflow-hidden">
        <div className="px-5 py-3 border-b border-edge">
          <h2 className="font-serif text-lg font-light text-ink">Entregas recentes</h2>
        </div>
        <table className="w-full text-sm">
          <thead>
            <tr className="text-[10px] uppercase tracking-wider text-muted border-b border-edge">
              <th className="text-left px-4 py-2.5 font-medium">Canal</th>
              <th className="text-left px-4 py-2.5 font-medium">Investigação</th>
              <th className="text-left px-4 py-2.5 font-medium">Status</th>
              <th className="text-left px-4 py-2.5 font-medium">Detalhe</th>
              <th className="text-left px-4 py-2.5 font-medium">Quando</th>
            </tr>
          </thead>
          <tbody>
            {deliveries.map((d) => (
              <tr key={d.delivery_id} className="border-b border-edge/50">
                <td className="px-4 py-2.5 text-ink">{channelLabel(d.channel)}</td>
                <td className="px-4 py-2.5 font-mono text-xs">
                  {d.investigation_id ? (
                    <Link to={`/investigations/${d.investigation_id}`} className="text-blue hover:underline">
                      {d.investigation_id}
                    </Link>
                  ) : (
                    <span className="text-muted">—</span>
                  )}
                </td>
                <td className="px-4 py-2.5">
                  <span className={`text-[10px] font-semibold uppercase tracking-wider border rounded px-1.5 py-0.5 ${deliveryStatusPill(d.status)}`}>
                    {deliveryStatusLabel(d.status)}
                  </span>
                </td>
                <td className="px-4 py-2.5 text-[11px] text-muted font-mono max-w-xs truncate" title={d.detail ?? ''}>
                  {d.detail ?? '—'}
                </td>
                <td className="px-4 py-2.5 text-xs text-muted font-mono">{fmtDateTime(d.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {deliveries.length === 0 && (
          <div className="p-6 text-sm text-muted text-center">Nenhuma entrega ainda.</div>
        )}
      </section>
    </div>
  )
}
