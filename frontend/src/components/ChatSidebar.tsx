import { useEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { useChat, type ChatMessage } from '../chat/ChatContext'
import type { ChatEvent } from '../api'
import { shortId } from '../lib/format'

function summarize(result: string): string {
  try {
    const data = JSON.parse(result)
    for (const key of Object.keys(data)) {
      if (Array.isArray(data[key])) data[key] = `[${data[key].length} linhas]`
    }
    const s = JSON.stringify(data, null, 2)
    return s.length > 800 ? s.slice(0, 800) + '\n…' : s
  } catch {
    return result.slice(0, 800)
  }
}

function EvidenceCard({ ev }: { ev: ChatEvent }) {
  const [open, setOpen] = useState(false)
  if (ev.type === 'tool_call') {
    const args = Object.entries(ev.args)
      .map(([k, v]) => `${k}=${JSON.stringify(v)}`)
      .join(', ')
    return (
      <button
        onClick={() => setOpen(!open)}
        className="block w-full text-left text-[11px] bg-panel-2 border border-edge rounded px-2 py-1.5 hover:border-accent/50 transition-colors"
      >
        <span className="text-teal">◈</span>{' '}
        <span className="font-mono text-accent">{ev.name}</span>
        <span className="font-mono text-slate-500">({args})</span>
        {open && (
          <pre className="mt-1 text-slate-400 whitespace-pre-wrap">{JSON.stringify(ev.args, null, 2)}</pre>
        )}
      </button>
    )
  }
  if (ev.type === 'tool_result') {
    return (
      <button
        onClick={() => setOpen(!open)}
        className="block w-full text-left text-[11px] bg-panel border border-edge/60 rounded px-2 py-1 hover:border-edge transition-colors"
      >
        <span className="text-slate-500">↳ resultado</span>
        {open && <pre className="mt-1 text-slate-400 whitespace-pre-wrap">{summarize(ev.result)}</pre>}
      </button>
    )
  }
  if (ev.type === 'error') {
    return <div className="text-[11px] text-danger bg-danger/10 rounded px-2 py-1">{ev.text}</div>
  }
  return null
}

function Message({ msg }: { msg: ChatMessage }) {
  if (msg.role === 'user') {
    return (
      <div className="self-end max-w-[85%] bg-accent/10 border border-accent/30 rounded-lg px-3 py-2 text-sm text-amber-100">
        {msg.content}
      </div>
    )
  }
  const evCards = (msg.events ?? []).filter((e) => e.type !== 'text' && e.type !== 'done')
  return (
    <div className="self-start max-w-[95%] space-y-1.5">
      {evCards.length > 0 && (
        <div className="space-y-1">
          {evCards.map((e, i) => (
            <EvidenceCard key={i} ev={e} />
          ))}
        </div>
      )}
      {msg.content && (
        <div className="group relative">
          <div className="text-sm text-slate-200 prose-sm prose-invert max-w-none [&_h1]:text-base [&_h2]:text-sm [&_h3]:text-sm [&_code]:text-accent [&_code]:font-mono [&_table]:text-xs [&_th]:border-b [&_th]:border-edge [&_th]:px-2 [&_th]:py-1 [&_td]:px-2 [&_td]:py-1 [&_td]:border-b [&_td]:border-edge/40">
            <Markdown remarkPlugins={[remarkGfm]}>{msg.content}</Markdown>
          </div>
          {!msg.streaming && (
            <button
              onClick={() => navigator.clipboard.writeText(msg.content)}
              className="absolute -top-1 right-0 opacity-0 group-hover:opacity-100 text-[10px] text-slate-500 hover:text-accent transition-opacity"
              title="Copiar resposta"
            >
              ⧉ copiar
            </button>
          )}
        </div>
      )}
      {msg.streaming && !msg.content && evCards.length === 0 && (
        <div className="text-xs text-slate-500 pulse-dot">● pensando…</div>
      )}
    </div>
  )
}

export default function ChatSidebar() {
  const { messages, send, running, scope, overridden, setScope } = useChat()
  const [input, setInput] = useState('')
  const endRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName
      if (e.key === '/' && tag !== 'INPUT' && tag !== 'TEXTAREA') {
        e.preventDefault()
        inputRef.current?.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const submit = () => {
    const text = input.trim()
    if (!text || running) return
    setInput('')
    send(text)
  }

  return (
    <aside className="w-[380px] shrink-0 border-l border-edge bg-panel flex flex-col">
      <div className="px-4 py-3 border-b border-edge">
        <div className="text-sm font-semibold tracking-wide text-slate-100">Investigador</div>
        <div className="text-[11px] text-slate-500">
          {scope === 'global' ? (
            'Pergunte sobre o dataset ou qualquer alerta'
          ) : (
            <span className="inline-flex items-center gap-1">
              Escopo: <span className="font-mono text-accent">{shortId(scope)}</span>
              {overridden && (
                <button
                  onClick={() => setScope(null)}
                  title="Limpar escopo — voltar ao chat global"
                  className="text-slate-500 hover:text-slate-200 leading-none"
                >
                  ×
                </button>
              )}
            </span>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-3 py-3 flex flex-col gap-3">
        {messages.length === 0 && (
          <div className="text-xs text-slate-500 space-y-2 mt-2">
            <p>O investigador pode consultar o dataset ao vivo com ferramentas — cada consulta vira um cartão de evidência.</p>
            <div className="space-y-1">
              {(scope === 'global'
                ? [
                    'O que os alertas de maior severidade têm em comum?',
                    'Resuma a fila de alertas por padrão.',
                    'Quais alertas parecem atividade benigna de folha ou varejo?',
                  ]
                : [
                    'Avalie este alerta — escalar ou descartar?',
                    'Rastreie o fluxo ao redor da conta hub.',
                    'Há alertas semelhantes envolvendo as mesmas contas?',
                  ]
              ).map((q) => (
                <button
                  key={q}
                  onClick={() => send(q)}
                  disabled={running}
                  className="block w-full text-left bg-panel-2 hover:bg-edge/60 border border-edge/50 rounded px-2 py-1.5 text-slate-400 hover:text-slate-200 transition-colors disabled:opacity-40"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <Message key={i} msg={m} />
        ))}
        <div ref={endRef} />
      </div>

      <div className="p-3 border-t border-edge">
        <div className="flex gap-2">
          <input
            ref={inputRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && submit()}
            placeholder="Pergunte ao investigador…  ( / )"
            className="flex-1 bg-panel-2 border border-edge rounded-lg px-3 py-2 text-sm text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-accent/60"
          />
          <button
            onClick={submit}
            disabled={running || !input.trim()}
            className="bg-accent text-ink font-semibold text-sm rounded-lg px-4 disabled:opacity-40 hover:bg-amber-300 transition-colors"
          >
            Enviar
          </button>
        </div>
      </div>
    </aside>
  )
}
