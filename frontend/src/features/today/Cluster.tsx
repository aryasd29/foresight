import { api } from '../../api/client'
import { Icon } from '../../components/ui/Icon'
import { riskLevel } from '../../lib/risk'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'

/** Today at a glance: one sentence, four numbers and the two main actions. */
export function Cluster() {
  const { state, run, busy, open } = useLoadedLane()
  const { can, session } = useAuth()
  const reports = can('plan') || can('report_own')
  const k = state.kpis
  const empty = k.scheduled === 0
  const headline = empty ? 'No cars booked yet'
    : k.at_risk === 0 ? `All ${k.scheduled} cars on track`
    : `${k.at_risk} of ${k.scheduled} cars may miss their pickup time`
  const onTime = Math.round(k.p_all_on_time * 100)
  return (
    <section className="summary" aria-label="Today at a glance">
      <div className="summary-main">
        <h1>{headline}</h1>
        {empty ? <p>Add bookings or load the sample day in Setup.</p> : (
          <dl className="readouts">
            <div title={`Out of ${state.forecast.runs.toLocaleString()} simulated days`}><dt>Every car on time</dt><dd className={`is-${riskLevel(1 - k.p_all_on_time)}`}>{onTime}%</dd></div>
            <div><dt>Cars at risk</dt><dd>{k.at_risk}</dd></div>
            <div><dt>Expected late</dt><dd>{k.expected_late.toFixed(1)}</dd></div>
            <div title="Hours a car sits in a bay waiting for a part"><dt>Bay hours lost to parts</dt><dd>{k.blocked_hours.toFixed(1)}</dd></div>
          </dl>
        )}
      </div>
      <div className="summary-actions">
        {can('plan') && (
          <button className="btn btn-primary" disabled={!!busy || empty} onClick={() => open({ kind: 'optimise' })}>
            Optimise today's plan
          </button>
        )}
        {reports && (
          <button className="btn" disabled={!!busy} onClick={() => open({ kind: 'report' })}>
            Report a problem
          </button>
        )}
        {can('plan') ? (
          <label className="switch">
            <input type="checkbox" checked={state.autopilot} disabled={!!busy} onChange={e => run('Saving', () => api.setAutopilot(e.target.checked))} />
            <span className="switch-track" aria-hidden="true" />
            <span>Fix problems automatically</span>
          </label>
        ) : (
          <p className="role-note"><Icon name="user" size={14} />{session!.user.role_label} view. {can('report_own') ? 'You can report problems in your bay.' : 'Changes are made by a service manager.'}</p>
        )}
      </div>
    </section>
  )
}
