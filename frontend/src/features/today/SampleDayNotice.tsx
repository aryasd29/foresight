import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'

const hiddenKey = (storeId: string) => `foresight-sample-hidden-${storeId}`
const wasHidden = (storeId: string) => { try { return localStorage.getItem(hiddenKey(storeId)) === '1' } catch { return false } }

/** A new workshop starts with the same made-up day as the demo accounts. Say so, so nobody mistakes it for
 *  someone else's workshop, and show what to do next. Not shown in the demo workshops, where the sample day is the point. */
export function SampleDayNotice() {
  const { session, can } = useAuth()
  const { state } = useLoadedLane()
  const store = session!.store
  const [hidden, setHidden] = useState(() => wasHidden(store.id))
  if (store.demo || state.day_kind !== 'sample' || hidden) return null
  const hide = () => { try { localStorage.setItem(hiddenKey(store.id), '1') } catch { /* private mode */ } setHidden(true) }
  return (
    <section className="card intro" aria-labelledby="sample-day-h">
      <header className="card-head">
        <h2 id="sample-day-h">You're looking at a sample day</h2>
        <div className="intro-actions">
          {can('setup') && <Link className="btn btn-primary" to="/setup">Load your own day</Link>}
          {can('users') && <Link className="btn" to="/people">Invite your team</Link>}
          <button className="btn" onClick={hide}>Hide</button>
        </div>
      </header>
      <p>
        {store.name} is your own workshop, and no other dealership can see it. To give you something to try, it starts
        with the same made-up cars, technicians and 8:00 AM start as the demo accounts. Nothing here is real, and
        changes you make don't affect anyone else.
        {can('setup')
          ? ' When you\'re ready, upload your bookings and technicians in Setup, or start an empty day there.'
          : ' Your service manager will load the real day.'}
      </p>
    </section>
  )
}
