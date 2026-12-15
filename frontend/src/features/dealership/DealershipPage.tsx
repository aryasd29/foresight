import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api/client'
import { Dialog } from '../../components/ui/Overlay'
import { fmt, pct } from '../../lib/format'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import type { WorkshopSummary } from '../../types'

const REFRESH_MS = 15_000

/** Admins: every workshop of the dealership side by side. Open one, staff it, or add another. */
export function DealershipPage() {
  const { state, setToast } = useLoadedLane()
  const { session, adopt, openWorkshop } = useAuth()
  const navigate = useNavigate()
  const [shops, setShops] = useState<WorkshopSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [sure, setSure] = useState<string | null>(null)
  const [form, setForm] = useState<{ name: string; start: 'sample' | 'empty' }>({ name: '', start: 'sample' })
  const [renaming, setRenaming] = useState<WorkshopSummary | null>(null)
  const stopRenaming = useCallback(() => setRenaming(null), [])
  const here = session!.store.id

  const load = useCallback(() => {
    if (!document.hidden) api.workshops().then(s => { setShops(s); setError(null) }).catch(e => setError(e.message))
  }, [])
  // this screen hears about changes to the open workshop straight away; the others are looked at every few seconds
  useEffect(load, [load, state.version])
  useEffect(() => {
    const timer = setInterval(load, REFRESH_MS)
    document.addEventListener('visibilitychange', load)
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', load) }
  }, [load])

  const act = (fn: () => Promise<void>) => {
    setBusy(true); setError(null)
    fn().catch(e => setError(e.message)).finally(() => { setBusy(false); setSure(null) })
  }
  const go = (id: string, page: '/' | '/people') => act(async () => { await openWorkshop(id); navigate(page) })
  const add = () => act(async () => {
    const made = await api.addWorkshop(form.name, form.start)
    await openWorkshop(made.id)
    navigate('/people')  // a new workshop needs its people first
  })
  const closeShop = (w: WorkshopSummary) => act(async () => {
    await api.closeWorkshop(w.id)
    adopt(await api.me())
    setToast(`${w.name} closed`)
    load()
  })

  return (
    <div className="page">
      <header className="page-head">
        <h1>Dealership</h1>
        <p>Every workshop you run, as it stands now. Open one to see its cars and plan, or choose who works there.</p>
      </header>
      {error && <p className="inline-error" role="alert">{error}</p>}

      <section className="shops" aria-label="Workshops">
        {shops?.map(w => (
          <article key={w.id} className="card shop" aria-labelledby={`shop-${w.id}`}>
            <header className="card-head">
              <h2 id={`shop-${w.id}`}>{w.name}</h2>
              {w.id === here && <span className="tag">Open on this screen</span>}
            </header>
            <dl className="facts">
              <div><dt>Cars today</dt><dd>{w.cars}</dd></div>
              <div><dt>At risk</dt><dd className={w.at_risk > 0 ? 'shop-risk' : undefined}>{w.at_risk}</dd></div>
              <div><dt>All on time</dt><dd>{w.scheduled > 0 ? pct(w.p_all_on_time) : '—'}</dd></div>
            </dl>
            <dl className="shop-who">
              <div><dt>Service manager</dt><dd>{w.managers.length > 0 ? w.managers.join(', ') : <span className="shop-missing">None yet</span>}</dd></div>
              <div><dt>Technicians</dt><dd>{w.bays} ({w.technicians > 0 ? `${w.technicians} can sign in` : 'no sign-ins yet'})</dd></div>
              <div><dt>Workshop time</dt><dd>{fmt(w.clock)}{w.day_kind === 'sample' ? ' (sample day)' : ''}</dd></div>
            </dl>
            <div className="shop-actions">
              <button className="btn btn-primary" disabled={busy} onClick={() => go(w.id, '/')}>Open<span className="sr-only"> {w.name}</span></button>
              <button className="btn" disabled={busy} onClick={() => go(w.id, '/people')}>People<span className="sr-only"> at {w.name}</span></button>
              {!w.demo && <button className="link-btn" disabled={busy} onClick={() => setRenaming(w)}>Rename<span className="sr-only"> {w.name}</span></button>}
              {/* only a workshop nobody works in can close, and the demo ones stay for the walkthrough */}
              {!w.demo && w.people === 0 && shops.length > 1 && (sure === w.id
                ? <button className="link-btn danger" disabled={busy} onClick={() => closeShop(w)}>Confirm close</button>
                : <button className="link-btn" disabled={busy} onClick={() => setSure(w.id)}>Close workshop</button>)}
            </div>
          </article>
        ))}
        {!shops && !error && <p className="muted">Loading your workshops…</p>}
      </section>

      <form className="card form" onSubmit={e => { e.preventDefault(); add() }}>
        <h2>Add a workshop</h2>
        <p className="form-note">It joins your dealership. Next, you choose its service manager and technicians.</p>
        <div className="form form-grid form-top">
          <div className="field"><label htmlFor="d-name">Name</label>
            <input id="d-name" required minLength={2} maxLength={60} value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} placeholder="Koramangala" /></div>
          <div className="field"><label htmlFor="d-start">Start with</label>
            <select id="d-start" value={form.start} onChange={e => setForm({ ...form, start: e.target.value as 'sample' | 'empty' })}>
              <option value="sample">The sample day</option>
              <option value="empty">An empty day</option>
            </select>
            <span className="form-note">{form.start === 'sample' ? 'Made-up cars and technicians to try things on. Replace them in Setup.' : 'No cars yet. Add bookings in Setup.'}</span></div>
          <div className="form-actions"><button className="btn btn-primary" disabled={busy || form.name.trim().length < 2}>Add workshop</button></div>
        </div>
      </form>
      {renaming && <RenameDialog shop={renaming} onClose={stopRenaming} onRenamed={async name => {
        adopt(await api.me())  // its name is also in the bar at the top
        setRenaming(null); setToast(`Renamed to ${name}`); load()
      }} />}
    </div>
  )
}

function RenameDialog({ shop, onRenamed, onClose }: { shop: WorkshopSummary; onRenamed: (name: string) => Promise<void>; onClose: () => void }) {
  const [name, setName] = useState(shop.name)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const save = () => {
    setBusy(true); setError(null)
    api.renameStore(name.trim(), shop.id).then(() => onRenamed(name.trim())).catch(e => setError(e.message)).finally(() => setBusy(false))
  }
  return (
    <Dialog title={`Rename ${shop.name}`} onClose={onClose}>
      <form className="form" onSubmit={e => { e.preventDefault(); save() }}>
        <div className="field"><label htmlFor="r-name">New name</label>
          <input id="r-name" required minLength={2} maxLength={60} value={name} onChange={e => setName(e.target.value)} />
          <span className="form-note">Everyone who works there sees the new name.</span></div>
        {error && <p className="inline-error" role="alert">{error}</p>}
        <div className="form-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy || name.trim() === shop.name || name.trim().length < 2}>Rename</button>
        </div>
      </form>
    </Dialog>
  )
}
