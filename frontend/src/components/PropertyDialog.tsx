import { useEffect, useRef, useState, type ComponentProps, type FormEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../services/api'
import { Select } from './Select'
import { ErrorNote } from './ui'

/** A property as the API returns it (GET /data/properties). Prices are in rupees. */
export interface Property {
  id: string; name: string; project: string; property_type: string; bhk: number | null; city: string; locality: string
  price_min: number; price_max: number; area_sqft: number | null; amenities: string[]
  status: string; units_available: number; possession: string; description: string
}

export const PROPERTY_STATUS: Record<string, string> = { available: 'Available', sold_out: 'Sold out', upcoming: 'Upcoming' }
const TYPES = [{ value: 'apartment', label: 'Apartment' }, { value: 'villa', label: 'Villa' }, { value: 'plot', label: 'Plot' }]
const LAKH = 100_000

/** e.g. "₹74.0 L", "₹1.15 Cr" */
export const inr = (v: number) => (v >= 1e7 ? `₹${(v / 1e7).toFixed(2)}\u00a0Cr` : `₹${(v / 1e5).toFixed(1)}\u00a0L`)

const toForm = (p: Property | null) => ({
  name: p?.name ?? '', project: p?.project ?? '', property_type: p?.property_type ?? 'apartment',
  bhk: p?.bhk?.toString() ?? '', city: p?.city ?? '', locality: p?.locality ?? '',
  price_min: p ? String(p.price_min / LAKH) : '', price_max: p ? String(p.price_max / LAKH) : '',
  area_sqft: p?.area_sqft?.toString() ?? '', amenities: p?.amenities.join(', ') ?? '',
  status: p?.status ?? 'available', units_available: p ? String(p.units_available) : '',
  possession: p?.possession ?? '', description: p?.description ?? '',
})
type Form = ReturnType<typeof toForm>

/** Add a property, or edit the given one. The agent's tools read these rows, so a save applies from its next search. */
export default function PropertyDialog({ property, onClose, onSaved }: {
  property: Property | null; onClose: () => void; onSaved: (p: Property) => void
}) {
  const [form, setForm] = useState<Form>(() => toForm(property))
  const [dirty, setDirty] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const first = useRef<HTMLInputElement>(null)
  const top = useRef<HTMLDivElement>(null)

  const set = (patch: Partial<Form>) => { setForm((f) => ({ ...f, ...patch })); setDirty(true) }

  useEffect(() => { first.current?.focus() }, [])
  useEffect(() => {
    // Escape doesn't throw away typed changes; Cancel does.
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape' && !dirty) onClose() }
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose, dirty])
  useEffect(() => { if (error) top.current?.scrollIntoView({ block: 'nearest' }) }, [error])

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    const price_min = Math.round(Number(form.price_min) * LAKH)
    const price_max = Math.round(Number(form.price_max) * LAKH)
    const units_available = Number(form.units_available)
    if (price_max < price_min) return setError('The highest price must be the same as or more than the starting price.')
    if (form.status === 'available' && units_available === 0)
      return setError('An available property needs at least 1 unit. If none are left, set the status to Sold out.')
    const body = {
      ...form, price_min, price_max, units_available,
      bhk: form.property_type === 'plot' || !form.bhk ? null : Number(form.bhk),
      area_sqft: form.area_sqft ? Number(form.area_sqft) : null,
      amenities: form.amenities.split(',').map((a) => a.trim()).filter(Boolean),
    }
    setBusy(true)
    try {
      onSaved(await api<Property>(property ? `/data/properties/${property.id}` : '/data/properties',
        { method: property ? 'PUT' : 'POST', json: body }))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save the property.')
      setBusy(false)
    }
  }

  const field = (key: keyof Form, label: string, props: ComponentProps<'input'> = {}, hint?: ReactNode) => (
    <div>
      <label className="label" htmlFor={`pr-${key}`}>{label}</label>
      <input id={`pr-${key}`} className="input" value={form[key]} onChange={(e) => set({ [key]: e.target.value })} {...props} />
      {hint && <p className="hint">{hint}</p>}
    </div>
  )
  const price = (v: string) => (Number(v) > 0 ? inr(Number(v) * LAKH) : 'For example 52 for ₹52 lakh')

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/30 p-4 backdrop-blur-sm">
      <div role="dialog" aria-modal="true" aria-labelledby="property-title"
        className="animate-rise flex max-h-full w-full max-w-2xl flex-col rounded-3xl bg-white shadow-[var(--shadow-float)] ring-1 ring-black/5">
        <h2 id="property-title" className="px-6 pb-4 pt-6 text-lg font-semibold tracking-tight text-slate-900">
          {property ? `Edit ${property.name}` : 'Add property'}</h2>
        <form onSubmit={submit} className="flex min-h-0 flex-col">
          <div className="min-h-0 overflow-y-auto px-6 pb-6 pt-1">
            <div ref={top}><ErrorNote error={error} /></div>
            <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
              <div>
                <label className="label" htmlFor="pr-status">Status</label>
                <Select id="pr-status" value={form.status}
                  onChange={(status) => set(status === 'sold_out' ? { status, units_available: '0' } : { status })}
                  options={Object.entries(PROPERTY_STATUS).map(([value, label]) => ({ value, label }))} />
                <p className="hint">The agent doesn't offer sold-out properties.</p>
              </div>
              {field('units_available', 'Units available', { type: 'number', min: 0, step: 1, required: true, disabled: form.status === 'sold_out' })}
              {field('name', 'Name', { required: true, maxLength: 200, ref: first }, 'The name the agent says to callers.')}
              {field('project', 'Project', { maxLength: 200 })}
              <div>
                <label className="label" htmlFor="pr-type">Type</label>
                <Select id="pr-type" value={form.property_type} onChange={(property_type) => set({ property_type })} options={TYPES} />
              </div>
              {form.property_type !== 'plot' && field('bhk', 'BHK', { type: 'number', min: 1, max: 20, step: 1, required: true })}
              {field('city', 'City', { required: true, maxLength: 80 })}
              {field('locality', 'Area', { required: true, maxLength: 120 }, 'Use the usual area name, such as Saravanampatti. Nearby search depends on it.')}
              {field('price_min', 'Starting price (₹ lakh)', { type: 'number', min: 0.01, step: 'any', required: true }, price(form.price_min))}
              {field('price_max', 'Highest price (₹ lakh)', { type: 'number', min: 0.01, step: 'any', required: true }, price(form.price_max))}
              {field('area_sqft', 'Size (sq ft)', { type: 'number', min: 1, step: 'any' })}
              {field('possession', 'Possession', { maxLength: 80, placeholder: 'e.g. December 2027' })}
              <div className="sm:col-span-2">{field('amenities', 'Amenities', { placeholder: 'Gym, Swimming pool, Park' }, 'Separate with commas.')}</div>
              <div className="sm:col-span-2">
                <label className="label" htmlFor="pr-description">Description</label>
                <textarea id="pr-description" className="input" rows={3} value={form.description} onChange={(e) => set({ description: e.target.value })} />
              </div>
            </div>
          </div>
          <div className="flex justify-end gap-2 border-t border-slate-100 px-6 py-4">
            <button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
            <button type="submit" className="btn" disabled={busy}>{busy ? 'Saving…' : property ? 'Save changes' : 'Add property'}</button>
          </div>
        </form>
      </div>
    </div>,
    document.body,
  )
}
