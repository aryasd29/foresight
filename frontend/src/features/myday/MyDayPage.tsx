import { Plate, RiskBadge, StageBadge } from '../../components/ui/Badges'
import { GettingStarted, type Step } from '../../components/layout/GettingStarted'
import { Icon } from '../../components/ui/Icon'
import { fmt } from '../../lib/format'
import { stageOf } from '../../lib/risk'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import type { ReportKind } from '../../types'

const TECH: Step[] = [
  { title: 'Your current car is at the top', text: 'It shows the promised time and when the forecast expects you to finish.' },
  { title: 'Report changes in one tap', text: 'Needs more time, part is late, part arrived. Your service manager sees it at once.' },
  { title: 'Up next is your queue', text: 'Cars are listed in the order you will work on them, with any part you are waiting for.' },
]

/** A technician's own view: the car in the bay, what comes next, and three buttons to report a problem. */
export function MyDayPage() {
  const { state, open } = useLoadedLane()
  const { session } = useAuth()
  const me = state.technicians.find(t => t.id === session?.user.tech_id)
  if (!me) {
    return (
      <div className="page"><header className="page-head"><h1>My day</h1>
        <p>Your account isn't linked to a bay on today's roster. Ask your admin to link it in People.</p></header></div>
    )
  }
  const ids = state.plan[me.id] || []
  const jobs = ids.map(id => state.jobs[id]).filter(Boolean)
  const current = jobs.find(j => j.status === 'in_progress') ?? null
  const next = jobs.filter(j => j.status === 'scheduled')
  const done = jobs.filter(j => j.status === 'done').length
  const report = (kind: ReportKind, jobId: string) => open({ kind: 'report', preset: { kind, jobId } })
  const f = current ? state.forecast.jobs[current.id] : null
  const first = me.name.split(' ')[0]

  return (
    <div className="page myday">
      <header className="page-head">
        <h1>Hi {first}</h1>
        <p>{me.bay} · {jobs.length} car{jobs.length === 1 ? '' : 's'} today · {done} finished · your shift ends at {fmt(me.shift_end)}</p>
      </header>
      <GettingStarted id="technician" steps={TECH} />

      <section className="card myday-now" aria-label="In your bay">
        <span className="kicker">In your bay now</span>
        {current && f ? (
          <>
            <div className="job-tags"><Plate ro={current.ro_number} /><RiskBadge p={f.p_late} /></div>
            <h2>{current.car}</h2>
            <p className="muted">{current.label} for {current.customer}. Promised {fmt(current.promised)}, likely ready {fmt(f.p50)}.</p>
            <div className="myday-actions">
              <button className="btn btn-lg" onClick={() => report('job_overrun', current.id)}><Icon name="wrench" />Needs more time</button>
              {current.part && <button className="btn btn-lg" onClick={() => report('part_delay', current.id)}><Icon name="box" />Part is late</button>}
              {current.part && stageOf(current, state.clock) === 'waiting_part' &&
                <button className="btn btn-lg" onClick={() => report('part_arrived', current.id)}><Icon name="check" />Part arrived</button>}
              <button className="btn btn-lg" onClick={() => open({ kind: 'job', id: current.id })}>Details</button>
            </div>
          </>
        ) : (
          <>
            <h2>{next.length ? 'Bay is free' : 'Nothing left today'}</h2>
            <p className="muted">{next.length ? `Next up: the ${next[0].car} at about ${fmt(state.forecast.jobs[next[0].id]?.plan_start ?? next[0].appointment)}.` : 'Every car on your list is finished. Nice work.'}</p>
          </>
        )}
      </section>

      {next.length > 0 && (
        <section className="card card-flush">
          <header className="card-head card-head-pad"><h2>Up next</h2><span className="muted">{next.length}</span></header>
          <ul className="myday-list">
            {next.map(j => {
              const fj = state.forecast.jobs[j.id]
              return (
                <li key={j.id}>
                  <button className="myday-row" onClick={() => open({ kind: 'job', id: j.id })}>
                    <span className="mono">{fj ? fmt(fj.plan_start) : fmt(j.appointment)}</span>
                    <span><b>{j.car}</b><span className="muted">{j.label}</span></span>
                    <StageBadge stage={stageOf(j, state.clock)} />
                    {fj && <RiskBadge p={fj.p_late} />}
                  </button>
                  {j.part && (
                    <div className="myday-part">
                      <span className="muted">{j.part.name}, due {fmt(j.part.eta)}</span>
                      <button className="link-btn" onClick={() => report('part_delay', j.id)}>Part is late</button>
                      {stageOf(j, state.clock) === 'waiting_part' && <button className="link-btn" onClick={() => report('part_arrived', j.id)}>Part arrived</button>}
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        </section>
      )}
    </div>
  )
}
