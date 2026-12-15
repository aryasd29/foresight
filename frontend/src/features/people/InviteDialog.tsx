import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import { Dialog } from '../../components/ui/Overlay'
import type { Invite, Role, Technician } from '../../types'
import { LinkToSend } from './LinkToSend'
import { ROLES, roleLabel } from './roles'

/** Makes a one-time link for a new person. Opened from a technician's row, it already knows who it is for. */
export function InviteDialog({ shop, technicians, role: startRole, tech, onMade, onClose }: {
  shop: string; technicians: Technician[]; role: Role; tech?: Technician; onMade: () => void; onClose: () => void
}) {
  const [role, setRole] = useState(startRole)
  const [bay, setBay] = useState(tech?.id ?? technicians[0]?.id ?? '')
  const [email, setEmail] = useState('')
  const [made, setMade] = useState<Invite | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const noBays = role === 'technician' && technicians.length === 0

  const make = () => {
    setBusy(true); setError(null)
    api.makeInvite({ role, email: email.trim() || null, tech_id: role === 'technician' ? bay : null })
      .then(i => { setMade(i); onMade() }).catch(e => setError(e.message)).finally(() => setBusy(false))
  }

  if (made) {
    return (
      <Dialog title="Send them this link" onClose={onClose}>
        <LinkToSend path={made.path!} onDone={onClose}>
          Send it to {tech?.name ?? `your new ${roleLabel(role).toLowerCase()}`} on WhatsApp or email. They open it, choose a password, and they're in.
          It works once, for 7 days{made.email ? `, and only for ${made.email}` : ''}.
        </LinkToSend>
      </Dialog>
    )
  }
  return (
    <Dialog title={tech ? `Invite ${tech.name}` : role === 'admin' ? 'Invite someone' : `Invite someone to ${shop}`} onClose={onClose}>
      <form className="form" onSubmit={e => { e.preventDefault(); make() }}>
        {tech ? <p>{tech.name} will sign in as a technician and see only {tech.bay}.</p> : (
          <fieldset className="role-picks">
            <legend>What will they do?</legend>
            {ROLES.map(r => (
              <label key={r.id} className="role-pick">
                <input type="radio" name="role" value={r.id} checked={role === r.id} onChange={() => setRole(r.id)} />
                <span><b>{r.label}</b><span>{r.can}</span></span>
              </label>
            ))}
          </fieldset>
        )}
        {!tech && role === 'technician' && !noBays && (
          <div className="field"><label htmlFor="i-bay">Which technician are they?</label>
            <select id="i-bay" value={bay} onChange={e => setBay(e.target.value)}>{technicians.map(t => <option key={t.id} value={t.id}>{t.name} ({t.bay})</option>)}</select></div>
        )}
        {noBays ? <p className="form-note">{shop} has no technicians yet. Add them in <Link to="/setup" onClick={onClose}>Setup</Link> first, then invite them here.</p> : (
          <div className="field"><label htmlFor="i-email">Their email (optional)</label>
            <input id="i-email" type="email" value={email} onChange={e => setEmail(e.target.value)} />
            <span className="form-note">If you add it, nobody else can use the link.</span></div>
        )}
        {error && <p className="inline-error" role="alert">{error}</p>}
        <div className="form-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy || noBays}>Make invite link</button>
        </div>
      </form>
    </Dialog>
  )
}
