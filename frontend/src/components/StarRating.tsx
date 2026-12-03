import { useState } from 'react'

const LABELS = ['Poor', 'Fair', 'Good', 'Very good', 'Excellent']

const Star = ({ filled, className = 'h-6 w-6' }: { filled: boolean; className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} aria-hidden fill={filled ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round">
    <path d="M12 3.6l2.6 5.3 5.8.8-4.2 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.2-4.1 5.8-.8z" />
  </svg>
)

/** Read-only stars, e.g. on a call's page. */
export function Stars({ value, className = 'h-4 w-4' }: { value: number; className?: string }) {
  return (
    <span className="inline-flex text-amber-400" role="img" aria-label={`${value} out of 5`}>
      {[1, 2, 3, 4, 5].map((i) => <Star key={i} filled={i <= value} className={className} />)}
    </span>
  )
}

/**
 * Five stars the caller clicks to rate the conversation. Keyboard: a radio group (arrow keys move, Enter/Space or a
 * click picks). `onRate` saves it; while it runs the stars are disabled, and the saved value stays shown.
 */
export function StarRating({ value, onRate, label = 'How did the agent do?' }: {
  value: number | null; onRate: (score: number) => Promise<void>; label?: string
}) {
  const [hover, setHover] = useState<number | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const shown = hover ?? value ?? 0
  const rate = async (score: number) => {
    setSaving(true); setError(null)
    try { await onRate(score) } catch (e) { setError((e as Error).message || 'Couldn’t save the rating') } finally { setSaving(false) }
  }
  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="text-sm text-slate-600">{label}</span>
        <div role="radiogroup" aria-label={label} className="flex text-amber-400" onMouseLeave={() => setHover(null)}>
          {[1, 2, 3, 4, 5].map((i) => (
            <button key={i} type="button" role="radio" aria-checked={value === i} aria-label={`${i} – ${LABELS[i - 1]}`}
              tabIndex={(value ?? 1) === i ? 0 : -1} disabled={saving}
              className="rounded-md p-0.5 transition-transform hover:scale-110 focus-visible:outline-2 focus-visible:outline-brand-500 disabled:opacity-60"
              onMouseEnter={() => setHover(i)} onFocus={() => setHover(i)} onBlur={() => setHover(null)}
              onKeyDown={(e) => {
                const next = e.key === 'ArrowRight' || e.key === 'ArrowUp' ? Math.min(5, i + 1) : e.key === 'ArrowLeft' || e.key === 'ArrowDown' ? Math.max(1, i - 1) : null
                if (next) { e.preventDefault(); (e.currentTarget.parentElement?.children[next - 1] as HTMLElement | undefined)?.focus() }
              }}
              onClick={() => rate(i)}>
              <Star filled={i <= shown} />
            </button>
          ))}
        </div>
        <span className="min-w-16 text-xs text-slate-500" aria-live="polite">
          {saving ? 'Saving…' : hover ? LABELS[hover - 1] : value ? 'Thanks for rating' : ''}
        </span>
      </div>
      {error && <p className="mt-1 text-xs text-rose-600">{error}</p>}
    </div>
  )
}
