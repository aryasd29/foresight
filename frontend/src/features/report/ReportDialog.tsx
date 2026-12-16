import { useMemo, useState } from 'react'
import { api } from '../../api/client'
import { Icon, type IconName } from '../../components/ui/Icon'
import { Dialog } from '../../components/ui/Overlay'
import { fmt, fromInput, toInput } from '../../lib/format'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import type { ReportKind } from '../../types'

type Option = { kind: ReportKind; icon: IconName; title: string; text: string }
const OPTIONS: Option[] = [
  { kind: 'part_delay', icon: 'box', title: 'A part is late', text: 'A supplier changed the delivery time' },
  { kind: 'part_arrived', icon: 'check', title: 'A part arrived', text: 'The car can be worked on now' },
  { kind: 'part_needed', icon: 'box', title: 'A car needs another part', text: 'Found during the job, or not in stock' },
  { kind: 'walk_in', icon: 'plus', title: 'A car walked in', text: 'A customer came without a booking' },
  { kind: 'cancellation', icon: 'close', title: 'A customer cancelled', text: 'Free up their slot' },
  { kind: 'no_show', icon: 'clock', title: 'A customer did not come', text: 'Their car never arrived' },
  { kind: 'job_overrun', icon: 'wrench', title: 'A job needs more time', text: 'Add time to a car in a bay' },
  { kind: 'tech_leaves', icon: 'bolt', title: 'A technician is leaving', text: 'Someone has to go home early' },
  { kind: 'message', icon: 'send', title: 'Message a technician', text: 'They get it straight away' },
]
/** What a technician sees: problems with the cars in their own bay, and themselves. */
const TECH_OPTIONS: Option[] = [
  { kind: 'job_overrun', icon: 'wrench', title: 'A job needs more time', text: 'The work is taking longer than planned' },
  { kind: 'extra_work', icon: 'wrench', title: 'I found extra work', text: 'Needs the customer\'s OK before you start it' },
  { kind: 'part_needed', icon: 'box', title: 'A car needs another part', text: 'Something has to be ordered' },
  { kind: 'part_delay', icon: 'box', title: 'A part is late', text: 'The supplier changed the delivery time' },
  { kind: 'part_arrived', icon: 'check', title: 'A part arrived', text: 'The car can be worked on now' },
  { kind: 'tech_leaves', icon: 'bolt', title: 'I have to leave early', text: 'Your cars will be re-planned' },
  { kind: 'message', icon: 'send', title: 'Something else', text: 'Send a message to the service manager' },
]
const NEEDS_CAR: ReportKind[] = ['part_delay', 'part_arrived', 'part_needed', 'extra_work', 'cancellation', 'no_show', 'job_overrun']

