import { api } from '../../api/client'
import { Gauge } from '../../components/ui/Gauge'
import { Icon } from '../../components/ui/Icon'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'

/** The instrument cluster: one dial, one sentence, three readouts and the two main actions. */
export function Cluster() {
  const { state, run, busy, open } = useLoadedLane()
  const { can, session } = useAuth()
  const reports = can('plan') || can('report_own')
  const k = state.kpis
  const empty = k.scheduled === 0
  const headline = empty ? 'No cars booked yet'
    : k.at_risk === 0 ? `All ${k.scheduled} cars are on track`
    : `${k.at_risk} of ${k.scheduled} cars may miss their pickup time`
  return (
    <section className="cluster" aria-label="Today at a glance">
      <Gauge value={empty ? 1 : k.p_all_on_time} caption="chance every car is ready on time" />
      <div className="cluster-main">
        <h1>{headline}</h1>
        <p>{empty ? 'Add bookings in Setup, or load the sample day, and Foresight will forecast it.'
          : 'Foresight replays the rest of today a thousand times using this workshop\'s history, and counts how often each car runs late.'}</p>
        <dl className="readouts">
          <div><dt>Cars at risk</dt><dd>{k.at_risk}</dd></div>
          <div><dt>Expected late</dt><dd>{k.expected_late.toFixed(1)}</dd></div>
          <div><dt title="Hours a car sits in a bay waiting for a part">Bay hours lost to parts</dt><dd>{k.blocked_hours.toFixed(1)}</dd></div>
        </dl>
      </div>
      <div className="cluster-actions">
        {can('plan') && (
          <button className="btn btn-primary btn-lg" disabled={!!busy || empty} onClick={() => open({ kind: 'optimise' })}>
            <Icon name="wrench" />Optimise today's plan
          </button>
        )}
        {reports && (
          <button className="btn btn-on-dark btn-lg" disabled={!!busy} onClick={() => open({ kind: 'report' })}>
            <Icon name="warning" />Report a problem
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
