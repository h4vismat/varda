import { useEffect, useRef, useState } from 'react'
import {
  activateDataset,
  deleteDataset,
  getDatasets,
  importDataset,
  importSqlDataset,
  refreshDataset,
  testConnection,
  type Dataset,
  type ImportResult,
} from '../api'
import { ErrorState, Skeleton } from '../components/States'
import { fmtDateTime } from '../lib/format'

const input =
  'bg-surface border border-edge rounded-lg px-3 py-1.5 text-sm text-ink focus:outline-none focus:border-blue/60'

const KIND_LABEL: Record<string, string> = { builtin: 'embutido', csv: 'csv', sql: 'sql' }

function FilePicker({
  label,
  required,
  file,
  onPick,
}: {
  label: string
  required?: boolean
  file: File | null
  onPick: (f: File | null) => void
}) {
  const ref = useRef<HTMLInputElement>(null)
  return (
    <div>
      <div className="text-[11px] text-muted mb-1">
        {label} {required && <span className="text-blue">*</span>}
      </div>
      <button
        type="button"
        onClick={() => ref.current?.click()}
        className="w-full text-left bg-surface border border-dashed border-edge rounded-lg px-3 py-2 text-xs text-ink hover:border-blue/60 transition-colors"
      >
        {file ? file.name : 'escolher CSV…'}
      </button>
      <input
        ref={ref}
        type="file"
        accept=".csv,text/csv"
        className="hidden"
        onChange={(e) => onPick(e.target.files?.[0] ?? null)}
      />
    </div>
  )
}

function QueryBox({
  label,
  required,
  value,
  onChange,
  placeholder,
}: {
  label: string
  required?: boolean
  value: string
  onChange: (v: string) => void
  placeholder: string
}) {
  return (
    <div>
      <div className="text-[11px] text-muted mb-1">
        {label} {required && <span className="text-blue">*</span>}
      </div>
      <textarea
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        rows={3}
        className={`${input} w-full font-mono text-[11px] leading-relaxed`}
      />
    </div>
  )
}

