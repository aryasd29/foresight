import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { Dialog } from '../../components/ui/Overlay'
import type { Me, Role, Technician } from '../../types'
import { LinkToSend } from './LinkToSend'
import { ROLES } from './roles'

/** Everything an admin can change about one person. Nothing happens until they press a button. */
export function PersonDialog({ person, here, workshops, technicians, onDone, onClose }: {
  person: Me; here: { id: string; name: string }; workshops: { id: string; name: string }[]; technicians: Technician[]
  onDone: (said: string) => void; onClose: () => void
}) {
  // an admin covers every workshop; given another role, they work in the one on screen
  const home = person.role === 'admin' ? here.id : person.store_id
  const [role, setRole] = useState<Role>(person.role)
  const [shop, setShop] = useState(home)
  const [bay, setBay] = useState(person.tech_id ?? '')
  const [away, setAway] = useState<{ shop: string; technicians: Technician[] } | null>(null)
  const [reset, setReset] = useState<string | null>(null)
  const [sure, setSure] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {  // another workshop has its own bays
    if (shop === here.id) return
    let live = true
    api.techniciansAt(shop).then(t => live && setAway({ shop, technicians: t })).catch(e => live && setError(e.message))
    return () => { live = false }
  }, [shop, here.id])
  const bays = shop === here.id ? technicians : away?.shop === shop ? away.technicians : []
  const needsBay = role === 'technician' && !bays.some(t => t.id === bay)
  const changed = role !== person.role || (role !== 'admin' && shop !== home) || (role === 'technician' && bay !== (person.tech_id ?? ''))

  const act = (fn: () => Promise<unknown>) => {
    setBusy(true); setError(null)
    fn().catch(e => setError(e.message)).finally(() => setBusy(false))
  }
  const save = () => act(async () => {
    await api.updateUser(person.id, { role, ...(role === 'admin' ? {} : { store_id: shop }), ...(role === 'technician' ? { tech_id: bay } : {}) })
    onDone(role !== 'admin' && shop !== here.id ? `${person.name} now works at ${workshops.find(w => w.id === shop)?.name}` : `${person.name} updated`)
  })

  if (reset) {
    return (
      <Dialog title="Send them this link" onClose={onClose}>
        <LinkToSend path={reset} onDone={onClose}>
          Send it only to {person.name}. They open it and choose a new password. It works once, for 24 hours, and their old password works until then.
        </LinkToSend>
      </Dialog>
    )
  }
  return (
    <Dialog title={person.name} onClose={onClose}>
      <form className="form" onSubmit={e => { e.preventDefault(); save() }}>
        <div className="field"><label htmlFor="p-role">Role</label>
          <select id="p-role" value={role} onChange={e => setRole(e.target.value as Role)}>{ROLES.map(r => <option key={r.id} value={r.id}>{r.label}</option>)}</select>
          <span className="form-note">{ROLES.find(r => r.id === role)?.can}</span></div>
        {role !== 'admin' && workshops.length > 1 && (
          <div className="field"><label htmlFor="p-shop">Works at</label>
            <select id="p-shop" value={shop} onChange={e => { setShop(e.target.value); setBay(e.target.value === person.store_id ? person.tech_id ?? '' : '') }}>
              {workshops.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}</select></div>
        )}
        {role === 'technician' && (
          <div className="field"><label htmlFor="p-bay">Bay</label>
            <select id="p-bay" value={needsBay ? '' : bay} onChange={e => setBay(e.target.value)}>
              {needsBay && <option value="" disabled>Choose a bay</option>}
              {bays.map(t => <option key={t.id} value={t.id}>{t.name} ({t.bay})</option>)}</select></div>
        )}
        {error && <p className="inline-error" role="alert">{error}</p>}
        <div className="form-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy || !changed || needsBay}>Save</button>
        </div>
      </form>
      <div className="person-more">
        <div><span>Forgot their password?</span>
          <button className="link-btn" disabled={busy} onClick={() => act(async () => setReset((await api.resetLink(person.id)).path))}>Make a reset link</button></div>
        <div><span>{sure ? `${person.name} won't be able to sign in any more.` : 'No longer works here?'}</span>
          {sure
            ? <button className="link-btn danger" disabled={busy} onClick={() => act(async () => { await api.removeUser(person.id); onDone(`${person.name} can no longer sign in`) })}>Yes, remove them</button>
            : <button className="link-btn danger" disabled={busy} onClick={() => setSure(true)}>Remove</button>}</div>
      </div>
    </Dialog>
  )
}
