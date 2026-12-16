import { api } from '../../api/client'
import { Plate, RiskBadge, StageBadge } from '../../components/ui/Badges'
import { GettingStarted, type Step } from '../../components/layout/GettingStarted'
import { Icon } from '../../components/ui/Icon'
import { fmt } from '../../lib/format'
import { stageOf } from '../../lib/risk'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import type { ReportKind } from '../../types'
import { SampleDayNotice } from '../today/SampleDayNotice'

const TECH: Step[] = [
  { title: 'Your current car is at the top', text: 'It shows the promised time and when the forecast expects you to finish.' },
  { title: 'Start and finish cars here', text: 'Start appears once the next car is here and has its part. Tap Finished when it is ready. The plan follows you.' },
  { title: 'Report anything in one tap', text: 'More time, another part, extra work, a late part. Your service manager gets a notification at once.' },
  { title: 'Up next is your queue', text: 'Cars are listed in the order you will work on them, with any part you are waiting for.' },
]

/** A technician's own view: the car in the bay, what comes next, and three buttons to report a problem. */
export function MyDayPage() {
  const { state, open, run, busy } = useLoadedLane()
  const { session, can } = useAuth()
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
  const act = (kind: 'job_start' | 'job_done', jobId: string, car: string) =>
    run(kind === 'job_start' ? 'Starting' : 'Saving', () => api.report({ kind, job_id: jobId }),
      kind === 'job_start' ? `Started the ${car}` : `The ${car} is finished. Your service manager has been told`)
  const waitingPart = (j: typeof jobs[number]) => !!j.part && j.part.eta > state.clock
  // a car can go on the lift once it is here and its part has arrived
  const startable = next.find(j => !waitingPart(j) && (j.arrived || j.appointment <= state.clock)) ?? null
  const f = current ? state.forecast.jobs[current.id] : null
  const first = me.name.split(' ')[0]

  return (
    <div className="page myday">
      <header className="page-head">
        <h1>Hi {first}</h1>
        <p>{me.bay} · {jobs.length} car{jobs.length === 1 ? '' : 's'} today · {done} finished · your shift ends at {fmt(me.shift_end)}</p>
        <div className="page-actions">
          <button className="btn" onClick={() => open({ kind: 'report' })}><Icon name="warning" />Report something</button>
          <button className="btn" onClick={() => open({ kind: 'report', preset: { kind: 'message' } })}><Icon name="send" />Message the manager</button>
        </div>
      </header>
      {!can('view_all') && <SampleDayNotice />}
      <GettingStarted id="technician" steps={TECH} />

      <section className="card myday-now" aria-label="In your bay">
        <span className="kicker">In your bay now</span>
        {current && f ? (
          <>
            <div className="job-tags"><Plate ro={current.ro_number} /><RiskBadge p={f.p_late} /></div>
            <h2>{current.car}</h2>
            <p className="muted">{current.label} for {current.customer}. Promised {fmt(current.promised)}, likely ready {fmt(f.p50)}.</p>
            {waitingPart(current) && <p className="myday-wait"><Icon name="box" size={16} />Waiting for the {current.part!.name}, due {fmt(current.part!.eta)}.</p>}
            <div className="myday-actions">
              <button className="btn btn-lg btn-primary" disabled={!!busy} onClick={() => act('job_done', current.id, current.car)}><Icon name="check" />Finished</button>
              <button className="btn btn-lg" onClick={() => report('job_overrun', current.id)}><Icon name="wrench" />Needs more time</button>
              <button className="btn btn-lg" onClick={() => report('extra_work', current.id)}><Icon name="wrench" />Found extra work</button>
              <button className="btn btn-lg" onClick={() => report('part_needed', current.id)}><Icon name="box" />Needs another part</button>
              {waitingPart(current) && <>
                <button className="btn btn-lg" onClick={() => report('part_delay', current.id)}><Icon name="box" />Part is late</button>
                <button className="btn btn-lg" onClick={() => report('part_arrived', current.id)}><Icon name="check" />Part arrived</button>
              </>}
              <button className="btn btn-lg" onClick={() => open({ kind: 'job', id: current.id })}>Details</button>
            </div>
          </>
        ) : (
          <>
            <h2>{next.length ? 'Bay is free' : 'Nothing left today'}</h2>
            <p className="muted">{next.length ? `Next up: the ${next[0].car} at about ${fmt(state.forecast.jobs[next[0].id]?.plan_start ?? next[0].appointment)}.` : 'Every car on your list is finished. Nice work.'}</p>
            {startable && (
              <div className="myday-actions">
                <button className="btn btn-lg btn-primary" disabled={!!busy} onClick={() => act('job_start', startable.id, startable.car)}><Icon name="play" />Start the {startable.car}</button>
                {startable.id !== next[0].id && <span className="muted">The {next[0].car} {waitingPart(next[0]) ? 'is still waiting for its part' : `is due at ${fmt(next[0].appointment)}`}.</span>}
              </div>
            )}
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
                  <div className="myday-part">
                    {j.part && <span className="muted">{j.part.name}, {waitingPart(j) ? `due ${fmt(j.part.eta)}` : 'here'}</span>}
                    {waitingPart(j) && <button className="link-btn" onClick={() => report('part_delay', j.id)}>Part is late</button>}
                    {waitingPart(j) && <button className="link-btn" onClick={() => report('part_arrived', j.id)}>Part arrived</button>}
                    <button className="link-btn" onClick={() => report('part_needed', j.id)}>Needs another part</button>
                  </div>
                </li>
              )
            })}
          </ul>
        </section>
      )}
    </div>
  )
}
