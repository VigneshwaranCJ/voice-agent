import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../services/api'
import { LANGUAGES, type Usage } from '../types'
import { Select } from './Select'
import { StarRating } from './StarRating'
import { TokenUsage } from './TokenUsage'
import { Badge } from './ui'

interface ChatOut {
  conversation_id: string; reply: string; language: string; escalated: boolean
  tool_calls: { name: string }[]; events: { type: string; message?: string }[]
}
interface Line {
  role: 'user' | 'agent' | 'system' | 'ended'; text: string; language?: string; tools?: string[]; escalated?: boolean
  usage?: Usage | null; conversationId?: string; rating?: number | null
}

/** Chat with an agent's saved configuration over plain HTTP (same engine, tools and guardrails as voice calls).
 *  Works on hosts that block WebSockets, and doesn't need a microphone. */
export default function TestChat({ agentId, languages }: { agentId: string; languages: string[] }) {
  const [lines, setLines] = useState<Line[]>([])
  const [conv, setConv] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [language, setLanguage] = useState('')
  const [busy, setBusy] = useState(false)
  const scroller = useRef<HTMLDivElement>(null)
  const convRef = useRef<string | null>(null)
  convRef.current = conv

  useEffect(() => { scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: 'smooth' }) }, [lines, busy])
  // End the test conversation when leaving, so it shows as completed (with a summary) under Calls.
  useEffect(() => () => { if (convRef.current) api(`/conversations/${convRef.current}/end`, { method: 'POST' }).catch(() => {}) }, [agentId])

  /** End the chat: it's analysed and saved under Calls, and its token usage is shown. */
  const endChat = async (): Promise<Line | null> => {
    if (!conv) return null
    setBusy(true)
    try {
      const r = await api<{ usage?: Usage }>(`/conversations/${conv}/end`, { method: 'POST' })
      return { role: 'ended', text: 'Chat ended', usage: r.usage ?? null, conversationId: conv }
    } catch (e) {
      return { role: 'system', text: `Couldn't end the chat: ${(e as Error).message}` }
    } finally { setConv(null); setBusy(false) }
  }
  /** The caller's post-call rating (1-5), saved on the conversation; the dashboard averages it. */
  const rate = async (conversationId: string, score: number) => {
    await api(`/conversations/${conversationId}/rating`, { method: 'POST', json: { score } })
    setLines((ls) => ls.map((l) => (l.role === 'ended' && l.conversationId === conversationId ? { ...l, rating: score } : l)))
  }
  const end = async () => { const line = await endChat(); if (line) setLines((l) => [...l, line]) }
  // New chat: end the current one, keep only its usage summary.
  const restart = async () => { const line = await endChat(); setLines(line ? [line] : []) }

  const send = async (e: FormEvent) => {
    e.preventDefault()
    const msg = text.trim()
    if (!msg || busy) return
    setText(''); setBusy(true)
    setLines((l) => [...l, { role: 'user', text: msg }])
    try {
      const r = await api<ChatOut>(`/agents/${agentId}/chat`, { method: 'POST', json: { text: msg, conversation_id: conv, language: language || null } })
      setConv(r.conversation_id)
      const errors = r.events.filter((ev) => ev.type === 'error' && ev.message).map((ev) => ({ role: 'system' as const, text: ev.message! }))
      setLines((l) => [...l, ...errors, { role: 'agent', text: r.reply, language: r.language, tools: r.tool_calls.map((t) => t.name), escalated: r.escalated }])
    } catch (err) {
      setLines((l) => [...l, { role: 'system', text: `Could not get a reply: ${(err as Error).message}` }])
    } finally { setBusy(false) }
  }

  return (
    <div className="card">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="card-title">Test chat</h2>
          <p className="card-desc">Talks to the last saved version. Save your changes first to test them.</p>
        </div>
        <div className="flex items-center gap-2">
          <Select label="Reply language" size="sm" className="w-auto min-w-40" value={language} onChange={setLanguage}
            options={[{ value: '', label: 'Auto language' }, ...languages.map((l) => ({ value: l, label: LANGUAGES[l] ?? l }))]} />
          <button className="btn-ghost btn-sm" onClick={end} disabled={!conv || busy}>End chat</button>
          <button className="btn-ghost btn-sm" onClick={restart} disabled={!lines.length || busy}>New chat</button>
        </div>
      </div>
      <div ref={scroller} className="h-72 space-y-2 overflow-y-auto rounded-2xl bg-slate-50 p-3">
        {!lines.length && <div className="pt-24 text-center text-sm text-slate-500">Ask what a customer would ask, e.g. “What are your opening hours?”</div>}
        {lines.map((l, i) => l.role === 'system' ? (
          <div key={i} className="text-center text-sm text-rose-600">{l.text}</div>
        ) : l.role === 'ended' ? (
          <div key={i} className="animate-rise mx-auto w-full max-w-md rounded-2xl bg-white p-4 shadow-sm ring-1 ring-black/5">
            <div className="mb-3 flex items-center gap-2">
              <span className="grid h-6 w-6 place-items-center rounded-full bg-emerald-50 text-emerald-600 ring-1 ring-inset ring-emerald-600/15" aria-hidden>
                <svg viewBox="0 0 16 16" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3.5 8.5l3 3 6-7" strokeLinecap="round" strokeLinejoin="round" /></svg>
              </span>
              <span className="text-sm font-medium text-slate-900">{l.text}</span>
              {l.conversationId && <Link to={`/calls/${l.conversationId}`} className="ml-auto text-xs font-medium text-brand-600 hover:underline">View call →</Link>}
            </div>
            {l.conversationId && (
              <div className="mb-3 rounded-xl bg-amber-50/60 px-3 py-2 ring-1 ring-inset ring-amber-500/10">
                <StarRating value={l.rating ?? null} onRate={(s) => rate(l.conversationId!, s)} label="Rate this chat as the caller" />
              </div>
            )}
            {l.usage ? <TokenUsage usage={l.usage} /> : <div className="text-sm text-slate-500">Usage isn't available.</div>}
          </div>
        ) : (
          <div key={i} className={`flex ${l.role === 'user' ? 'justify-end' : ''}`}>
            <div className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${l.role === 'user' ? 'bg-brand-600 text-white' : 'bg-white ring-1 ring-black/5'}`}>
              <div className="whitespace-pre-wrap">{l.text}</div>
              {l.role === 'agent' && (!!l.tools?.length || l.escalated || l.language) && (
                <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                  {l.language && <span>{LANGUAGES[l.language] ?? l.language}</span>}
                  {l.tools?.map((t) => <code key={t} className="rounded-md bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">{t}</code>)}
                  {l.escalated && <Badge tone="red">handed to a person</Badge>}
                </div>
              )}
            </div>
          </div>
        ))}
        {busy && <div className="text-sm text-slate-500">Agent is typing…</div>}
      </div>
      <form onSubmit={send} className="mt-3 flex gap-2">
        <input className="input" placeholder="Type a message" value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} />
        <button className="btn" disabled={busy || !text.trim()}>Send</button>
      </form>
    </div>
  )
}
