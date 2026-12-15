import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import type { AuditRow, Invite, Me, Role, Technician } from '../../types'
import { InviteDialog } from './InviteDialog'
import { PersonDialog } from './PersonDialog'

const day = (t: number) => new Date(t * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
const when = (t: number) => new Date(t * 1000).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
/** "GET /api/compare: Your role can't do that." reads better without the address. */
const plain = (detail: string) => detail.replace(/^[A-Z]+ \/\S*: /, '')

const REFRESH_MS = 10_000

type Open = { invite: { role: Role; tech?: Technician } } | { person: Me } | null

/** Admins: who works in the open workshop, and whether each of them can sign in. One line per person. */
export function PeoplePage() {
  const { state, setToast } = useLoadedLane()
  const { session } = useAuth()
  const { store, workshops, user: me } = session!
  const [users, setUsers] = useState<Me[] | null>(null)
  const [invites, setInvites] = useState<Invite[]>([])
  const [open, setOpen] = useState<Open>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    Promise.all([api.users(), api.invites()]).then(([u, i]) => { setUsers(u); setInvites(i); setError(null) }).catch(e => setError(e.message))
  }, [])
  useEffect(() => {  // someone using their invite shows up here without a reload
    load()
    const again = () => { if (!document.hidden) load() }
    const timer = setInterval(again, REFRESH_MS)
    document.addEventListener('visibilitychange', again)
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', again) }
  }, [load])
  const close = useCallback(() => setOpen(null), [])
  const done = (said: string) => { setOpen(null); setToast(said); load() }
  const cancel = (i: Invite) => api.cancelInvite(i.id).then(() => done('Invite cancelled. The link no longer works')).catch(e => setError(e.message))

  const all = users ?? []
  const techs = state.technicians
  const withRole = (r: Role) => all.filter(u => u.role === r)
  const person = (u: Me, about?: string) => (
    <Row key={u.id} name={u.name} you={u.id === me.id} about={about ? `${about} · ${u.email}` : u.email} status="in"
      action={u.id !== me.id && <button className="btn btn-sm" onClick={() => setOpen({ person: u })}>Change<span className="sr-only"> {u.name}</span></button>} />
  )
  const invited = (i: Invite, name: string, about?: string) => (
    <Row key={i.id} name={name} about={[about, i.email, `link works until ${day(i.expires)}`].filter(Boolean).join(' · ')} status="invited"
      action={<button className="btn btn-sm" onClick={() => cancel(i)}>Cancel invite<span className="sr-only"> for {name}</span></button>} />
  )
  const waiting = (r: Role, label: string) => invites.filter(i => i.role === r).map(i => invited(i, label))

  const managers = withRole('manager'), managerInvites = waiting('manager', 'New service manager')
  const viewers = withRole('viewer'), viewerInvites = waiting('viewer', 'New view-only person')
  const bayless = withRole('technician').filter(u => !techs.some(t => t.id === u.tech_id))

  return (
    <div className="page">
      <header className="page-head page-head-row">
        <div>
          <h1>People</h1>
          <p>Who works at {store.name}, and who can sign in.</p>
        </div>
        <button className="btn btn-primary" disabled={!users} onClick={() => setOpen({ invite: { role: managers.length ? 'technician' : 'manager' } })}>Invite someone</button>
      </header>
      {error && <p className="inline-error" role="alert">{error}</p>}
      {!users && !error && <p className="muted">Loading…</p>}

      {users && (
        <div className="card card-flush people">
          <Group title="Service manager">
            {managers.map(u => person(u))}
            {managerInvites}
            {managers.length + managerInvites.length === 0 && (
              <Row name="No service manager yet" about="They plan the day for this workshop" status="none"
                action={<button className="btn btn-sm" onClick={() => setOpen({ invite: { role: 'manager' } })}>Invite<span className="sr-only"> a service manager</span></button>} />
            )}
          </Group>

          <Group title="Technicians">
            {techs.map(t => {
              const accounts = all.filter(u => u.role === 'technician' && u.tech_id === t.id)
              const links = invites.filter(i => i.role === 'technician' && i.tech_id === t.id)
              if (accounts.length + links.length > 0) {
                return [...accounts.map(u => person(u, u.name.split(' ')[0] === t.name ? t.bay : `${t.bay}, as ${t.name}`)), ...links.map(i => invited(i, t.name, t.bay))]
              }
              return <Row key={t.id} name={t.name} about={t.bay} status="none"
                action={<button className="btn btn-sm" onClick={() => setOpen({ invite: { role: 'technician', tech: t } })}>Invite<span className="sr-only"> {t.name}</span></button>} />
            })}
            {bayless.map(u => person(u, 'No bay chosen yet'))}
            {techs.length + bayless.length === 0 && <p className="people-none">No technicians yet. Add them in <Link to="/setup">Setup</Link>, then invite them here.</p>}
          </Group>

          {viewers.length + viewerInvites.length > 0 && <Group title="View only">{viewers.map(u => person(u))}{viewerInvites}</Group>}

          <Group title="Admin" note={workshops.length > 1 ? 'Runs every workshop' : undefined}>
            {withRole('admin').map(u => person(u))}
            {waiting('admin', 'New admin')}
          </Group>
        </div>
      )}

      <Activity />

      {open && 'invite' in open && <InviteDialog shop={store.name} technicians={techs} role={open.invite.role} tech={open.invite.tech} onMade={load} onClose={close} />}
      {open && 'person' in open && <PersonDialog person={open.person} here={store} workshops={workshops} technicians={techs} onDone={done} onClose={close} />}
    </div>
  )
}

function Group({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return <section className="people-group" aria-label={title}><h2>{title}{note && <span>{note}</span>}</h2>{children}</section>
}

const STATUS = { in: ['ok', 'Can sign in'], invited: ['watch', 'Invited'], none: ['idle', 'No sign-in yet'] } as const

function Row({ name, you, about, status, action }: { name: string; you?: boolean; about: string; status: keyof typeof STATUS; action: ReactNode }) {
  const [lamp, said] = STATUS[status]
  return (
    <div className="person">
      <div className="person-who"><b>{name}{you && <span className="muted"> (you)</span>}</b><span>{about}</span></div>
      <span className="person-status"><i className={`lamp lamp-${lamp}`} aria-hidden="true" />{said}</span>
      <div className="person-act">{action}</div>
    </div>
  )
}

/** The record of sign-ins and account changes. Folded away, and only fetched when someone opens it. */
function Activity() {
  const [log, setLog] = useState<AuditRow[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const show = (opened: boolean) => { if (opened) api.audit().then(l => { setLog(l); setError(null) }).catch(e => setError(e.message)) }
  return (
    <details className="more" onToggle={e => show(e.currentTarget.open)}>
      <summary>Show recent activity</summary>
      {error && <p className="inline-error" role="alert">{error}</p>}
      {log && (log.length === 0 ? <p className="muted">Nothing recorded yet.</p> : (
        <section className="card card-flush">
          <div className="table-scroll">
            <table className="table">
              <thead><tr><th>When</th><th>Who</th><th>What</th><th>Detail</th></tr></thead>
              <tbody>{log.map((r, i) => <tr key={i}><td className="mono">{when(r.at)}</td><td>{r.user ?? '—'}</td><td>{r.action}</td><td className="muted">{plain(r.detail)}</td></tr>)}</tbody>
            </table>
          </div>
        </section>
      ))}
    </details>
  )
}
