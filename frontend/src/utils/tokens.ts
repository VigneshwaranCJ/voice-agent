import type { TokenCounts } from '../types'

/** Token and cost formatting shared by the token usage card, the dashboard and the Sarvam panel. */

export const n = (v: number | null | undefined) => (v == null ? '—' : v.toLocaleString())

/** "₹0.0123": small amounts keep enough digits to be meaningful. */
export function rupees(v: number): string {
  return `₹${v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: v < 1 ? 4 : 2 })}`
}

/** "12.3K" for tight spaces (chart labels, compact tiles). */
export function shortTokens(v: number): string {
  if (v < 1000) return String(v)
  if (v < 1_000_000) return `${(v / 1000).toFixed(v < 10_000 ? 1 : 0).replace(/\.0$/, '')}K`
  return `${(v / 1_000_000).toFixed(1).replace(/\.0$/, '')}M`
}

/** Purposes in display order, with a label, a hint and a colour shared by the bar and the legend. */
export const PURPOSES: Record<string, { label: string; hint: string; bar: string }> = {
  reply: { label: 'Agent replies', hint: 'The agent answering the caller, including tool rounds', bar: 'bg-brand-500' },
  analysis: { label: 'Post-call analysis', hint: 'The analyst rating sentiment and outcome, including retries and re-runs', bar: 'bg-violet-accent' },
}
export const purpose = (p: string) => PURPOSES[p] ?? { label: p, hint: '', bar: 'bg-slate-400' }
export const order = (p: string) => { const i = Object.keys(PURPOSES).indexOf(p); return i < 0 ? 99 : i }

/** One line, e.g. "1,234 tokens · ₹0.01 · 4 requests" (or "usage not reported"). */
export function usageLine(u: TokenCounts): string {
  if (!u.requests) return 'No LLM requests'
  const req = `${u.requests} request${u.requests === 1 ? '' : 's'}`
  if (u.total_tokens == null) return `${req} · usage not reported`
  const cost = u.cost_inr != null ? ` · ${rupees(u.cost_inr)}` : ''
  return `${u.total_tokens.toLocaleString()} tokens${cost} · ${req}${u.unreported ? ` (${u.unreported} not reported)` : ''}`
}

