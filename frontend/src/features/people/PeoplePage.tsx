import { useCallback, useEffect, useState } from 'react'
import { api } from '../../api/client'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import type { AuditRow, Invite, Me, Role } from '../../types'

const ROLES: { id: Role; label: string; can: string }[] = [
  { id: 'manager', label: 'Service manager', can: 'Plans the day, applies fixes, moves cars, sets up bookings' },
  { id: 'technician', label: 'Technician', can: 'Sees only their own bay, and reports problems on the cars in it' },
  { id: 'admin', label: 'Admin', can: 'Everything a manager can do, plus people and access' },
  { id: 'viewer', label: 'View only', can: 'Sees everything and can run what-ifs, changes nothing' },
]
const EMPTY = { email: '', role: 'technician' as Role, tech_id: '' }
const full = (path: string) => `${window.location.origin}${path}`
const when = (t: number) => new Date(t * 1000).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })

/** Admins: who can sign in to this store, what they can do, and a record of who did what. */
export function PeoplePage() {
  const { state, setToast } = useLoadedLane()
  const { session, adopt } = useAuth()
  const [shopName, setShopName] = useState(session!.store.name)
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
    const inv = await api.makeInvite({ role: form.role, email: form.email || null,
      tech_id: form.role === 'technician' ? form.tech_id || state.technicians[0]?.id : null })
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
  const techName = (id: string | null) => state.technicians.find(t => t.id === id)?.name

  return (
    <div className="page">
      <header className="page-head">
        <h1>People</h1>
        <p>Everyone who can sign in to {session!.store.name}. Each workshop is separate: admins see and manage only their own workshop's people.</p>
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
                  <td className="cell-action">{!self && <button className="link-btn" disabled={busy} onClick={() => resetFor(u)}>Reset link</button>}{' '}{!self && (sure === u.id
                    ? <button className="link-btn danger" disabled={busy} onClick={() => act(() => api.removeUser(u.id), `${u.name} can no longer sign in`)}>Confirm remove</button>
                    : <button className="link-btn" disabled={busy} onClick={() => setSure(u.id)}>Remove</button>)}</td>
                </tr>
              )
            })}</tbody>
          </table>
        </div>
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

      <form className="card form" onSubmit={e => {
        e.preventDefault()
        act(async () => { const s = await api.renameStore(shopName); adopt(s); setShopName(s.store.name) }, 'Workshop renamed')
      }}>
        <h2>Workshop name</h2>
        {session!.store.demo ? (
          <p className="form-note">{session!.store.name} is one of the demo workshops, so it keeps its name. Create your own workshop from the sign-in page to choose a name.</p>
        ) : (
          <div className="form form-grid form-top">
            <div className="field"><label htmlFor="w-name">Name</label>
              <input id="w-name" required minLength={2} maxLength={60} value={shopName} onChange={e => setShopName(e.target.value)} />
              <span className="form-note">Everyone in this workshop sees the new name. It must be different from other workshops' names.</span></div>
            <div className="form-actions"><button className="btn btn-primary" disabled={busy || shopName.trim() === session!.store.name || shopName.trim().length < 2}>Rename</button></div>
          </div>
        )}
      </form>

      <form className="card form" onSubmit={e => { e.preventDefault(); invite() }}>
        <h2>Invite someone</h2>
        <p className="form-note">Make a link and send it to them. They choose their own name and password, so you never handle it.</p>
        <div className="form form-grid form-top">
          <div className="field"><label htmlFor="u-role">Role</label>
            <select id="u-role" value={form.role} onChange={e => setForm({ ...form, role: e.target.value as Role })}>{ROLES.map(r => <option key={r.id} value={r.id}>{r.label}</option>)}</select>
            <span className="form-note">{ROLES.find(r => r.id === form.role)?.can}</span></div>
          {form.role === 'technician' && (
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
