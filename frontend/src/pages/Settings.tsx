import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  deleteAccount,
  disconnectIntegration,
  disconnectSlack,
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
import { useAuth } from '../auth/AuthContext'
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

const SECTIONS: {
  id: string
  title: string
  channel?: Channel
  desc: string
  fields: FieldDef[]
  advanced?: FieldDef[]
}[] = [
  {
    id: 'slack',
    title: 'Slack',
    channel: 'slack',
    desc: 'Qualquer pessoa adiciona o Varda ao próprio workspace com "Add to Slack" — menções a @Varda abrem investigações e os relatórios voltam no canal. Eventos chegam via Socket Mode ou pelo endpoint HTTP.',
    fields: [{ key: 'slack_enabled', label: 'Ativado' }],
    advanced: [
      { key: 'slack_bot_token', label: 'Bot token manual (xoxb-…)', secret: true },
      { key: 'slack_channel', label: 'Canal padrão p/ relatórios', placeholder: '#aml ou C0123…' },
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
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [searchParams, setSearchParams] = useSearchParams()
  const { me } = useAuth()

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

  const disconnectInstall = async (teamId: string) => {
    try {
      await disconnectSlack(teamId)
      setCfg(await getIntegrationSettings())
      setMsg((m) => ({ ...m, [`test_slack_${teamId}`]: 'desconectado' }))
    } catch (e) {
      setMsg((m) => ({ ...m, [`test_slack_${teamId}`]: `falhou: ${e}` }))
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

  const test = async (channel: Channel, teamId?: string, target?: string) => {
    const key = `test_${channel}${teamId ? `_${teamId}` : ''}`
    setMsg((m) => ({ ...m, [key]: 'enviando…' }))
    try {
      const r = await testIntegration(channel, { team_id: teamId, target })
      setMsg((m) => ({
        ...m,
        [key]: r.status === 'failed' ? `falhou: ${r.error}` : `${r.status} ✓`,
      }))
      getDeliveries().then(setDeliveries)
    } catch (e) {
      setMsg((m) => ({ ...m, [key]: `falhou: ${e}` }))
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

  const removeAccount = async () => {
    if (deleting) return
    setDeleting(true)
    try {
      await deleteAccount()
      window.location.assign('/login')
    } catch (e) {
      setMsg((m) => ({ ...m, delete_account: `falhou: ${e}` }))
      setDeleting(false)
    }
  }

  const renderField = (f: FieldDef) => {
    const isToggle = f.key.endsWith('_enabled') || f.key === 'auto_deliver'
    const cur = cfg!.settings[f.key]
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
  }

  const installs = cfg.slack_installations ?? []

  return (
    <div className="max-w-4xl mx-auto px-8 py-7 space-y-5">
      <header>
        <h1 className="font-serif text-2xl font-light text-ink">Configurações</h1>
        <p className="text-sm text-muted mt-1">
          Conecte workspaces Slack e ajuste o comportamento do agente. Credenciais do app
          Slack, OAuth e Resend vêm do .env / fly secrets.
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
                <span
                  title={cfg.runtime.socket_mode_error ?? ''}
                  className={`text-[10px] font-mono ${cfg.runtime.socket_mode_error ? 'text-red' : cfg.runtime.socket_mode_running ? 'text-ink' : 'text-muted'}`}
                >
                  ● socket mode {cfg.runtime.socket_mode_error ? `erro — ${cfg.runtime.socket_mode_error}` : cfg.runtime.socket_mode_running ? 'ativo' : 'inativo'}
                </span>
              )}
              {sec.id === 'slack' && cfg.settings.slack_client_id?.set && (
                <a href={SLACK_INSTALL_URL}>
                  <img
                    alt="Add to Slack"
                    height="32"
                    width="111"
                    src="https://platform.slack-edge.com/img/add_to_slack.png"
                    srcSet="https://platform.slack-edge.com/img/add_to_slack.png 1x, https://platform.slack-edge.com/img/add_to_slack@2x.png 2x"
                  />
                </a>
              )}
              {sec.channel && sec.id !== 'slack' && (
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
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {sec.fields.map(renderField)}
          </div>
          {sec.id === 'slack' && (
            <div className="space-y-2">
              {installs.map((inst) => (
                <div
                  key={inst.team_id}
                  className="flex items-center justify-between gap-3 border border-edge rounded-lg px-3 py-2"
                >
                  <div className="min-w-0">
                    <div className="text-sm text-ink truncate">{inst.team_name || inst.team_id}</div>
                    <div className="text-[11px] text-muted font-mono truncate">
                      {inst.team_id}
                      {inst.default_channel ? ` · canal ${inst.default_channel}` : ''}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {msg[`test_slack_${inst.team_id}`] && (
                      <span className="text-[11px] text-muted">{msg[`test_slack_${inst.team_id}`]}</span>
                    )}
                    <button
                      onClick={() => test('slack', inst.team_id)}
                      className="text-xs border border-edge rounded-lg px-3 py-1.5 text-ink hover:border-blue/60"
                    >
                      Testar
                    </button>
                    <button
                      onClick={() => disconnectInstall(inst.team_id)}
                      className="text-xs border border-edge rounded-lg px-3 py-1.5 text-muted hover:border-red-300 hover:text-red-600"
                    >
                      Desconectar
                    </button>
                  </div>
                </div>
              ))}
              {installs.length === 0 && (
                <p className="text-[11px] text-muted">
                  Nenhum workspace conectado ainda — o botão "Add to Slack" instala o Varda em
                  qualquer workspace.
                </p>
              )}
              {!cfg.settings.slack_client_id?.set && (
                <p className="text-[11px] text-muted">
                  O botão "Add to Slack" precisa de um app Slack: baixe o{' '}
                  <a className="text-blue hover:underline" href="/api/slack/manifest.json" download="varda-slack-manifest.json">
                    manifest pronto
                  </a>
                  , crie o app em api.slack.com → "From a manifest" e configure
                  SLACK_CLIENT_ID/SLACK_CLIENT_SECRET no .env (ou fly secrets).
                </p>
              )}
              {sec.advanced && (
                <details className="border border-edge rounded-lg px-3 py-2 group">
                  <summary className="text-xs text-muted cursor-pointer select-none">
                    Configuração manual (avançado) — credenciais via env e modo Socket/HTTP
                  </summary>
                  <div className="pt-3 space-y-3">
                    <p className="text-[11px] text-muted">
                      Credenciais do app vêm de variáveis de ambiente (.env / fly secrets):
                      SLACK_CLIENT_ID/SECRET habilitam o "Add to Slack", SLACK_APP_TOKEN
                      habilita Socket Mode e SLACK_SIGNING_SECRET protege o endpoint HTTP
                      (POST {cfg.urls?.slack_hook ?? '/api/hooks/slack'}). Bot token/canal
                      manuais abaixo são um fallback de workspace único — instalações via
                      OAuth guardam os próprios tokens por workspace.
                    </p>
                    <div className="text-[11px] font-mono text-muted space-y-0.5">
                      {(
                        [
                          ['slack_client_id', 'SLACK_CLIENT_ID'],
                          ['slack_client_secret', 'SLACK_CLIENT_SECRET'],
                          ['slack_app_token', 'SLACK_APP_TOKEN'],
                          ['slack_signing_secret', 'SLACK_SIGNING_SECRET'],
                        ] as const
                      ).map(([key, env]) => (
                        <div key={key}>
                          {env}: {cfg.settings[key]?.set ? `configurado ${cfg.settings[key].value}` : 'não configurado'}
                        </div>
                      ))}
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      {sec.advanced.map(renderField)}
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => save(sec.advanced!)}
                        disabled={!!saving}
                        className="text-xs bg-yellow text-ink font-semibold rounded-lg px-4 py-1.5 hover:brightness-95 disabled:opacity-40"
                      >
                        {saving === sec.advanced[0].key ? 'Salvando…' : 'Salvar'}
                      </button>
                      <button
                        onClick={() => test('slack')}
                        className="text-xs border border-edge rounded-lg px-3 py-1.5 text-ink hover:border-blue/60"
                      >
                        Testar
                      </button>
                      <button
                        onClick={() => disconnect('slack')}
                        className="text-xs border border-edge rounded-lg px-3 py-1.5 text-muted hover:border-red-300 hover:text-red-600"
                      >
                        Limpar credenciais manuais
                      </button>
                      {msg[sec.advanced[0].key] && (
                        <span className="text-[11px] text-muted">{msg[sec.advanced[0].key]}</span>
                      )}
                      {msg.test_slack && (
                        <span className="text-[11px] text-muted">teste: {msg.test_slack}</span>
                      )}
                    </div>
                  </div>
                </details>
              )}
            </div>
          )}
          <div className="flex gap-4 text-[11px]">
            {msg[sec.fields[0].key] && <span className="text-muted">{msg[sec.fields[0].key]}</span>}
            {sec.channel && sec.id !== 'slack' && msg[`test_${sec.channel}`] && (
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

      {me?.authenticated && (
        <section className="bg-white border border-red/30 rounded-xl p-5 space-y-3">
          <h2 className="font-serif text-lg font-light text-ink">Conta</h2>
          <p className="text-xs text-muted">
            Conectado como {me.user?.name || me.user?.email} ({me.user?.provider}). Excluir a
            conta apaga seus datasets importados, investigações e agendamentos — irreversível.
          </p>
          {confirmDelete ? (
            <div className="flex items-center gap-3 flex-wrap">
              <span className="text-xs text-red">Tem certeza?</span>
              <button
                onClick={removeAccount}
                disabled={deleting}
                className="text-xs bg-red text-white font-semibold rounded-lg px-4 py-1.5 hover:brightness-95 disabled:opacity-40"
              >
                {deleting ? 'Excluindo…' : 'Excluir definitivamente'}
              </button>
              <button
                onClick={() => setConfirmDelete(false)}
                className="text-xs border border-edge rounded-lg px-3 py-1.5 text-muted hover:border-blue/60"
              >
                Cancelar
              </button>
              {msg.delete_account && (
                <span className="text-[11px] text-muted">{msg.delete_account}</span>
              )}
            </div>
          ) : (
            <div>
              <button
                onClick={() => setConfirmDelete(true)}
                className="text-xs border border-edge rounded-lg px-3 py-1.5 text-muted hover:border-red/60 hover:text-red"
              >
                Excluir conta
              </button>
            </div>
          )}
        </section>
      )}
    </div>
  )
}
