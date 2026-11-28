import { useState } from 'react'
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { Database, FlaskConical, MessageSquare } from 'lucide-react'
import { completeOnboarding, slackInstallUrl, testConnection } from '../api'
import { useAuth } from '../auth/AuthContext'
import { Splash } from '../components/States'

const input =
  'bg-surface border border-edge rounded-lg px-3 py-1.5 text-sm text-ink focus:outline-none focus:border-blue/60 w-full'

export default function Onboarding() {
  const { me, loading, refresh } = useAuth()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const installedSlack = params.get('installed') === 'slack'

  const [name, setName] = useState('')
  const [dsn, setDsn] = useState('')
  const [query, setQuery] = useState('')
  const [connStatus, setConnStatus] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState<'sandbox' | 'sql' | 'test' | null>(null)

  if (loading || !me) return <Splash />
  if (me.auth_enabled && !me.authenticated) return <Navigate to="/login" replace />
  if (!me.auth_enabled || me.onboarded) return <Navigate to="/" replace />

  const finish = async (fn: () => Promise<unknown>, kind: 'sandbox' | 'sql' | 'test') => {
    setBusy(kind)
    setError('')
    try {
      await fn()
      await refresh()
      navigate('/', { replace: true })
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(null)
    }
  }

  const pickSandbox = () => finish(() => completeOnboarding({ mode: 'sandbox' }), 'sandbox')

  const pickSql = () => {
    if (!name.trim() || !dsn.trim() || !query.trim()) return
    finish(
      () =>
        completeOnboarding({
          mode: 'sql',
          name: name.trim(),
          dsn: dsn.trim(),
          query: query.trim(),
        }),
      'sql',
    )
  }

  const checkConn = async () => {
    setBusy('test')
    setConnStatus('')
    setError('')
    try {
      await testConnection(dsn.trim())
      setConnStatus('conexão ok')
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="min-h-screen bg-bg flex items-center justify-center px-6 py-10">
      <div className="w-full max-w-3xl">
        <header className="text-center mb-8">
          <img src="/logo.png" alt="Varda" className="w-11 h-11 mx-auto rounded-lg" />
          <h1 className="font-serif text-3xl font-light text-ink mt-4">
            Bem-vindo{me.user?.name ? `, ${me.user.name.split(' ')[0]}` : ''}
          </h1>
          <p className="text-sm text-muted mt-2 max-w-md mx-auto">
            De onde vêm os dados? O agente, os detectores e as investigações vão consultar a fonte
            que você escolher aqui.
          </p>
        </header>

        <div className="grid md:grid-cols-2 gap-4">
          <div className="bg-white border border-edge rounded-2xl p-6 flex flex-col">
            <div className="w-9 h-9 rounded-lg bg-yellow-tint border border-yellow/40 flex items-center justify-center text-ink">
              <FlaskConical size={17} />
            </div>
            <h2 className="font-medium text-ink mt-4">Sandbox — dados sintéticos</h2>
            <p className="text-xs text-muted mt-1.5 leading-relaxed flex-1">
              Base embutida com partes, contas e ~20 mil movimentações geradas, já com alertas dos
              detectores. Ideal para explorar o produto sem credenciais.
            </p>
            <button
              onClick={pickSandbox}
              disabled={busy !== null}
              className="mt-5 text-xs bg-yellow text-ink font-semibold rounded-lg px-4 py-2.5 hover:brightness-95 transition-colors disabled:opacity-40"
            >
              {busy === 'sandbox' ? 'preparando…' : 'Começar com o sandbox'}
            </button>
          </div>

          <div className="bg-white border border-edge rounded-2xl p-6 flex flex-col">
            <div className="w-9 h-9 rounded-lg bg-blue-tint border border-blue/30 flex items-center justify-center text-blue">
              <Database size={17} />
            </div>
            <h2 className="font-medium text-ink mt-4">Importar dados — fonte SQL</h2>
            <p className="text-xs text-muted mt-1.5 leading-relaxed">
              Uma query contra Postgres, MySQL ou SQLite que retorne as movimentações; contas e
              partes são derivadas. A query fica salva para refresh.
            </p>
            <div className="space-y-2.5 mt-4">
              <input
                className={input}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="nome do dataset — ex.: producao"
              />
              <input
                className={`${input} font-mono text-[11px]`}
                value={dsn}
                onChange={(e) => {
                  setDsn(e.target.value)
                  setConnStatus('')
                }}
                placeholder="postgres://user:senha@host:5432/db · mysql://… · sqlite:///x.db"
              />
              <textarea
                className={`${input} font-mono text-[11px] leading-relaxed`}
                rows={3}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={
                  'SELECT id AS movement_id, src AS source_account_id,\n  dst AS destination_account_id, amount AS amount_minor,\n  currency, settled_at FROM transactions'
                }
              />
            </div>
            <div className="flex items-center gap-3 mt-4">
              <button
                onClick={pickSql}
                disabled={busy !== null || !name.trim() || !dsn.trim() || !query.trim()}
                className="text-xs bg-blue text-white font-semibold rounded-lg px-4 py-2.5 hover:brightness-95 transition-colors disabled:opacity-40"
              >
                {busy === 'sql' ? 'importando…' : 'Importar e começar'}
              </button>
              <button
                onClick={checkConn}
                disabled={busy !== null || !dsn.trim()}
                className="text-[11px] border border-edge text-ink rounded-lg px-3 py-2 hover:border-blue/60 transition-colors disabled:opacity-40"
              >
                {busy === 'test' ? 'testando…' : 'testar conexão'}
              </button>
              {connStatus && <span className="text-[11px] text-green-700">{connStatus}</span>}
            </div>
          </div>
        </div>

        {(me.slack.configured || me.slack.team) && (
          <div className="mt-4 bg-white border border-edge rounded-2xl px-6 py-4 flex items-center gap-4">
            <div className="w-9 h-9 rounded-lg bg-surface border border-edge flex items-center justify-center text-ink shrink-0">
              <MessageSquare size={16} />
            </div>
            <div className="flex-1 min-w-0">
              <h2 className="text-sm font-medium text-ink">Slack — opcional</h2>
              <p className="text-xs text-muted mt-0.5 leading-relaxed">
                {me.slack.team
                  ? 'Menções a @Varda abrem investigações e os relatórios voltam no canal.'
                  : 'Mencione @Varda no workspace para abrir investigações; os relatórios voltam no canal. Dá para conectar depois em Configurações.'}
              </p>
            </div>
            {me.slack.team ? (
              <span className="text-[11px] text-muted shrink-0">
                conectado a <span className="text-ink font-medium">{me.slack.team}</span>
              </span>
            ) : (
              <a href={slackInstallUrl('/onboarding')} className="shrink-0">
                <img
                  alt="Add to Slack"
                  height="32"
                  width="111"
                  src="https://platform.slack-edge.com/img/add_to_slack.png"
                  srcSet="https://platform.slack-edge.com/img/add_to_slack.png 1x, https://platform.slack-edge.com/img/add_to_slack@2x.png 2x"
                />
              </a>
            )}
          </div>
        )}

        {installedSlack && (
          <div className="mt-4 text-xs text-green-800 bg-green-50 border border-green-200 rounded-lg px-3 py-2 max-w-3xl mx-auto">
            Slack conectado — escolha a fonte de dados para começar.
          </div>
        )}

        {(error || params.get('error')) && (
          <div className="mt-4 text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2 whitespace-pre-line max-w-3xl mx-auto">
            {error || params.get('error')}
          </div>
        )}

        <p className="text-center text-[11px] text-muted mt-6">
          Você pode trocar a fonte depois em <span className="font-medium text-ink">Dados</span> —
          ou em <span className="font-medium text-ink">Configurações</span>.
        </p>
      </div>
    </div>
  )
}
