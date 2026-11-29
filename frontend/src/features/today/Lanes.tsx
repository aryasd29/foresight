import { fmt, pct } from '../../lib/format'
import { riskLevel } from '../../lib/risk'
import { useLoadedLane } from '../../state/LaneContext'

const START = 8, END = 19
const x = (h: number) => ((Math.min(Math.max(h, START), END) - START) / (END - START)) * 100
const HOURS = Array.from({ length: END - START + 1 }, (_, i) => START + i)

/** The service lane as a road: one lane per technician, cars placed at their most likely times. */
export function Lanes() {
  const { state, open } = useLoadedLane()
  return (
    <section className="card">
      <header className="card-head">
        <h2>Service lanes</h2>
        <ul className="legend" aria-label="Colours">
          <li><i className="lamp lamp-ok" />On track</li><li><i className="lamp lamp-watch" />Watch</li><li><i className="lamp lamp-late" />Likely late</li>
        </ul>
      </header>
      <div className="lanes-scroll">
        <div className="lanes">
          <div className="lane lane-head" aria-hidden="true">
            <div />
            <div className="lane-hours">{HOURS.map(h => <span key={h} style={{ left: `${x(h)}%` }}>{h > 12 ? h - 12 : h}{h === 12 ? ' pm' : h === START ? ' am' : ''}</span>)}</div>
          </div>
          {state.technicians.map(t => (
            <div className="lane" key={t.id}>
              <div className="lane-who"><b>{t.name}</b><span>{t.bay}{t.ev_certified && <em className="ev">EV</em>}</span></div>
              <div className="lane-track">
                {HOURS.slice(1, -1).map(h => <i key={h} className="lane-hour" style={{ left: `${x(h)}%` }} />)}
                {t.shift_end < END && <i className="lane-closed" style={{ left: `${x(t.shift_end)}%` }} title={`${t.name} leaves at ${fmt(t.shift_end)}`} />}
                {(state.plan[t.id] || []).map(id => {
                  const j = state.jobs[id], f = state.forecast.jobs[id]
                  if (!j || !f) return null
                  const look = j.status === 'done' ? 'done' : riskLevel(f.p_late)
                  const end = Math.min(f.plan_end, END)
                  const tip = `${j.car}, ${j.label}\nPromised ${fmt(j.promised)}, likely ready ${fmt(f.p50)}\n${j.status === 'done' ? 'Finished' : `${pct(f.p_late)} chance of running late`}`
                  return (
                    <button key={id} title={tip} onClick={() => open({ kind: 'job', id })}
                      className={`car car-${look}${j.status === 'in_progress' ? ' car-active' : ''}${j.urgent ? ' car-urgent' : ''}`}
                      style={{ left: `${x(f.plan_start)}%`, width: `${Math.max(x(end) - x(f.plan_start), 2.6)}%` }}>
                      <span className="car-name">{j.car}</span>
                      {(look === 'watch' || look === 'late') && <span className="car-risk">{pct(f.p_late)}</span>}
                    </button>
                  )
                })}
                <i className="lane-now" style={{ left: `${x(state.clock)}%` }} />
              </div>
            </div>
          ))}
        </div>
      </div>
      <p className="card-note">The bright line is the time now. Hatched cars are in the bay. Select any car to see why it is on track or at risk.</p>
    </section>
  )
}
