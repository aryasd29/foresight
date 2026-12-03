import { api } from '../../api/client'
import { Gauge } from '../../components/ui/Gauge'
import { Icon } from '../../components/ui/Icon'
import { Term } from '../../components/ui/InfoTip'
import { riskLevel } from '../../lib/risk'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import { HandMoves } from './HandMoves'

/** Today at a glance: one sentence, three dials and the main actions. */
export function Cluster() {
  const { state, run, busy, open, openCompare } = useLoadedLane()
  const { can, session } = useAuth()
  const reports = can('plan') || can('report_own')
  const k = state.kpis
  const empty = k.scheduled === 0
  const headline = empty ? 'No cars booked yet'
    : k.at_risk === 0 ? `All ${k.scheduled} cars on track`
    : `${k.at_risk} of ${k.scheduled} cars may miss their pickup time`
  const onTime = Math.round(k.p_all_on_time * 100)
  // every bay is open 8 AM to 7 PM, so a day holds 11 bay hours per technician
  const bayHours = Math.max(1, state.technicians.length * 11)
  return (
    <section className="summary" aria-label="Today at a glance">
      <div className="summary-head">
        <div>
          <h1>{headline}</h1>
          {empty && <p>Add bookings or load the sample day in Setup.</p>}
        </div>
        <div className="summary-actions">
          {reports && (
            <button className="btn" disabled={!!busy} onClick={() => open({ kind: 'report' })}>
              <Icon name="warning" size={16} />Report a problem
            </button>
          )}
          {can('plan') && (
            <button className="btn btn-primary" disabled={!!busy || empty} onClick={() => open({ kind: 'optimise' })}
              title="Find a better bay and order for every car. You see the changes before anything is applied.">
              <Icon name="bolt" size={16} />Optimise today's plan
            </button>
          )}
        </div>
      </div>
      {!empty && (
        <dl className="readouts">
          <div><dt><Term tip={`Foresight simulates the rest of today ${state.forecast.runs.toLocaleString()} times. This is the share of those days in which every car is ready by its promised time.`}>Chance all cars are on time</Term></dt><dd className={`is-${riskLevel(1 - k.p_all_on_time)}`}><Gauge fraction={k.p_all_on_time} reading={`${onTime}%`} min="0" max="100%" tone={riskLevel(1 - k.p_all_on_time)} /></dd></div>
          <div><dt><Term tip="The average number of cars that miss their promised time across the simulated days. 0.6 means probably none, possibly one.">Expected late cars</Term></dt><dd><Gauge fraction={k.expected_late / Math.max(1, k.scheduled)} reading={k.expected_late.toFixed(1)} min="0" max={`${k.scheduled} cars`} /></dd></div>
          <div><dt><Term align="end" tip="Hours a car is expected to sit in a bay waiting for a part, so the bay can't be used for anything else.">Bay hours waiting on parts</Term></dt><dd><Gauge fraction={k.blocked_hours / bayHours} reading={k.blocked_hours.toFixed(1)} min="0" max={`${bayHours} h`} /></dd></div>
        </dl>
      )}
      <HandMoves />
      <div className="summary-foot">
        {can('plan') ? (
          <label className="switch" title="When on, reporting a problem re-plans the day straight away and messages any customer whose car is now likely to be late. When off, you get suggested fixes to apply yourself.">
            <input type="checkbox" checked={state.autopilot} disabled={!!busy} onChange={e => run('Saving', () => api.setAutopilot(e.target.checked))} />
            <span className="switch-track" aria-hidden="true" />
            <span>Fix problems automatically</span>
          </label>
        ) : (
          <p className="role-note"><Icon name="user" size={14} />{session!.user.role_label} view. {can('report_own') ? 'You can report problems in your bay.' : 'Changes are made by a service manager.'}</p>
        )}
        {!empty && <button className="link-btn summary-compare" onClick={openCompare} disabled={!!busy}>Compare with no re-planning<Icon name="chevron" size={14} /></button>}
      </div>
    </section>
  )
}