export default function Datasets() {
  const [datasets, setDatasets] = useState<Dataset[] | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [mode, setMode] = useState<'csv' | 'sql'>('csv')

  const [name, setName] = useState('')
  const [movements, setMovements] = useState<File | null>(null)
  const [accounts, setAccounts] = useState<File | null>(null)
  const [parties, setParties] = useState<File | null>(null)

  const [dsn, setDsn] = useState('')
  const [qMovements, setQMovements] = useState('')
  const [qAccounts, setQAccounts] = useState('')
  const [qParties, setQParties] = useState('')
  const [connStatus, setConnStatus] = useState('')

  const [busy, setBusy] = useState(false)

  const reload = () =>
    getDatasets()
      .then((d) => setDatasets(d.datasets))
      .catch((e) => setError(`Não foi possível carregar os datasets — a API está no ar em :8000? (${e})`))

  useEffect(() => {
    reload()
  }, [])

  const noticeFor = (r: ImportResult & { refreshed?: boolean }) =>
    `${r.refreshed ? 'Dataset atualizado' : `Dataset '${r.name}' importado e ativado`} — ` +
    `${r.n_movements} movimentações, ${r.n_accounts} contas, ${r.n_alerts} alertas gerados pelos detectores.` +
    (r.schedules_disabled ? ` ${r.schedules_disabled} monitoramento(s) desativado(s).` : '')

  const submitCsv = async () => {
    if (!name.trim() || !movements) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const r = await importDataset(name.trim(), { movements, accounts, parties })
      setNotice(noticeFor(r))
      setName('')
      setMovements(null)
      setAccounts(null)
      setParties(null)
      await reload()
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }

  const submitSql = async () => {
    if (!name.trim() || !dsn.trim() || !qMovements.trim()) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const r = await importSqlDataset(name.trim(), dsn.trim(), {
        movements: qMovements,
        accounts: qAccounts.trim() || null,
        parties: qParties.trim() || null,
      })
      setNotice(noticeFor(r))
      await reload()
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }

  const checkConn = async () => {
    setBusy(true)
    setConnStatus('')
    setError('')
    try {
      await testConnection(dsn.trim())
      setConnStatus('conexão ok')
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }

  const activate = async (n: string) => {
    setBusy(true)
    setError('')
    try {
      const r = await activateDataset(n)
      setNotice(
        `Dataset '${r.name}' ativado.` +
          (r.schedules_disabled ? ` ${r.schedules_disabled} monitoramento(s) desativado(s).` : ''),
      )
      await reload()
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }

  const refresh = async (n: string) => {
    setBusy(true)
    setError('')
    try {
      const r = await refreshDataset(n)
      setNotice(noticeFor(r))
      await reload()
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }

  const remove = async (n: string) => {
    setBusy(true)
    setError('')
    try {
      await deleteDataset(n)
      await reload()
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }

  if (error && !datasets) return <ErrorState error={error} retry={reload} />
  if (!datasets) return <Skeleton />

  return (
    <div className="max-w-5xl mx-auto px-8 py-7 space-y-5">
      <header>
        <h1 className="font-serif text-2xl font-light text-ink">Datasets</h1>
        <p className="text-sm text-muted mt-1">
          Importe CSVs ou conecte uma fonte SQL — a base ativa alimenta detectores, alertas,
          exploração e o agente.
        </p>
      </header>

      <div className="bg-white border border-edge rounded-xl p-4 space-y-3">
        <div className="flex items-center gap-2">
          <div className="text-[11px] uppercase tracking-wider text-muted font-medium mr-2">
            Importar dataset
          </div>
          {(['csv', 'sql'] as const).map((m) => (
            <button
              key={m}
              onClick={() => setMode(m)}
              className={`text-[11px] font-semibold rounded-full px-3 py-1 border transition-colors ${
                mode === m
                  ? 'text-blue border-blue/40 bg-blue-tint'
                  : 'text-muted border-edge bg-surface hover:text-ink'
              }`}
            >
              {m === 'csv' ? 'Upload CSV' : 'Fonte SQL'}
            </button>
          ))}
        </div>

        <div className="max-w-xs">
          <div className="text-[11px] text-muted mb-1">nome</div>
          <input
            className={`${input} w-full`}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="ex.: fraude-2026-01"
          />
        </div>

        {mode === 'csv' ? (
          <>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-end">
              <FilePicker label="movements.csv" required file={movements} onPick={setMovements} />
              <FilePicker label="accounts.csv (opcional)" file={accounts} onPick={setAccounts} />
              <FilePicker label="parties.csv (opcional)" file={parties} onPick={setParties} />
            </div>
            <div className="flex items-center gap-3">
              <button
                onClick={submitCsv}
                disabled={busy || !name.trim() || !movements}
                className="text-xs bg-yellow text-ink font-semibold rounded-lg px-4 py-2 hover:brightness-95 transition-colors disabled:opacity-40"
              >
                {busy ? 'importando…' : 'Importar e ativar'}
              </button>
              <span className="text-[11px] text-muted">
                Só movements.csv é obrigatório — contas e partes faltantes são derivadas dos endpoints.
              </span>
            </div>
          </>
        ) : (
          <>
            <div>
              <div className="text-[11px] text-muted mb-1">DSN (connection string)</div>
              <input
                className={`${input} w-full font-mono text-[11px]`}
                value={dsn}
                onChange={(e) => {
                  setDsn(e.target.value)
                  setConnStatus('')
                }}
                placeholder="postgres://user:senha@host:5432/db  ·  mysql://…  ·  sqlite:///caminho.db"
              />
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <QueryBox
                label="query movements"
                required
                value={qMovements}
                onChange={setQMovements}
                placeholder={'SELECT id AS movement_id, src AS source_account_id,\n  dst AS destination_account_id, amount AS amount_minor,\n  currency, settled_at,\n  src_owner AS source_party_id, src_kind AS source_account_type,\n  dst_owner AS destination_party_id, dst_kind AS destination_account_type\n  FROM transactions'}
              />
              <QueryBox
                label="query accounts (opcional)"
                value={qAccounts}
                onChange={setQAccounts}
                placeholder={'SELECT id AS account_id, owner AS party_id,\n  kind AS account_type FROM accounts'}
              />
              <QueryBox
                label="query parties (opcional)"
                value={qParties}
                onChange={setQParties}
                placeholder={'SELECT id AS party_id, doc_type AS tax_number_type,\n  doc AS tax_number FROM owners'}
              />
            </div>
            <div className="flex items-center gap-3">
              <button
                onClick={submitSql}
                disabled={busy || !name.trim() || !dsn.trim() || !qMovements.trim()}
                className="text-xs bg-yellow text-ink font-semibold rounded-lg px-4 py-2 hover:brightness-95 transition-colors disabled:opacity-40"
              >
                {busy ? 'importando…' : 'Importar e ativar'}
              </button>
              <button
                onClick={checkConn}
                disabled={busy || !dsn.trim()}
                className="text-xs border border-edge text-ink rounded-lg px-3 py-2 hover:border-blue/60 transition-colors disabled:opacity-40"
              >
                testar conexão
              </button>
              {connStatus && <span className="text-[11px] text-green-700">{connStatus}</span>}
              <span className="text-[11px] text-muted">
                As queries ficam salvas — o dataset pode ser atualizado depois via refresh.
              </span>
            </div>
          </>
        )}

        {notice && (
          <div className="text-xs text-green-700 bg-green-50 border border-green-200 rounded-lg px-3 py-2 whitespace-pre-line">
            {notice}
          </div>
        )}
        {error && datasets && (
          <div className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2 whitespace-pre-line">
            {error}
          </div>
        )}
      </div>

      <div className="bg-white border border-edge rounded-xl overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-[10px] uppercase tracking-wider text-muted border-b border-edge">
              <th className="text-left px-4 py-2.5">dataset</th>
              <th className="text-left px-4 py-2.5">partes</th>
              <th className="text-left px-4 py-2.5">contas</th>
              <th className="text-left px-4 py-2.5">movimentações</th>
              <th className="text-left px-4 py-2.5">alertas</th>
              <th className="text-left px-4 py-2.5">criado em</th>
              <th className="text-right px-4 py-2.5">ações</th>
            </tr>
          </thead>
          <tbody>
            {datasets.map((d) => (
              <tr key={d.name} className="border-b border-edge/50 last:border-0">
                <td className="px-4 py-2.5">
                  <span className="font-medium text-ink">{d.name}</span>
                  <span className="ml-2 text-[10px] font-semibold uppercase tracking-wider border rounded px-1.5 py-0.5 text-muted border-edge bg-surface">
                    {KIND_LABEL[d.kind] ?? d.kind}
                  </span>
                  {d.active ? (
                    <span className="ml-2 text-[10px] font-semibold uppercase tracking-wider border rounded-full px-2 py-0.5 text-blue border-blue/40 bg-blue-tint">
                      ativo
                    </span>
                  ) : (
                    !d.exists && (
                      <span className="ml-2 text-[10px] font-semibold uppercase tracking-wider border rounded-full px-2 py-0.5 text-red-600 border-red-300 bg-red-50">
                        arquivos ausentes
                      </span>
                    )
                  )}
                  {d.dsn_masked && (
                    <div className="text-[10px] text-muted font-mono mt-0.5">{d.dsn_masked}</div>
                  )}
                </td>
                <td className="px-4 py-2.5 tabular-nums text-muted">{d.n_parties}</td>
                <td className="px-4 py-2.5 tabular-nums text-muted">{d.n_accounts}</td>
                <td className="px-4 py-2.5 tabular-nums text-muted">{d.n_movements}</td>
                <td className="px-4 py-2.5 tabular-nums text-muted">{d.n_alerts}</td>
                <td className="px-4 py-2.5 text-muted text-xs">{fmtDateTime(d.created_at)}</td>
                <td className="px-4 py-2.5 text-right space-x-2">
                  {d.refreshable && (
                    <button
                      onClick={() => refresh(d.name)}
                      disabled={busy}
                      className="text-[11px] font-semibold text-blue hover:underline disabled:opacity-40"
                    >
                      atualizar
                    </button>
                  )}
                  {!d.active && (
                    <button
                      onClick={() => activate(d.name)}
                      disabled={busy || !d.exists}
                      className="text-[11px] font-semibold text-blue hover:underline disabled:opacity-40"
                    >
                      ativar
                    </button>
                  )}
                  {!d.active && d.name !== 'synthetic' && (
                    <button
                      onClick={() => remove(d.name)}
                      disabled={busy}
                      className="text-[11px] font-semibold text-red-600 hover:underline disabled:opacity-40"
                    >
                      remover
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="text-[11px] text-muted leading-relaxed bg-surface border border-edge rounded-xl p-4 space-y-1.5">
        <div>
          <span className="font-semibold text-ink">Contrato:</span> movements exige{' '}
          <code className="text-[10px]">
            movement_id, source_account_id, destination_account_id, amount_minor, currency,
            settled_at
          </code>
          . accounts opcional: <code className="text-[10px]">account_id, party_id, account_type</code>.
          parties opcional:{' '}
          <code className="text-[10px]">party_id, tax_number_type, tax_number</code>. Valem tanto
          para colunas do CSV quanto para o resultado das queries (use <code className="text-[10px]">AS</code> para
          renomear). Uma única fonte também pode trazer colunas de enriquecimento em movements —{' '}
          <code className="text-[10px]">
            source_party_id, destination_party_id, source_account_type,
            destination_account_type, source_party_tax_number_type, source_party_tax_number,
            destination_party_tax_number_type, destination_party_tax_number
          </code>{' '}
          — que viram contas e partes reais em vez de derivadas.
        </div>
        <div>
          <span className="font-semibold text-ink">Fonte SQL:</span> postgres://, mysql:// e
          sqlite:/// — a query de movements é obrigatória; contas/partes faltantes são derivadas.
          Credenciais ficam no servidor e são exibidas mascaradas. Ao trocar o dataset ativo,
          monitoramentos recorrentes são desativados.
        </div>
      </div>
    </div>
  )
}
