import type { Usage } from '../types'
import { n, order, purpose, rupees } from '../utils/tokens'

const InfoIcon = () => (
  <svg viewBox="0 0 16 16" className="mt-0.5 h-3.5 w-3.5 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden>
    <circle cx="8" cy="8" r="6.25" /><path d="M8 7.25v3.5M8 5.1v.1" strokeLinecap="round" />
  </svg>
)

/**
 * A call's (or a period's) token usage: the total with its cost, a bar split by purpose, prompt / completion, and
 * notes for anything the numbers leave out. `voice` adds the Sarvam caveat; `compact` drops the per-purpose legend.
 */
export function TokenUsage({ usage, voice = false, compact = false }: { usage: Usage; voice?: boolean; compact?: boolean }) {
  const rows = Object.entries(usage.by_purpose).sort(([a], [b]) => order(a) - order(b))
  const total = usage.total_tokens ?? 0
  const notes: string[] = []
  if (usage.unreported > 0) notes.push(`${usage.unreported} request${usage.unreported === 1 ? '' : 's'} had no token counts from the provider, so the totals may be low.`)
  if (voice) notes.push('The Sarvam voice agent runs its own model inside Sarvam, which doesn’t report that usage. Only this platform’s requests are counted.')
  if (!compact && !usage.pricing && usage.total_tokens != null) notes.push('Cost isn’t shown until LLM prices are set (LLM_PRICE_INPUT_INR_PER_MILLION and LLM_PRICE_OUTPUT_INR_PER_MILLION).')

  return (
    <div className="text-sm">
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <div>
          <div className="flex items-baseline gap-2">
            <span className="text-3xl font-semibold leading-none tracking-tight tabular-nums text-slate-900">{n(usage.total_tokens)}</span>
            <span className="text-slate-500">tokens</span>
          </div>
          <div className="mt-1.5 text-xs text-slate-500">
            {usage.requests} LLM request{usage.requests === 1 ? '' : 's'}
            {usage.total_tokens != null && (
              <> · <span title="Tokens sent to the model: instructions, history, tool results">{n(usage.prompt_tokens)} in</span>
                {' · '}<span title="Tokens the model wrote">{n(usage.completion_tokens)} out</span>
                {!!usage.reasoning_tokens && <> · {n(usage.reasoning_tokens)} reasoning</>}
                {!!usage.cached_tokens && <> · {n(usage.cached_tokens)} cached</>}</>
            )}
          </div>
        </div>
        {usage.cost_inr != null && (
          <div className="rounded-xl bg-emerald-50 px-3 py-1.5 text-right ring-1 ring-inset ring-emerald-600/15"
            title={usage.pricing ? `₹${usage.pricing.input_per_million}/M input · ₹${usage.pricing.output_per_million}/M output` : undefined}>
            <div className="text-[11px] font-medium uppercase tracking-wide text-emerald-700/80">Est. cost</div>
            <div className="font-semibold tabular-nums text-emerald-800">{rupees(usage.cost_inr)}</div>
          </div>
        )}
      </div>

      {total > 0 && rows.length > 1 && (
        <div className="mt-4 flex h-2 gap-0.5 overflow-hidden rounded-full bg-slate-100" role="img"
          aria-label={rows.map(([p, c]) => `${purpose(p).label} ${c.total_tokens ?? 0} tokens`).join(', ')}>
          {rows.map(([p, c]) => (c.total_tokens ?? 0) > 0 && (
            <div key={p} className={`${purpose(p).bar} transition-[width] duration-700`} style={{ width: `${((c.total_tokens ?? 0) / total) * 100}%` }} />
          ))}
        </div>
      )}

      {!compact && rows.length > 0 && (
        <ul className={`${total > 0 && rows.length > 1 ? 'mt-3' : 'mt-4 border-t border-slate-100 pt-3'} space-y-1.5`}>
          {rows.map(([p, c]) => (
            <li key={p} className="flex items-center gap-2" title={purpose(p).hint}>
              <span aria-hidden className={`h-2 w-2 shrink-0 rounded-full ${purpose(p).bar}`} />
              <span className="text-slate-700">{purpose(p).label}</span>
              <span className="text-xs text-slate-400">{c.requests} req</span>
              <span className="ml-auto font-medium tabular-nums text-slate-900">{n(c.total_tokens)}</span>
              {total > 0 && c.total_tokens != null && <span className="w-10 text-right text-xs tabular-nums text-slate-400">{Math.round((c.total_tokens / total) * 100)}%</span>}
              {c.cost_inr != null && <span className="w-20 text-right text-xs tabular-nums text-slate-500">{rupees(c.cost_inr)}</span>}
            </li>
          ))}
        </ul>
      )}

      {notes.length > 0 && (
        <div className="mt-3 space-y-1 rounded-xl bg-slate-50 p-2.5 text-xs leading-relaxed text-slate-500">
          {notes.map((t) => <p key={t} className="flex gap-1.5"><InfoIcon />{t}</p>)}
        </div>
      )}
      {!compact && !!usage.models.length && <p className="mt-2 text-xs text-slate-400">Model: <span className="font-mono">{usage.models.join(', ')}</span></p>}
    </div>
  )
}
