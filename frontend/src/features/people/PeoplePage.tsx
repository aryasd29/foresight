import { useCallback, useEffect, useState } from 'react'
import { api } from '../../api/client'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import type { AuditRow, Me, Role } from '../../types'

const ROLES: { id: Role; label: string; can: string }[] = [
  { id: 'manager', label: 'Service manager', can: 'Plans the day, applies fixes, moves cars, sets up bookings' },
  { id: 'technician', label: 'Technician', can: 'Sees the day, reports problems on cars in their own bay' },
  { id: 'admin', label: 'Admin', can: 'Everything a manager can do, plus people and access' },
  { id: 'viewer', label: 'View only', can: 'Sees everything and can run what-ifs, changes nothing' },
]
const EMPTY = { name: '', email: '', role: 'manager' as Role, tech_id: '', password: '' }
const when = (t: number) => new Date(t * 1000).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })

/** Admins: who can sign in to this store, what they can do, and a record of who did what. */
export function PeoplePage() {
  const { state, setToast } = useLoadedLane()
  const { session } = useAuth()
  const [users, setUsers] = useState<Me[]>([])
  const [log, setLog] = useState<AuditRow[]>([])
  const [form, setForm] = useState(EMPTY)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [sure, setSure] = useState<string | null>(null)
  const load = useCallback(() => {
    api.users().then(setUsers).catch(e => setError(e.message))
    api.audit().then(setLog).catch(() => setLog([]))
  }, [])
  useEffect(load, [load])

  const act = (fn: () => Promise<unknown>, done: string) => {
    setBusy(true); setError(null)
    fn().then(() => { setToast(done); load() }).catch(e => setError(e.message)).finally(() => { setBusy(false); setSure(null) })
  }
  const techName = (id: string | null) => state.technicians.find(t => t.id === id)?.name

  return (
    <div className="page">
      <header className="page-head">
        <h1>People</h1>
        <p>Everyone who can sign in to {session!.store.name}. Each role is checked on the server for every request, so hiding a button is never the only protection.</p>
      </header>
      {error && <p className="inline-error" role="alert">{error}</p>}

      <section className="card card-flush">
        <header className="card-head card-head-pad"><h2>Accounts</h2><span className="muted">{users.length}</span></header>
        <div className="table-scroll">
          <table className="table">
            <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Bay</th><th /></tr></thead>
            <tbody>{users.map(u => {
              const self = u.id === session!.user.id
              return (
                <tr key={u.id}>
                  <td><b>{u.name}</b>{self && <span className="muted"> (you)</span>}</td>
                  <td className="muted">{u.email}</td>
                  <td>{self ? u.role_label : (
                    <select aria-label={`Role for ${u.name}`} value={u.role} disabled={busy}
                      onChange={e => act(() => api.updateUser(u.id, { role: e.target.value, tech_id: e.target.value === 'technician' ? u.tech_id ?? state.technicians[0]?.id : null }), `${u.name} is now ${ROLES.find(r => r.id === e.target.value)?.label}`)}>
                      {ROLES.map(r => <option key={r.id} value={r.id}>{r.label}</option>)}
                    </select>)}</td>
                  <td>{u.role === 'technician' ? (
                    <select aria-label={`Bay for ${u.name}`} value={u.tech_id ?? ''} disabled={busy}
                      onChange={e => act(() => api.updateUser(u.id, { role: u.role, tech_id: e.target.value }), 'Saved')}>
                      {state.technicians.map(t => <option key={t.id} value={t.id}>{t.name} ({t.bay})</option>)}
                    </select>) : <span className="muted">{techName(u.tech_id) ?? '—'}</span>}</td>
                  <td className="cell-action">{!self && (sure === u.id
                    ? <button className="link-btn danger" disabled={busy} onClick={() => act(() => api.removeUser(u.id), `${u.name} can no longer sign in`)}>Confirm remove</button>
                    : <button className="link-btn" disabled={busy} onClick={() => setSure(u.id)}>Remove</button>)}</td>
                </tr>
              )
            })}</tbody>
          </table>
        </div>
      </section>

      <div className="split">
        <form className="card form" onSubmit={e => {
          e.preventDefault()
          act(() => api.addUser({ ...form, tech_id: form.role === 'technician' ? form.tech_id || state.technicians[0]?.id : null }).then(() => setForm(EMPTY)), `${form.name} can now sign in`)
        }}>
          <h2>Add someone</h2>
          <div className="field"><label htmlFor="u-name">Name</label><input id="u-name" required value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} /></div>
          <div className="field"><label htmlFor="u-email">Work email</label><input id="u-email" type="email" required value={form.email} onChange={e => setForm({ ...form, email: e.target.value })} /></div>
          <div className="field"><label htmlFor="u-role">Role</label>
            <select id="u-role" value={form.role} onChange={e => setForm({ ...form, role: e.target.value as Role })}>{ROLES.map(r => <option key={r.id} value={r.id}>{r.label}</option>)}</select></div>
          {form.role === 'technician' && (
            <div className="field"><label htmlFor="u-tech">Their bay</label>
              <select id="u-tech" value={form.tech_id || state.technicians[0]?.id} onChange={e => setForm({ ...form, tech_id: e.target.value })}>{state.technicians.map(t => <option key={t.id} value={t.id}>{t.name} ({t.bay})</option>)}</select></div>
          )}
          <div className="field"><label htmlFor="u-pw">First password</label><input id="u-pw" type="password" minLength={8} required autoComplete="new-password" value={form.password} onChange={e => setForm({ ...form, password: e.target.value })} />
            <span className="form-note">At least 8 characters. It's stored hashed; share it with them in person.</span></div>
          <div className="form-actions"><button className="btn btn-primary" disabled={busy}>Add account</button></div>
        </form>
        <section className="card">
          <h2>What each role can do</h2>
          <dl className="roles">{ROLES.map(r => <div key={r.id}><dt>{r.label}</dt><dd>{r.can}</dd></div>)}</dl>
        </section>
      </div>

      <section className="card card-flush">
        <header className="card-head card-head-pad"><h2>Audit trail</h2><span className="muted">Sign-ins, refusals, account changes and assistant actions</span></header>
        {log.length === 0 ? <p className="empty">Nothing recorded yet.</p> : (
          <div className="table-scroll">
            <table className="table">
              <thead><tr><th>When</th><th>Who</th><th>What</th><th>Detail</th></tr></thead>
              <tbody>{log.map((r, i) => <tr key={i}><td className="mono">{when(r.at)}</td><td>{r.user ?? '—'}</td><td>{r.action}</td><td className="muted">{r.detail}</td></tr>)}</tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}
