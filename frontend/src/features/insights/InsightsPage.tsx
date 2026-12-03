import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { useLoadedLane } from '../../state/LaneContext'
import type { Learned } from '../../types'

/** What the forecast is built on: technician speed, supplier reliability and no-show rates. */
export function InsightsPage() {
  const { state } = useLoadedLane()
  const [data, setData] = useState<Learned | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  useEffect(() => { api.learned().then(setData).catch(e => setFailed(e.message)) }, [state.technicians.length])

  if (failed) return <div className="page"><p className="inline-error">{failed}</p></div>
  if (!data) return <div className="page"><div className="skeleton" style={{ height: 320 }} /></div>
  const types = Object.keys(state.job_types)
  // "EV diagnostics" stays as it is; "Oil service" becomes "oil service"
  const noun = (t: string) => { const l = state.job_types[t].label; return /^[A-Z]{2}/.test(l) ? l : l[0].toLowerCase() + l.slice(1) }

  return (
    <div className="page">
      <header className="page-head">
        <h1>Insights</h1>
        <p>Learned from {data.counts.repair_orders?.toLocaleString()} past repair orders, {data.counts.parts_deliveries?.toLocaleString()} parts deliveries and {data.counts.appointments?.toLocaleString()} bookings.</p>
      </header>

      <section className="card">
        <header className="card-head"><h2>Technicians</h2></header>
        <p className="card-lede">Time taken compared with the manufacturer's book time. 0.90× is 10% faster than the book; 1.40× is 40% slower.</p>
        <div className="crew">
          {state.technicians.map(t => {
            const known = types.map(ty => ({ ty, s: data.fingerprint[t.id]?.[ty] })).filter((x): x is { ty: string; s: { mean: number; p90: number; n: number } } => !!x.s)
            const quick = known.filter(k => k.s.mean < 0.92), slow = known.filter(k => k.s.mean > 1.12)
            return (
              <article className="crew-card" key={t.id}>
                <h3>{t.name}</h3>
                <p className="muted">{t.bay}{t.ev_certified ? ', EV-certified' : ''}</p>
                {known.length === 0 && <p className="muted">No history yet. Forecasts use the workshop average.</p>}
                {quick.map(k => <p key={k.ty} className="trait trait-quick">Faster at {noun(k.ty)}<b>{k.s.mean.toFixed(2)}×</b></p>)}
                {slow.map(k => <p key={k.ty} className="trait trait-slow">Slower at {noun(k.ty)}<b>{k.s.mean.toFixed(2)}×</b></p>)}
                {known.length > 0 && quick.length === 0 && slow.length === 0 && <p className="muted">Close to book time on everything.</p>}
              </article>
            )
          })}
        </div>
        <details className="more">
          <summary>Show every technician and job type</summary>
          <div className="table-scroll">
            <table className="table">
              <thead><tr><th>Technician</th>{types.map(t => <th key={t}>{state.job_types[t].label}</th>)}</tr></thead>
              <tbody>{state.technicians.map(t => (
                <tr key={t.id}><td><b>{t.name}</b></td>{types.map(ty => {
                  const s = data.fingerprint[t.id]?.[ty]
                  return <td key={ty} className={!s ? 'cell-none' : s.mean > 1.12 ? 'cell-slow' : s.mean < 0.92 ? 'cell-quick' : ''}>{s ? `${s.mean.toFixed(2)}×` : '—'}</td>
                })}</tr>
              ))}</tbody>
            </table>
          </div>
        </details>
      </section>

      <section className="card">
        <header className="card-head"><h2>Parts suppliers</h2></header>
        <p className="card-lede">How often each supplier delivers within 30 minutes of the time they promised.</p>
        <ul className="suppliers">
          {Object.entries(data.suppliers).sort((a, b) => b[1].on_time - a[1].on_time).map(([name, s]) => (
            <li key={name}>
              <div className="supplier-top"><b>{name}</b><span>{Math.round(s.on_time * 100)}% on time</span></div>
              <div className="meter"><i style={{ width: `${s.on_time * 100}%` }} className={s.on_time < 0.7 ? 'meter-late' : s.on_time < 0.9 ? 'meter-watch' : 'meter-ok'} /></div>
              <span className="muted">On a bad day, about {s.p90 >= 1 ? `${s.p90.toFixed(1)} hours` : `${Math.round(s.p90 * 60)} minutes`} late</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="card">
        <header className="card-head"><h2>Customers who do not come</h2></header>
        <div className="noshow">
          <div><b>{Math.round(data.no_show.before_930 * 100)}%</b><span>of bookings before 9:30 AM are missed</span></div>
          <div><b>{Math.round(data.no_show.after_930 * 100)}%</b><span>of later bookings are missed</span></div>
        </div>
      </section>
    </div>
  )
}
