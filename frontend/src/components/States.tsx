export function Skeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="max-w-6xl mx-auto px-8 py-7 space-y-3">
      <div className="h-7 w-48 bg-surface rounded-lg animate-pulse" />
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="h-16 bg-white border border-edge rounded-xl animate-pulse" />
      ))}
    </div>
  )
}

export function Splash() {
  return (
    <div className="flex h-screen items-center justify-center bg-bg">
      <img src="/logo.png" alt="Varda" className="w-10 h-10 rounded-lg animate-pulse" />
    </div>
  )
}

export function ErrorState({ error, retry }: { error: string; retry: () => void }) {
  return (
    <div className="max-w-6xl mx-auto px-8 py-16 text-center">
      <div className="text-red text-sm mb-3">{error}</div>
      <button
        onClick={retry}
        className="text-xs border border-edge rounded-lg px-4 py-1.5 text-ink hover:border-blue/60"
      >
        Tentar novamente
      </button>
    </div>
  )
}
