import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api/client'
import { Plate } from '../../components/ui/Badges'
import { Icon } from '../../components/ui/Icon'
import { fmt, fromInput, toInput } from '../../lib/format'
import { carRows } from '../../lib/risk'
import { useLoadedLane } from '../../state/LaneContext'

const NEW_BOOKING = { car: '', customer: '', type: 'oil', appointment: '09:00', promised: '12:00', part_name: '', part_vendor: '', part_eta: '', part_sister_available: false }
const NEW_TECH = { name: '', bay: '', ev_certified: false, shift_end: '18:00' }

/** A file field that looks like the rest of the app and shows the chosen file's name. */
function FilePick({ label, file, onPick }: { label: string; file: File | null; onPick: (f: File | null) => void }) {
  return (
    <label className="filepick">
      <span className="filepick-label">{label}</span>
      <span className="filepick-row">
        <span className="btn"><Icon name="upload" size={16} />Choose file</span>
        <span className={file ? 'filepick-name' : 'filepick-name muted'}>{file ? file.name : 'No file chosen'}</span>
      </span>
      <input type="file" accept=".csv,text/csv" className="sr-only" onChange={e => onPick(e.target.files?.[0] ?? null)} />
    </label>
  )
}

/** Where a day begins: choose the bookings, check the crew, add or remove cars. */
export function SetupPage() {
  const { state, run, busy } = useLoadedLane()
  const navigate = useNavigate()
  const [booking, setBooking] = useState(NEW_BOOKING)
  const [tech, setTech] = useState(NEW_TECH)
  const [bookingsFile, setBookingsFile] = useState<File | null>(null)
  const [techFile, setTechFile] = useState<File | null>(null)
  const [confirming, setConfirming] = useState<'sample' | 'empty' | null>(null)
  const rows = carRows(state).sort((a, b) => a.job.appointment - b.job.appointment)
  const off = !!busy
  const startDay = (label: string, action: () => ReturnType<typeof api.state>, done: string) =>
    run(label, () => action().then(s => { navigate('/'); return s }), done)

  return (
    <div className="page">
      <header className="page-head">
        <h1>Set up the day</h1>
        <p>Choose today's bookings, then check who is working. Starting a new day resets workshop time to 8:00 AM.</p>
      </header>

      <section className="starts" aria-label="Start a day">
        <div className="start">
          <b>Use the sample day</b><span>14 bookings across 5 bays, with a late part and a busy afternoon. Best for a first look.</span>
          {confirming === 'sample' ? (
            <div className="start-confirm"><span>This replaces today's bookings, resets workshop time and turns automatic fixes on.</span>
              <div className="form-actions"><button className="btn" onClick={() => setConfirming(null)}>Cancel</button>
                <button className="btn btn-primary" disabled={off} onClick={() => { setConfirming(null); startDay('Loading the sample day', api.loadSampleDay, 'Sample day loaded') }}>Replace</button></div></div>
          ) : <button className="btn" disabled={off} onClick={() => setConfirming('sample')}>Load sample day</button>}
        </div>
        <div className="start">
          <b>Start an empty day</b><span>Keeps your technicians and clears the bookings. Add bookings one at a time below.</span>
          {confirming === 'empty' ? (
            <div className="start-confirm"><span>This removes all of today's bookings and resets workshop time.</span>
              <div className="form-actions"><button className="btn" onClick={() => setConfirming(null)}>Cancel</button>
                <button className="btn btn-primary" disabled={off} onClick={() => { setConfirming(null); run('Starting an empty day', api.startEmptyDay, 'Empty day started') }}>Clear bookings</button></div></div>
          ) : <button className="btn" disabled={off} onClick={() => setConfirming('empty')}>Start empty day</button>}
        </div>
        <form className="start start-upload" onSubmit={e => { e.preventDefault(); if (bookingsFile) startDay('Reading your file', () => api.uploadDay(bookingsFile, techFile), 'Your day is loaded') }}>
          <b>Upload a spreadsheet</b>
          <span>Today's bookings exported from your DMS as CSV. <a href="/api/day/template.csv" download="foresight-bookings-template.csv">Download the template</a> to see the columns.</span>
          <FilePick label="Bookings (CSV)" file={bookingsFile} onPick={setBookingsFile} />
          <FilePick label="Technicians (CSV, optional)" file={techFile} onPick={setTechFile} />
          <button className="btn btn-primary" disabled={off || !bookingsFile}>Upload and forecast</button>
        </form>
      </section>

      <section className="card">
        <header className="card-head"><h2>Technicians</h2><span className="muted">{state.technicians.length} on today's roster</span></header>
        <p className="card-lede">Changes save as soon as you make them. Only EV-certified technicians are given EV work.</p>
        <div className="table-scroll">
          <table className="table">
            <thead><tr><th>Name</th><th>Bay</th><th>Works on EVs</th><th>Leaves at</th><th>Cars today</th><th /></tr></thead>
            <tbody>{state.technicians.map(t => {
              const n = (state.plan[t.id] || []).length
              return (
                <tr key={t.id}>
                  <td><b>{t.name}</b></td><td>{t.bay}</td>
                  <td><input aria-label={`${t.name} works on EVs`} type="checkbox" checked={t.ev_certified} disabled={off}
                    onChange={e => run('Saving', () => api.updateTechnician(t.id, { ev_certified: e.target.checked }), 'Saved')} /></td>
                  <td><input aria-label={`${t.name} leaves at`} type="time" key={t.shift_end} defaultValue={toInput(t.shift_end)} disabled={off}
                    onBlur={e => { const v = fromInput(e.target.value); if (e.target.value && v !== t.shift_end) run('Saving', () => api.updateTechnician(t.id, { shift_end: v }), 'Saved') }} /></td>
                  <td>{n}</td>
                  <td className="cell-action">{n === 0 && state.technicians.length > 1 &&
                    <button className="link-btn" disabled={off} onClick={() => run('Removing', () => api.removeTechnician(t.id), `${t.name} removed`)}>Remove</button>}</td>
                </tr>
              )
            })}</tbody>
          </table>
        </div>
        <form className="form form-inline" onSubmit={e => {
          e.preventDefault()
          run('Adding the technician', () => api.addTechnician({ ...tech, shift_end: fromInput(tech.shift_end) }).then(s => { setTech(NEW_TECH); return s }), 'Technician added')
        }}>
          <div className="field"><label htmlFor="t-name">New technician</label><input id="t-name" required value={tech.name} placeholder="Farah" onChange={e => setTech({ ...tech, name: e.target.value })} /></div>
          <div className="field"><label htmlFor="t-bay">Bay</label><input id="t-bay" required value={tech.bay} placeholder={`Bay ${state.technicians.length + 1}`} onChange={e => setTech({ ...tech, bay: e.target.value })} /></div>
          <div className="field"><label htmlFor="t-end">Leaves at</label><input id="t-end" type="time" required value={tech.shift_end} onChange={e => setTech({ ...tech, shift_end: e.target.value })} /></div>
          <label className="check"><input type="checkbox" checked={tech.ev_certified} onChange={e => setTech({ ...tech, ev_certified: e.target.checked })} />Works on EVs</label>
          <button className="btn" disabled={off}>Add technician</button>
        </form>
      </section>

      <section className="card">
        <header className="card-head"><h2>Add a booking</h2></header>
        <form className="form form-grid" onSubmit={e => {
          e.preventDefault()
          run('Adding the booking', () => api.addBooking({
            ...booking, appointment: fromInput(booking.appointment), promised: fromInput(booking.promised),
            part_name: booking.part_name || null, part_vendor: booking.part_vendor || null, part_eta: booking.part_eta ? fromInput(booking.part_eta) : null,
          }).then(s => { setBooking(NEW_BOOKING); return s }), 'Booking added')
        }}>
          <div className="field"><label htmlFor="b-car">Car</label><input id="b-car" required value={booking.car} placeholder="Creta" onChange={e => setBooking({ ...booking, car: e.target.value })} /></div>
          <div className="field"><label htmlFor="b-cust">Customer</label><input id="b-cust" required value={booking.customer} placeholder="Mrs. Rao" onChange={e => setBooking({ ...booking, customer: e.target.value })} /></div>
          <div className="field"><label htmlFor="b-type">Work</label><select id="b-type" value={booking.type} onChange={e => setBooking({ ...booking, type: e.target.value })}>{Object.entries(state.job_types).map(([k, t]) => <option key={k} value={k}>{t.label} ({t.book_hours} h)</option>)}</select></div>
          <div className="field"><label htmlFor="b-appt">Arrives at</label><input id="b-appt" type="time" required value={booking.appointment} onChange={e => setBooking({ ...booking, appointment: e.target.value })} /></div>
          <div className="field"><label htmlFor="b-prom">Promised by</label><input id="b-prom" type="time" required value={booking.promised} onChange={e => setBooking({ ...booking, promised: e.target.value })} /></div>
          <div className="field"><label htmlFor="b-part">Part to wait for, optional</label><input id="b-part" value={booking.part_name} placeholder="brake pads" onChange={e => setBooking({ ...booking, part_name: e.target.value })} /></div>
          {booking.part_name && (
            <>
              <div className="field"><label htmlFor="b-ven">Supplier</label><input id="b-ven" value={booking.part_vendor} placeholder="QuickSpares" onChange={e => setBooking({ ...booking, part_vendor: e.target.value })} /></div>
              <div className="field"><label htmlFor="b-eta">Part due at</label><input id="b-eta" type="time" required value={booking.part_eta} onChange={e => setBooking({ ...booking, part_eta: e.target.value })} /></div>
              <label className="check"><input type="checkbox" checked={booking.part_sister_available} onChange={e => setBooking({ ...booking, part_sister_available: e.target.checked })} />{state.sister_store} has it in stock</label>
            </>
          )}
          <div className="form-actions"><button className="btn btn-primary" disabled={off}>Add booking</button></div>
        </form>
      </section>

      <section className="card card-flush">
        <header className="card-head card-head-pad"><h2>Today's bookings</h2><span className="muted">{rows.length}</span></header>
        {rows.length === 0 ? <p className="empty">No bookings yet. Add one above, upload a spreadsheet, or load the sample day.</p> : (
          <div className="table-scroll">
            <table className="table">
              <thead><tr><th>Repair order</th><th>Car</th><th>Work</th><th>Arrives</th><th>Promised</th><th>Part</th><th /></tr></thead>
              <tbody>{rows.map(({ job: j, techName }) => (
                <tr key={j.id}>
                  <td><Plate ro={j.ro_number} /></td>
                  <td><b>{j.car}</b><br /><span className="muted">{j.customer}</span></td>
                  <td>{j.label}</td><td>{fmt(j.appointment)}</td><td>{fmt(j.promised)}</td>
                  <td>{j.part ? <>{j.part.name}<br /><span className="muted">{j.part.source === 'sister' ? state.sister_store : j.part.vendor}, {fmt(j.part.eta)}</span></> : <span className="muted">—</span>}</td>
                  <td className="cell-action">{j.status === 'scheduled' && techName &&
                    <button className="link-btn" disabled={off} onClick={() => run('Removing the booking', () => api.removeBooking(j.id), 'Booking removed')}>Remove</button>}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}
