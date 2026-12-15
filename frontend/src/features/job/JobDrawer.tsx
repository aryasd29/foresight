import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { Plate, RiskBadge, StageBadge } from '../../components/ui/Badges'
import { Icon } from '../../components/ui/Icon'
import { Term } from '../../components/ui/InfoTip'
import { Drawer } from '../../components/ui/Overlay'
import { fmt } from '../../lib/format'
import { stageOf } from '../../lib/risk'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import type { Explanation, ReportKind } from '../../types'
import { useHandMoves } from '../today/HandMoves'

/** Everything about one car: its timing, why it is at risk, what was done, and quick actions. */
export function JobDrawer({ id }: { id: string }) {
  const { state, close, ask, open, run, busy } = useLoadedLane()
  const { can, session } = useAuth()
  const [moveTo, setMoveTo] = useState('')
  const hand = useHandMoves()
  const [info, setInfo] = useState<Explanation | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    setFailed(null)
    api.explain(id).then(e => live && setInfo(e)).catch(e => live && setFailed(e.message))
    return () => { live = false }
  }, [id, state])

  const job = state.jobs[id]
  if (!job) return <Drawer title="Car not found" onClose={close}><p>{can('view_all') ? 'This car is no longer part of today.' : 'This car is no longer in your bay.'}</p></Drawer>
  const stage = stageOf(job, state.clock)
  const scheduled = info?.p_late !== undefined
  const owner = Object.entries(state.plan).find(([, ids]) => ids.includes(id))?.[0]
  const mine = !!session?.user.tech_id && session.user.tech_id === owner
  const canReport = can('plan') || (can('report_own') && mine)
  const movable = can('plan') && !!owner && job.status === 'scheduled'
  const targets = state.technicians.filter(t => t.id !== owner && (!state.job_types[job.type]?.needs_ev || t.ev_certified))
  const report = (kind: ReportKind) => open({ kind: 'report', preset: { kind, jobId: id } })
  const waiting = !!job.part && job.part.eta > state.clock
  const bayBusy = !!owner && (state.plan[owner] || []).some(j => state.jobs[j]?.status === 'in_progress')
  const mark = (kind: 'job_start' | 'job_done') =>
    run(kind === 'job_start' ? 'Starting' : 'Saving', () => api.report({ kind, job_id: id }), kind === 'job_start' ? `Started the ${job.car}` : `The ${job.car} is finished`)

  return (
    <Drawer title={`${job.car}, ${job.customer}`} onClose={close}
      footer={scheduled && stage !== 'done' && canReport ? (
        <div className="quick">
          <span className="muted">Something changed for this car?</span>
          <div className="quick-row">
            {job.status === 'in_progress' && <button className="btn btn-primary" disabled={!!busy} onClick={() => mark('job_done')}>Finished</button>}
            {job.status === 'scheduled' && !waiting && !bayBusy && (job.arrived || job.appointment <= state.clock) &&
              <button className="btn" disabled={!!busy} onClick={() => mark('job_start')}>Start work</button>}
            {waiting && <button className="btn" onClick={() => report('part_delay')}>Part is late</button>}
            {waiting && <button className="btn" onClick={() => report('part_arrived')}>Part arrived</button>}
            <button className="btn" onClick={() => report('part_needed')}>Needs another part</button>
            <button className="btn" onClick={() => report('job_overrun')}>Needs more time</button>
            {mine && !can('plan') && <button className="btn" onClick={() => report('extra_work')}>Found extra work</button>}
            {job.status === 'scheduled' && can('plan') && <button className="btn" onClick={() => report('cancellation')}>Cancelled</button>}
          </div>
        </div>
      ) : undefined}>
      <div className="job">
        <div className="job-tags"><Plate ro={job.ro_number} /><StageBadge stage={stage} />{job.urgent && <span className="tag tag-urgent">Urgent</span>}</div>
        {failed && <p className="inline-error">{failed}</p>}
        {!info && !failed && <div className="skeleton" style={{ height: 180 }} />}
        {info && !scheduled && <p>{info.summary}</p>}
        {info && scheduled && (
          <>
            <p className="muted">{info.type} in {info.bay} with {info.technician}</p>
            {stage !== 'done' && <RiskBadge p={info.p_late!} />}
            <dl className="facts">
              <div><dt>Promised</dt><dd>{fmt(info.promised)}</dd></div>
              <div><dt><Term tip="Half of the simulated days finish the car by this time.">Likely ready</Term></dt><dd>{fmt(info.p50)}</dd></div>
              <div><dt><Term align="end" tip="Eight in ten simulated days finish the car by this time. A safe time to give the customer.">80% sure by</Term></dt><dd>{fmt(info.p80)}</dd></div>
            </dl>
            {info.customer_notified && <p className="notice">The customer has been sent an updated time.</p>}
            {info.factors.length > 0 && <section><h3>What affects this car</h3><ul className="bullets">{info.factors.map((f, i) => <li key={i}>{f}</li>)}</ul></section>}
            {info.decisions.length > 0 && <section><h3>Changes made</h3><ul className="bullets">{info.decisions.map((d, i) => <li key={i}>{d}</li>)}</ul></section>}
            {movable && targets.length > 0 && (
              <section className="move">
                <h3>Move to another bay</h3>
                <form className="move-row" onSubmit={e => { e.preventDefault(); const t = moveTo || targets[0].id; run('Moving the car', () => api.moveCar(id, t), `${job.car} moved to ${state.technicians.find(x => x.id === t)?.name}`) }}>
                  <select aria-label="Move to technician" value={moveTo || targets[0].id} onChange={e => setMoveTo(e.target.value)}>
                    {targets.map(t => <option key={t.id} value={t.id}>{t.name} ({t.bay})</option>)}
                  </select>
                  <button className="btn" disabled={!!busy}><Icon name="move" size={16} />Move</button>
                </form>
                {hand.moved.length > 0 && (
                  <p className="move-undo">
                    {hand.moved.some(m => m.job_id === id) ? 'You moved this car by hand.' : `You moved ${hand.moved.length === 1 ? 'one car' : `${hand.moved.length} cars`} by hand.`}
                    <button type="button" className="link-btn" disabled={!!busy} onClick={hand.undo}><Icon name="undo" size={14} />Undo my moves</button>
                  </p>
                )}
              </section>
            )}
            <button className="btn" onClick={() => ask(`Why is the ${job.car} ${info.p_late! >= 0.25 ? 'at risk' : 'on this schedule'}?`)}>Ask the assistant about this car</button>
          </>
        )}
      </div>
    </Drawer>
  )
}
