import { Dialog } from '../../components/ui/Overlay'
import { useLoadedLane } from '../../state/LaneContext'

const ROWS: [string, string, (v: number) => string][] = [
  ['Expected late pickups', 'Expected late cars', v => v.toFixed(1)],
  ['Bay-hours blocked waiting for parts', 'Bay hours waiting on parts', v => v.toFixed(1)],
  ['Customers surprised by a delay', 'Customers surprised by a delay', v => v.toFixed(1)],
  ['Chance every promise is kept', 'Chance all cars are on time', v => `${Math.round(v)}%`],
]

/** The same day, with the same problems, replayed with and without Foresight. */
export function CompareDialog() {
  const { compare, close } = useLoadedLane()
  return (
    <Dialog title="With and without re-planning" onClose={close} wide>
      {!compare ? <div className="skeleton" style={{ height: 220 }} aria-label="Simulating both versions of the day" /> : (
        <>
          <p className="muted">Today's bookings and problems, simulated 1,000 times two ways: with Foresight's changes, and with no re-planning, no part transfers and no early messages to customers. Shorter bars are better, except for the last row.</p>
          <div className="duel">
            {ROWS.map(([key, label, show]) => {
              const r = compare.rows.find(x => x.label === key)
              if (!r) return null
              const better = r.better === 'lower' ? r.with <= r.without : r.with >= r.without
              const max = Math.max(r.with, r.without, 0.01)
              return (
                <div className="duel-row" key={key}>
                  <span className="duel-label">{label}</span>
                  <div className="duel-bars">
                    <div><span>Without</span><i style={{ width: `${(r.without / max) * 100}%` }} className="bar-without" /><b>{show(r.without)}</b></div>
                    <div><span>With Foresight</span><i style={{ width: `${(r.with / max) * 100}%` }} className={better ? 'bar-with' : 'bar-worse'} /><b>{show(r.with)}</b></div>
                  </div>
                </div>
              )
            })}
          </div>
          <p className="form-note">Averages across the simulated days, from the current workshop time to closing.</p>
        </>
      )}
    </Dialog>
  )
}
