import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'
import { useApi } from '../hooks/useApi'
import PropertyDialog, { PROPERTY_STATUS, inr, type Property } from '../components/PropertyDialog'
import { useToast } from '../components/Toast'
import { Badge, Empty, ErrorNote, PageHeader, fmtDate, statusTone } from '../components/ui'

type Row = Record<string, any>
type Col = [key: string, label: string, render?: (r: Row) => React.ReactNode]

function Table({ rows, cols }: { rows: Row[] | null; cols: Col[] }) {
  if (!rows?.length) return <Empty>No records.</Empty>
  return (
    <div className="overflow-x-auto"><table className="table table-stack">
      <thead><tr>{cols.map(([, l]) => <th key={l}>{l}</th>)}</tr></thead>
      <tbody>{rows.map((r) => <tr key={r.id}>{cols.map(([k, l, f]) => <td key={l} data-label={l || undefined}>{f ? f(r) : String(r[k] ?? '—')}</td>)}</tr>)}</tbody>
    </table></div>
  )
}

export default function BusinessData() {
  const { user, tenants, tenantId } = useAuth()
  const toast = useToast()
  const isAdmin = user?.role === 'platform_admin' || user?.role === 'tenant_admin'
  const [editing, setEditing] = useState<Property | 'new' | null>(null)
  const industry = tenants.find((t) => t.id === tenantId)?.industry
  const props = useApi<Property[]>(industry === 'real_estate' ? '/data/properties' : null)
  const doctors = useApi<Row[]>(industry === 'healthcare' ? '/data/doctors' : null)
  const appts = useApi<Row[]>('/appointments')
  return (
    <div className="space-y-6">
      <PageHeader eyebrow="Records" title="Business Data" subtitle="Live records the agent reads and writes through its tools." />
      {industry === 'real_estate' && (
        <div className="card">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <h2 className="card-title">Properties</h2>
            {isAdmin && <button className="btn btn-sm" onClick={() => setEditing('new')}>Add property</button>}
          </div>
          <ErrorNote error={props.error} />
          <Table rows={props.data} cols={[['name', 'Name'], ['locality', 'Locality'], ['city', 'City'], ['price', 'Price', (r) => `${inr(r.price_min)} – ${inr(r.price_max)}`],
            ['units_available', 'Units'], ['status', 'Status', (r) => <Badge tone={r.status === 'available' ? 'green' : 'gray'}>{PROPERTY_STATUS[r.status] ?? r.status}</Badge>], ['possession', 'Possession'],
            ...(isAdmin ? [['edit', '', (r) => <button className="btn-ghost btn-xs" aria-label={`Edit ${r.name}`} onClick={() => setEditing(r as Property)}>Edit</button>] as Col] : [])]} /></div>
      )}
      {industry === 'healthcare' && (
        <div className="card"><h2 className="card-title mb-3">Doctors</h2>
          <Table rows={doctors.data} cols={[['name', 'Name'], ['specialization', 'Specialization'], ['department', 'Department'], ['consultation_fee', 'Fee (₹)'], ['free_slots', 'Free slots']]} /></div>
      )}
      <div className="card"><h2 className="card-title mb-3">Appointments / site visits</h2>
        <Table rows={appts.data} cols={[['starts_at', 'When', (r) => fmtDate(r.starts_at)], ['kind', 'Type'], ['contact_name', 'Name'], ['contact_phone', 'Phone'], ['status', 'Status', (r) => <Badge tone={statusTone(r.status)}>{String(r.status).replace(/_/g, ' ')}</Badge>], ['notes', 'Notes']]} /></div>
      <div className="card flex flex-wrap items-center justify-between gap-3">
        <div><h2 className="card-title">Leads</h2>
          <p className="card-desc">Assign, track and export leads on the Follow-ups page.</p></div>
        <Link to="/follow-ups" className="btn">Open Follow-ups</Link></div>
      {editing && (
        <PropertyDialog property={editing === 'new' ? null : editing} onClose={() => setEditing(null)}
          onSaved={(p) => { setEditing(null); toast(`${p.name} saved`); props.reload() }} />
      )}
    </div>
  )
}
