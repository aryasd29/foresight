import { useCallback, useEffect, useState } from 'react'
import { api } from '../../api/client'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import type { AuditRow, Invite, Me, Role } from '../../types'

const ROLES: { id: Role; label: string; can: string }[] = [
  { id: 'manager', label: 'Service manager', can: 'Plans the day, applies fixes, moves cars, sets up bookings' },
  { id: 'technician', label: 'Technician', can: 'Sees only their own bay, and reports problems on the cars in it' },
  { id: 'admin', label: 'Admin', can: 'Runs every workshop in the dealership, and decides who works in each' },
  { id: 'viewer', label: 'View only', can: 'Sees everything and can run what-ifs, changes nothing' },
]
const EMPTY = { email: '', role: null as Role | null, tech_id: '' }
const full = (path: string) => `${window.location.origin}${path}`
const when = (t: number) => new Date(t * 1000).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })

/** Admins: who works in the open workshop, what they can do, and a record of who did what. */
export function PeoplePage() {
  const { state, setToast } = useLoadedLane()
  const { session, adopt } = useAuth()
  const { store, workshops } = session!
  const several = workshops.length > 1
  const [shopName, setShopName] = useState(store.name)
  const [users, setUsers] = useState<Me[]>([])
  const [log, setLog] = useState<AuditRow[]>([])
  const [form, setForm] = useState(EMPTY)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [sure, setSure] = useState<string | null>(null)
  const [invites, setInvites] = useState<Invite[]>([])
  const [made, setMade] = useState<{ title: string; url: string; note: string } | null>(null)
  const [copied, setCopied] = useState(false)
  const load = useCallback(() => {
    api.users().then(setUsers).catch(e => setError(e.message))
    api.invites().then(setInvites).catch(() => setInvites([]))
    api.audit().then(setLog).catch(() => setLog([]))
  }, [])
  const copy = (url: string) => {
    navigator.clipboard?.writeText(url).then(() => setCopied(true)).catch(() => setCopied(false))
  }
  const invite = () => act(async () => {
    const inv = await api.makeInvite({ role, email: form.email || null,
      tech_id: role === 'technician' ? form.tech_id || state.technicians[0]?.id : null })
    setMade({ title: `Invite link for a new ${inv.role_label.toLowerCase()}`, url: full(inv.path!),
      note: `Send it to them however you like (WhatsApp, email). It works once and expires in 7 days.${inv.email ? ` Only ${inv.email} can use it.` : ''}` })
    setCopied(false); setForm(EMPTY)
  }, 'Invite link ready')
  const resetFor = (u: Me) => act(async () => {
    const r = await api.resetLink(u.id)
    setMade({ title: `Password reset link for ${u.name}`, url: full(r.path),
      note: 'Send it only to them. It works once and expires in 24 hours. Their old password keeps working until they use it.' })
    setCopied(false)
  }, 'Reset link ready')
  useEffect(load, [load])

  const act = (fn: () => Promise<unknown>, done: string) => {
    setBusy(true); setError(null)
    fn().then(() => { setToast(done); load() }).catch(e => setError(e.message)).finally(() => { setBusy(false); setSure(null) })
  }
  const staff = users.filter(u => u.role !== 'admin')
  // the first person a workshop needs is its service manager
  const role = form.role ?? (users.length > 0 && !staff.some(u => u.role === 'manager') ? 'manager' : 'technician')
  const techName = (id: string | null) => state.technicians.find(t => t.id === id)?.name

  return (
    <div className="page">
      <header className="page-head">
        <h1>People</h1>
        <p>Who can sign in to {store.name}, and what they can do.{several && ' To staff another workshop, pick it at the top of the page.'} Other dealerships never see your people, and you never see theirs.</p>
      </header>
      {error && <p className="inline-error" role="alert">{error}</p>}

      <section className="card card-flush">
        <header className="card-head card-head-pad"><h2>Accounts</h2><span className="muted">{users.length}</span></header>
        <div className="table-scroll">
          <table className="table">
            <thead><tr><th>Name</th><th>Email</th><th>Role</th>{several && <th>Workshop</th>}<th>Bay</th><th /></tr></thead>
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
                  {several && <td>{u.role === 'admin' ? <span className="muted">All</span> : (
                    <select aria-label={`Workshop for ${u.name}`} value={u.store_id} disabled={busy}
                      onChange={e => act(() => api.updateUser(u.id, { store_id: e.target.value }),
                        `${u.name} now works at ${workshops.find(w => w.id === e.target.value)?.name}${u.role === 'technician' ? '. Choose their bay there' : ''}`)}>
                      {workshops.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
                    </select>)}</td>}
                  <td>{u.role === 'technician' ? (
                    <select aria-label={`Bay for ${u.name}`} value={u.tech_id ?? ''} disabled={busy}
                      onChange={e => act(() => api.updateUser(u.id, { role: u.role, tech_id: e.target.value }), 'Saved')}>
                      {!u.tech_id && <option value="" disabled>Choose a bay</option>}
                      {state.technicians.map(t => <option key={t.id} value={t.id}>{t.name} ({t.bay})</option>)}
                    </select>) : <span className="muted">{techName(u.tech_id) ?? '—'}</span>}</td>
                  <td className="cell-action">{!self && <button className="link-btn" disabled={busy} onClick={() => resetFor(u)}>Reset link</button>}{' '}{!self && (sure === u.id
                    ? <button className="link-btn danger" disabled={busy} onClick={() => act(() => api.removeUser(u.id), `${u.name} can no longer sign in`)}>Confirm remove</button>
                    : <button className="link-btn" disabled={busy} onClick={() => setSure(u.id)}>Remove</button>)}</td>
                </tr>
              )
            })}</tbody>
          </table>
        </div>
        {users.length > 0 && staff.length === 0 && <p className="empty">Nobody works at {store.name} yet. Invite its service manager and technicians below.</p>}
      </section>

      {made && (
        <section className="card form" aria-live="polite">
          <h2>{made.title}</h2>
          <div className="copy-link">
            <input readOnly value={made.url} aria-label="Link" onFocus={e => e.target.select()} />
            <button className="btn btn-primary" onClick={() => copy(made.url)}>{copied ? 'Copied' : 'Copy'}</button>
          </div>
          <p className="form-note">{made.note} It is shown only now.</p>
          <div className="form-actions"><button className="btn" onClick={() => setMade(null)}>Done</button></div>
        </section>
      )}

      <form className="card form" onSubmit={e => { e.preventDefault(); invite() }}>
        <h2>Invite someone{several && role !== 'admin' ? ` to ${store.name}` : ''}</h2>
        <p className="form-note">Make a link and send it to them. They choose their own name and password, so you never handle it.</p>
        <div className="form form-grid form-top">
          <div className="field"><label htmlFor="u-role">Role</label>
            <select id="u-role" value={role} onChange={e => setForm({ ...form, role: e.target.value as Role })}>{ROLES.map(r => <option key={r.id} value={r.id}>{r.label}</option>)}</select>
            <span className="form-note">{ROLES.find(r => r.id === role)?.can}</span></div>
          {role === 'technician' && (
            <div className="field"><label htmlFor="u-tech">Their bay</label>
              <select id="u-tech" value={form.tech_id || state.technicians[0]?.id} onChange={e => setForm({ ...form, tech_id: e.target.value })}>{state.technicians.map(t => <option key={t.id} value={t.id}>{t.name} ({t.bay})</option>)}</select></div>
          )}
          <div className="field"><label htmlFor="u-email">Their email (optional)</label><input id="u-email" type="email" value={form.email} onChange={e => setForm({ ...form, email: e.target.value })} />
            <span className="form-note">If you give one, only that email can use the link.</span></div>
          <div className="form-actions"><button className="btn btn-primary" disabled={busy}>Make invite link</button></div>
        </div>
      </form>

      {invites.length > 0 && (
        <section className="card card-flush">
          <header className="card-head card-head-pad"><h2>Invites not used yet</h2><span className="muted">{invites.length}</span></header>
          <div className="table-scroll">
            <table className="table">
              <thead><tr><th>Role</th><th>Bay</th><th>For</th><th>Made by</th><th>Expires</th><th /></tr></thead>
              <tbody>{invites.map(i => (
                <tr key={i.id}>
                  <td>{i.role_label}</td>
                  <td className="muted">{techName(i.tech_id) ?? '—'}</td>
                  <td className="muted">{i.email ?? 'Anyone with the link'}</td>
                  <td className="muted">{i.created_by ?? '—'}</td>
                  <td className="mono">{when(i.expires)}</td>
                  <td className="cell-action"><button className="link-btn danger" disabled={busy} onClick={() => act(() => api.cancelInvite(i.id), 'Invite cancelled. The link no longer works')}>Cancel</button></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </section>
      )}

      <form className="card form" onSubmit={e => {
        e.preventDefault()
        act(async () => { const s = await api.renameStore(shopName); adopt(s); setShopName(s.store.name) }, 'Workshop renamed')
      }}>
        <h2>Workshop name</h2>
        {store.demo ? (
          <p className="form-note">{store.name} is one of the demo workshops, so it keeps its name.</p>
        ) : (
          <div className="form form-grid form-top">
            <div className="field"><label htmlFor="w-name">Name</label>
              <input id="w-name" required minLength={2} maxLength={60} value={shopName} onChange={e => setShopName(e.target.value)} />
              <span className="form-note">Everyone in this workshop sees the new name. It must be different from other workshops' names.</span></div>
            <div className="form-actions"><button className="btn btn-primary" disabled={busy || shopName.trim() === store.name || shopName.trim().length < 2}>Rename</button></div>
          </div>
        )}
      </form>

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