/** Two steps: pick what happened, then give only the details that kind of problem needs. */
export function ReportDialog({ preset }: { preset?: { kind?: ReportKind; jobId?: string } }) {
  const { state, run, busy, close } = useLoadedLane()
  const { can, session } = useAuth()
  const manager = can('plan')
  const myTech = session?.user.tech_id ?? null
  const options = manager ? OPTIONS : TECH_OPTIONS
  const soon = toInput(Math.min(19, Math.ceil((state.clock + 2) * 4) / 4))
  const [kind, setKind] = useState<ReportKind | null>(preset?.kind ?? null)
  const [jobId, setJobId] = useState(preset?.jobId ?? '')
  const [time, setTime] = useState(soon)
  const [minutes, setMinutes] = useState('45')
  const [techId, setTechId] = useState(state.technicians[0]?.id ?? '')
  const [walkIn, setWalkIn] = useState({ car: '', customer: '', type: 'oil', promised: soon, urgent: false })
  const [partName, setPartName] = useState('')
  const [vendor, setVendor] = useState('')
  const [note, setNote] = useState('')
  const [aboutCar, setAboutCar] = useState(preset?.jobId ?? '')

  const scheduled = useMemo(() => {
    const ids = new Set(manager ? Object.values(state.plan).flat() : (myTech ? state.plan[myTech] || [] : []))
    return Object.values(state.jobs).filter(j => ids.has(j.id))
  }, [state, manager, myTech])
  const cars = kind === 'part_delay' || kind === 'part_arrived' ? scheduled.filter(j => j.part && j.status !== 'done')
    : kind === 'cancellation' || kind === 'no_show' ? scheduled.filter(j => j.status === 'scheduled')
    : kind === 'job_overrun' || kind === 'part_needed' || kind === 'extra_work' ? scheduled.filter(j => j.status === 'scheduled' || j.status === 'in_progress')
    : kind === 'message' ? scheduled.filter(j => j.status !== 'cancelled' && j.status !== 'no_show') : []
  const needsCar = kind !== null && NEEDS_CAR.includes(kind)
  const chosen = cars.some(j => j.id === jobId) ? jobId : cars[0]?.id ?? ''

  const submit = () => {
    if (!kind) return
    const event: Record<string, unknown> = { kind }
    if (needsCar) event.job_id = chosen
    if (kind === 'part_delay') event.new_eta = fromInput(time)
    if (kind === 'job_overrun') event.extra_hours = Number(minutes) / 60
    if (kind === 'tech_leaves') { event.tech_id = manager ? techId : myTech; event.at = fromInput(time) }
    if (kind === 'part_needed') { event.part_name = partName; event.part_vendor = vendor || null; event.new_eta = fromInput(time) }
    if (kind === 'extra_work') { event.note = note; event.extra_hours = Number(minutes) / 60 }
    if (kind === 'message') {
      event.note = note
      if (manager) event.tech_id = techId
      else if (aboutCar && cars.some(j => j.id === aboutCar)) event.job_id = aboutCar
    }
    if (kind === 'walk_in') event.walk_in = { ...walkIn, appointment: state.clock, promised: fromInput(walkIn.promised) }
    const done = kind === 'message' ? 'Message sent' : kind === 'extra_work' ? 'Sent to the service manager for the customer\'s OK' : 'Reported'
    run(kind === 'message' ? 'Sending' : 'Updating the plan', () => api.report(event), done)
  }

  return (
    <Dialog title={kind ? options.find(o => o.kind === kind)?.title ?? 'Report' : 'What happened?'} onClose={close}>
      {!kind ? (<>
        {!manager && <p className="form-note">Report anything about the cars in your bay. Your service manager gets a notification straight away.</p>}
        <div className="choices">
          {options.map(o => (
            <button key={o.kind} className="choice" onClick={() => setKind(o.kind)}>
              <span className="choice-icon"><Icon name={o.icon} /></span>
              <span><b>{o.title}</b><span>{o.text}</span></span>
            </button>
          ))}
        </div>
      </>) : (
        <form className="form" onSubmit={e => { e.preventDefault(); submit() }}>
          {needsCar && (
            <div className="field">
              <label htmlFor="r-car">Which car?</label>
              <select id="r-car" value={chosen} onChange={e => setJobId(e.target.value)}>
                {cars.length === 0 && <option value="">No car on today's schedule fits this</option>}
                {cars.map(j => <option key={j.id} value={j.id}>{j.car}, {j.customer}{j.part && kind.startsWith('part') ? ` (${j.part.name}, due ${fmt(j.part.eta)})` : ''}</option>)}
              </select>
            </div>
          )}
          {kind === 'part_delay' && <div className="field"><label htmlFor="r-time">New delivery time</label><input id="r-time" type="time" required value={time} onChange={e => setTime(e.target.value)} /></div>}
          {kind === 'part_needed' && (<>
            <div className="field"><label htmlFor="r-part">Which part?</label><input id="r-part" required maxLength={80} value={partName} placeholder="Brake caliper" onChange={e => setPartName(e.target.value)} /></div>
            <div className="field-row">
              <div className="field"><label htmlFor="r-vendor">Supplier</label>
                <select id="r-vendor" value={vendor} onChange={e => setVendor(e.target.value)}>
                  <option value="">Not sure yet</option>
                  {state.suppliers.map(v => <option key={v} value={v}>{v}</option>)}
                </select></div>
              <div className="field"><label htmlFor="r-due">Due at</label><input id="r-due" type="time" required value={time} onChange={e => setTime(e.target.value)} /></div>
            </div>
            <p className="form-note">{cars.find(j => j.id === chosen)?.status === 'in_progress' ? 'The car stays on the lift until the part arrives.' : 'The car can\'t start until the part arrives.'} Foresight uses the supplier's real delivery record to judge when it will really come.</p>
          </>)}
          {kind === 'extra_work' && (<>
            <div className="field"><label htmlFor="r-what">What did you find?</label><textarea id="r-what" required maxLength={500} value={note} placeholder="Rear rotors are worn below the limit" onChange={e => setNote(e.target.value)} /></div>
            <div className="field"><label htmlFor="r-xmin">How long would it take? (minutes)</label><input id="r-xmin" type="number" min="5" max="480" step="5" required value={minutes} onChange={e => setMinutes(e.target.value)} /></div>
            <p className="form-note">Nothing changes until the customer agrees. Your service manager asks them, and you get a notification with the answer.</p>
          </>)}
          {kind === 'message' && (<>
            {manager ? (
              <div className="field"><label htmlFor="r-to">To</label><select id="r-to" value={techId} onChange={e => setTechId(e.target.value)}>{state.technicians.map(t => <option key={t.id} value={t.id}>{t.name} ({t.bay})</option>)}</select></div>
            ) : (
              <div className="field"><label htmlFor="r-about">About a car? (optional)</label>
                <select id="r-about" value={aboutCar} onChange={e => setAboutCar(e.target.value)}>
                  <option value="">No particular car</option>
                  {cars.map(j => <option key={j.id} value={j.id}>{j.car}, {j.customer}</option>)}
                </select></div>
            )}
            <div className="field"><label htmlFor="r-msg">Message</label><textarea id="r-msg" required maxLength={500} value={note} onChange={e => setNote(e.target.value)} placeholder={manager ? 'Please come to the service desk' : 'Lift 2 is making a grinding noise'} /></div>
          </>)}
          {kind === 'job_overrun' && <div className="field"><label htmlFor="r-min">Extra minutes needed</label><input id="r-min" type="number" min="5" max="480" step="5" required value={minutes} onChange={e => setMinutes(e.target.value)} /></div>}
          {kind === 'tech_leaves' && !manager && (
            <div className="field"><label htmlFor="r-at">I have to leave at</label><input id="r-at" type="time" required value={time} onChange={e => setTime(e.target.value)} /></div>
          )}
          {kind === 'tech_leaves' && manager && (
            <div className="field-row">
              <div className="field"><label htmlFor="r-tech">Who is leaving?</label><select id="r-tech" value={techId} onChange={e => setTechId(e.target.value)}>{state.technicians.map(t => <option key={t.id} value={t.id}>{t.name} ({t.bay})</option>)}</select></div>
              <div className="field"><label htmlFor="r-at">At what time?</label><input id="r-at" type="time" required value={time} onChange={e => setTime(e.target.value)} /></div>
            </div>
          )}
          {kind === 'walk_in' && (
            <>
              <div className="field-row">
                <div className="field"><label htmlFor="w-car">Car</label><input id="w-car" required value={walkIn.car} placeholder="Ioniq 5" onChange={e => setWalkIn({ ...walkIn, car: e.target.value })} /></div>
                <div className="field"><label htmlFor="w-cust">Customer</label><input id="w-cust" required value={walkIn.customer} placeholder="Mr. Shah" onChange={e => setWalkIn({ ...walkIn, customer: e.target.value })} /></div>
              </div>
              <div className="field-row">
                <div className="field"><label htmlFor="w-type">Work needed</label><select id="w-type" value={walkIn.type} onChange={e => setWalkIn({ ...walkIn, type: e.target.value })}>{Object.entries(state.job_types).map(([k, t]) => <option key={k} value={k}>{t.label}</option>)}</select></div>
                <div className="field"><label htmlFor="w-prom">Promised by</label><input id="w-prom" type="time" required value={walkIn.promised} onChange={e => setWalkIn({ ...walkIn, promised: e.target.value })} /></div>
              </div>
              <label className="check"><input type="checkbox" checked={walkIn.urgent} onChange={e => setWalkIn({ ...walkIn, urgent: e.target.checked })} />This is urgent</label>
            </>
          )}
          {kind !== 'message' && kind !== 'extra_work' && <p className="form-note">Logged at {fmt(state.clock)}. {state.autopilot ? 'Foresight will re-plan the day straight away.' : 'Foresight will update the forecast and suggest fixes.'}{!manager && ' Your service manager is notified.'}</p>}
          <div className="form-actions">
            {options.length > 1 && <button type="button" className="btn" onClick={() => setKind(null)}>Back</button>}
            <button className="btn btn-primary" disabled={!!busy || (needsCar && !chosen)}>{kind === 'message' ? 'Send' : kind === 'extra_work' ? 'Ask for the OK' : 'Report it'}</button>
          </div>
        </form>
      )}
    </Dialog>
  )
}
