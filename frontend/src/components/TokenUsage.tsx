import type { TokenCounts, Usage } from '../types'

const n = (v: number | null | undefined) => (v == null ? '—' : v.toLocaleString())
const PURPOSE: Record<string, string> = { reply: 'Agent replies', analysis: 'Post-call analysis' }

/** One line, e.g. "1,234 tokens · 4 requests" (or "usage not reported"). */
export function usageLine(u: TokenCounts): string {
  if (!u.requests) return 'No LLM requests'
  const req = `${u.requests} request${u.requests === 1 ? '' : 's'}`
  if (u.total_tokens == null) return `${req} · usage not reported`
  return `${u.total_tokens.toLocaleString()} tokens · ${req}${u.unreported ? ` (${u.unreported} not reported)` : ''}`
}

/** A call's token usage: total, prompt / completion, then a row per purpose. `voice` adds the Sarvam caveat. */
export function TokenUsage({ usage, voice = false, compact = false }: { usage: Usage; voice?: boolean; compact?: boolean }) {
  const rows = Object.entries(usage.by_purpose)
  return (
    <div className="text-sm">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-2xl font-semibold tabular-nums text-slate-900">{n(usage.total_tokens)}</span>
        <span className="text-slate-500">tokens · {usage.requests} LLM request{usage.requests === 1 ? '' : 's'}</span>
      </div>
      {usage.total_tokens != null && (
        <div className="mt-1 text-xs text-slate-500 tabular-nums">
          {n(usage.prompt_tokens)} prompt · {n(usage.completion_tokens)} completion
          {!!usage.reasoning_tokens && <> · {n(usage.reasoning_tokens)} reasoning</>}
          {!!usage.cached_tokens && <> · {n(usage.cached_tokens)} cached</>}
        </div>
      )}
      {!compact && rows.length > 0 && (
        <dl className="mt-3 grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 border-t border-slate-100 pt-3">
          {rows.map(([purpose, c]) => (
            <div key={purpose} className="contents">
              <dt className="text-slate-600">{PURPOSE[purpose] ?? purpose} <span className="text-slate-400">({c.requests})</span></dt>
              <dd className="text-right font-medium tabular-nums text-slate-900">{n(c.total_tokens)}</dd>
            </div>
          ))}
        </dl>
      )}
      {usage.unreported > 0 && (
        <p className="mt-2 text-xs text-slate-500">{usage.unreported} request{usage.unreported === 1 ? '' : 's'} had no token counts from the provider.</p>
      )}
      {voice && (
        <p className="mt-2 text-xs text-slate-500">The Sarvam voice agent runs its own model inside Sarvam, and Sarvam doesn't report that usage. This shows only this platform's requests.</p>
      )}
      {!compact && !!usage.models.length && <p className="mt-2 text-xs text-slate-400">Model: <span className="font-mono">{usage.models.join(', ')}</span></p>}
    </div>
  )
}
