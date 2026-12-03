import { api } from '../../api/client'
import { fmt } from '../../lib/format'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import { Icon } from '../ui/Icon'

/** The context bar under the app bar: which store, and the simulated workshop clock.
 *  Managers move the clock forward to play out the day. */
export function LocalNav() {
  const { state, run, busy } = useLoadedLane()
  const { session, can } = useAuth()
  const advance = (minutes: number) =>
    run('Moving the clock forward', () => api.setClock(Math.min(19, state.clock + minutes / 60)), 'Clock moved forward')
  const dayOver = state.clock >= 19
  return (
    <div className="lnav">
      <div className="lnav-inner">
        <p className="lnav-title"><Icon name="garage" size={16} /><span>{session!.store.name}</span></p>
        <div className="lnav-clock" role="group" aria-label="Workshop time (simulated)" title="Workshop time is simulated. Move it forward to play out the day.">
          <span className="lnav-label">Workshop time</span>
          <b className="lnav-time" key={state.clock}>{fmt(state.clock)}</b>
          {can('plan') && <>
            <button className="pill pill-quiet" disabled={!!busy || dayOver} onClick={() => advance(15)} title="Move workshop time forward 15 minutes">
              <span className="long">+15 min</span><span className="short">+15m</span>
            </button>
            <button className="pill" disabled={!!busy || dayOver} onClick={() => advance(60)} title="Move workshop time forward 1 hour">
              <Icon name="forward" size={13} /><span className="long">+1 hr</span><span className="short">+1h</span>
            </button>
          </>}
        </div>
      </div>
    </div>
  )
}
