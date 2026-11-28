import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { chat, type ChatEvent } from '../api'

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  events?: ChatEvent[]
  streaming?: boolean
}

interface ChatCtx {
  messages: ChatMessage[]
  scope: string
  overridden: boolean
  setScope: (id: string | null) => void
  send: (text: string) => void
  running: boolean
}

const Ctx = createContext<ChatCtx | null>(null)

// Per-scope history so switching pages keeps conversations.
const store = new Map<string, ChatMessage[]>()

export function ChatProvider({ scope: routeScope, children }: { scope: string; children: ReactNode }) {
  const [override, setOverride] = useState<string | null>(null)
  const scope = override ?? routeScope
  // Route changes win: entering a case detail or leaving it resets a manual scope.
  useEffect(() => setOverride(null), [routeScope])
  const [, bump] = useState(0)
  const [running, setRunning] = useState(false)
  const messages = store.get(scope) ?? []

  const send = useCallback(
    (text: string) => {
      const history = [...(store.get(scope) ?? []), { role: 'user', content: text } as ChatMessage]
      store.set(scope, history)
      const assistant: ChatMessage = { role: 'assistant', content: '', events: [], streaming: true }
      history.push(assistant)
      setRunning(true)
      bump((n) => n + 1)

      const apiMessages = history
        .filter((m) => m !== assistant)
        .map((m) => ({ role: m.role, content: m.content }))

      const alertId = scope === 'global' ? undefined : scope
      ;(async () => {
        for await (const ev of chat(apiMessages, { alertId })) {
          if (ev.type === 'done') break
          assistant.events!.push(ev)
          if (ev.type === 'text') assistant.content += ev.text
          bump((n) => n + 1)
        }
        assistant.streaming = false
        setRunning(false)
        bump((n) => n + 1)
      })()
    },
    [scope],
  )

  return (
    <Ctx.Provider value={{ messages, scope, overridden: override !== null, setScope: setOverride, send, running }}>
      {children}
    </Ctx.Provider>
  )
}

export const useChat = () => {
  const ctx = useContext(Ctx)
  if (!ctx) throw new Error('useChat outside provider')
  return ctx
}
