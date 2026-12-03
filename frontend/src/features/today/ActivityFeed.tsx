import { fmt } from '../../lib/format'
import { useLoadedLane } from '../../state/LaneContext'
import type { LogEntry } from '../../types'

const WHO: Record<LogEntry['agent'], string> = {
  Forecast: 'Forecast', Dispatch: 'Schedule', Parts: 'Parts', Customer: 'Customer message', Event: 'Reported', Manager: 'Manager', Technician: 'Technician',
}

export function ActivityList({ log, limit }: { log: LogEntry[]; limit?: number }) {
  return (
    <ol className="feed">
      {(limit ? log.slice(0, limit) : log).map((entry, i) => (
        <li key={i} className={`feed-item feed-${entry.agent.toLowerCase()}`}>
          <i className="feed-dot" aria-hidden="true" />
          <div>
            <p className="feed-meta"><b>{entry.by && (entry.agent === 'Manager' || entry.agent === 'Technician' || entry.agent === 'Event') ? entry.by : WHO[entry.agent]}</b><time>{fmt(entry.time)}</time></p>
            <p>{entry.text}</p>
          </div>
        </li>
      ))}
    </ol>
  )
}

export function ActivityFeed() {
  const { state, open } = useLoadedLane()
  // moving the simulated clock is logged every time; the preview keeps to what actually happened
  const recent = state.log.filter(e => !(e.agent === 'Event' && e.text.startsWith('Workshop time moved')))
  return (
    <section className="card">
      <header className="card-head">
        <h2>Activity</h2>
        <button className="link-btn" onClick={() => open({ kind: 'activity' })}>See all {state.log.length}</button>
      </header>
      <ActivityList log={recent} limit={4} />
    </section>
  )
}
