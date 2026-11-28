import { useState } from 'react'
import { Navigate, useSearchParams } from 'react-router-dom'
import { authStartUrl, devLogin } from '../api'
import { useAuth } from '../auth/AuthContext'
import { Splash } from '../components/States'

function GoogleMark() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden>
      <path
        fill="#4285F4"
        d="M23.5 12.3c0-.9-.1-1.5-.3-2.2H12v4.1h6.5c-.1 1.1-.8 2.7-2.4 3.8l-.02.15 3.5 2.7.24.03c2.2-2.1 3.7-5.1 3.7-8.6z"
      />
      <path
        fill="#34A853"
        d="M12 24c3.2 0 5.9-1.1 7.9-2.9l-3.8-2.9c-1 .7-2.4 1.2-4.1 1.2-3.1 0-5.8-2.1-6.8-5l-.14.01-3.7 2.9-.05.13C3.3 21.3 7.3 24 12 24z"
      />
      <path
        fill="#FBBC05"
        d="M5.2 14.4c-.24-.7-.4-1.5-.4-2.4s.15-1.7.4-2.4l-.01-.16-3.75-2.9-.12.06C.44 8.2 0 10 0 12s.44 3.8 1.3 5.4l3.9-3z"
      />
      <path
        fill="#EA4335"
        d="M12 4.6c2.2 0 3.8 1 4.7 1.8l3.4-3.3C18 1.2 15.2 0 12 0 7.3 0 3.3 2.7 1.3 6.6l3.9 3c1-2.9 3.7-5 6.8-5z"
      />
    </svg>
  )
}

function GitHubMark() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden>
      <path d="M12 .5C5.65.5.5 5.65.5 12c0 5.08 3.29 9.39 7.86 10.91.58.11.79-.25.79-.55 0-.27-.01-1.17-.02-2.12-3.2.7-3.87-1.36-3.87-1.36-.52-1.33-1.28-1.68-1.28-1.68-1.04-.71.08-.7.08-.7 1.15.08 1.76 1.18 1.76 1.18 1.03 1.76 2.69 1.25 3.35.96.1-.75.4-1.25.72-1.54-2.55-.29-5.23-1.28-5.23-5.68 0-1.26.45-2.28 1.18-3.09-.12-.29-.51-1.46.11-3.05 0 0 .96-.31 3.15 1.18a10.9 10.9 0 0 1 5.74 0c2.19-1.49 3.15-1.18 3.15-1.18.62 1.59.23 2.76.11 3.05.74.81 1.18 1.83 1.18 3.09 0 4.41-2.69 5.38-5.25 5.67.41.35.77 1.05.77 2.12 0 1.53-.01 2.76-.01 3.14 0 .3.2.67.8.55A11.52 11.52 0 0 0 23.5 12C23.5 5.65 18.35.5 12 .5z" />
    </svg>
  )
}

const PROVIDER_MARK: Record<string, React.ReactNode> = {
  google: <GoogleMark />,
  github: <GitHubMark />,
}

export default function Login() {
  const { me, loading, refresh } = useAuth()
  const [params] = useSearchParams()
  const [error, setError] = useState(params.get('error') ?? '')
  const [busy, setBusy] = useState(false)

  if (loading || !me) return <Splash />
  if (me.authenticated) return <Navigate to={me.onboarded ? '/' : '/onboarding'} replace />

  const devBypass = async () => {
    setBusy(true)
    setError('')
    try {
      await devLogin()
      await refresh()
    } catch (e) {
      setError(String(e))
      setBusy(false)
    }
  }

  return (
    <div className="flex h-screen items-center justify-center bg-bg">
      <div className="w-full max-w-sm mx-auto px-6">
        <div className="bg-white border border-edge rounded-2xl p-8 text-center shadow-sm">
          <img src="/logo.png" alt="Varda" className="w-12 h-12 mx-auto rounded-lg" />
          <div className="font-serif italic text-2xl text-ink mt-3">Varda</div>
          <p className="text-sm text-muted mt-1 mb-6">
            Monitoramento AML — alertas, exploração e investigações autônomas.
          </p>

          {me.providers.length > 0 ? (
            <div className="space-y-2.5">
              {me.providers.map((p) => (
                <a
                  key={p.id}
                  href={authStartUrl(p.id)}
                  className="flex items-center justify-center gap-2.5 w-full border border-edge rounded-lg px-4 py-2.5 text-sm font-medium text-ink bg-surface hover:border-blue/60 hover:bg-blue-tint/40 transition-colors"
                >
                  {PROVIDER_MARK[p.id] ?? null}
                  Continuar com {p.label}
                </a>
              ))}
            </div>
          ) : (
            <div className="text-xs text-muted bg-surface border border-edge rounded-lg px-3 py-2.5 leading-relaxed">
              Nenhum provedor configurado. Defina{' '}
              <code className="text-[10px]">GOOGLE_CLIENT_ID/SECRET</code> ou{' '}
              <code className="text-[10px]">GITHUB_CLIENT_ID/SECRET</code> no <code>.env</code> —
              ou use o acesso de desenvolvimento abaixo.
            </div>
          )}

          {me.dev_login && (
            <button
              onClick={devBypass}
              disabled={busy}
              className="mt-4 text-[11px] text-muted underline underline-offset-2 hover:text-ink transition-colors disabled:opacity-40"
            >
              {busy ? 'entrando…' : 'continuar sem login (dev)'}
            </button>
          )}

          {error && (
            <div className="mt-4 text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
              {error}
            </div>
          )}
        </div>
        <p className="text-center text-[10px] text-muted mt-4 tracking-wide uppercase">
          anti-money-laundering demo
        </p>
      </div>
    </div>
  )
}
